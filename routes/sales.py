from datetime import date, datetime
from decimal import Decimal
from flask import Blueprint, render_template, request, redirect, url_for, flash, current_app, send_file, abort
from flask_login import login_required, current_user
from sqlalchemy import or_
from models import db, Sale, SaleItem, Customer, Vehicle, Service
from utils import money, require_sale_access, admin_required
from services.settings import get_setting
from services.pdf_generator import create_sale_pdf

bp = Blueprint("sales", __name__, url_prefix="/vendas")
PAYMENT_METHODS = {"cash", "pix", "credit", "debit"}


def parse_date(value):
    if not value:
        return None
    return datetime.strptime(value, "%Y-%m-%d").date()


@bp.route("/")
@login_required
def list_sales():
    search = request.args.get("q", "").strip()
    query = Sale.query
    if not current_user.is_admin:
        query = query.filter_by(seller_id=current_user.id)
    if search:
        term = f"%{search}%"
        query = query.join(Customer).filter(or_(Customer.full_name.ilike(term), Sale.id == (int(search) if search.isdigit() else -1)))
    sales = query.order_by(Sale.purchase_date.desc(), Sale.id.desc()).limit(250).all()
    return render_template("sales.html", sales=sales, search=search)


@bp.route("/nova", methods=["GET", "POST"])
@login_required
def new_sale():
    customers = Customer.query.order_by(Customer.full_name.asc()).all()
    vehicles_by_customer = {
        str(customer.id): [{"id": v.id, "label": f"{v.model} — {v.color} — {v.plate or v.chassis}"} for v in customer.vehicles]
        for customer in customers
    }
    services = Service.query.filter_by(active=True).order_by(Service.name.asc()).all()

    if request.method == "POST":
        try:
            customer_id = int(request.form.get("customer_id", "0"))
            vehicle_id = int(request.form.get("vehicle_id", "0"))
        except ValueError:
            customer_id, vehicle_id = 0, 0
        customer = db.session.get(Customer, customer_id)
        vehicle = db.session.get(Vehicle, vehicle_id)
        if not customer or not vehicle or vehicle.customer_id != customer.id:
            flash("Selecione um cliente e um veículo pertencente a ele.", "danger")
            return render_template("sale_form.html", customers=customers, services=services, vehicles_by_customer=vehicles_by_customer, form_data=request.form)

        customer_type = request.form.get("customer_type", "street")
        if customer_type not in ("street", "dealership"):
            flash("Tipo de cliente inválido.", "danger")
            return render_template("sale_form.html", customers=customers, services=services, vehicles_by_customer=vehicles_by_customer, form_data=request.form)

        try:
            purchase_date = parse_date(request.form.get("purchase_date")) or date.today()
            delivery_date = parse_date(request.form.get("delivery_date"))
            global_discount = money(request.form.get("global_discount", "0"))
            quantities = request.form.getlist("quantity[]")
            service_ids = request.form.getlist("service_id[]")
            discounts = request.form.getlist("item_discount[]")
            if not (len(service_ids) == len(quantities) == len(discounts)):
                raise ValueError("Linhas de serviços incompletas.")
            if not service_ids:
                raise ValueError("Adicione pelo menos um serviço à venda.")

            lines = []
            subtotal = Decimal("0.00")
            item_discount_total = Decimal("0.00")
            for sid, qty_text, discount_text in zip(service_ids, quantities, discounts):
                if not sid:
                    continue
                service = db.session.get(Service, int(sid))
                if not service or not service.active:
                    raise ValueError("Um dos serviços selecionados está indisponível.")
                quantity = int(qty_text)
                if quantity < 1 or quantity > 100:
                    raise ValueError("Quantidade de serviço inválida.")
                unit_price = money(service.price)
                discount = money(discount_text)
                gross = money(unit_price * quantity)
                if discount < 0 or discount > gross:
                    raise ValueError(f"Desconto inválido para {service.name}.")
                line_total = money(gross - discount)
                subtotal += gross
                item_discount_total += discount
                lines.append((service, quantity, unit_price, discount, line_total))

            if not lines:
                raise ValueError("Adicione pelo menos um serviço à venda.")
            available_for_global = money(subtotal - item_discount_total)
            if global_discount < 0 or global_discount > available_for_global:
                raise ValueError("O desconto geral não pode superar o saldo da venda.")
            total = money(available_for_global - global_discount)

            payment_status = request.form.get("payment_status", "pending")
            if payment_status not in ("pending", "paid"):
                raise ValueError("Situação de pagamento inválida.")
            payment_method = request.form.get("payment_method") or None
            installments = None
            if payment_status == "paid":
                if payment_method not in PAYMENT_METHODS:
                    raise ValueError("Selecione a forma de pagamento registrada.")
                if payment_method == "credit":
                    installments = int(request.form.get("credit_installments", "1"))
                    if installments < 1 or installments > 24:
                        raise ValueError("Informe de 1 a 24 parcelas no crédito.")
            else:
                payment_method = None

            rate_key = "commission_street" if customer_type == "street" else "commission_dealership"
            commission_rate = money(get_setting(rate_key))
            commission_amount = money(total * commission_rate / Decimal("100"))

        except (ValueError, TypeError, ArithmeticError) as error:
            flash(str(error) or "Confira os valores informados.", "danger")
            return render_template("sale_form.html", customers=customers, services=services, vehicles_by_customer=vehicles_by_customer, form_data=request.form)

        sale = Sale(
            customer_id=customer.id, vehicle_id=vehicle.id, seller_id=current_user.id,
            customer_type=customer_type, purchase_date=purchase_date, delivery_date=delivery_date,
            subtotal=money(subtotal), item_discount_total=money(item_discount_total),
            global_discount=global_discount, total=total, payment_status=payment_status,
            payment_method=payment_method, credit_installments=installments,
            paid_at=datetime.utcnow() if payment_status == "paid" else None,
            commission_rate=commission_rate, commission_amount=commission_amount,
            notes=request.form.get("notes", "").strip() or None
        )
        for service, quantity, unit_price, discount, line_total in lines:
            sale.items.append(SaleItem(
                service_id=service.id, service_name=service.name,
                quantity=quantity, unit_price=unit_price,
                discount_amount=discount, line_total=line_total
            ))
        db.session.add(sale)
        db.session.commit()
        flash("Venda registrada. O documento PDF já pode ser gerado.", "success")
        return redirect(url_for("sales.detail", sale_id=sale.id))

    defaults = {"purchase_date": date.today().isoformat(), "customer_type": "street", "payment_status": "pending", "global_discount": "0"}
    return render_template("sale_form.html", customers=customers, services=services, vehicles_by_customer=vehicles_by_customer, form_data=defaults)


