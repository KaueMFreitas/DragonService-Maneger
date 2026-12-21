from decimal import Decimal
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify, abort, send_file
from flask_login import login_required, current_user
from sqlalchemy import func

from models import (
    db, Sale, SalePayment, SaleRefund, SaleItem, User, Branch,
    CommissionPayment, CommissionPaymentItem, OperationalNotification, MonthlyGoalRecord,
)
from services.financials import (
    sale_amounts, build_monthly_chart_data, sale_responsible_branch_id,
)
from utils import money, admin_required
from services.authorization import (
    has_permission, permission_required, report_export_required,
    branch_origin_scope_query, branch_movement_scope_query, branch_scope_query,
    branch_ids_for_user, goal_seller_scope_query,
    commission_branch_scope_query, commission_payment_branch_scope_query,
)
from services.settings import get_cycle_period
from services.goals import sync_monthly_goals
from services.excel_exporter import export_goals_xlsx, export_financial_xlsx
from services.authorization import is_platform_admin, role_slug

bp = Blueprint("finance", __name__, url_prefix="/financeiro")


def _parse_month_year(month_value, year_value):
    today = datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    try:
        month = int(month_value) if month_value else today.month
        year = int(year_value) if year_value else today.year
        if month < 1 or month > 12 or year < 2000 or year > 2100:
            raise ValueError
        start = date(year, month, 1)
        end = date(year + (month == 12), 1 if month == 12 else month + 1, 1)
        return month, year, start, end
    except (TypeError, ValueError):
        start = date(today.year, today.month, 1)
        end = date(today.year + (today.month == 12), 1 if today.month == 12 else today.month + 1, 1)
        return today.month, today.year, start, end


def _commission_date(sale):
    return sale.commission_earned_at or sale.sold_at or sale.created_at


def _local_day_start_utc(day):
    local_start = datetime.combine(day, datetime.min.time()).replace(
        tzinfo=ZoneInfo("America/Sao_Paulo")
    )
    return local_start.astimezone(timezone.utc).replace(tzinfo=None)


def _local_date(value):
    if not value:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(ZoneInfo("America/Sao_Paulo")).date()




def _finance_data_version():
    """Assinatura leve das movimentações que alteram os números do Financeiro."""
    if not (has_permission("finance.view_all") or has_permission("finance.view_own")):
        abort(403)

    sales_query = branch_origin_scope_query(Sale.query.filter(
        Sale.status.in_(("sold", "cancelled"))
    ))
    payments_query = branch_movement_scope_query(
        SalePayment.query.join(Sale).filter(SalePayment.status != "cancelled"), SalePayment
    )
    refunds_query = branch_movement_scope_query(SaleRefund.query.join(Sale), SaleRefund)
    commission_items_query = commission_payment_branch_scope_query(
        CommissionPaymentItem.query.join(CommissionPayment).join(Sale)
    )
    commission_sales_query = commission_branch_scope_query(Sale.query.filter(
        Sale.status.in_(("sold", "cancelled")),
        Sale.commission_amount > 0,
        Sale.commission_user_id.isnot(None),
    ))
    if not has_permission("finance.view_all"):
        sales_query = sales_query.filter(Sale.seller_id == current_user.id)
        payments_query = payments_query.filter(Sale.seller_id == current_user.id)
        refunds_query = refunds_query.filter(Sale.seller_id == current_user.id)
        commission_items_query = commission_items_query.filter(Sale.commission_user_id == current_user.id)
        commission_sales_query = commission_sales_query.filter(
            Sale.commission_user_id == current_user.id
        )

    sales = sales_query.with_entities(
        func.count(Sale.id), func.max(Sale.id),
        func.coalesce(func.sum(Sale.total), 0),
        func.coalesce(func.sum(Sale.commission_amount), 0),
        func.max(Sale.sold_at), func.max(Sale.commission_paid_at),
    ).first()
    sold_sales = sales_query.filter(Sale.status == "sold").with_entities(
        func.count(Sale.id), func.coalesce(func.sum(Sale.total), 0),
        func.coalesce(func.sum(Sale.commission_amount), 0),
    ).first()
    cancelled_sales = sales_query.filter(Sale.status == "cancelled").with_entities(
        func.count(Sale.id), func.coalesce(func.sum(Sale.total), 0),
    ).first()
    payments = payments_query.with_entities(
        func.count(SalePayment.id), func.max(SalePayment.id),
        func.coalesce(func.sum(SalePayment.amount), 0),
        func.max(SalePayment.paid_at),
    ).first()
    refunds = refunds_query.with_entities(
        func.count(SaleRefund.id), func.max(SaleRefund.id),
        func.coalesce(func.sum(SaleRefund.amount), 0),
        func.max(SaleRefund.refunded_at),
    ).first()
    commission_items = commission_items_query.with_entities(
        func.count(CommissionPaymentItem.id), func.max(CommissionPaymentItem.id),
        func.coalesce(func.sum(CommissionPaymentItem.amount), 0),
    ).first()
    commission_sales = commission_sales_query.with_entities(
        func.count(Sale.id), func.max(Sale.id),
        func.coalesce(func.sum(Sale.commission_amount), 0),
        func.max(Sale.commission_earned_at), func.max(Sale.commission_paid_at),
    ).first()

    values = (
        tuple(sales or ()) + tuple(sold_sales or ()) + tuple(cancelled_sales or ())
        + tuple(payments or ()) + tuple(refunds or ())
        + tuple(commission_items or ()) + tuple(commission_sales or ())
    )
    return "|".join(str(value or "") for value in values)


