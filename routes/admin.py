from decimal import Decimal, InvalidOperation
from datetime import date, datetime
from zoneinfo import ZoneInfo
import re

from flask import Blueprint, render_template, request, redirect, url_for, flash, send_file, abort
from flask_login import current_user, login_required
from sqlalchemy import or_
from sqlalchemy.orm import selectinload
from sqlalchemy.exc import IntegrityError

from models import db, User, Service, ServicePriceHistory, Sale, Branch, UserBranchAccess, UserBranchAccessHistory, BranchServicePrice, Role, Permission, RolePermission, UserPermissionOverride, PermissionAuditLog, MonthlyGoalOverride
from utils import admin_required, money
from services.authorization import (
    permission_required, report_export_required, has_permission, can_access_branch,
    branch_ids_for_user, goal_seller_scope_query, role_slug,
)
from services.catalog import (
    create_service_prices_for_all_branches, ensure_branch_service_prices,
    reset_branch_service_price, set_branch_service_price, update_service_default_price,
)
from services.settings import get_setting, set_setting, get_cycle_period
from services.excel_exporter import export_sales_xlsx

bp = Blueprint("admin", __name__)

MODULE_LABELS = {
    "dashboard": "Painel",
    "sales": "Pedidos",
    "customers": "Clientes",
    "vehicles": "Veículos",
    "services": "Serviços",
    "finance": "Financeiro",
    "commissions": "Comissões",
    "goals": "Metas",
    "users": "Funcionários",
    "reports": "Relatórios",
    "branches": "Filiais",
    "profile": "Perfil",
}

PERMISSION_DESCRIPTIONS = {
    "dashboard.view_all": "Visualiza os indicadores gerais da operação dentro das filiais autorizadas.",
    "dashboard.view_own": "Visualiza somente os próprios resultados e indicadores.",
    "dashboard.goals.view": "Exibe ou oculta a seção de metas na dashboard deste funcionário.",
    "goals.view": "Permite acessar a aba de metas; vendedores visualizam somente a própria meta.",
    "goals.edit": "Permite personalizar metas de vendedores autorizados.",
    "goals.export": "Permite exportar o relatório de metas em Excel.",
    "sales.view_all": "Consulta os pedidos da equipe dentro do escopo de filiais permitido.",
    "sales.view_own": "Consulta pedidos criados pelo funcionário ou atribuídos a ele.",
    "sales.create": "Registra novos pedidos no sistema.",
    "sales.manage": "Executa ações de gestão nos pedidos que pode acessar.",
    "sales.manage_own": "Altera os próprios pedidos ou aqueles atribuídos ao funcionário.",
    "sales.cancel": "Cancela pedidos conforme as regras do sistema.",
    "sales.refund": "Registra estornos vinculados aos pedidos autorizados.",
    "sales.transfer": "Transfere a responsabilidade de um pedido para outro funcionário.",
    "sales.branch_transfer.request": "Solicita a transferência do pedido para outra filial; o responsável muda somente após a autorização.",
    "sales.branch_transfer.approve": "Aprova ou rejeita transferências de pedidos destinadas às filiais vinculadas ao funcionário.",
    "sales.discount.apply": "Concede descontos limitados ao saldo devedor atual do pedido.",
    "sales.discount.approve": "Aprova descontos que ultrapassam o saldo devedor, conforme a filial responsável.",
    "sales.payments.manage": "Corrige, cancela ou estorna pagamentos registrados, preservando a auditoria e a filial do recebimento.",
    "sales.reopen.review": "Analisa e decide solicitações de reabertura de pedidos.",
    "customers.view": "Consulta os cadastros centralizados de clientes.",
    "customers.create": "Cadastra novos clientes.",
    "customers.edit": "Atualiza os dados dos clientes cadastrados.",
    "vehicles.view": "Consulta veículos vinculados aos clientes.",
    "vehicles.create": "Cadastra veículos no sistema.",
    "vehicles.edit": "Atualiza os dados dos veículos cadastrados.",
    "services.view": "Consulta o catálogo de serviços.",
    "services.select": "Seleciona serviços ao montar um pedido.",
    "services.manage": "Cadastra, altera ou administra serviços e preços.",
    "finance.view_all": "Consulta os dados financeiros gerais dentro do escopo autorizado.",
    "finance.view_own": "Consulta somente os próprios resultados financeiros.",
    "commissions.view_team": "Consulta as comissões da equipe dentro do escopo autorizado.",
    "commissions.view_own": "Consulta somente as próprias comissões.",
    "commissions.settle": "Permite ao Administrador registrar a quitação integral das comissões.",
    "users.view_team": "Consulta os funcionários da equipe, sem administrar suas contas.",
    "reports.view_all": "Acessa relatórios gerais dentro das permissões e filiais autorizadas.",
    "branches.view_all": "Consulta informações de todas as filiais permitidas.",
    "branches.view": "Visualiza as filiais às quais possui acesso.",
    "branches.create": "Cadastra novas filiais no sistema.",
    "branches.edit": "Altera dados e situação das filiais cadastradas.",
    "profile.view": "Acessa os dados da própria conta.",
}


def clean_cpf(value):
    digits = re.sub(r"\D", "", value or "")
    return digits or None


