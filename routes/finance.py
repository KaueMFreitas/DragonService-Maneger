from decimal import Decimal
from datetime import date, datetime
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort
from flask_login import login_required, current_user
from sqlalchemy import func

from models import db, Sale, SaleItem, User
from utils import money, admin_required

bp = Blueprint("finance", __name__, url_prefix="/financeiro")


@bp.route("/")
@login_required
def index():
    """Indicadores financeiros consideram apenas pedidos confirmados como vendidos."""
    query = Sale.query.filter(Sale.status == "sold")
    if not current_user.is_admin:
        query = query.filter_by(seller_id=current_user.id)
    sales = query.order_by(Sale.purchase_date.desc(), Sale.id.desc()).all()

    total_sold = sum((money(s.total) for s in sales), Decimal("0.00"))
    month_start = date.today().replace(day=1)
    month_sales = [sale for sale in sales if sale.purchase_date >= month_start]
    sales_total_month = sum((money(s.total) for s in month_sales), Decimal("0.00"))
    received_month = sum((money(s.total) for s in month_sales if s.payment_status == "paid"), Decimal("0.00"))
    total_paid = sum((money(s.total) for s in sales if s.payment_status == "paid"), Decimal("0.00"))
    total_receivable = sum((money(s.total) for s in sales if s.payment_status != "paid"), Decimal("0.00"))
    commission_total_month = sum((money(s.commission_amount) for s in month_sales if not s.commission_paid), Decimal("0.00"))
    commission_due = sum((money(s.commission_amount) for s in sales if not s.commission_paid), Decimal("0.00"))

    item_query = db.session.query(
        SaleItem.service_name,
        func.sum(SaleItem.quantity).label("quantity"),
        func.sum(SaleItem.line_total).label("total")
    ).join(Sale, SaleItem.sale_id == Sale.id).filter(Sale.status == "sold")
    if not current_user.is_admin:
        item_query = item_query.filter(Sale.seller_id == current_user.id)
    top_services = item_query.group_by(SaleItem.service_name).order_by(func.sum(SaleItem.quantity).desc()).limit(8).all()

    seller_commissions = []
    commission_orders = []
    if current_user.is_admin:
        grouped = db.session.query(
            User.id, User.username, User.full_name,
            func.coalesce(func.sum(Sale.commission_amount), 0).label("commission_total"),
            func.coalesce(func.sum(Sale.total), 0).label("sales_total")
        ).join(Sale, Sale.seller_id == User.id).filter(
            Sale.status == "sold", Sale.commission_paid.is_(False)
        ).group_by(User.id, User.username, User.full_name).order_by(func.sum(Sale.commission_amount).desc()).all()
        seller_commissions = grouped
        commission_orders = Sale.query.filter_by(status="sold", commission_paid=False).order_by(
            Sale.purchase_date.asc(), Sale.id.asc()
        ).all()

    return render_template(
        "finance.html", sales=sales[:100], total_sold=total_sold,
        sales_total_month=sales_total_month, received_month=received_month,
        total_paid=total_paid, total_receivable=total_receivable,
        commission_total_month=commission_total_month,
        commission_due=commission_due, top_services=top_services,
        seller_commissions=seller_commissions,
        commission_orders=commission_orders,
    )


@bp.route("/comissoes/baixar", methods=["POST"])
@admin_required
def mark_commissions_paid():
    ids = []
    for value in request.form.getlist("sale_ids[]"):
        try:
            ids.append(int(value))
        except (TypeError, ValueError):
            continue
    if not ids:
        flash("Selecione pelo menos um pedido para baixar a comissão.", "warning")
        return redirect(url_for("finance.index"))

    orders = Sale.query.filter(
        Sale.id.in_(ids), Sale.status == "sold", Sale.commission_paid.is_(False)
    ).all()
    if not orders:
        flash("Nenhuma das seleções possui comissão pendente para baixar.", "warning")
        return redirect(url_for("finance.index"))

    total = sum((money(order.commission_amount) for order in orders), Decimal("0.00"))
    timestamp = datetime.utcnow()
    for order in orders:
        order.commission_paid = True
        order.commission_paid_at = timestamp
    db.session.commit()
    flash(f"Comissão baixada em {len(orders)} pedido(s). Total registrado: R$ {total:.2f}.", "success")
    return redirect(url_for("finance.index"))
