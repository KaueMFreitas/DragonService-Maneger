from datetime import date, datetime
from decimal import Decimal
from flask import Blueprint, render_template
from flask_login import login_required, current_user
from sqlalchemy import func, or_, and_

from models import db, Sale, SalePayment, SaleRefund, User
from services.financials import sale_amounts, build_monthly_chart_data
from utils import money
from services.settings import get_setting

bp = Blueprint("dashboard", __name__)


@bp.route("/")
def home():
    from flask import redirect, url_for
    return redirect(url_for("dashboard.index")) if current_user.is_authenticated else redirect(url_for("auth.login"))


@bp.route("/dashboard")
@login_required
def index():
    today = date.today()
    try:
        cycle_start = date.fromisoformat(get_setting("financial_cycle_start") or today.replace(day=1).isoformat())
        cycle_end = date.fromisoformat(get_setting("financial_cycle_end") or today.isoformat())
        if cycle_start > cycle_end:
            raise ValueError
    except ValueError:
        cycle_start, cycle_end = today.replace(day=1), today
    month_start = cycle_start
    query = Sale.query.filter(Sale.status == "sold")
    if not current_user.is_admin:
        query = query.filter_by(seller_id=current_user.id)

    month_sales = [
        sale for sale in query.all()
        if cycle_start <= (sale.sold_at.date() if sale.sold_at else sale.purchase_date) <= cycle_end
    ]
    active_sales = query.all()
    all_financial_query = Sale.query.filter(Sale.status.in_(("sold", "cancelled")))
    if not current_user.is_admin:
        all_financial_query = all_financial_query.filter_by(seller_id=current_user.id)
    all_financial_sales = all_financial_query.all()

    sales_total_month = sum((money(s.total) for s in month_sales), Decimal("0.00"))
    cycle_start_dt = datetime.combine(cycle_start, datetime.min.time())
    cycle_end_dt = datetime.combine(cycle_end + __import__("datetime").timedelta(days=1), datetime.min.time())
    payment_query = SalePayment.query.join(Sale).filter(SalePayment.paid_at >= cycle_start_dt, SalePayment.paid_at < cycle_end_dt)
    refund_query = SaleRefund.query.join(Sale).filter(SaleRefund.refunded_at >= cycle_start_dt, SaleRefund.refunded_at < cycle_end_dt)
    if not current_user.is_admin:
        payment_query = payment_query.filter(Sale.seller_id == current_user.id)
        refund_query = refund_query.filter(Sale.seller_id == current_user.id)
    received = sum((money(p.amount) for p in payment_query.all()), Decimal("0.00"))
    refunded = sum((money(r.amount) for r in refund_query.all()), Decimal("0.00"))
    received_month = max(money(received - refunded), Decimal("0.00"))

    receivable = sum(
        (sale_amounts(s)["balance"] for s in active_sales),
        Decimal("0.00"),
    )
    commission_due = sum(
        (money(s.commission_amount) for s in all_financial_sales if not s.commission_paid),
        Decimal("0.00"),
    )
    # Vendas canceladas após a quitação continuam compondo a comissão do vendedor.
    commission_month = commission_due

    deliveries = query.filter(
        Sale.delivered.is_(False), Sale.delivery_date.isnot(None)
    ).order_by(Sale.delivery_date.asc()).limit(8).all()

    top_sellers = []
    if current_user.is_admin:
        top_sellers = db.session.query(
            User.username, User.full_name,
            func.coalesce(func.sum(Sale.total), 0).label("total"),
        ).join(Sale, Sale.seller_id == User.id).filter(
            Sale.status == "sold",
            or_(
                and_(Sale.sold_at >= cycle_start_dt, Sale.sold_at < cycle_end_dt),
                and_(Sale.sold_at.is_(None), Sale.purchase_date >= cycle_start, Sale.purchase_date <= cycle_end),
            ),
        ).group_by(User.id, User.username, User.full_name).order_by(
            func.sum(Sale.total).desc()
        ).limit(5).all()

    chart_data = build_monthly_chart_data(
        seller_id=None if current_user.is_admin else current_user.id,
        month_count=6,
    )
    return render_template(
        "dashboard.html", sales_total_month=sales_total_month,
        received_month=received_month, receivable=receivable,
        commission_due=commission_due, commission_month=commission_month,
        deliveries=deliveries, top_sellers=top_sellers,
        sale_count=len(month_sales), chart_data=chart_data, cycle_start=cycle_start, cycle_end=cycle_end,
    )