def set_primary_branch_with_history(target, branch_id, actor_id):
    if target.primary_branch_id == branch_id:
        return
    old_branch = db.session.get(Branch, target.primary_branch_id) if target.primary_branch_id else None
    new_branch = db.session.get(Branch, branch_id) if branch_id else None
    db.session.add(UserBranchAccessHistory(
        user_id=target.id, branch_id=branch_id or target.primary_branch_id,
        action="primary_changed",
        details=f"Filial principal alterada de {old_branch.name if old_branch else 'Sem filial'} para {new_branch.name if new_branch else 'Sem filial'}.",
        changed_by_id=actor_id,
    ))
    target.primary_branch_id = branch_id


def clear_user_branch_accesses(target, actor_id):
    """Remove vínculos adicionais quando a conta passa a ser Administrador global."""
    for access in list(target.branch_accesses):
        branch_name = access.branch.name if access.branch else f"#{access.branch_id}"
        db.session.add(UserBranchAccessHistory(
            user_id=target.id, branch_id=access.branch_id,
            action="access_removed",
            details=f"Acesso adicional removido porque o colaborador passou a Administrador global ({branch_name}).",
            changed_by_id=actor_id,
        ))
        db.session.delete(access)


@bp.route("/usuarios", methods=["GET", "POST"])
@admin_required
def users():
    if request.method == "POST":
        action = request.form.get("action")
        if action == "create":
            username = request.form.get("username", "").strip()
            full_name = request.form.get("full_name", "").strip()
            phone = request.form.get("phone", "").strip() or None
            email = request.form.get("email", "").strip() or None
            cpf = clean_cpf(request.form.get("cpf"))
            role = request.form.get("role", "vendedor")
            role_record = Role.query.filter_by(slug=role, is_active=True).first()

            if not full_name:
                flash("Informe o nome completo do funcionário.", "danger")
            elif not username:
                flash("Informe o usuário de acesso.", "danger")
            elif not role_record:
                flash("Cargo inválido ou desativado.", "danger")
            elif User.query.filter_by(username=username).first():
                flash("Esse nome de usuário já existe.", "danger")
            elif cpf and User.query.filter_by(cpf=cpf).first():
                flash("Esse CPF já está vinculado a outro usuário.", "danger")
            else:
                primary_branch = None
                raw_branch_id = request.form.get("primary_branch_id", "").strip()
                if role != "admin":
                    primary_branch = (
                        db.session.get(Branch, int(raw_branch_id))
                        if raw_branch_id.isdigit() else None
                    )
                    if not primary_branch or not primary_branch.is_active:
                        flash("Selecione uma filial principal ativa para este funcionário. Gerência também precisa ter filiais vinculadas.", "danger")
                        return redirect(url_for("admin.users"))
                user = User(
                    username=username, full_name=full_name, phone=phone,
                    email=email, cpf=cpf, role=role, role_id=role_record.id, must_change_password=True,
                    primary_branch_id=primary_branch.id if primary_branch else None,
                )
                # Senha inicial definida no requisito atual; troca obrigatória no primeiro acesso.
                user.set_password("123456")
                db.session.add(user)
                try:
                    db.session.flush()
                    if user.primary_branch_id:
                        initial_branch = db.session.get(Branch, user.primary_branch_id)
                        db.session.add(UserBranchAccessHistory(
                            user_id=user.id, branch_id=user.primary_branch_id,
                            action="primary_changed",
                            details=f"Filial principal inicial definida como {initial_branch.name if initial_branch else 'filial ativa'}.",
                            changed_by_id=current_user.id,
                        ))
                    db.session.add(PermissionAuditLog(
                        actor_id=current_user.id, target_user_id=user.id,
                        action="user.create", subject=user.username,
                        after_value=f"role={role}",
                    ))
                    db.session.commit()
                    flash(f"Usuário criado. Senha temporária: 123456. Informe-a diretamente ao funcionário.", "success")
                except IntegrityError:
                    db.session.rollback()
                    flash("Não foi possível criar o usuário. Verifique nome de usuário e CPF.", "danger")

        elif action == "update_role":
            target = db.session.get(User, request.form.get("user_id", type=int))
            role = request.form.get("role")
            role_record = Role.query.filter_by(slug=role, is_active=True).first() if role else None
            if not target or not role_record:
                flash("Usuário ou cargo inválido.", "danger")
            elif target.id == current_user.id:
                flash("Por segurança, não é permitido alterar o próprio cargo.", "danger")
            else:
                previous_role = target.role
                target.role = role
                target.role_id = role_record.id
                db.session.add(PermissionAuditLog(
                    actor_id=current_user.id, target_user_id=target.id,
                    action="user.role.change", subject=target.username,
                    before_value=previous_role, after_value=role,
                ))
                if role == "admin":
                    set_primary_branch_with_history(target, None, current_user.id)
                    clear_user_branch_accesses(target, current_user.id)
                try:
                    db.session.commit()
                    flash("Permissão atualizada.", "success")
                except Exception as error:
                    db.session.rollback()
                    flash(str(error), "danger")

        elif action == "toggle_active":
            target = db.session.get(User, request.form.get("user_id", type=int))
            if not target:
                flash("Usuário não encontrado.", "danger")
            elif target.id == current_user.id:
                flash("Você não pode desativar sua própria conta.", "danger")
            else:
                target.active = False if target.is_operational else not target.active
                try:
                    db.session.commit()
                    flash("Situação da conta atualizada.", "success")
                except Exception as error:
                    db.session.rollback()
                    flash(str(error), "danger")

        elif action == "reset_password":
            target = db.session.get(User, request.form.get("user_id", type=int))
            if not target:
                flash("Usuário não encontrado.", "danger")
            else:
                target.set_password("123456")
                target.must_change_password = True
                db.session.commit()
                flash(f"Senha temporária de {target.display_name} redefinida. Ele deverá alterá-la ao entrar.", "success")
        return redirect(url_for("admin.users"))

    return render_template(
        "users.html",
        users=User.query.order_by(User.full_name, User.username).all(),
        roles=Role.query.filter_by(is_active=True).order_by(Role.is_system.desc(), Role.name).all(),
        branches=Branch.query.filter_by(is_active=True).order_by(Branch.name).all(),
    )


