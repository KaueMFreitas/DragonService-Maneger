"""Cálculos financeiros compartilhados pelas telas e rotas."""
from datetime import date, datetime, timezone
from decimal import Decimal

from models import Sale, SalePayment, SaleRefund
from utils import money

MONTH_LABELS = ("jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez")
LOCAL_TIMEZONE = "America/Sao_Paulo"


def _local_month_key(value):
    """Retorna ano/mês no horário de São Paulo para uma data armazenada em UTC."""
    if not value:
        return None
    from zoneinfo import ZoneInfo
    local_zone = ZoneInfo(LOCAL_TIMEZONE)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return (value.astimezone(local_zone).year, value.astimezone(local_zone).month)


def _current_month_key():
    from zoneinfo import ZoneInfo
    now = datetime.now(ZoneInfo(LOCAL_TIMEZONE))
    return (now.year, now.month)


def sale_responsible_branch_id(sale):
    """Filial que responde atualmente pelo saldo; origem é apenas fallback legado."""
    return getattr(sale, "responsible_branch_id", None) or getattr(sale, "origin_branch_id", None)


def sale_amounts(sale):
    """Calcula saldo e crédito usando o mês-calendário das movimentações.

    O campo payment_cycle legado continua armazenado para compatibilidade e
    auditoria, mas não define mais o período financeiro. Cada pagamento e
    estorno pertence ao mês em que foi registrado, sem apagar o histórico.
    """
    current_month = _current_month_key()

    def movement_month(movement, primary_date):
        value = getattr(movement, primary_date, None) or getattr(movement, "created_at", None)
        return _local_month_key(value)

    active_payments = [
        payment for payment in sale.payments
        if getattr(payment, "status", "active") != "cancelled"
    ]
    current_payments = [
        payment for payment in active_payments
        if movement_month(payment, "paid_at") == current_month
    ]
    current_refunds = [
        refund for refund in sale.refunds
        if movement_month(refund, "refunded_at") == current_month
    ]
    prior_payments = [
        payment for payment in active_payments
        if movement_month(payment, "paid_at") and movement_month(payment, "paid_at") < current_month
    ]
    prior_refunds = [
        refund for refund in sale.refunds
        if movement_month(refund, "refunded_at") and movement_month(refund, "refunded_at") < current_month
    ]

    gross_paid = sum((money(payment.amount) for payment in current_payments), Decimal("0.00"))
    refunded = sum((money(refund.amount) for refund in current_refunds), Decimal("0.00"))
    current_net_signed = money(gross_paid - refunded)
    net_received = max(current_net_signed, Decimal("0.00"))

    prior_gross = sum((money(payment.amount) for payment in prior_payments), Decimal("0.00"))
    prior_refunded = sum((money(refund.amount) for refund in prior_refunds), Decimal("0.00"))
    prior_net_signed = money(prior_gross - prior_refunded)

    lifetime_gross = sum((money(payment.amount) for payment in active_payments), Decimal("0.00"))
    lifetime_refunded = sum((money(refund.amount) for refund in sale.refunds), Decimal("0.00"))
    lifetime_net = max(money(lifetime_gross - lifetime_refunded), Decimal("0.00"))
    total = money(sale.total)
    balance = max(money(total - lifetime_net), Decimal("0.00"))
    credit_applied = min(
        max(money(prior_net_signed + min(current_net_signed, Decimal("0.00"))), Decimal("0.00")),
        total,
    )
    credit_remaining = max(money(lifetime_net - total), Decimal("0.00"))

    return {
        "gross_paid": money(gross_paid),
        "refunded": money(refunded),
        "net_received": money(net_received),
        "balance": money(balance),
        "prior_net_received": max(money(prior_net_signed), Decimal("0.00")),
        "credit_applied": money(credit_applied),
        "credit_remaining": money(credit_remaining),
        "lifetime_gross_paid": money(lifetime_gross),
        "lifetime_refunded": money(lifetime_refunded),
        "lifetime_net_received": money(lifetime_net),
    }


