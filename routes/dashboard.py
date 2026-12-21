from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from flask import Blueprint, render_template
from flask_login import login_required, current_user
from sqlalchemy import func, or_, and_

from models import db, Sale, SalePayment, SaleRefund, User
from services.financials import sale_amounts, build_monthly_chart_data
from utils import money
from services.authorization import (
    has_permission, branch_scope_query, branch_origin_scope_query,
    branch_movement_scope_query, role_slug, commission_branch_scope_query,
)
from services.settings import get_cycle_period
from services.goals import sync_monthly_goals

bp = Blueprint("dashboard", __name__)


@bp.route("/")
def home():
    from flask import redirect, url_for
    return redirect(url_for("dashboard.index")) if current_user.is_authenticated else redirect(url_for("auth.login"))


@bp.route("/dashboard")
@login_required
def index():
    local_zone = ZoneInfo("America/Sao_Paulo")
    today_local = datetime.now(local_zone).date()
    cycle_start, cycle_end = get_cycle_period(today=today_local)

    # As vendas permanecem atribuídas à filial de origem.
    origin_sales_query = branch_origin_scope_query(
        Sale.query.filter(Sale.status == "sold")
    )
    if not has_permission("dashboard.view_all"):
        origin_sales_query = origin_sales_query.filter_by(seller_id=current_user.id)

    def sale_local_date(sale):
        if not sale.sold_at:
            return sale.purchase_date
        sold_at = sale.sold_at
        if sold_at.tzinfo is None:
            sold_at = sold_at.replace(tzinfo=timezone.utc)
        return sold_at.astimezone(local_zone).date()

    month_sales = [
        sale for sale in origin_sales_query.all()
        if cycle_start <= sale_local_date(sale) <= cycle_end
    ]

    # Saldo a receber e entregas acompanham a filial atualmente responsável.
    responsible_sales_query = branch_scope_query(
        Sale.query.filter(Sale.status == "sold")
    )
    if not has_permission("dashboard.view_all"):
        responsible_sales_query = responsible_sales_query.filter_by(
            seller_id=current_user.id
        )
    active_sales = responsible_sales_query.all()

    all_financial_query = branch_origin_scope_query(
        Sale.query.filter(Sale.status.in_(("sold", "cancelled")))
    )
    if not has_permission("dashboard.view_all"):
        all_financial_query = all_financial_query.filter_by(
            seller_id=current_user.id
        )
    all_financial_sales = all_financial_query.all()

    sales_total_month = sum(
        (money(sale.total) for sale in month_sales), Decimal("0.00")
    )

    # O ciclo é definido em horário local e convertido para UTC para consultar
    # movimentações armazenadas em UTC, evitando deslocamento na virada do dia.
    cycle_start_dt = datetime.combine(
        cycle_start, datetime.min.time()
    ).replace(tzinfo=local_zone).astimezone(timezone.utc).replace(tzinfo=None)
    cycle_end_dt = datetime.combine(
        cycle_end + timedelta(days=1), datetime.min.time()
    ).replace(tzinfo=local_zone).astimezone(timezone.utc).replace(tzinfo=None)

    payment_query = branch_movement_scope_query(
        SalePayment.query.join(Sale).filter(
            SalePayment.status != "cancelled",
            SalePayment.paid_at >= cycle_start_dt,
            SalePayment.paid_at < cycle_end_dt,
        ),
        SalePayment,
    )
    refund_query = branch_movement_scope_query(
        SaleRefund.query.join(Sale).filter(
            SaleRefund.refunded_at >= cycle_start_dt,
            SaleRefund.refunded_at < cycle_end_dt,
        ),
        SaleRefund,
    )
    if not has_permission("dashboard.view_all"):
        payment_query = payment_query.filter(Sale.seller_id == current_user.id)
        refund_query = refund_query.filter(Sale.seller_id == current_user.id)

    received = sum(
        (money(payment.amount) for payment in payment_query.all()),
        Decimal("0.00"),
    )
    refunded = sum(
        (money(refund.amount) for refund in refund_query.all()),
        Decimal("0.00"),
    )
    received_month = max(
        money(received - refunded), Decimal("0.00")
    )

    receivable = sum(
        (sale_amounts(sale)["balance"] for sale in active_sales),
        Decimal("0.00"),
    )
    commission_query = commission_branch_scope_query(
        Sale.query.filter(
            Sale.status.in_(("sold", "cancelled")),
            Sale.commission_amount > 0,
            Sale.commission_user_id.isnot(None),
            Sale.commission_paid.is_(False),
        )
    )
    if not has_permission("dashboard.view_all"):
        commission_query = commission_query.filter(
            Sale.commission_user_id == current_user.id
        )
    commission_due = sum(
        (money(sale.commission_amount) for sale in commission_query.all()),
        Decimal("0.00"),
    )
    # Vendas canceladas após a quitação continuam compondo a comissão do vendedor.
    commission_month = commission_due

    deliveries = responsible_sales_query.filter(
        Sale.delivered.is_(False), Sale.delivery_date.isnot(None)
    ).order_by(Sale.delivery_date.asc(), Sale.id.asc()).all()

    top_sellers = []
    if has_permission("reports.view_all"):
        top_sellers = branch_origin_scope_query(
            db.session.query(
                User.username, User.full_name,
                func.coalesce(func.sum(Sale.total), 0).label("total"),
            ).join(Sale, Sale.seller_id == User.id).filter(
                Sale.status == "sold",
                or_(
                    and_(
                        Sale.sold_at >= cycle_start_dt,
                        Sale.sold_at < cycle_end_dt,
                    ),
                    and_(
                        Sale.sold_at.is_(None),
                        Sale.purchase_date >= cycle_start,
                        Sale.purchase_date <= cycle_end,
                    ),
                ),
            ).group_by(
                User.id, User.username, User.full_name
            ).order_by(func.sum(Sale.total).desc()).limit(5)
        )
        top_sellers = top_sellers.all()

    show_dashboard_goals = has_permission("dashboard.goals.view")
    dashboard_goal_progress = None
    dashboard_goal_role = role_slug(current_user)
    if show_dashboard_goals and dashboard_goal_role == "vendedor":
        goal_rows, _, _ = sync_monthly_goals([current_user])
        dashboard_goal_progress = goal_rows[0] if goal_rows else None
    can_open_goals = has_permission("goals.view") or has_permission("goals.edit")

    chart_data = build_monthly_chart_data(
        seller_id=None if has_permission("dashboard.view_all") else current_user.id,
        month_count=6,
    )
    return render_template(
        "dashboard.html", sales_total_month=sales_total_month,
        received_month=received_month, receivable=receivable,
        commission_due=commission_due, commission_month=commission_month,
        deliveries=deliveries, top_sellers=top_sellers,
        sale_count=len(month_sales), chart_data=chart_data,
        cycle_start=cycle_start, cycle_end=cycle_end,
        show_dashboard_goals=show_dashboard_goals,
        dashboard_goal_progress=dashboard_goal_progress,
        dashboard_goal_role=dashboard_goal_role, can_open_goals=can_open_goals,
    )