@bp.route("/usuarios/<int:user_id>/editar", methods=["GET", "POST"])
@admin_required
def edit_user(user_id):
    target = db.get_or_404(User, user_id)
    if target.is_operational:
        flash("Esta conta pertence ao antigo setor operacional e foi desativada. O registro histórico foi preservado.", "warning")
        return redirect(url_for("admin.users"))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        full_name = request.form.get("full_name", "").strip()
        phone = request.form.get("phone", "").strip() or None
        email = request.form.get("email", "").strip() or None
        cpf = clean_cpf(request.form.get("cpf"))
        role = request.form.get("role", target.role)
        role_record = Role.query.filter_by(slug=role, is_active=True).first()

        duplicate_username = User.query.filter(User.username == username, User.id != target.id).first()
        duplicate_cpf = User.query.filter(User.cpf == cpf, User.id != target.id).first() if cpf else None
        if not full_name or not username:
            flash("Nome completo e usuário de acesso são obrigatórios.", "danger")
        elif not role_record:
            flash("Cargo inválido ou desativado.", "danger")
        elif duplicate_username:
            flash("Esse nome de usuário já está sendo utilizado.", "danger")
        elif duplicate_cpf:
            flash("Esse CPF já está vinculado a outro usuário.", "danger")
        elif target.id == current_user.id and role != target.role:
            flash("Por segurança, não é permitido alterar o próprio cargo.", "danger")
        else:
            target.username = username
            target.full_name = full_name
            target.phone = phone
            target.email = email
            target.cpf = cpf
            previous_role = target.role
            target.role = role
            target.role_id = role_record.id
            if previous_role != role:
                db.session.add(PermissionAuditLog(
                    actor_id=current_user.id, target_user_id=target.id,
                    action="user.role.change", subject=target.username,
                    before_value=previous_role, after_value=role,
                ))
            if role == "admin":
                set_primary_branch_with_history(target, None, current_user.id)
                clear_user_branch_accesses(target, current_user.id)
            target.active = request.form.get("active") == "on" and not target.is_operational
            if target.id == current_user.id:
                target.active = True
            try:
                db.session.commit()
                flash("Dados do usuário atualizados.", "success")
                return redirect(url_for("admin.users"))
            except IntegrityError:
                db.session.rollback()
                flash("Não foi possível salvar. Confira se CPF e usuário não estão repetidos.", "danger")
    return render_template(
        "user_edit.html", user=target,
        roles=Role.query.filter_by(is_active=True).order_by(Role.is_system.desc(), Role.name).all(),
    )



@bp.route("/filiais", methods=["GET", "POST"])
@login_required
def branches():
    can_view = has_permission("branches.view") or has_permission("branches.view_all")
    can_create = has_permission("branches.create")
    can_edit = has_permission("branches.edit")
    if not (can_view or can_create or can_edit):
        abort(403)
    if request.method == "POST":
        action = request.form.get("action")
        if action == "create" and not can_create:
            abort(403)
        if action in ("update", "toggle") and not can_edit:
            abort(403)
        if action == "create":
            name = request.form.get("name", "").strip()
            if not name:
                flash("Informe o nome da filial.", "danger")
            else:
                import uuid
                item = Branch(code=f"NEW-{uuid.uuid4().hex[:12].upper()}", name=name, is_active=True)
                db.session.add(item)
                db.session.flush()
                item.code = f"FILIAL-{item.id}"
                ensure_branch_service_prices(item, current_user.id)
                db.session.add(PermissionAuditLog(actor_id=current_user.id, action="branch.create", subject=item.name, after_value=f"id=#{item.id};name={item.name}"))
                db.session.commit()
                flash(f"Filial #{item.id} cadastrada com sucesso.", "success")
        elif action == "update":
            item = db.session.get(Branch, request.form.get("branch_id", type=int))
            name = request.form.get("name", "").strip()
            if not item or not name:
                flash("Filial e nome são obrigatórios.", "danger")
            elif not can_access_branch(item.id):
                abort(403)
            else:
                before = item.name
                item.name = name
                db.session.add(PermissionAuditLog(actor_id=current_user.id, action="branch.update", subject=item.name, before_value=before, after_value=f"id=#{item.id};name={item.name}"))
                db.session.commit()
                flash("Nome da filial atualizado. O identificador permanece o mesmo.", "success")
        elif action == "toggle":
            item = db.session.get(Branch, request.form.get("branch_id", type=int))
            if not item:
                flash("Filial não encontrada.", "danger")
            elif not can_access_branch(item.id):
                abort(403)
            elif item.is_active and Branch.query.filter_by(is_active=True).count() <= 1:
                flash("Não é possível desativar a última filial ativa.", "danger")
            else:
                item.is_active = not item.is_active
                db.session.add(PermissionAuditLog(actor_id=current_user.id, action="branch.toggle", subject=item.name, after_value=str(item.is_active)))
                db.session.commit()
                flash("Situação da filial atualizada. Os registros históricos foram preservados.", "success")
        return redirect(url_for("admin.branches"))

    items = Branch.query.order_by(Branch.name).all() if can_view else []
    if can_view:
        items = [item for item in items if can_access_branch(item.id)]
    members_by_branch = {}
    for item in items:
        members = {user.id: user for user in item.users}
        for access in UserBranchAccess.query.filter_by(branch_id=item.id).all():
            if access.user:
                members[access.user.id] = access.user
        members_by_branch[item.id] = sorted(members.values(), key=lambda u: (u.full_name or u.username).lower())
    return render_template("branches.html", branches=items, branch_members=members_by_branch,
                           can_view=can_view, can_create=can_create, can_edit=can_edit)


