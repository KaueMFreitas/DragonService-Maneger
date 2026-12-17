from decimal import Decimal, InvalidOperation
from datetime import date
import re

from flask import Blueprint, render_template, request, redirect, url_for, flash, send_file, abort
from flask_login import current_user
from sqlalchemy.exc import IntegrityError

from models import db, User, Service, Sale
from utils import admin_required, money
from services.settings import get_setting, set_setting
from services.excel_exporter import export_sales_xlsx

bp = Blueprint("admin", __name__)


def clean_cpf(value):
    digits = re.sub(r"\D", "", value or "")
    return digits or None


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

            if not full_name:
                flash("Informe o nome completo do funcionário.", "danger")
            elif not username:
                flash("Informe o usuário de acesso.", "danger")
            elif role not in ("admin", "vendedor", "operador"):
                flash("Perfil inválido.", "danger")
            elif User.query.filter_by(username=username).first():
                flash("Esse nome de usuário já existe.", "danger")
            elif cpf and User.query.filter_by(cpf=cpf).first():
                flash("Esse CPF já está vinculado a outro usuário.", "danger")
            else:
                user = User(
                    username=username, full_name=full_name, phone=phone,
                    email=email, cpf=cpf, role=role, must_change_password=True
                )
                # Senha inicial definida no requisito atual; troca obrigatória no primeiro acesso.
                user.set_password("123456")
                db.session.add(user)
                try:
                    db.session.commit()
                    flash(f"Usuário criado. Senha temporária: 123456. Informe-a diretamente ao funcionário.", "success")
                except IntegrityError:
                    db.session.rollback()
                    flash("Não foi possível criar o usuário. Verifique nome de usuário e CPF.", "danger")

        elif action == "update_role":
            target = db.session.get(User, request.form.get("user_id", type=int))
            role = request.form.get("role")
            if not target or role not in ("admin", "vendedor", "operador"):
                flash("Usuário ou perfil inválido.", "danger")
            elif target.id == current_user.id and role != "admin":
                flash("Você não pode retirar seu próprio acesso administrativo.", "danger")
            else:
                target.role = role
                db.session.commit()
                flash("Permissão atualizada.", "success")

        elif action == "toggle_active":
            target = db.session.get(User, request.form.get("user_id", type=int))
            if not target:
                flash("Usuário não encontrado.", "danger")
            elif target.id == current_user.id:
                flash("Você não pode desativar sua própria conta.", "danger")
            else:
                target.active = not target.active
                db.session.commit()
                flash("Situação da conta atualizada.", "success")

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
        users=User.query.order_by(User.full_name, User.username).all()
    )


@bp.route("/usuarios/<int:user_id>/editar", methods=["GET", "POST"])
@admin_required
def edit_user(user_id):
    target = db.get_or_404(User, user_id)
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        full_name = request.form.get("full_name", "").strip()
        phone = request.form.get("phone", "").strip() or None
        email = request.form.get("email", "").strip() or None
        cpf = clean_cpf(request.form.get("cpf"))
        role = request.form.get("role", target.role)

        duplicate_username = User.query.filter(User.username == username, User.id != target.id).first()
        duplicate_cpf = User.query.filter(User.cpf == cpf, User.id != target.id).first() if cpf else None
        if not full_name or not username:
            flash("Nome completo e usuário de acesso são obrigatórios.", "danger")
        elif role not in ("admin", "vendedor", "operador"):
            flash("Perfil inválido.", "danger")
        elif duplicate_username:
            flash("Esse nome de usuário já está sendo utilizado.", "danger")
        elif duplicate_cpf:
            flash("Esse CPF já está vinculado a outro usuário.", "danger")
        elif target.id == current_user.id and role != "admin":
            flash("Você não pode retirar seu próprio acesso administrativo.", "danger")
        else:
            target.username = username
            target.full_name = full_name
            target.phone = phone
            target.email = email
            target.cpf = cpf
            target.role = role
            target.active = request.form.get("active") == "on"
            if target.id == current_user.id:
                target.active = True
            try:
                db.session.commit()
                flash("Dados do usuário atualizados.", "success")
                return redirect(url_for("admin.users"))
            except IntegrityError:
                db.session.rollback()
                flash("Não foi possível salvar. Confira se CPF e usuário não estão repetidos.", "danger")
    return render_template("user_edit.html", user=target)


@bp.route("/configuracoes", methods=["GET", "POST"])
@admin_required
def settings():
    if request.method == "POST":
        action = request.form.get("action")
        if action == "save_cycles":
            try:
                for prefix in ("financial", "operational"):
                    start = date.fromisoformat(request.form.get(f"{prefix}_cycle_start", ""))
                    end = date.fromisoformat(request.form.get(f"{prefix}_cycle_end", ""))
                    if start > end:
                        raise ValueError
                    set_setting(f"{prefix}_cycle_start", start.isoformat())
                    set_setting(f"{prefix}_cycle_end", end.isoformat())
                db.session.commit()
                flash("Períodos dos ciclos atualizados. Os lançamentos e suas datas originais não foram alterados.", "success")
            except (ValueError, TypeError):
                db.session.rollback()
                flash("Informe datas válidas e confira se o início não é posterior ao fim.", "danger")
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
        elif action == "create_service":
            name = request.form.get("name", "").strip()
            description = request.form.get("description", "").strip() or None
            try:
                price = money(request.form.get("price", "0"))
                if not name or price < 0:
                    raise ValueError
                db.session.add(Service(name=name, description=description, price=price))
                db.session.commit()
                flash("Serviço cadastrado.", "success")
            except (ValueError, InvalidOperation, IntegrityError):
                db.session.rollback()
                flash("Não foi possível cadastrar. Confira o nome (não pode repetir) e o preço.", "danger")
        elif action == "update_service":
            service = db.session.get(Service, request.form.get("service_id", type=int))
            if not service:
                flash("Serviço não encontrado.", "danger")
            else:
                name = request.form.get("name", "").strip()
                description = request.form.get("description", "").strip() or None
                try:
                    price = money(request.form.get("price", "0"))
                    if not name or price < 0:
                        raise ValueError
                    service.name, service.description, service.price = name, description, price
                    service.active = request.form.get("active") == "on"
                    db.session.commit()
                    flash("Serviço atualizado. Pedidos antigos mantêm o histórico.", "success")
                except (ValueError, InvalidOperation, IntegrityError):
                    db.session.rollback()
                    flash("Não foi possível atualizar. Verifique nome e preço.", "danger")
        return redirect(url_for("admin.settings"))

    return render_template(
        "settings.html", services=Service.query.order_by(Service.name).all(),
        commission_rates={
            "ETU": get_setting("commission_etu"),
            "ETO": get_setting("commission_eto"),
            "ETN": get_setting("commission_etn"),
            "ETR": get_setting("commission_etr"),
        },
        cycle_dates={
            "financial_start": get_setting("financial_cycle_start") or date.today().replace(day=1).isoformat(),
            "financial_end": get_setting("financial_cycle_end") or date.today().isoformat(),
            "operational_start": get_setting("operational_cycle_start") or date.today().replace(day=1).isoformat(),
            "operational_end": get_setting("operational_cycle_end") or date.today().isoformat(),
        },
    )


@bp.route("/relatorios/vendas.xlsx")
@admin_required
def export_sales():
    sales = Sale.query.order_by(Sale.purchase_date.desc(), Sale.id.desc()).all()
    output = export_sales_xlsx(sales)
    return send_file(output, mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", as_attachment=True, download_name="relatorio_pedidos_dragonservice.xlsx")
