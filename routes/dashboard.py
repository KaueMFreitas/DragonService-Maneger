from datetime import date
from decimal import Decimal
from flask import Blueprint, render_template
from flask_login import login_required, current_user
from sqlalchemy import func
from models import db, Sale, User, SaleItem
from utils import money

bp = Blueprint("dashboard", __name__)


@bp.route("/")
def home():
    from flask import redirect, url_for
    from flask_login import current_user
    return redirect(url_for("dashboard.index")) if current_user.is_authenticated else redirect(url_for("auth.login"))


@bp.route("/dashboard")
@login_required
def index():
    today = date.today()
    month_start = today.replace(day=1)
    query = Sale.query.filter(Sale.status == "sold")
    if not current_user.is_admin:
        query = query.filter_by(seller_id=current_user.id)

    month_sales = query.filter(Sale.purchase_date >= month_start).all()
    all_sales = query.all()
    sales_total_month = sum((money(s.total) for s in month_sales), Decimal("0.00"))
    received_month = sum((money(s.total) for s in month_sales if s.payment_status == "paid"), Decimal("0.00"))
    receivable = sum((money(s.total) for s in all_sales if s.payment_status != "paid"), Decimal("0.00"))
    commission_due = sum((money(s.commission_amount) for s in all_sales if not s.commission_paid), Decimal("0.00"))
    commission_month = sum((money(s.commission_amount) for s in month_sales if not s.commission_paid), Decimal("0.00"))

    deliveries = query.filter(
        Sale.status == "sold", Sale.delivered.is_(False), Sale.delivery_date.isnot(None)
    ).order_by(Sale.delivery_date.asc()).limit(8).all()

    top_sellers = []
    if current_user.is_admin:
        top_sellers = db.session.query(
            User.username, User.full_name, func.coalesce(func.sum(Sale.total), 0).label("total")
        ).join(Sale, Sale.seller_id == User.id).filter(
            Sale.status == "sold", Sale.purchase_date >= month_start
        ).group_by(User.id, User.username, User.full_name).order_by(func.sum(Sale.total).desc()).limit(5).all()

    return render_template(
        "dashboard.html", sales_total_month=sales_total_month,
        received_month=received_month, receivable=receivable,
        commission_due=commission_due, commission_month=commission_month, deliveries=deliveries,
        top_sellers=top_sellers, sale_count=len(month_sales)
    )