def refresh_sale_financial_state(sale):
    """Atualiza os campos-resumo com crédito histórico e movimentações do mês."""
    amounts = sale_amounts(sale)
    total = money(sale.total)
    sale.payment_status = "paid" if total > 0 and amounts["balance"] == 0 else "pending"

    if amounts["balance"] > 0:
        sale.payment_confirmed = False
    elif total > 0 and amounts["lifetime_net_received"] >= total:
        # Se o crédito líquido acumulado cobre o valor atual, não há nova
        # cobrança; a quitação pode ser confirmada sem criar recebimento fictício.
        sale.payment_confirmed = True

    if sale.payment_confirmed and sale.paid_confirmed_at is None:
        sale.paid_confirmed_at = datetime.utcnow()
    elif not sale.payment_confirmed:
        sale.paid_confirmed_at = None

    current_month = _current_month_key()
    current_payments = [
        payment for payment in sale.payments
        if getattr(payment, "status", "active") != "cancelled"
        and _local_month_key(payment.paid_at or payment.created_at) == current_month
    ]
    if current_payments:
        latest_payment = max(
            current_payments,
            key=lambda payment: payment.paid_at or payment.created_at or datetime.min,
        )
        sale.payment_method = latest_payment.method
        sale.credit_installments = latest_payment.credit_installments
        if sale.payment_status == "paid":
            sale.paid_at = latest_payment.paid_at
    else:
        sale.payment_method = None
        sale.credit_installments = None
        sale.paid_at = None

    if not sale.commission_paid and sale.commission_finalized_at is None:
        # A comissão só é adquirida quando pagamento e entrega estão confirmados.
        # O resultado é congelado mesmo se o responsável for Admin/Gerência.
        if (
            sale.status == "sold"
            and sale.delivered
            and sale.payment_confirmed
            and total > 0
            and amounts["lifetime_net_received"] >= total
        ):
            from services.authorization import role_slug
            responsible = sale.responsible or sale.seller
            sale.commission_user_id = (
                responsible.id
                if responsible and role_slug(responsible) == "vendedor"
                else None
            )
            sale.commission_finalized_at = datetime.utcnow()
            if sale.commission_user_id:
                sale.commission_amount = money(
                    total * money(sale.commission_rate) / Decimal("100")
                )
                if money(sale.commission_amount) > 0:
                    sale.commission_earned_at = sale.commission_finalized_at
            else:
                sale.commission_amount = Decimal("0.00")
    return amounts


def start_new_payment_cycle(sale):
    """Registra nova reabertura mantendo o histórico financeiro intacto.

    O contador antigo é mantido apenas para compatibilidade com bancos já
    existentes; a competência financeira passa a ser o mês das movimentações.
    """
    sale.payment_cycle = (getattr(sale, "payment_cycle", 1) or 1) + 1
    sale.payment_confirmed = False
    sale.paid_confirmed_at = None
    sale.payment_status = "pending"
    sale.payment_method = None
    sale.credit_installments = None
    sale.paid_at = None
    sale.commission_amount = Decimal("0.00")
    if not sale.commission_paid:
        # A comissão do ciclo anterior permanece na auditoria; o novo ciclo
        # poderá adquirir outra comissão somente após pagamento + entrega.
        sale.commission_user_id = None
        sale.commission_finalized_at = None
        sale.commission_earned_at = None