@bp.route("/usuarios/<int:user_id>/filiais", methods=["GET", "POST"])
@admin_required
def user_branches(user_id):
    target = db.get_or_404(User, user_id)
    if target.is_operational:
        flash("Esta conta pertence ao antigo setor operacional e não pode receber novos vínculos.", "warning")
        return redirect(url_for("admin.users"))

    if request.method == "POST":
        selected = {int(value) for value in request.form.getlist("branch_ids") if value.isdigit()}
        raw_primary = request.form.get("primary_branch_id", "").strip()
        primary_id = int(raw_primary) if raw_primary.isdigit() else None
        active = {item.id: item for item in Branch.query.filter_by(is_active=True).all()}
        if target.role == "admin":
            primary_id = None
            selected.clear()
        elif primary_id not in active:
            flash("Selecione uma filial principal ativa para este colaborador. Gerência também possui escopo restrito às filiais vinculadas.", "danger")
            return redirect(url_for("admin.user_branches", user_id=target.id))
        if any(branch_id not in active for branch_id in selected):
            flash("Um dos vínculos selecionados aponta para uma filial inativa ou inválida.", "danger")
            return redirect(url_for("admin.user_branches", user_id=target.id))
        selected.discard(primary_id)

        old_primary = target.primary_branch_id
        if old_primary != primary_id:
            old_item = db.session.get(Branch, old_primary) if old_primary else None
            new_name = active[primary_id].name if primary_id else "Sem filial"
            db.session.add(UserBranchAccessHistory(
                user_id=target.id, branch_id=primary_id or old_primary,
                action="primary_changed",
                details=f"Filial principal alterada de {old_item.name if old_item else 'Sem filial'} para {new_name}.",
                changed_by_id=current_user.id,
            ))
            target.primary_branch_id = primary_id

        existing = {row.branch_id: row for row in UserBranchAccess.query.filter_by(user_id=target.id).all()}
        for branch_id, row in existing.items():
            if branch_id not in selected and row.branch and row.branch.is_active:
                db.session.add(UserBranchAccessHistory(
                    user_id=target.id, branch_id=branch_id, action="access_removed",
                    details=f"Acesso adicional removido da filial {row.branch.name}.",
                    changed_by_id=current_user.id,
                ))
                db.session.delete(row)
        for branch_id in sorted(selected):
            if branch_id not in existing:
                db.session.add(UserBranchAccess(user_id=target.id, branch_id=branch_id))
                db.session.add(UserBranchAccessHistory(
                    user_id=target.id, branch_id=branch_id, action="access_added",
                    details=f"Acesso adicional concedido à filial {active[branch_id].name}.",
                    changed_by_id=current_user.id,
                ))
        try:
            db.session.add(PermissionAuditLog(
                actor_id=current_user.id, target_user_id=target.id,
                action="user.branches.update", subject=target.username,
                before_value=f"primary={old_primary}",
                after_value=f"primary={primary_id};additional={','.join(map(str, sorted(selected)))}",
            ))
            db.session.commit()
            flash("Vínculos atualizados. O cargo e as exceções individuais continuam valendo em todas as filiais autorizadas.", "success")
            return redirect(url_for("admin.user_branches", user_id=target.id))
        except Exception:
            db.session.rollback()
            flash("Não foi possível salvar os vínculos. Nenhuma alteração foi aplicada.", "danger")

    history = UserBranchAccessHistory.query.filter_by(user_id=target.id).order_by(UserBranchAccessHistory.created_at.desc(), UserBranchAccessHistory.id.desc()).all()
    additional_ids = {row.branch_id for row in UserBranchAccess.query.filter_by(user_id=target.id).all()}
    return render_template(
        "user_branches.html", target=target,
        branches=Branch.query.filter_by(is_active=True).order_by(Branch.name).all(),
        additional_ids=additional_ids, history=history,
    )


