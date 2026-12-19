from decimal import Decimal
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify, abort
from flask_login import login_required, current_user
from sqlalchemy import func

from models import (
    db, Sale, SalePayment, SaleRefund, SaleItem, User, Branch,
    CommissionPayment, CommissionPaymentItem, OperationalNotification,
)
from services.financials import sale_amounts, build_monthly_chart_data
from utils import money, admin_required
from services.authorization import (
    has_permission, permission_required, branch_scope_query,
    branch_origin_scope_query, branch_movement_scope_query, branch_ids_for_user,
)
from services.settings import get_cycle_period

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

    sales_query = branch_scope_query(Sale.query.filter(
        Sale.status.in_(("sold", "cancelled"))
    ))
    payments_query = branch_movement_scope_query(
        SalePayment.query.join(Sale).filter(SalePayment.status != "cancelled"), SalePayment
    )
    refunds_query = branch_movement_scope_query(SaleRefund.query.join(Sale), SaleRefund)
    commission_items_query = branch_movement_scope_query(
        CommissionPaymentItem.query.join(Sale), CommissionPaymentItem
    )
    if not has_permission("finance.view_all"):
        sales_query = sales_query.filter(Sale.seller_id == current_user.id)
        payments_query = payments_query.filter(Sale.seller_id == current_user.id)
        refunds_query = refunds_query.filter(Sale.seller_id == current_user.id)
        commission_items_query = commission_items_query.filter(Sale.seller_id == current_user.id)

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

    values = (
        tuple(sales or ()) + tuple(sold_sales or ()) + tuple(cancelled_sales or ())
        + tuple(payments or ()) + tuple(refunds or ()) + tuple(commission_items or ())
    )
    return "|".join(str(value or "") for value in values)


@bp.route("/api/versao")
@login_required
def data_version():
    return jsonify({"version": _finance_data_version()})


