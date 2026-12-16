from decimal import Decimal
from datetime import date
from flask import Blueprint, render_template
from flask_login import login_required, current_user
from sqlalchemy import func
from models import db, Sale, SaleItem, User
from utils import money

bp = Blueprint("finance", __name__, url_prefix="/financeiro")


@bp.route("/")
@login_required
def index():
    query = Sale.query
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
    commission_total = sum((money(s.commission_amount) for s in sales), Decimal("0.00"))
    commission_due = sum((money(s.commission_amount) for s in sales if not s.commission_paid), Decimal("0.00"))

    item_query = db.session.query(
        SaleItem.service_name,
        func.sum(SaleItem.quantity).label("quantity"),
        func.sum(SaleItem.line_total).label("total")
    ).join(Sale, SaleItem.sale_id == Sale.id)
    if not current_user.is_admin:
        item_query = item_query.filter(Sale.seller_id == current_user.id)
    top_services = item_query.group_by(SaleItem.service_name).order_by(func.sum(SaleItem.quantity).desc()).limit(8).all()

    seller_commissions = []
    if current_user.is_admin:
        grouped = db.session.query(
            User.id, User.username,
            func.coalesce(func.sum(Sale.commission_amount), 0).label("commission_total"),
            func.coalesce(func.sum(Sale.total), 0).label("sales_total")
        ).join(Sale, Sale.seller_id == User.id).filter(
            Sale.commission_paid.is_(False)
        ).group_by(User.id, User.username).order_by(func.sum(Sale.commission_amount).desc()).all()
        seller_commissions = grouped

    return render_template(
        "finance.html", sales=sales[:100], total_sold=total_sold,
        sales_total_month=sales_total_month, received_month=received_month,
        total_paid=total_paid, total_receivable=total_receivable,
        commission_total=commission_total, commission_due=commission_due,
        top_services=top_services, seller_commissions=seller_commissions
    )