@bp.route("/servicos", methods=["GET", "POST"])
@login_required
def services():
    can_manage = has_permission("services.manage")
    can_view = has_permission("services.view") or can_manage
    if not can_view:
        abort(403)

    if request.method == "POST":
        if not can_manage:
            abort(403)
        action = request.form.get("action", "")
        try:
            if action == "create":
                name = request.form.get("name", "").strip()
                description = request.form.get("description", "").strip() or None
                price = money(request.form.get("price", ""))
                if not name or price < 0:
                    raise ValueError("Informe nome e preço válido.")
                service = Service(name=name, description=description, price=price, active=True)
                db.session.add(service)
                db.session.flush()
                create_service_prices_for_all_branches(service)
                db.session.add(ServicePriceHistory(
                    service_id=service.id, changed_by_id=current_user.id,
                    change_type="created_default", previous_price=None, new_price=price,
                ))
                db.session.commit()
                flash("Serviço cadastrado e disponibilizado nas filiais existentes.", "success")

            elif action == "update":
                service = db.session.get(Service, request.form.get("service_id", type=int))
                if not service:
                    abort(404)
                name = request.form.get("name", "").strip()
                description = request.form.get("description", "").strip() or None
                price = money(request.form.get("price", ""))
                if not name or price < 0:
                    raise ValueError("Informe nome e preço válido.")
                service.name = name
                service.description = description
                service.active = request.form.get("active") == "on"
                update_service_default_price(service, price, current_user.id)
                db.session.commit()
                flash("Serviço atualizado. Os preços personalizados foram preservados.", "success")

            elif action in ("branch_price", "reset_price", "branch_availability"):
                service = db.session.get(Service, request.form.get("service_id", type=int))
                branch = db.session.get(Branch, request.form.get("branch_id", type=int))
                if not service or not branch:
                    abort(404)
                if not can_access_branch(branch.id):
                    abort(403)
                row = BranchServicePrice.query.filter_by(
                    service_id=service.id, branch_id=branch.id
                ).first()
                if row is None:
                    row = BranchServicePrice(
                        service_id=service.id, branch_id=branch.id,
                        price=service.price, active=service.active,
                        uses_default_price=True,
                    )
                    db.session.add(row)
                    db.session.flush()

                if action == "branch_price":
                    price = money(request.form.get("price", ""))
                    if price < 0:
                        raise ValueError("Informe um preço válido.")
                    set_branch_service_price(service, branch, price, current_user.id)
                    flash(f"Preço de {service.name} atualizado para {branch.name}.", "success")
                elif action == "reset_price":
                    reset_branch_service_price(service, branch, current_user.id)
                    flash(f"{branch.name} voltou a acompanhar o preço padrão.", "success")
                else:
                    row.active = request.form.get("active") == "on"
                    db.session.add(PermissionAuditLog(
                        actor_id=current_user.id, action="service.branch_availability",
                        subject=f"{service.name} · {branch.name}",
                        after_value="active" if row.active else "inactive",
                    ))
                    flash(f"Disponibilidade de {service.name} atualizada em {branch.name}.", "success")
                db.session.commit()
            else:
                abort(400)
        except (ValueError, InvalidOperation, IntegrityError):
            db.session.rollback()
            flash("Não foi possível salvar. Confira os dados informados.", "danger")
        return redirect(url_for("admin.services"))

    branches = [
        branch for branch in Branch.query.order_by(Branch.name).all()
        if can_access_branch(branch.id)
    ]
    search_id = request.args.get("id", "").strip()
    search_name = request.args.get("name", "").strip()
    page = request.args.get("page", 1, type=int) or 1
    if request.args.get("reset_page") == "1":
        page = 1
    services_query = Service.query
    if not can_manage:
        services_query = services_query.filter(Service.active.is_(True))
    if search_id:
        services_query = services_query.filter(
            Service.id == (int(search_id) if search_id.isdigit() else -1)
        )
    if search_name:
        services_query = services_query.filter(Service.name.ilike(f"%{search_name}%"))
    # Serviços ativos primeiro; dentro de cada grupo, mantém a ordem crescente do ID.
    services_pagination = services_query.order_by(
        Service.active.desc(), Service.id.asc()
    ).paginate(page=max(page, 1), per_page=15, error_out=False)
    services_list = services_pagination.items
    branch_prices = {
        (row.service_id, row.branch_id): row
        for row in BranchServicePrice.query.filter(
            BranchServicePrice.branch_id.in_([branch.id for branch in branches])
        ).all()
    } if branches else {}
    history = ServicePriceHistory.query.order_by(
        ServicePriceHistory.created_at.desc(), ServicePriceHistory.id.desc()
    ).limit(250).all() if can_manage else []
    allowed_service_ids = {service.id for service in services_list}
    history = [entry for entry in history if entry.service_id in allowed_service_ids
               and (entry.branch_id is None or can_access_branch(entry.branch_id))]
    return render_template(
        "services.html", services=services_list, pagination=services_pagination,
        branches=branches, branch_prices=branch_prices, history=history,
        can_manage=can_manage, search_id=search_id, search_name=search_name,
    )