def build_monthly_chart_data(seller_id=None, month_count=6, start_period=None, end_period=None, branch_id=None, start_date=None, end_date=None):
    """Séries mensais e movimentações detalhadas para o gráfico financeiro."""
    today = date.today()
    if start_period and end_period and start_period <= end_period:
        months = []
        year, month = start_period.year, start_period.month
        while (year, month) <= (end_period.year, end_period.month):
            months.append((year, month))
            month += 1
            if month == 13:
                month, year = 1, year + 1
    else:
        months = []
        year, month = today.year, today.month
        for _ in range(max(1, min(month_count, 24))):
            months.append((year, month))
            month -= 1
            if month == 0:
                month, year = 12, year - 1
        months.reverse()

    first_year, first_month = months[0]
    last_year, last_month = months[-1]
    chart_start_date = date(first_year, first_month, 1)
    chart_end_date = date(last_year + (last_month == 12), 1 if last_month == 12 else last_month + 1, 1)
    exact_start_date = start_date or chart_start_date
    exact_end_date = end_date or chart_end_date
    from zoneinfo import ZoneInfo
    local_zone = ZoneInfo(LOCAL_TIMEZONE)
    start_datetime = datetime.combine(exact_start_date, datetime.min.time()).replace(
        tzinfo=local_zone
    ).astimezone(timezone.utc).replace(tzinfo=None)
    end_datetime = datetime.combine(exact_end_date, datetime.min.time()).replace(
        tzinfo=local_zone
    ).astimezone(timezone.utc).replace(tzinfo=None)

    from services.authorization import branch_origin_scope_query, branch_movement_scope_query
    sales_query = branch_origin_scope_query(Sale.query.filter(Sale.status == "sold"))
    if branch_id:
        sales_query = sales_query.filter(Sale.origin_branch_id == branch_id)
    payments_query = branch_movement_scope_query(SalePayment.query.join(Sale).filter(
        SalePayment.status != "cancelled",
        SalePayment.paid_at >= start_datetime, SalePayment.paid_at < end_datetime
    ), SalePayment)
    refunds_query = branch_movement_scope_query(SaleRefund.query.join(Sale).filter(
        SaleRefund.refunded_at >= start_datetime, SaleRefund.refunded_at < end_datetime
    ), SaleRefund)
    if branch_id:
        payments_query = payments_query.filter(SalePayment.branch_id == branch_id)
        refunds_query = refunds_query.filter(SaleRefund.branch_id == branch_id)
    if seller_id is not None:
        sales_query = sales_query.filter(Sale.seller_id == seller_id)
        payments_query = payments_query.filter(Sale.seller_id == seller_id)
        refunds_query = refunds_query.filter(Sale.seller_id == seller_id)

    sales_by_month, received_by_month, refunds_by_month = {}, {}, {}
    sales_details, received_details, refunds_details = {}, {}, {}
    for sale in sales_query.all():
        sold_date = sale.sold_at
        if sold_date:
            if sold_date.tzinfo is None:
                sold_date = sold_date.replace(tzinfo=timezone.utc)
            sold_date = sold_date.astimezone(local_zone).date()
        else:
            sold_date = sale.purchase_date
        if not (exact_start_date <= sold_date < exact_end_date):
            continue
        key = (sold_date.year, sold_date.month)
        sales_by_month[key] = sales_by_month.get(key, Decimal("0.00")) + money(sale.total)
        sales_details.setdefault(key, []).append({
            "sale_id": sale.id, "customer": sale.customer.full_name,
            "vehicle": sale.vehicle.model, "seller": sale.seller.display_name if sale.seller else "—",
            "amount": money(sale.total), "date": sold_date,
        })

    for payment in payments_query.all():
        key = _local_month_key(payment.paid_at)
        received_by_month[key] = received_by_month.get(key, Decimal("0.00")) + money(payment.amount)
        received_details.setdefault(key, []).append({
            "sale_id": payment.sale_id, "customer": payment.sale.customer.full_name,
            "amount": money(payment.amount), "date": payment.paid_at,
            "method": payment.method or "Não informado",
            "notes": payment.notes or "",
        })

    for refund in refunds_query.all():
        key = _local_month_key(refund.refunded_at)
        refunds_by_month[key] = refunds_by_month.get(key, Decimal("0.00")) + money(refund.amount)
        refunds_details.setdefault(key, []).append({
            "sale_id": refund.sale_id, "customer": refund.sale.customer.full_name,
            "amount": money(refund.amount), "date": refund.refunded_at,
            "reason": refund.reason,
        })

    rows = []
    for year, month in months:
        key = (year, month)
        rows.append({
            "label": f"{MONTH_LABELS[month - 1]}/{str(year)[-2:]}",
            "year": year, "month": month,
            "sales": money(sales_by_month.get(key, 0)),
            "received": money(received_by_month.get(key, 0)),
            "refunds": money(refunds_by_month.get(key, 0)),
            "sales_details": sales_details.get(key, []),
            "received_details": received_details.get(key, []),
            "refunds_details": refunds_details.get(key, []),
        })

    maximum = max(
        (max(row["sales"], row["received"], row["refunds"]) for row in rows),
        default=Decimal("0.00"),
    )
    maximum = max(maximum, Decimal("1.00"))
    for row in rows:
        row["sales_percent"] = int(row["sales"] / maximum * 100) if row["sales"] else 0
        row["received_percent"] = int(row["received"] / maximum * 100) if row["received"] else 0
        row["refunds_percent"] = int(row["refunds"] / maximum * 100) if row["refunds"] else 0
    return rows
