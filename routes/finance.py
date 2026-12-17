from decimal import Decimal
from datetime import date, datetime
from flask import Blueprint, render_template, request, redirect, url_for, flash
from flask_login import login_required, current_user
from sqlalchemy import func

from models import db, Sale, SalePayment, SaleRefund, SaleItem, User
from services.financials import sale_amounts, build_monthly_chart_data
from utils import money, admin_required
from services.settings import get_setting

bp = Blueprint("finance", __name__, url_prefix="/financeiro")


@bp.route("/")
@login_required
def index():
    """Indicadores baseados nos lançamentos reais de pagamentos e estornos."""
    query = Sale.query.filter(Sale.status == "sold")
    if not current_user.is_admin:
        query = query.filter_by(seller_id=current_user.id)
    sales = query.order_by(Sale.purchase_date.desc(), Sale.id.desc()).all()

    all_query = Sale.query.filter(Sale.status.in_(("sold", "cancelled")))
    if not current_user.is_admin:
        all_query = all_query.filter_by(seller_id=current_user.id)
    all_sales = all_query.all()

    total_sold = sum((money(s.total) for s in sales), Decimal("0.00"))
    today = date.today()
    try:
        cycle_start = date.fromisoformat(get_setting("financial_cycle_start") or today.replace(day=1).isoformat())
        cycle_end = date.fromisoformat(get_setting("financial_cycle_end") or today.isoformat())
        if cycle_start > cycle_end:
            raise ValueError
    except ValueError:
        cycle_start, cycle_end = today.replace(day=1), today
    month_start = cycle_start
    month_sales = [
        sale for sale in sales
        if cycle_start <= (sale.sold_at.date() if sale.sold_at else sale.purchase_date) <= cycle_end
    ]
    sales_total_month = sum((money(s.total) for s in month_sales), Decimal("0.00"))

    financial_by_sale = {sale.id: sale_amounts(sale) for sale in all_sales}
    total_paid = sum((values["net_received"] for values in financial_by_sale.values()), Decimal("0.00"))
    total_refunded = sum((values["refunded"] for values in financial_by_sale.values()), Decimal("0.00"))
    total_receivable = sum(
        (financial_by_sale[sale.id]["balance"] for sale in sales),
        Decimal("0.00"),
    )

    cycle_start_dt = datetime.combine(cycle_start, datetime.min.time())
    cycle_end_dt = datetime.combine(cycle_end + __import__("datetime").timedelta(days=1), datetime.min.time())
    payment_query = SalePayment.query.join(Sale).filter(SalePayment.paid_at >= cycle_start_dt, SalePayment.paid_at < cycle_end_dt)
    refund_query = SaleRefund.query.join(Sale).filter(SaleRefund.refunded_at >= cycle_start_dt, SaleRefund.refunded_at < cycle_end_dt)
    if not current_user.is_admin:
        payment_query = payment_query.filter(Sale.seller_id == current_user.id)
        refund_query = refund_query.filter(Sale.seller_id == current_user.id)
    received_month_gross = sum((money(p.amount) for p in payment_query.all()), Decimal("0.00"))
    refunded_month = sum((money(r.amount) for r in refund_query.all()), Decimal("0.00"))
    received_month = max(money(received_month_gross - refunded_month), Decimal("0.00"))

    # Comissões pendentes incluem vendas canceladas depois de já terem sido quitadas.
    commission_total_month = sum(
        (money(s.commission_amount) for s in all_sales if not s.commission_paid),
        Decimal("0.00"),
    )
    commission_due = commission_total_month

    item_query = db.session.query(
        SaleItem.service_name,
        func.sum(SaleItem.quantity).label("quantity"),
        func.sum(SaleItem.line_total).label("total"),
    ).join(Sale, SaleItem.sale_id == Sale.id).filter(Sale.status == "sold")
    if not current_user.is_admin:
        item_query = item_query.filter(Sale.seller_id == current_user.id)
    top_services = (
        item_query.group_by(SaleItem.service_name)
        .order_by(func.sum(SaleItem.quantity).desc())
        .limit(8).all()
    )

    seller_commissions = []
    commission_orders = []
    if current_user.is_admin:
        seller_commissions = db.session.query(
            User.id, User.username, User.full_name,
            func.coalesce(func.sum(Sale.commission_amount), 0).label("commission_total"),
            func.coalesce(func.sum(Sale.total), 0).label("sales_total"),
        ).join(Sale, Sale.seller_id == User.id).filter(
            Sale.status.in_(("sold", "cancelled")),
            Sale.commission_paid.is_(False),
            Sale.commission_amount > 0,
        ).group_by(User.id, User.username, User.full_name).order_by(
            func.sum(Sale.commission_amount).desc()
        ).all()
        commission_orders = Sale.query.filter(
            Sale.status.in_(("sold", "cancelled")),
            Sale.commission_paid.is_(False),
            Sale.commission_amount > 0,
        ).order_by(Sale.purchase_date.asc(), Sale.id.asc()).all()

    chart_data = build_monthly_chart_data(
        seller_id=None if current_user.is_admin else current_user.id,
        month_count=6,
    )
    return render_template(
        "finance.html", sales=sales[:100], total_sold=total_sold,
        sales_total_month=sales_total_month, received_month=received_month,
        total_paid=total_paid, total_refunded=total_refunded,
        total_receivable=total_receivable,
        commission_total_month=commission_total_month,
        commission_due=commission_due, top_services=top_services,
        seller_commissions=seller_commissions,
        commission_orders=commission_orders, chart_data=chart_data,
        sale_financials=financial_by_sale, cycle_start=cycle_start, cycle_end=cycle_end,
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
        Sale.id.in_(ids),
        Sale.status.in_(("sold", "cancelled")),
        Sale.commission_paid.is_(False),
        Sale.commission_amount > 0,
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
    flash(
        f"Comissão baixada em {len(orders)} pedido(s). Total registrado: R$ {total:.2f}.",
        "success",
    )
    return redirect(url_for("finance.index"))