@bp.route("/configuracoes", methods=["GET", "POST"])
@admin_required
def settings():
    if request.method == "POST":
        action = request.form.get("action")
        if action == "save_cycles":
            try:
                cycle_day = int(request.form.get("cycle_start_day", "1"))
                if cycle_day < 1 or cycle_day > 31:
                    raise ValueError
                set_setting("cycle_start_day", cycle_day)
                db.session.commit()
                flash("Dia de início do ciclo financeiro atualizado.", "success")
            except (ValueError, TypeError):
                db.session.rollback()
                flash("Informe um dia válido entre 1 e 31.", "danger")
        elif action == "save_goals":
            try:
                goals = [
                    Decimal(request.form.get("monthly_goal_1", "0").replace(",", ".")),
                    Decimal(request.form.get("monthly_goal_2", "0").replace(",", ".")),
                    Decimal(request.form.get("monthly_goal_3", "0").replace(",", ".")),
                ]
                if any(not value.is_finite() or value <= 0 for value in goals) or not (goals[0] < goals[1] < goals[2]):
                    raise ValueError
                for index, value in enumerate(goals, start=1):
                    set_setting(f"monthly_goal_{index}", value.quantize(Decimal("0.01")))
                db.session.commit()
                flash("As três metas universais mensais foram atualizadas.", "success")
            except (InvalidOperation, ValueError):
                db.session.rollback()
                flash("Informe três valores positivos, em ordem crescente.", "danger")
        elif action == "save_commissions":
            try:
                rates = {
                    "ETU": Decimal(request.form.get("commission_etu", "0")),
                    "ETO": Decimal(request.form.get("commission_eto", "0")),
                    "ETN": Decimal(request.form.get("commission_etn", "5")),
                    "ETR": Decimal(request.form.get("commission_etr", "10")),
                }
                if any(not (0 <= rate <= 100) for rate in rates.values()):
                    raise ValueError
                for category, rate in rates.items():
                    set_setting(f"commission_{category.lower()}", rate.quantize(Decimal("0.01")))
                db.session.commit()
                flash("Comissões das quatro categorias atualizadas para novos pedidos.", "success")
            except (InvalidOperation, ValueError):
                db.session.rollback()
                flash("Informe percentuais entre 0 e 100.", "danger")
        return redirect(url_for("admin.settings"))

    return render_template(
        "settings.html",
        commission_rates={
            "ETU": get_setting("commission_etu"),
            "ETO": get_setting("commission_eto"),
            "ETN": get_setting("commission_etn"),
            "ETR": get_setting("commission_etr"),
        },
        cycle_start_day=get_setting("cycle_start_day") or "1",
        monthly_goals={
            "goal_1": get_setting("monthly_goal_1") or "60000.00",
            "goal_2": get_setting("monthly_goal_2") or "65000.00",
            "goal_3": get_setting("monthly_goal_3") or "70000.00",
        },
    )


@bp.route("/relatorios/vendas.xlsx")
@report_export_required("reports.view_all")
def export_sales():
    """Exporta pedidos somente dentro do escopo de filiais e filtros autorizados."""
    start_value = request.args.get("start_date", "").strip()
    end_value = request.args.get("end_date", "").strip()
    try:
        start_date = date.fromisoformat(start_value) if start_value else None
        end_date = date.fromisoformat(end_value) if end_value else None
    except ValueError:
        abort(400)

    if start_date and end_date and start_date > end_date:
        abort(400)

    branch_ids = branch_ids_for_user()
    query = Sale.query.options(
        selectinload(Sale.customer),
        selectinload(Sale.vehicle),
        selectinload(Sale.seller),
        selectinload(Sale.responsible),
        selectinload(Sale.origin_branch),
        selectinload(Sale.responsible_branch),
        selectinload(Sale.items),
        selectinload(Sale.payments),
        selectinload(Sale.refunds),
    )

    # Escopo obrigatório: a filial responsável atual prevalece; pedidos antigos
    # sem essa atribuição usam a filial de origem como fallback.
    if branch_ids is not None:
        if not branch_ids:
            query = query.filter(Sale.id == -1)
        else:
            query = query.filter(
                Sale.responsible_branch_id.in_(branch_ids)
                | (
                    Sale.responsible_branch_id.is_(None)
                    & Sale.origin_branch_id.in_(branch_ids)
                )
            )

    branch_value = request.args.get("branch", "").strip()
    selected_branch = None
    if branch_value:
        if not branch_value.isdigit():
            abort(400)
        selected_branch = db.session.get(Branch, int(branch_value))
        if not selected_branch:
            abort(400)
        if branch_ids is not None and selected_branch.id not in branch_ids:
            abort(403)
        query = query.filter(
            (Sale.responsible_branch_id == selected_branch.id)
            | (
                Sale.responsible_branch_id.is_(None)
                & (Sale.origin_branch_id == selected_branch.id)
            )
        )

    if start_date:
        query = query.filter(Sale.purchase_date >= start_date)
    if end_date:
        query = query.filter(Sale.purchase_date <= end_date)

    seller_value = request.args.get("seller", "").strip()
    selected_seller = None
    if seller_value:
        if not seller_value.isdigit():
            abort(400)
        selected_seller = db.session.get(User, int(seller_value))
        if not selected_seller:
            abort(400)
        query = query.filter(
            (Sale.responsible_id == selected_seller.id)
            | (
                Sale.responsible_id.is_(None)
                & (Sale.seller_id == selected_seller.id)
            )
        )

    status_filter = request.args.get("status", "active")
    finalized = Sale.delivered.is_(True) & Sale.payment_confirmed.is_(True)
    if status_filter == "active":
        query = query.filter(Sale.status != "cancelled")
    elif status_filter == "created":
        query = query.filter(Sale.status == "open")
    elif status_filter in ("open", "sold"):
        query = query.filter(Sale.status == "sold", ~finalized)
    elif status_filter in ("finalized", "delivered"):
        query = query.filter(Sale.status == "sold", finalized)
    elif status_filter == "cancelled":
        query = query.filter(Sale.status == "cancelled")
    elif status_filter == "pending_payment":
        query = query.filter(Sale.status == "sold", Sale.payment_confirmed.is_(False))
    elif status_filter == "paid":
        query = query.filter(Sale.status == "sold", Sale.payment_confirmed.is_(True))
    elif status_filter != "all":
        abort(400)

    sales = query.order_by(Sale.purchase_date.desc(), Sale.id.desc()).all()
    status_labels = {
        "active": "Todos os ativos",
        "created": "Pedido criado",
        "open": "Aberto",
        "sold": "Aberto",
        "finalized": "Finalizado",
        "delivered": "Finalizado",
        "cancelled": "Cancelados",
        "pending_payment": "Pagamento pendente",
        "paid": "Pagamento quitado",
        "all": "Todos",
    }
    filters = {
        "start_date": start_date.strftime("%d/%m/%Y") if start_date else "Não informado",
        "end_date": end_date.strftime("%d/%m/%Y") if end_date else "Não informado",
        "branch": selected_branch.name if selected_branch else "Todas as filiais autorizadas",
        "seller": selected_seller.display_name if selected_seller else "Todos os responsáveis",
        "status": status_labels[status_filter],
    }
    output = export_sales_xlsx(sales, filters=filters)
    return send_file(
        output,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name="relatorio_vendas_dragonservice.xlsx",
    )