@bp.route("/<int:sale_id>")
@login_required
def detail(sale_id):
    sale = db.get_or_404(Sale, sale_id)
    require_sale_access(sale)
    return render_template("sale_detail.html", sale=sale)


@bp.route("/<int:sale_id>/pagamento", methods=["POST"])
@login_required
def update_payment(sale_id):
    sale = db.get_or_404(Sale, sale_id)
    require_sale_access(sale)
    status = request.form.get("payment_status")
    method = request.form.get("payment_method") or None
    installments = None
    if status not in ("paid", "pending"):
        flash("Situação de pagamento inválida.", "danger")
    elif status == "paid" and method not in PAYMENT_METHODS:
        flash("Selecione uma forma de pagamento válida.", "danger")
    else:
        if status == "paid" and method == "credit":
            try:
                installments = int(request.form.get("credit_installments", "1"))
            except ValueError:
                installments = 0
            if not 1 <= installments <= 24:
                flash("Informe de 1 a 24 parcelas no crédito.", "danger")
                return redirect(url_for("sales.detail", sale_id=sale.id))
        sale.payment_status = status
        sale.payment_method = method if status == "paid" else None
        sale.credit_installments = installments if method == "credit" and status == "paid" else None
        sale.paid_at = datetime.utcnow() if status == "paid" else None
        db.session.commit()
        flash("Registro de pagamento atualizado.", "success")
    return redirect(url_for("sales.detail", sale_id=sale.id))


@bp.route("/<int:sale_id>/entrega", methods=["POST"])
@login_required
def update_delivery(sale_id):
    sale = db.get_or_404(Sale, sale_id)
    require_sale_access(sale)
    try:
        sale.delivery_date = parse_date(request.form.get("delivery_date"))
    except ValueError:
        flash("Data de entrega inválida.", "danger")
        return redirect(url_for("sales.detail", sale_id=sale.id))
    sale.delivered = request.form.get("delivered") == "on"
    db.session.commit()
    flash("Previsão e situação da entrega atualizadas.", "success")
    return redirect(url_for("sales.detail", sale_id=sale.id))


@bp.route("/<int:sale_id>/comissao", methods=["POST"])
@admin_required
def update_commission(sale_id):
    sale = db.get_or_404(Sale, sale_id)
    sale.commission_paid = request.form.get("commission_paid") == "on"
    sale.commission_paid_at = datetime.utcnow() if sale.commission_paid else None
    db.session.commit()
    flash("Situação da comissão atualizada.", "success")
    return redirect(url_for("sales.detail", sale_id=sale.id))


@bp.route("/<int:sale_id>/pdf")
@login_required
def pdf(sale_id):
    sale = db.get_or_404(Sale, sale_id)
    require_sale_access(sale)
    logo = current_app.root_path + "/static/img/dragonservice-logo.png"
    output = create_sale_pdf(sale, logo)
    return send_file(output, mimetype="application/pdf", as_attachment=True, download_name=f"DragonService_Venda_{sale.id}.pdf")