@bp.route("/api/versao")
@login_required
def data_version():
    return jsonify({"version": _finance_data_version()})


@bp.route("/")
@login_required
def index():
    """Painel financeiro com filtro global de filial e período."""
    today_local = datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    period = request.args.get("period", "month")
    if period not in ("day", "week", "month", "year", "custom"):
        period = "month"

    def parse_date(value, fallback):
        try:
            parsed = date.fromisoformat(value or "")
            if date(2000, 1, 1) <= parsed <= date(2100, 12, 31):
                return parsed
        except (TypeError, ValueError):
            pass
        return fallback

    selected_date = parse_date(request.args.get("selected_date"), today_local)
    selected_month = request.args.get("selected_month", type=int) or today_local.month
    selected_year = request.args.get("selected_year", type=int) or today_local.year
    if not 1 <= selected_month <= 12:
        selected_month = today_local.month
    if not 2000 <= selected_year <= 2100:
        selected_year = today_local.year

    if period == "day":
        period_start = selected_date
        period_until = period_start + timedelta(days=1)
    elif period == "week":
        period_start = selected_date - timedelta(days=selected_date.weekday())
        period_until = period_start + timedelta(days=7)
    elif period == "year":
        period_start = date(selected_year, 1, 1)
        period_until = date(selected_year + 1, 1, 1)
    elif period == "custom":
        period_start = parse_date(request.args.get("start_date"), today_local.replace(day=1))
        custom_end = parse_date(request.args.get("end_date"), today_local)
        if custom_end < period_start or (custom_end - period_start).days > 1825:
            period_start = today_local.replace(day=1)
            custom_end = today_local
        period_until = custom_end + timedelta(days=1)
    else:
        period_start = date(selected_year, selected_month, 1)
        period_until = date(selected_year + (selected_month == 12), 1 if selected_month == 12 else selected_month + 1, 1)

    period_end = period_until - timedelta(days=1)
    period_start_dt = _local_day_start_utc(period_start)
    period_until_dt = _local_day_start_utc(period_until)

    accessible_branch_ids = branch_ids_for_user()
    branch_options = Branch.query.filter_by(is_active=True).order_by(Branch.name).all()
    if accessible_branch_ids is not None:
        branch_options = [branch for branch in branch_options if branch.id in accessible_branch_ids]
    allowed_branch_ids = {branch.id for branch in branch_options}
    selected_branch_id = request.args.get("branch_id", type=int)
    if selected_branch_id not in allowed_branch_ids:
        selected_branch_id = None

    seller_source_query = branch_origin_scope_query(Sale.query.filter(
        Sale.status.in_(("sold", "cancelled"))
    ))
    if selected_branch_id:
        seller_source_query = seller_source_query.filter(Sale.origin_branch_id == selected_branch_id)
    if accessible_branch_ids is not None:
        seller_source_query = seller_source_query.filter(Sale.origin_branch_id.in_(accessible_branch_ids))
    available_seller_ids = {
        seller_id for (seller_id,) in seller_source_query.with_entities(Sale.seller_id).distinct().all()
        if seller_id
    }
    commission_seller_source_query = commission_branch_scope_query(Sale.query.filter(
        Sale.status.in_(("sold", "cancelled")),
        Sale.commission_user_id.isnot(None),
        Sale.commission_amount > 0,
    ))
    if selected_branch_id:
        commission_seller_source_query = commission_seller_source_query.filter(
            Sale.commission_recipient.has(User.primary_branch_id == selected_branch_id)
        )
    available_seller_ids.update(
        seller_id for (seller_id,) in commission_seller_source_query.with_entities(
            Sale.commission_user_id
        ).distinct().all() if seller_id
    )
    if has_permission("finance.view_all"):
        seller_options = User.query.filter(
            User.id.in_(available_seller_ids)
        ).order_by(User.full_name, User.username).all() if available_seller_ids else []
        allowed_seller_ids = {seller.id for seller in seller_options}
        selected_seller_id = request.args.get("seller_id", type=int)
        if selected_seller_id not in allowed_seller_ids:
            selected_seller_id = None
    else:
        seller_options = []
        selected_seller_id = current_user.id

    def apply_sale_branch(query):
        query = branch_origin_scope_query(query)
        if selected_branch_id:
            query = query.filter(Sale.origin_branch_id == selected_branch_id)
        if selected_seller_id:
            query = query.filter(Sale.seller_id == selected_seller_id)
        if not has_permission("finance.view_all"):
            query = query.filter(Sale.seller_id == current_user.id)
        return query

    def sale_in_period(sale):
        sale_date = _local_date(sale.sold_at) if sale.sold_at else sale.purchase_date
        return bool(sale_date and period_start <= sale_date < period_until)

    # O faturamento continua na filial de origem. Já o saldo a receber acompanha
    # a filial atualmente responsável pelo pedido, inclusive após transferência.
    receivable_query = branch_scope_query(Sale.query.filter(Sale.status == "sold"))
    if selected_branch_id:
        receivable_query = receivable_query.filter(
            (Sale.responsible_branch_id == selected_branch_id)
            | (
                Sale.responsible_branch_id.is_(None)
                & (Sale.origin_branch_id == selected_branch_id)
            )
        )
    if selected_seller_id:
        receivable_query = receivable_query.filter(Sale.seller_id == selected_seller_id)
    if not has_permission("finance.view_all"):
        receivable_query = receivable_query.filter(Sale.seller_id == current_user.id)
    receivable_sales = [
        sale for sale in receivable_query.order_by(Sale.purchase_date.desc(), Sale.id.desc()).all()
        if sale_in_period(sale)
    ]
    total_receivable = sum(
        (sale_amounts(sale)["balance"] for sale in receivable_sales),
        Decimal("0.00"),
    )

    sales_query = apply_sale_branch(Sale.query.filter(Sale.status == "sold"))
    period_sales = [sale for sale in sales_query.order_by(Sale.purchase_date.desc(), Sale.id.desc()).all() if sale_in_period(sale)]
    sale_ids = [sale.id for sale in period_sales]
    sale_financials = {sale.id: sale_amounts(sale) for sale in period_sales}

    total_sold = sum((money(sale.total) for sale in period_sales), Decimal("0.00"))
    sold_count = len(period_sales)
    average_ticket = money(total_sold / sold_count) if sold_count else Decimal("0.00")
    payment_query = branch_movement_scope_query(SalePayment.query.join(Sale).filter(
        SalePayment.status != "cancelled",
        SalePayment.paid_at >= period_start_dt,
        SalePayment.paid_at < period_until_dt,
    ), SalePayment)
    refund_query = branch_movement_scope_query(SaleRefund.query.join(Sale).filter(
        SaleRefund.refunded_at >= period_start_dt,
        SaleRefund.refunded_at < period_until_dt,
    ), SaleRefund)
    if selected_branch_id:
        payment_query = payment_query.filter(SalePayment.branch_id == selected_branch_id)
        refund_query = refund_query.filter(SaleRefund.branch_id == selected_branch_id)
    if selected_seller_id:
        payment_query = payment_query.filter(Sale.seller_id == selected_seller_id)
        refund_query = refund_query.filter(Sale.seller_id == selected_seller_id)
    if not has_permission("finance.view_all"):
        payment_query = payment_query.filter(Sale.seller_id == current_user.id)
        refund_query = refund_query.filter(Sale.seller_id == current_user.id)
    period_payments = payment_query.order_by(SalePayment.paid_at, SalePayment.id).all()
    period_refunds = refund_query.order_by(SaleRefund.refunded_at, SaleRefund.id).all()
    total_received_gross = sum((money(item.amount) for item in period_payments), Decimal("0.00"))
    total_refunded = sum((money(item.amount) for item in period_refunds), Decimal("0.00"))
    total_paid = money(total_received_gross - total_refunded)
    received_by_method = {}
    for payment in period_payments:
        method = payment.method or "Não informado"
        received_by_method[method] = received_by_method.get(method, Decimal("0.00")) + money(payment.amount)
    for refund in period_refunds:
        method = (refund.payment.method if refund.payment else None) or "Não informado"
        received_by_method[method] = received_by_method.get(method, Decimal("0.00")) - money(refund.amount)
    payment_method_rows = [
        {"method": method, "amount": amount}
        for method, amount in sorted(received_by_method.items(), key=lambda item: item[1], reverse=True)
    ]

    branch_comparison_rows = []
    if not selected_branch_id:
        branch_totals = {
            branch.id: {
                "branch": branch, "gross": Decimal("0.00"), "received_gross": Decimal("0.00"),
                "refunded": Decimal("0.00"), "receivable": Decimal("0.00"), "orders": 0,
            }
            for branch in branch_options
        }
        for sale in period_sales:
            row = branch_totals.get(sale.origin_branch_id)
            if row is not None:
                row["gross"] += money(sale.total)
                row["orders"] += 1
        for sale in receivable_sales:
            responsible_branch_id = sale_responsible_branch_id(sale)
            row = branch_totals.get(responsible_branch_id)
            if row is not None:
                row["receivable"] += sale_amounts(sale)["balance"]
        for payment in period_payments:
            row = branch_totals.get(payment.branch_id)
            if row is not None:
                row["received_gross"] += money(payment.amount)
        for refund in period_refunds:
            row = branch_totals.get(refund.branch_id)
            if row is not None:
                row["refunded"] += money(refund.amount)
        branch_comparison_rows = []
        for row in branch_totals.values():
            row["received"] = money(row["received_gross"] - row["refunded"])
            row["average_ticket"] = money(row["gross"] / row["orders"]) if row["orders"] else Decimal("0.00")
            branch_comparison_rows.append(row)

    item_query = db.session.query(
        SaleItem.service_name,
        func.sum(SaleItem.quantity).label("quantity"),
        func.sum(SaleItem.line_total).label("total"),
    ).join(Sale, SaleItem.sale_id == Sale.id).filter(Sale.id.in_(sale_ids)) if sale_ids else None
    if item_query is not None:
        service_rows = item_query.group_by(SaleItem.service_name).order_by(
            func.sum(SaleItem.quantity).desc(), SaleItem.service_name.asc()
        ).all()
    else:
        service_rows = []
    top_services = service_rows[:5]
    all_services = service_rows

    # O histórico de comissões acompanha a filial principal atual do titular;
    # a filial de origem da venda permanece preservada no pedido.
    period_mode = request.args.get("period_mode", "competence")
    if period_mode not in ("competence", "payment"):
        period_mode = "competence"
    commission_query = commission_branch_scope_query(Sale.query.filter(
        Sale.status.in_(("sold", "cancelled")),
        Sale.commission_amount > 0,
        Sale.commission_user_id.isnot(None),
    ))
    if selected_branch_id:
        commission_query = commission_query.filter(
            Sale.commission_recipient.has(User.primary_branch_id == selected_branch_id)
        )
    if has_permission("commissions.view_team"):
        if selected_seller_id:
            commission_query = commission_query.filter(Sale.commission_user_id == selected_seller_id)
    else:
        commission_query = commission_query.filter(Sale.commission_user_id == current_user.id)
    commission_sales = commission_query.order_by(Sale.commission_user_id, Sale.id).all()

    def commission_in_period(sale):
        if period_mode == "payment" and sale.commission_paid:
            value = sale.commission_paid_at or _commission_date(sale)
        else:
            value = _commission_date(sale)
        local_date = _local_date(value)
        return bool(local_date and period_start <= local_date < period_until)


    if selected_seller_id and has_permission("commissions.view_team"):
        commission_sales = [sale for sale in commission_sales if sale.commission_user_id == selected_seller_id]
    filtered_sales = [sale for sale in commission_sales if commission_in_period(sale)]
    commission_acquired = sum((money(sale.commission_amount) for sale in filtered_sales), Decimal("0.00"))
    commission_paid = sum((money(sale.commission_amount) for sale in filtered_sales if sale.commission_paid), Decimal("0.00"))
    commission_pending = sum((money(sale.commission_amount) for sale in filtered_sales if not sale.commission_paid), Decimal("0.00"))
    employee_count = len({sale.commission_user_id for sale in filtered_sales if sale.commission_user_id and money(sale.commission_amount) > 0})

    commission_employees = []
    if has_permission("commissions.view_team"):
        # A quitação é global por colaborador; o filtro de filial não limita o pagamento.
        pending_query = commission_branch_scope_query(Sale.query.filter(
            Sale.status.in_(("sold", "cancelled")),
            Sale.commission_paid.is_(False),
            Sale.commission_amount > 0,
            Sale.commission_user_id.isnot(None),
        ))
        if selected_branch_id:
            pending_query = pending_query.filter(
                Sale.commission_recipient.has(User.primary_branch_id == selected_branch_id)
            )
        if selected_seller_id:
            pending_query = pending_query.filter(Sale.commission_user_id == selected_seller_id)
        pending_by_employee = {}
        for order in pending_query.order_by(Sale.commission_user_id, Sale.id).all():
            bucket = pending_by_employee.setdefault(order.commission_user_id, {
                "seller": order.commission_recipient, "amount": Decimal("0.00"), "count": 0,
                "orders": [], "branch_totals": {},
            })
            amount = money(order.commission_amount)
            bucket["amount"] += amount
            bucket["count"] += 1
            bucket["orders"].append(order)
            branch_name = order.origin_branch.name if order.origin_branch else "Filial não identificada"
            bucket["branch_totals"][branch_name] = bucket["branch_totals"].get(
                branch_name, Decimal("0.00")
            ) + amount
        for bucket in pending_by_employee.values():
            bucket["branch_totals"] = sorted(bucket["branch_totals"].items(), key=lambda item: item[0].lower())
        commission_employees = sorted(
            pending_by_employee.values(),
            key=lambda item: (item["seller"].full_name or item["seller"].username or "").lower()
        )

    history_month, history_year, history_date_from, history_date_until = _parse_month_year(
        request.args.get("history_month"), request.args.get("history_year")
    )
    history_page = max(request.args.get("history_page", 1, type=int) or 1, 1)
    if request.args.get("reset_history_page") == "1":
        history_page = 1
    history_type = request.args.get("history_type", "all").lower()
    if history_type not in ("all", "etr"):
        history_type = "all"
    history_branch_id = request.args.get("history_branch_id", type=int)
    if history_branch_id not in allowed_branch_ids:
        history_branch_id = None
    if selected_branch_id:
        history_branch_id = selected_branch_id
    history_branch_options = branch_options

    commission_history = []
    commission_history_rows = []
    history_count = 0
    history_pages = 1
    if has_permission("commissions.view_team"):
        history_from = max(history_date_from, period_start)
        history_until = min(history_date_until, period_until)
        history_query = commission_payment_branch_scope_query(
            CommissionPayment.query.join(CommissionPaymentItem).join(Sale).filter(
                CommissionPayment.paid_at >= _local_day_start_utc(history_from),
                CommissionPayment.paid_at < _local_day_start_utc(history_until),
            )
        )
        if selected_branch_id:
            history_query = history_query.filter(
                CommissionPayment.employee.has(User.primary_branch_id == selected_branch_id)
            )
        elif history_branch_id:
            history_query = history_query.filter(
                CommissionPayment.employee.has(User.primary_branch_id == history_branch_id)
            )
        if selected_seller_id:
            history_query = history_query.filter(CommissionPayment.employee_id == selected_seller_id)
        if history_type == "etr":
            history_query = history_query.filter(Sale.customer_type == "ETR")
        if history_until <= history_from:
            history_query = history_query.filter(CommissionPayment.id == -1)
        history_query = history_query.distinct()
        history_per_page = 10
        history_count = history_query.count()
        history_pages = max((history_count + history_per_page - 1) // history_per_page, 1)
        history_page = min(history_page, history_pages)
        commission_history = history_query.order_by(
            CommissionPayment.paid_at.desc(), CommissionPayment.id.desc()
        ).offset((history_page - 1) * history_per_page).limit(history_per_page).all()
        for payment in commission_history:
            items = [
                item for item in payment.items
                if (accessible_branch_ids is None or item.branch_id in accessible_branch_ids)
                and (not selected_branch_id or item.branch_id == selected_branch_id)
                and (not history_branch_id or item.branch_id == history_branch_id)
                and (history_type != "etr" or (item.sale and item.sale.customer_type == "ETR"))
            ]
            commission_history_rows.append({
                "payment": payment, "items": items,
                "amount": sum((money(item.amount) for item in items), Decimal("0.00")),
            })

    etr_notifications = []
    if has_permission("commissions.view_team"):
        active_notifications = OperationalNotification.query.filter(
            OperationalNotification.recipient_id == current_user.id,
            OperationalNotification.kind == "etr_commission_pending",
            OperationalNotification.resolved_at.is_(None),
        ).order_by(OperationalNotification.created_at.desc()).all()
        now = datetime.utcnow()
        resolved_notifications = False
        for notification in active_notifications:
            order = notification.sale
            if order and (
                (accessible_branch_ids is not None and order.origin_branch_id not in accessible_branch_ids)
                or (selected_branch_id and order.origin_branch_id != selected_branch_id)
                or (selected_seller_id and order.commission_user_id != selected_seller_id)
            ):
                continue
            eligible = bool(
                order and order.customer_type == "ETR"
                and order.status in ("sold", "cancelled")
                and order.payment_confirmed and not order.commission_paid
                and money(order.commission_amount) > 0
                and not CommissionPaymentItem.query.filter_by(sale_id=order.id).first()
            )
            if eligible:
                etr_notifications.append(notification)
            else:
                notification.resolved_at = now
                resolved_notifications = True
        if resolved_notifications:
            db.session.commit()
    etr_notification_sales = {
        notification.sale_id: notification.sale
        for notification in etr_notifications if notification.sale_id and notification.sale
    }

    sales_page = max(request.args.get("sales_page", 1, type=int) or 1, 1)
    sales_per_page = 10
    sales_count = len(period_sales)
    sales_pages = max((sales_count + sales_per_page - 1) // sales_per_page, 1)
    sales_page = min(sales_page, sales_pages)
    recent_sales = period_sales[(sales_page - 1) * sales_per_page:sales_page * sales_per_page]

    chart_data = build_monthly_chart_data(
        seller_id=selected_seller_id,
        start_period=date(period_start.year, period_start.month, 1),
        end_period=date(period_end.year, period_end.month, 1),
        start_date=period_start,
        end_date=period_until,
        branch_id=selected_branch_id,
    )
    annual_totals = {}
    for point in chart_data:
        annual = annual_totals.setdefault(point["year"], {
            "year": point["year"], "sales": Decimal("0.00"),
            "received": Decimal("0.00"), "refunds": Decimal("0.00"),
        })
        annual["sales"] += point["sales"]
        annual["received"] += point["received"]
        annual["refunds"] += point["refunds"]
    annual_trend_rows = [annual_totals[year] for year in sorted(annual_totals)]
    commission_summary_rows = sorted(
        filtered_sales,
        key=lambda sale: ((sale.commission_recipient.display_name if sale.commission_recipient else "").lower(), sale.id),
    )
    commission_page = max(request.args.get("commission_page", 1, type=int) or 1, 1)
    commission_per_page = 10
    commission_count = len(commission_summary_rows)
    commission_pages = max((commission_count + commission_per_page - 1) // commission_per_page, 1)
    commission_page = min(commission_page, commission_pages)
    commission_summary_rows = commission_summary_rows[
        (commission_page - 1) * commission_per_page:commission_page * commission_per_page
    ]

    goal_role = role_slug(current_user)
    can_view_goals = has_permission("goals.view")
    goal_team_access = goal_role in ("admin", "gerencia")
    current_cycle_start, current_cycle_end = get_cycle_period(today_local)

    if can_view_goals and goal_team_access:
        current_goal_users_query = goal_seller_scope_query(
            User.query.filter_by(role="vendedor"),
            cycle_start=current_cycle_start,
            cycle_end=current_cycle_end,
        )
        goal_users = [
            user for user in current_goal_users_query.all() if user.active
        ]
    elif can_view_goals and goal_role == "vendedor":
        goal_users = [current_user] if current_user.active else []
    else:
        goal_users = []

    goal_cycle_options = []
    goal_history_records = []
    if can_view_goals:
        goal_cycle_query = db.session.query(
            MonthlyGoalRecord.cycle_start, func.max(MonthlyGoalRecord.cycle_end)
        ).join(User, User.id == MonthlyGoalRecord.user_id).filter(
            User.role == "vendedor"
        )
        if goal_role == "vendedor":
            goal_cycle_query = goal_cycle_query.filter(
                MonthlyGoalRecord.user_id == current_user.id
            )
        available_cycles = goal_cycle_query.group_by(
            MonthlyGoalRecord.cycle_start
        ).order_by(MonthlyGoalRecord.cycle_start.desc()).all()

        for cycle_start, cycle_end in available_cycles:
            if goal_team_access:
                cycle_user_ids = {
                    user_id for (user_id,) in goal_seller_scope_query(
                        User.query.filter_by(role="vendedor"),
                        cycle_start=cycle_start,
                        cycle_end=cycle_end,
                    ).with_entities(User.id).all()
                }
            elif goal_role == "vendedor":
                cycle_user_ids = {current_user.id}
            else:
                cycle_user_ids = set()

            if not cycle_user_ids:
                continue

            goal_cycle_options.append((cycle_start, cycle_end))
            goal_history_records.extend(
                MonthlyGoalRecord.query.filter(
                    MonthlyGoalRecord.cycle_start == cycle_start,
                    MonthlyGoalRecord.is_closed.is_(True),
                    MonthlyGoalRecord.user_id.in_(cycle_user_ids),
                ).all()
            )

        if goal_users and not any(
            start == current_cycle_start for start, _ in goal_cycle_options
        ):
            goal_cycle_options.insert(0, (current_cycle_start, current_cycle_end))

        goal_history_records.sort(
            key=lambda record: (record.cycle_start, record.user_id),
            reverse=True,
        )

    return render_template(
        "finance.html",
        sales=recent_sales, sales_page=sales_page, sales_pages=sales_pages,
        sales_count=sales_count, total_sold=total_sold, sold_count=sold_count,
        average_ticket=average_ticket, total_paid=total_paid,
        total_received_gross=total_received_gross, total_refunded=total_refunded,
        total_receivable=total_receivable, top_services=top_services,
        all_services=all_services, payment_method_rows=payment_method_rows,
        branch_comparison_rows=branch_comparison_rows,
        chart_data=chart_data, annual_trend_rows=annual_trend_rows,
        period=period, period_start=period_start,
        period_end=period_end, period_until=period_until,
        selected_date=selected_date, selected_month=selected_month,
        selected_year=selected_year, start_date=period_start.isoformat(),
        end_date=period_end.isoformat(), branch_options=branch_options,
        selected_branch_id=selected_branch_id,
        commission_summary_rows=commission_summary_rows,
        sale_financials=sale_financials, period_mode=period_mode,
        selected_seller_id=selected_seller_id, seller_options=seller_options,
        commission_page=commission_page, commission_pages=commission_pages,
        commission_count=commission_count,
        commission_employees=commission_employees,
        commission_history=commission_history, history_month=history_month,
        history_year=history_year, history_page=history_page,
        history_pages=history_pages, history_count=history_count,
        history_type=history_type, history_branch_id=history_branch_id,
        history_branch_options=history_branch_options,
        commission_history_rows=commission_history_rows,
        etr_notifications=etr_notifications,
        etr_notification_sales=etr_notification_sales,
        can_settle_commissions=is_platform_admin(current_user),
        commission_acquired=commission_acquired,
        commission_paid=commission_paid,
        commission_pending=commission_pending,
        employee_count=employee_count,
        goal_progress_rows=sync_monthly_goals(goal_users)[0] if can_view_goals else [],
        goal_cycle_options=goal_cycle_options,
        goal_history_records=goal_history_records,
        finance_data_version=_finance_data_version(),
    )



@bp.route("/relatorios/financeiro.xlsx")
@report_export_required("reports.view_all")
def export_financial_report():
    """Exporta vendas, recebimentos e estornos com atribuição financeira histórica."""
    start_value = request.args.get("start_date", "").strip()
    end_value = request.args.get("end_date", "").strip()
    try:
        start_date = date.fromisoformat(start_value) if start_value else None
        end_date = date.fromisoformat(end_value) if end_value else None
    except ValueError:
        abort(400)
    if start_date and end_date and start_date > end_date:
        abort(400)
    if start_date and end_date and (end_date - start_date).days > 1825:
        abort(400)

    selected_branch_id = request.args.get("branch_id", type=int)
    selected_seller_id = request.args.get("seller_id", type=int)
    branch_ids = branch_ids_for_user()
    selected_branch = db.session.get(Branch, selected_branch_id) if selected_branch_id else None
    if selected_branch_id and (
        not selected_branch or (branch_ids is not None and selected_branch_id not in branch_ids)
    ):
        abort(403)
    selected_seller = db.session.get(User, selected_seller_id) if selected_seller_id else None
    if selected_seller_id and not selected_seller:
        abort(400)
    if branch_ids is not None and not branch_ids:
        abort(403)

    start_dt = _local_day_start_utc(start_date) if start_date else None
    until_dt = _local_day_start_utc(end_date + timedelta(days=1)) if end_date else None

    # Faturamento pertence à filial de origem da venda.
    sales_query = branch_origin_scope_query(Sale.query.filter(Sale.status == "sold"))
    if selected_branch_id:
        sales_query = sales_query.filter(Sale.origin_branch_id == selected_branch_id)
    if selected_seller_id:
        sales_query = sales_query.filter(Sale.seller_id == selected_seller_id)
    if start_date:
        sales_query = sales_query.filter(
            (Sale.sold_at >= start_dt)
            | ((Sale.sold_at.is_(None)) & (Sale.purchase_date >= start_date))
        )
    if end_date:
        sales_query = sales_query.filter(
            (Sale.sold_at < until_dt)
            | ((Sale.sold_at.is_(None)) & (Sale.purchase_date <= end_date))
        )
    sales = sales_query.order_by(Sale.sold_at, Sale.id).all()

    # Recebimentos e estornos pertencem à filial imutável do lançamento.
    payments_query = branch_movement_scope_query(
        SalePayment.query.join(Sale).filter(SalePayment.status != "cancelled"), SalePayment
    )
    refunds_query = branch_movement_scope_query(SaleRefund.query.join(Sale), SaleRefund)
    if start_dt:
        payments_query = payments_query.filter(SalePayment.paid_at >= start_dt)
        refunds_query = refunds_query.filter(SaleRefund.refunded_at >= start_dt)
    if until_dt:
        payments_query = payments_query.filter(SalePayment.paid_at < until_dt)
        refunds_query = refunds_query.filter(SaleRefund.refunded_at < until_dt)
    if selected_branch_id:
        payments_query = payments_query.filter(SalePayment.branch_id == selected_branch_id)
        refunds_query = refunds_query.filter(SaleRefund.branch_id == selected_branch_id)
    if selected_seller_id:
        payments_query = payments_query.filter(Sale.seller_id == selected_seller_id)
        refunds_query = refunds_query.filter(Sale.seller_id == selected_seller_id)

    payments = payments_query.order_by(SalePayment.paid_at, SalePayment.id).all()
    refunds = refunds_query.order_by(SaleRefund.refunded_at, SaleRefund.id).all()
    filters = {
        "start_date": start_date.strftime("%d/%m/%Y") if start_date else "Todo o período",
        "end_date": end_date.strftime("%d/%m/%Y") if end_date else "Todo o período",
        "branch": selected_branch.name if selected_branch else "Todas as filiais autorizadas",
        "seller": selected_seller.display_name if selected_seller else "Todos os vendedores",
    }
    output = export_financial_xlsx(sales, payments, refunds, filters=filters)
    return send_file(
        output,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name="relatorio_financeiro_dragonservice.xlsx",
    )


@bp.route("/metas/relatorio.xlsx")
@report_export_required("goals.export")
def export_goals_report():
    """Exporta o ciclo mensal selecionado, preservando os registros históricos encerrados."""
    current_role = role_slug(current_user)
    current_cycle_start, current_cycle_end = get_cycle_period(
        datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    )
    selected_value = request.args.get("cycle_start", "").strip()
    try:
        cycle_start = date.fromisoformat(selected_value) if selected_value else current_cycle_start
    except ValueError:
        abort(400)

    sellers = [current_user] if current_role == "vendedor" else []
    selected_cycle_end = current_cycle_end if cycle_start == current_cycle_start else db.session.query(
        func.max(MonthlyGoalRecord.cycle_end)
    ).filter(MonthlyGoalRecord.cycle_start == cycle_start).scalar()
    if selected_cycle_end is None:
        abort(404)
    if current_role != "vendedor":
        sellers = goal_seller_scope_query(
            User.query.filter_by(role="vendedor"),
            cycle_start=cycle_start, cycle_end=selected_cycle_end,
        ).order_by(User.full_name, User.username).all()
    seller_ids = [seller.id for seller in sellers]

    if cycle_start == current_cycle_start:
        sync_monthly_goals(sellers)
    records = MonthlyGoalRecord.query.filter(
        MonthlyGoalRecord.cycle_start == cycle_start,
        MonthlyGoalRecord.user_id.in_(seller_ids or [-1]),
    ).order_by(MonthlyGoalRecord.user_id.asc()).all()
    if not records:
        abort(404)

    rows = []
    for record in records:
        total = money(record.services_paid_total)
        targets = (money(record.goal_1), money(record.goal_2), money(record.goal_3))
        level = max(
            (index + 1 for index, target in enumerate(targets) if total >= target),
            default=0,
        )
        next_target = targets[level] if level < 3 else None
        remaining = max(money(next_target - total), Decimal("0.00")) if next_target is not None else Decimal("0.00")
        rows.append({
            "user": record.user, "record": record, "total": total,
            "achieved_level": level,
            "remaining": remaining,
        })
    cycle_end = records[0].cycle_end
    output = export_goals_xlsx(rows, cycle_start, cycle_end)
    return send_file(
        output,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name=f"relatorio_metas_{cycle_start:%Y_%m_%d}.xlsx",
    )


@bp.route("/comissoes/baixar", methods=["POST"])
@admin_required
def mark_commissions_paid():
    redirect_filters = {
        key: request.form.get(key)
        for key in ("period", "selected_date", "selected_month", "selected_year", "start_date", "end_date", "seller_id")
        if request.form.get(key)
    }
    if request.form.get("branch_id"):
        redirect_filters["branch_id"] = request.form.get("branch_id", type=int)
    employee_id = request.form.get("employee_id", type=int)
    if not employee_id:
        flash("Selecione um funcionário para quitar as comissões.", "warning")
        return redirect(url_for("finance.index", **redirect_filters))

    if not is_platform_admin(current_user):
        abort(403)
    orders_query = branch_origin_scope_query(Sale.query.filter(
        Sale.commission_user_id == employee_id,
        Sale.status.in_(("sold", "cancelled")),
        Sale.commission_paid.is_(False),
        Sale.commission_amount > 0,
    ))
    orders = orders_query.order_by(Sale.id).with_for_update().all()
    if not orders:
        flash("Este funcionário não possui comissões pendentes para quitar.", "warning")
        return redirect(url_for("finance.index", **redirect_filters))

    order_ids = [order.id for order in orders]
    if CommissionPaymentItem.query.filter(
        CommissionPaymentItem.sale_id.in_(order_ids)
    ).first():
        flash("Foi encontrada uma comissão com quitação já registrada. Revise o histórico antes de continuar.", "danger")
        return redirect(url_for("finance.index", **redirect_filters))

    total = sum((money(order.commission_amount) for order in orders), Decimal("0.00"))
    timestamp = datetime.utcnow()
    payment = CommissionPayment(
        employee_id=employee_id,
        paid_by_id=current_user.id,
        amount=total,
        paid_at=timestamp,
    )
    db.session.add(payment)
    db.session.flush()

    for order in orders:
        db.session.add(CommissionPaymentItem(
            payment_id=payment.id,
            sale_id=order.id,
            amount=money(order.commission_amount),
            branch_id=order.origin_branch_id,
        ))
        order.commission_paid = True
        order.commission_paid_at = timestamp
        if order.customer_type == "ETR":
            OperationalNotification.query.filter(
                OperationalNotification.sale_id == order.id,
                OperationalNotification.kind == "etr_commission_pending",
                OperationalNotification.resolved_at.is_(None),
            ).update({"resolved_at": timestamp}, synchronize_session=False)

    db.session.commit()
    recipient_name = (
        orders[0].commission_recipient.display_name
        if orders[0].commission_recipient else "colaborador"
    )
    flash(
        f"Quitação integral registrada para {recipient_name}. "
        f"{len(orders)} comissão(ões), total de R$ {total:.2f}.",
        "success",
    )
    return redirect(url_for("finance.index", **redirect_filters))


@bp.route("/comissoes/etr/<int:sale_id>/baixar", methods=["POST"])
@admin_required
def mark_etr_commission_paid(sale_id):
    """Compatibilidade: direciona para a quitação integral do colaborador."""
    if not is_platform_admin(current_user):
        abort(403)
    order = branch_origin_scope_query(Sale.query.filter(Sale.id == sale_id)).first()
    if not order:
        flash("Pedido não encontrado.", "warning")
        return redirect(url_for("finance.index"))
    flash("A quitação é feita pelo total pendente do colaborador, reunindo todas as filiais.", "info")
    return redirect(url_for("finance.index", seller_id=order.seller_id))
