from decimal import Decimal, InvalidOperation
from flask import Blueprint, render_template, request, redirect, url_for, flash, send_file
from flask_login import login_required, current_user
from sqlalchemy.exc import IntegrityError
from models import db, User, Service, Sale
from utils import admin_required, money
from services.settings import get_setting, set_setting
from services.excel_exporter import export_sales_xlsx

bp = Blueprint("admin", __name__)


@bp.route("/usuarios", methods=["GET", "POST"])
@admin_required
def users():
    if request.method == "POST":
        action = request.form.get("action")
        if action == "create":
            username = request.form.get("username", "").strip()
            role = request.form.get("role", "vendedor")
            if not username:
                flash("Informe o nome de usuário.", "danger")
            elif role not in ("admin", "vendedor"):
                flash("Perfil inválido.", "danger")
            elif User.query.filter_by(username=username).first():
                flash("Esse nome de usuário já existe.", "danger")
            else:
                user = User(username=username, role=role, must_change_password=True)
                user.set_password("123456")
                db.session.add(user)
                db.session.commit()
                flash(f"Usuário criado. Senha temporária: 123456. Ele deverá alterá-la no primeiro acesso.", "success")
        elif action == "update_role":
            target = db.session.get(User, request.form.get("user_id", type=int))
            role = request.form.get("role")
            if not target or role not in ("admin", "vendedor"):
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
                flash(f"Senha de {target.username} redefinida para 123456. Será exigida a troca no próximo login.", "success")
        return redirect(url_for("admin.users"))
    return render_template("users.html", users=User.query.order_by(User.username).all())


@bp.route("/configuracoes", methods=["GET", "POST"])
@admin_required
def settings():
    if request.method == "POST":
        action = request.form.get("action")
        if action == "save_commissions":
            try:
                street = Decimal(request.form.get("commission_street", "10"))
                dealership = Decimal(request.form.get("commission_dealership", "5"))
                if not (0 <= street <= 100 and 0 <= dealership <= 100):
                    raise ValueError
                set_setting("commission_street", street.quantize(Decimal("0.01")))
                set_setting("commission_dealership", dealership.quantize(Decimal("0.01")))
                db.session.commit()
                flash("Comissões padrão atualizadas. A nova taxa vale para as próximas vendas.", "success")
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
                service = Service(name=name, description=description, price=price)
                db.session.add(service)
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
                    flash("Serviço atualizado. Vendas antigas mantêm o preço histórico.", "success")
                except (ValueError, InvalidOperation, IntegrityError):
                    db.session.rollback()
                    flash("Não foi possível atualizar. Verifique nome e preço.", "danger")
        return redirect(url_for("admin.settings"))

    return render_template(
        "settings.html", services=Service.query.order_by(Service.name).all(),
        commission_street=get_setting("commission_street"),
        commission_dealership=get_setting("commission_dealership")
    )


@bp.route("/relatorios/vendas.xlsx")
@admin_required
def export_sales():
    sales = Sale.query.order_by(Sale.purchase_date.desc(), Sale.id.desc()).all()
    output = export_sales_xlsx(sales)
    return send_file(output, mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", as_attachment=True, download_name="relatorio_vendas_dragonservice.xlsx")