@bp.route("/")
@login_required
def index():
    """Resumo financeiro individual e painel de comissões para administração."""
    cycle_start, cycle_end = get_cycle_period()
    query = branch_scope_query(Sale.query.filter(Sale.status == "sold"))
    if not has_permission("finance.view_all"):
        query = query.filter_by(seller_id=current_user.id)
    sales = query.order_by(Sale.purchase_date.desc(), Sale.id.desc()).all()

    all_query = branch_scope_query(Sale.query.filter(Sale.status.in_(("sold", "cancelled"))))
    if not has_permission("finance.view_all"):
        all_query = all_query.filter_by(seller_id=current_user.id)
    all_sales = all_query.all()

    total_sold = sum((money(s.total) for s in sales), Decimal("0.00"))
    month_sales = [
        sale for sale in sales
        if cycle_start <= (sale.sold_at.date() if sale.sold_at else sale.purchase_date) <= cycle_end
    ]
    sales_total_month = sum((money(s.total) for s in month_sales), Decimal("0.00"))

    financial_by_sale = {sale.id: sale_amounts(sale) for sale in all_sales}
    total_paid = sum((values["lifetime_net_received"] for values in financial_by_sale.values()), Decimal("0.00"))
    total_refunded = sum((values["lifetime_refunded"] for values in financial_by_sale.values()), Decimal("0.00"))
    total_receivable = sum(
        (financial_by_sale[sale.id]["balance"] for sale in sales),
        Decimal("0.00"),
    )

    cycle_start_dt = datetime.combine(cycle_start, datetime.min.time())
    cycle_end_dt = datetime.combine(cycle_end + timedelta(days=1), datetime.min.time())
    payment_query = branch_movement_scope_query(SalePayment.query.join(Sale).filter(
        SalePayment.status != "cancelled",
        SalePayment.paid_at >= cycle_start_dt, SalePayment.paid_at < cycle_end_dt
    ), SalePayment)
    refund_query = branch_movement_scope_query(SaleRefund.query.join(Sale).filter(
        SaleRefund.refunded_at >= cycle_start_dt, SaleRefund.refunded_at < cycle_end_dt
    ), SaleRefund)
    if not has_permission("finance.view_all"):
        payment_query = payment_query.filter(Sale.seller_id == current_user.id)
        refund_query = refund_query.filter(Sale.seller_id == current_user.id)
    received_month_gross = sum((money(p.amount) for p in payment_query.all()), Decimal("0.00"))
    refunded_month = sum((money(r.amount) for r in refund_query.all()), Decimal("0.00"))
    received_month = max(money(received_month_gross - refunded_month), Decimal("0.00"))

    item_query = branch_scope_query(db.session.query(
        SaleItem.service_name,
        func.sum(SaleItem.quantity).label("quantity"),
        func.sum(SaleItem.line_total).label("total"),
    ).join(Sale, SaleItem.sale_id == Sale.id).filter(Sale.status == "sold"))
    if not has_permission("finance.view_all"):
        item_query = item_query.filter(Sale.seller_id == current_user.id)
    top_services = (
        item_query.group_by(SaleItem.service_name)
        .order_by(func.sum(SaleItem.quantity).desc(), SaleItem.service_name.asc())
        .limit(5).all()
    )
    all_services = (
        item_query.group_by(SaleItem.service_name)
        .order_by(func.sum(SaleItem.quantity).desc(), SaleItem.service_name.asc())
        .all()
    )

    # Comissões: competência = aquisição; pagamento = data efetiva da quitação.
    period_mode = request.args.get("period_mode", "competence")
    if period_mode not in ("competence", "payment"):
        period_mode = "competence"
    selected_month, selected_year, date_from, date_until = _parse_month_year(
        request.args.get("month"), request.args.get("year")
    )
    selected_seller_id = request.args.get("seller_id", type=int) if has_permission("commissions.view_team") else current_user.id

    accessible_branch_ids = branch_ids_for_user()
    commission_branch_options = Branch.query.filter_by(is_active=True).order_by(Branch.name).all()
    if accessible_branch_ids is not None:
        commission_branch_options = [
            branch for branch in commission_branch_options
            if branch.id in accessible_branch_ids
        ]
    allowed_commission_branch_ids = {branch.id for branch in commission_branch_options}
    commission_branch_id = request.args.get("commission_branch_id", type=int)
    if commission_branch_id not in allowed_commission_branch_ids:
        commission_branch_id = None

    commission_query = branch_origin_scope_query(Sale.query.filter(
        Sale.status.in_(("sold", "cancelled")),
        Sale.commission_amount > 0,
    ))
    if commission_branch_id:
        commission_query = commission_query.filter(Sale.origin_branch_id == commission_branch_id)
    if selected_seller_id:
        commission_query = commission_query.filter(Sale.seller_id == selected_seller_id)
    commission_sales = commission_query.order_by(Sale.seller_id, Sale.id).all()

    def in_range(value):
        if not value:
            return False
        local_date = _local_date(value)
        return date_from <= local_date < date_until

    def earned_in_range(sale):
        return in_range(_commission_date(sale))

    def paid_in_range(sale):
        paid_date = sale.commission_paid_at or (_commission_date(sale) if sale.commission_paid else None)
        return in_range(paid_date)

    if period_mode == "payment":
        filtered_sales = [
            s for s in commission_sales
            if (s.commission_paid and paid_in_range(s))
            or (not s.commission_paid and earned_in_range(s))
        ]
    else:
        filtered_sales = [s for s in commission_sales if earned_in_range(s)]

    commission_acquired = sum((money(s.commission_amount) for s in filtered_sales), Decimal("0.00"))
    commission_paid = sum((money(s.commission_amount) for s in filtered_sales if s.commission_paid), Decimal("0.00"))
    commission_pending = sum((money(s.commission_amount) for s in filtered_sales if not s.commission_paid), Decimal("0.00"))
    employee_count = len({s.seller_id for s in filtered_sales if money(s.commission_amount) > 0})

    seller_options = []
    commission_employees = []
    commission_history = []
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
    history_branch_options = Branch.query.filter_by(is_active=True).order_by(Branch.name).all()
    if accessible_branch_ids is not None:
        history_branch_options = [
            branch for branch in history_branch_options
            if branch.id in accessible_branch_ids
        ]
    allowed_history_branch_ids = {branch.id for branch in history_branch_options}
    if history_branch_id not in allowed_history_branch_ids:
        history_branch_id = None
    history_per_page = 10
    history_count = 0
    commission_history_rows = []
    history_pages = 1
    etr_notifications = []
    if has_permission("commissions.view_team"):
        branch_seller_query = branch_origin_scope_query(Sale.query.filter(
            Sale.status.in_(("sold", "cancelled")),
            Sale.commission_amount > 0,
        ))
        if commission_branch_id:
            branch_seller_query = branch_seller_query.filter(Sale.origin_branch_id == commission_branch_id)
        branch_seller_ids = {
            seller_id for (seller_id,) in branch_seller_query.with_entities(Sale.seller_id).distinct().all()
            if seller_id
        }
        seller_query = User.query.filter(
            User.role == "vendedor",
            User.active.is_(True),
            User.id.in_(branch_seller_ids),
        )
        seller_options = seller_query.order_by(User.full_name, User.username).all()
        allowed_seller_ids = {seller.id for seller in seller_options}
        if selected_seller_id and selected_seller_id not in allowed_seller_ids:
            selected_seller_id = None
            fallback_commission_query = branch_origin_scope_query(Sale.query.filter(
                Sale.status.in_(("sold", "cancelled")),
                Sale.commission_amount > 0,
            ))
            if commission_branch_id:
                fallback_commission_query = fallback_commission_query.filter(
                    Sale.origin_branch_id == commission_branch_id
                )
            commission_sales = fallback_commission_query.order_by(Sale.seller_id, Sale.id).all()
            if period_mode == "payment":
                filtered_sales = [
                    sale for sale in commission_sales
                    if (sale.commission_paid and paid_in_range(sale))
                    or (not sale.commission_paid and earned_in_range(sale))
                ]
            else:
                filtered_sales = [sale for sale in commission_sales if earned_in_range(sale)]
            commission_acquired = sum((money(sale.commission_amount) for sale in filtered_sales), Decimal("0.00"))
            commission_paid = sum((money(sale.commission_amount) for sale in filtered_sales if sale.commission_paid), Decimal("0.00"))
            commission_pending = sum((money(sale.commission_amount) for sale in filtered_sales if not sale.commission_paid), Decimal("0.00"))
            employee_count = len({sale.seller_id for sale in filtered_sales if money(sale.commission_amount) > 0})
        pending_query = branch_origin_scope_query(Sale.query.filter(
            Sale.status.in_(("sold", "cancelled")),
            Sale.commission_paid.is_(False),
            Sale.commission_amount > 0,
        ))
        if commission_branch_id:
            pending_query = pending_query.filter(Sale.origin_branch_id == commission_branch_id)
        if selected_seller_id:
            pending_query = pending_query.filter(Sale.seller_id == selected_seller_id)
        pending_orders = pending_query.order_by(Sale.seller_id, Sale.id).all()
        pending_by_employee = {}
        for order in pending_orders:
            bucket = pending_by_employee.setdefault(order.seller_id, {
                "seller": order.seller, "amount": Decimal("0.00"), "count": 0, "orders": [],
            })
            bucket["amount"] += money(order.commission_amount)
            bucket["count"] += 1
            bucket["orders"].append(order)
        commission_employees = sorted(
            pending_by_employee.values(),
            key=lambda item: (item["seller"].full_name or item["seller"].username or "").lower()
        )
        history_query = branch_movement_scope_query(
            CommissionPayment.query.join(CommissionPaymentItem).join(Sale).filter(
                CommissionPayment.paid_at >= _local_day_start_utc(history_date_from),
                CommissionPayment.paid_at < _local_day_start_utc(history_date_until),
            ),
            CommissionPaymentItem,
        ).distinct()
        if selected_seller_id:
            history_query = history_query.filter(CommissionPayment.employee_id == selected_seller_id)
        if history_branch_id:
            history_query = history_query.filter(CommissionPaymentItem.branch_id == history_branch_id)
        if history_type == "etr":
            history_query = history_query.filter(Sale.customer_type == "ETR")
        history_count = history_query.count()
        history_pages = max((history_count + history_per_page - 1) // history_per_page, 1)
        history_page = min(history_page, history_pages)
        commission_history = history_query.order_by(
            CommissionPayment.paid_at.desc(), CommissionPayment.id.desc()
        ).offset((history_page - 1) * history_per_page).limit(history_per_page).all()
        for payment in commission_history:
            items = list(payment.items)
            if accessible_branch_ids is not None:
                items = [item for item in items if item.branch_id in accessible_branch_ids]
            if history_branch_id:
                items = [item for item in items if item.branch_id == history_branch_id]
            if history_type == "etr":
                items = [item for item in items if item.sale and item.sale.customer_type == "ETR"]
            commission_history_rows.append({
                "payment": payment,
                "items": items,
                "amount": sum((money(item.amount) for item in items), Decimal("0.00")),
            })
        notification_query = OperationalNotification.query.filter(
            OperationalNotification.recipient_id == current_user.id,
            OperationalNotification.kind == "etr_commission_pending",
            OperationalNotification.resolved_at.is_(None),
        ).order_by(OperationalNotification.created_at.desc())
        active_notifications = notification_query.all()
        now = datetime.utcnow()
        for notification in active_notifications:
            order = notification.sale
            eligible = bool(
                order
                and order.customer_type == "ETR"
                and order.status in ("sold", "cancelled")
                and order.payment_confirmed
                and not order.commission_paid
                and money(order.commission_amount) > 0
                and not CommissionPaymentItem.query.filter_by(sale_id=order.id).first()
            )
            if eligible:
                etr_notifications.append(notification)
            else:
                # Fecha lembretes antigos que não correspondem mais a uma comissão ETR válida.
                notification.resolved_at = now
        if len(etr_notifications) != len(active_notifications):
            db.session.commit()

    # Paginação da lista de pedidos vendidos recentes (10 por página).
    sales_page = max(request.args.get("sales_page", 1, type=int) or 1, 1)
    sales_per_page = 10
    sales_count = len(sales)
    sales_pages = max((sales_count + sales_per_page - 1) // sales_per_page, 1)
    sales_page = min(sales_page, sales_pages)
    sales_offset = (sales_page - 1) * sales_per_page
    recent_sales = sales[sales_offset:sales_offset + sales_per_page]

    etr_notification_sales = {}
    if etr_notifications:
        etr_sale_ids = [n.sale_id for n in etr_notifications if n.sale_id]
        if etr_sale_ids:
            etr_notification_sales = {
                sale.id: sale
                for sale in Sale.query.filter(Sale.id.in_(etr_sale_ids)).all()
            }

    chart_period = request.args.get("chart_period", "6m")
    if chart_period not in ("6m", "1y", "custom"):
        chart_period = "6m"
    today_local = datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    if chart_period == "1y":
        chart_end = date(today_local.year, today_local.month, 1)
        chart_start = chart_end
        for _ in range(11):
            chart_start = date(chart_start.year - (chart_start.month == 1), 12 if chart_start.month == 1 else chart_start.month - 1, 1)
    elif chart_period == "custom":
        start_month, start_year, chart_start, _ = _parse_month_year(
            request.args.get("chart_start_month"), request.args.get("chart_start_year")
        )
        end_month, end_year, _, chart_end_exclusive = _parse_month_year(
            request.args.get("chart_end_month"), request.args.get("chart_end_year")
        )
        chart_end = date(end_year, end_month, 1)
        if chart_start > chart_end or (chart_end.year - chart_start.year) * 12 + chart_end.month - chart_start.month > 59:
            chart_period = "6m"
            chart_end = date(today_local.year, today_local.month, 1)
            chart_start = date(chart_end.year, chart_end.month, 1)
            for _ in range(5):
                chart_start = date(chart_start.year - (chart_start.month == 1), 12 if chart_start.month == 1 else chart_start.month - 1, 1)
    else:
        chart_end = date(today_local.year, today_local.month, 1)
        chart_start = chart_end
        for _ in range(5):
            chart_start = date(chart_start.year - (chart_start.month == 1), 12 if chart_start.month == 1 else chart_start.month - 1, 1)

    chart_data = build_monthly_chart_data(
        seller_id=None if has_permission("finance.view_all") else current_user.id,
        start_period=chart_start,
        end_period=chart_end,
    )
    commission_summary_rows = sorted(
        filtered_sales,
        key=lambda sale: ((sale.seller.display_name if sale.seller else "").lower(), sale.id),
    )
    commission_page = max(request.args.get("commission_page", 1, type=int) or 1, 1)
    commission_per_page = 10
    commission_count = len(commission_summary_rows)
    commission_pages = max((commission_count + commission_per_page - 1) // commission_per_page, 1)
    commission_page = min(commission_page, commission_pages)
    commission_summary_rows = commission_summary_rows[
        (commission_page - 1) * commission_per_page:commission_page * commission_per_page
    ]
    return render_template(
        "finance.html",
        sales=recent_sales, sales_page=sales_page, sales_pages=sales_pages,
        sales_count=sales_count, total_sold=total_sold,
        sales_total_month=sales_total_month, received_month=received_month,
        total_paid=total_paid, total_refunded=total_refunded,
        total_receivable=total_receivable, top_services=top_services, all_services=all_services,
        chart_data=chart_data, chart_period=chart_period,
        chart_start_month=chart_start.month, chart_start_year=chart_start.year,
        chart_end_month=chart_end.month, chart_end_year=chart_end.year,
        commission_summary_rows=commission_summary_rows,
        sale_financials=financial_by_sale,
        cycle_start=cycle_start, cycle_end=cycle_end,
        period_mode=period_mode, selected_month=selected_month, selected_year=selected_year,
        selected_seller_id=selected_seller_id,
        commission_branch_id=commission_branch_id,
        commission_branch_options=commission_branch_options,
        commission_page=commission_page, commission_pages=commission_pages,
        commission_count=commission_count,
        seller_options=seller_options, commission_employees=commission_employees,
        commission_history=commission_history, history_month=history_month,
        history_year=history_year, history_page=history_page, history_pages=history_pages,
        history_count=history_count, history_type=history_type,
        history_branch_id=history_branch_id, history_branch_options=history_branch_options,
        commission_history_rows=commission_history_rows,
        etr_notifications=etr_notifications,
        etr_notification_sales=etr_notification_sales,
        commission_acquired=commission_acquired,
        commission_paid=commission_paid,
        commission_pending=commission_pending,
        employee_count=employee_count,
        finance_data_version=_finance_data_version(),
    )


@bp.route("/comissoes/baixar", methods=["POST"])
@permission_required("commissions.settle")
def mark_commissions_paid():
    employee_id = request.form.get("employee_id", type=int)
    if not employee_id:
        flash("Selecione um funcionário para quitar as comissões.", "warning")
        return redirect(url_for("finance.index"))

    orders = branch_origin_scope_query(Sale.query.filter(
        Sale.seller_id == employee_id,
        Sale.status.in_(("sold", "cancelled")),
        Sale.commission_paid.is_(False),
        Sale.commission_amount > 0,
    )).order_by(Sale.id).with_for_update().all()
    if not orders:
        flash("Este funcionário não possui comissões pendentes para quitar.", "warning")
        return redirect(url_for("finance.index"))

    order_ids = [order.id for order in orders]
    if CommissionPaymentItem.query.filter(
        CommissionPaymentItem.sale_id.in_(order_ids)
    ).first():
        flash("Foi encontrada uma comissão com quitação já registrada. Revise o histórico antes de continuar.", "danger")
        return redirect(url_for("finance.index"))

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
    flash(
        f"Quitação integral registrada para {orders[0].seller.display_name}. "
        f"{len(orders)} comissão(ões), total de R$ {total:.2f}.",
        "success",
    )
    return redirect(url_for("finance.index"))


@bp.route("/comissoes/etr/<int:sale_id>/baixar", methods=["POST"])
@permission_required("commissions.settle")
def mark_etr_commission_paid(sale_id):
    """Quita somente a comissão ETR do pedido selecionado."""
    order = branch_origin_scope_query(Sale.query.filter(
        Sale.id == sale_id,
    )).with_for_update().first()
    if not order:
        flash("Pedido não encontrado. Nenhuma quitação foi registrada.", "warning")
        return redirect(url_for("finance.index"))

    eligible = (
        order.customer_type == "ETR"
        and order.status in ("sold", "cancelled")
        and order.payment_confirmed
        and not order.commission_paid
        and money(order.commission_amount) > 0
    )
    if not eligible:
        # Uma chamada antiga nunca deve criar pagamento para pedido que deixou de ser ETR elegível.
        OperationalNotification.query.filter(
            OperationalNotification.sale_id == order.id,
            OperationalNotification.kind == "etr_commission_pending",
            OperationalNotification.resolved_at.is_(None),
        ).update({"resolved_at": datetime.utcnow()}, synchronize_session=False)
        db.session.commit()
        flash(
            f"O pedido #{order.id} não possui mais uma comissão ETR elegível para quitação. "
            "Nenhum pagamento ou histórico foi alterado.",
            "warning",
        )
        return redirect(url_for("finance.index"))

    if CommissionPaymentItem.query.filter_by(sale_id=order.id).first():
        OperationalNotification.query.filter(
            OperationalNotification.sale_id == order.id,
            OperationalNotification.kind == "etr_commission_pending",
            OperationalNotification.resolved_at.is_(None),
        ).update({"resolved_at": datetime.utcnow()}, synchronize_session=False)
        db.session.commit()
        flash(
            "Este pedido já possui registro de quitação no histórico. "
            "O lembrete foi encerrado e nenhum novo pagamento foi criado.",
            "warning",
        )
        return redirect(url_for("finance.index"))

    amount = money(order.commission_amount)
    timestamp = datetime.utcnow()
    payment = CommissionPayment(
        employee_id=order.seller_id,
        paid_by_id=current_user.id,
        amount=amount,
        paid_at=timestamp,
    )
    db.session.add(payment)
    db.session.flush()
    db.session.add(CommissionPaymentItem(
        payment_id=payment.id,
        sale_id=order.id,
        amount=amount,
        branch_id=order.origin_branch_id,
    ))
    order.commission_paid = True
    order.commission_paid_at = timestamp
    OperationalNotification.query.filter(
        OperationalNotification.sale_id == order.id,
        OperationalNotification.kind == "etr_commission_pending",
        OperationalNotification.resolved_at.is_(None),
    ).update({"resolved_at": timestamp}, synchronize_session=False)

    db.session.commit()
    flash(
        f"Comissão ETR do pedido #{order.id} quitada individualmente: R$ {amount:.2f}.",
        "success",
    )
    return redirect(url_for("finance.index"))