@bp.route("/cargos", methods=["GET", "POST"])
@admin_required
def roles():
    from re import sub
    if request.method == "POST":
        action = request.form.get("action")
        role = db.session.get(Role, request.form.get("role_id", type=int)) if request.form.get("role_id") else None
        if action == "create":
            name = request.form.get("name", "").strip()
            description = request.form.get("description", "").strip() or None
            slug = sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:80]
            if not name or not slug or Role.query.filter_by(slug=slug).first():
                flash("Nome inválido ou já utilizado.", "danger")
            else:
                db.session.add(Role(slug=slug, name=name, description=description, is_system=False, is_active=True))
                db.session.flush()
                db.session.add(PermissionAuditLog(
                    actor_id=current_user.id, action="role.create",
                    subject=name, after_value=slug,
                ))
                db.session.commit()
                flash("Cargo personalizado criado.", "success")
        elif action == "toggle" and role:
            if role.is_system:
                flash("Os cargos padrão não podem ser desativados.", "danger")
            elif role.is_active and User.query.filter_by(role_id=role.id, active=True).first():
                flash("Não é possível desativar um cargo que ainda possui funcionários ativos vinculados.", "danger")
            else:
                role.is_active = not role.is_active
                db.session.add(PermissionAuditLog(
                    actor_id=current_user.id, role_id=role.id, action="role.toggle",
                    subject=role.name, after_value=str(role.is_active),
                ))
                db.session.commit()
                flash("Situação do cargo atualizada.", "success")
        elif action == "permissions" and role:
            if role.slug == "admin":
                flash("O cargo Administrador mantém acesso administrativo completo.", "warning")
            else:
                before = sorted(link.permission.code for link in role.permissions)
                selected = {value for value in request.form.getlist("permission_ids") if value.isdigit()}
                RolePermission.query.filter_by(role_id=role.id).delete(synchronize_session=False)
                for permission in Permission.query.all():
                    if str(permission.id) in selected:
                        db.session.add(RolePermission(role_id=role.id, permission_id=permission.id))
                after = sorted(permission.code for permission in Permission.query.filter(
                    Permission.id.in_([int(value) for value in selected])
                ).all()) if selected else []
                db.session.add(PermissionAuditLog(
                    actor_id=current_user.id, role_id=role.id, action="role.permissions",
                    subject=role.name, before_value=",".join(before), after_value=",".join(after),
                ))
                db.session.commit()
                flash("Permissões do cargo atualizadas.", "success")
        return redirect(url_for("admin.roles"))

    roles_list = Role.query.order_by(Role.is_system.desc(), Role.name).all()
    return render_template(
        "roles.html", roles=roles_list,
        permissions=Permission.query.order_by(Permission.module, Permission.name).all(),
        role_permission_ids={role.id: {link.permission_id for link in role.permissions} for role in roles_list},
        module_labels=MODULE_LABELS, permission_descriptions=PERMISSION_DESCRIPTIONS,
    )


@bp.route("/usuarios/<int:user_id>/permissoes", methods=["GET", "POST"])
@admin_required
def user_permissions(user_id):
    target = db.get_or_404(User, user_id)
    if target.id == current_user.id:
        abort(403)
    if request.method == "POST":
        before = {
            row.permission_id: row.effect
            for row in UserPermissionOverride.query.filter_by(user_id=target.id).all()
        }
        for permission in Permission.query.all():
            value = request.form.get(f"permission_{permission.id}", "inherit")
            existing = UserPermissionOverride.query.filter_by(
                user_id=target.id, permission_id=permission.id
            ).first()
            if value not in ("inherit", "allow", "deny"):
                continue
            if value == "inherit":
                if existing:
                    db.session.delete(existing)
            elif existing:
                existing.effect = value
                existing.updated_by_id = current_user.id
            else:
                db.session.add(UserPermissionOverride(
                    user_id=target.id, permission_id=permission.id,
                    effect=value, updated_by_id=current_user.id,
                ))
        try:
            db.session.flush()
            after = {
                row.permission.code: row.effect
                for row in UserPermissionOverride.query.filter_by(user_id=target.id).all()
            }
            before_by_code = {
                permission.code: effect
                for permission_id, effect in before.items()
                if (permission := db.session.get(Permission, permission_id)) is not None
            }
            db.session.add(PermissionAuditLog(
                actor_id=current_user.id, target_user_id=target.id,
                action="user.permission_overrides", subject=target.username,
                before_value=str(before_by_code),
                after_value=str(after),
            ))
            db.session.commit()
            flash("Permissões individuais atualizadas com sucesso.", "success")
        except Exception:
            db.session.rollback()
            flash("Não foi possível salvar as permissões. Nenhuma alteração foi aplicada.", "danger")
        return redirect(url_for("admin.user_permissions", user_id=target.id))

    overrides = {
        row.permission_id: row.effect
        for row in UserPermissionOverride.query.filter_by(user_id=target.id).all()
    }
    return render_template(
        "user_permissions.html", target=target, overrides=overrides,
        permissions=Permission.query.order_by(Permission.module, Permission.name).all(),
        module_labels=MODULE_LABELS, permission_descriptions=PERMISSION_DESCRIPTIONS,
    )



@bp.route("/equipe")
@permission_required("users.view_team")
def team():
    branch_options = Branch.query.filter_by(is_active=True).order_by(Branch.name).all()
    accessible_branch_ids = branch_ids_for_user()
    if accessible_branch_ids is not None:
        branch_options = [branch for branch in branch_options if branch.id in accessible_branch_ids]

    selected_branch_id = request.args.get("branch_id", type=int)
    allowed_branch_ids = {branch.id for branch in branch_options}
    if selected_branch_id not in allowed_branch_ids:
        selected_branch_id = None

    team_query = User.query.filter(
        User.active.is_(True), User.role != "operador"
    )
    if accessible_branch_ids is not None:
        if accessible_branch_ids:
            team_query = team_query.filter(
                User.primary_branch_id.in_(accessible_branch_ids)
                | User.branch_accesses.any(UserBranchAccess.branch_id.in_(accessible_branch_ids))
            )
        else:
            team_query = team_query.filter(User.id == -1)

    if selected_branch_id:
        team_query = team_query.filter(
            (User.primary_branch_id == selected_branch_id)
            | User.branch_accesses.any(UserBranchAccess.branch_id == selected_branch_id)
        )

    team_members = team_query.order_by(User.full_name, User.username).all()
    return render_template(
        "team.html", team_members=team_members,
        branch_options=branch_options, selected_branch_id=selected_branch_id,
    )



@bp.route("/metas", methods=["GET", "POST"])
@login_required
def goals_management():
    """Aba de metas: visão individual para vendedores e gestão da equipe para os demais."""
    if not (has_permission("goals.view") or has_permission("goals.edit")):
        abort(403)
    from services.goals import sync_monthly_goals

    current_role = role_slug(current_user)
    is_seller = current_role == "vendedor"
    if is_seller:
        return redirect(url_for("dashboard.index"))
    can_edit = has_permission("goals.edit")
    cycle_start, cycle_end = get_cycle_period(
        datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    )

    if request.method == "POST":
        if not can_edit:
            abort(403)
        seller_id = request.form.get("seller_id", type=int)
        if is_seller and seller_id != current_user.id:
            abort(403)
        seller = goal_seller_scope_query(
            User.query.filter_by(role="vendedor", active=True),
            cycle_start=cycle_start, cycle_end=cycle_end,
        ).filter_by(id=seller_id).first()
        if not seller:
            flash("Vendedor não encontrado ou cargo inválido.", "danger")
            return redirect(url_for("admin.goals_management"))

        override = MonthlyGoalOverride.query.filter_by(user_id=seller.id).first()
        action = request.form.get("action")
        if action == "save":
            try:
                values = [
                    Decimal(request.form.get(f"goal_{index}", "").strip().replace(",", "."))
                    for index in (1, 2, 3)
                ]
                if any(not value.is_finite() or value <= 0 for value in values):
                    raise ValueError
                if not (values[0] < values[1] < values[2]):
                    raise ValueError
                if override is None:
                    override = MonthlyGoalOverride(user_id=seller.id)
                    db.session.add(override)
                override.goal_1, override.goal_2, override.goal_3 = [
                    value.quantize(Decimal("0.01")) for value in values
                ]
                override.configured_by_id = current_user.id
                db.session.commit()
                flash(
                    f"Metas personalizadas de {seller.display_name} atualizadas imediatamente "
                    "no ciclo atual.",
                    "success",
                )
            except (InvalidOperation, ValueError):
                db.session.rollback()
                flash("Informe três valores positivos, em ordem crescente.", "danger")
        elif action == "reset":
            if override:
                db.session.delete(override)
                db.session.commit()
            flash(
                f"{seller.display_name} voltou a utilizar a meta universal imediatamente "
                "no ciclo atual.",
                "success",
            )
        else:
            flash("Ação inválida.", "warning")
        return redirect(url_for("admin.goals_management"))

    sellers = goal_seller_scope_query(
        User.query.filter(User.role == "vendedor", User.active.is_(True)),
        cycle_start=cycle_start, cycle_end=cycle_end,
    ).order_by(User.full_name, User.username).all()
    progress_rows, cycle_start, cycle_end = sync_monthly_goals(sellers)
    progress_by_user = {row["user"].id: row for row in progress_rows}
    seller_rows = []
    for seller in sellers:
        override = MonthlyGoalOverride.query.filter_by(user_id=seller.id).first()
        seller_rows.append({
            "user": seller,
            "override": override,
            "progress": progress_by_user.get(seller.id),
        })

    universal_goals = (
        get_setting("monthly_goal_1") or "60000.00",
        get_setting("monthly_goal_2") or "65000.00",
        get_setting("monthly_goal_3") or "70000.00",
    )
    return render_template(
        "goals_management.html",
        seller_rows=seller_rows,
        universal_goals=universal_goals,
        cycle_start=cycle_start,
        cycle_end=cycle_end,
        can_edit=can_edit,
    )
