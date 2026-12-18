"""Cálculos financeiros compartilhados pelas telas e rotas."""
from datetime import date, datetime
from decimal import Decimal

from models import Sale, SalePayment, SaleRefund
from utils import money

MONTH_LABELS = ("jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez")


def sale_amounts(sale):
    """Retorna o financeiro do ciclo atual e totais históricos para relatórios."""
    cycle = getattr(sale, "payment_cycle", 1) or 1
    current_payments = [
        payment for payment in sale.payments
        if (getattr(payment, "payment_cycle", 1) or 1) == cycle
    ]
    current_refunds = [
        refund for refund in sale.refunds
        if (getattr(refund, "payment_cycle", 1) or 1) == cycle
    ]
    gross_paid = sum((money(payment.amount) for payment in current_payments), Decimal("0.00"))
    refunded = sum((money(refund.amount) for refund in current_refunds), Decimal("0.00"))
    net_received = max(money(gross_paid - refunded), Decimal("0.00"))
    balance = max(money(sale.total) - net_received, Decimal("0.00"))

    lifetime_gross = sum((money(payment.amount) for payment in sale.payments), Decimal("0.00"))
    lifetime_refunded = sum((money(refund.amount) for refund in sale.refunds), Decimal("0.00"))
    lifetime_net = max(money(lifetime_gross - lifetime_refunded), Decimal("0.00"))
    return {
        "gross_paid": money(gross_paid),
        "refunded": money(refunded),
        "net_received": money(net_received),
        "balance": money(balance),
        "lifetime_gross_paid": money(lifetime_gross),
        "lifetime_refunded": money(lifetime_refunded),
        "lifetime_net_received": money(lifetime_net),
    }


def refresh_sale_financial_state(sale):
    """Atualiza os campos-resumo usando somente os lançamentos do ciclo atual."""
    amounts = sale_amounts(sale)
    total = money(sale.total)
    sale.payment_status = "paid" if total > 0 and amounts["balance"] == 0 else "pending"
    if amounts["balance"] > 0:
        sale.payment_confirmed = False

    cycle = getattr(sale, "payment_cycle", 1) or 1
    current_payments = [
        payment for payment in sale.payments
        if (getattr(payment, "payment_cycle", 1) or 1) == cycle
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

    # A comissão é adquirida após o recebimento integral e confirmado no ciclo atual.
    # Depois disso, estornos posteriores não apagam o direito já adquirido pelo vendedor.
    if not sale.commission_paid and sale.payment_confirmed:
        sale.commission_amount = (
            money(total * money(sale.commission_rate) / Decimal("100"))
            if amounts["net_received"] >= total and total > 0
            else Decimal("0.00")
        )
    return amounts



def start_new_payment_cycle(sale):
    """Abre um novo ciclo de pagamento sem alterar lançamentos anteriores."""
    sale.payment_cycle = (getattr(sale, "payment_cycle", 1) or 1) + 1
    sale.payment_confirmed = False
    sale.payment_status = "pending"
    sale.payment_method = None
    sale.credit_installments = None
    sale.paid_at = None
    sale.commission_amount = Decimal("0.00")


def build_monthly_chart_data(seller_id=None, month_count=6):
    """Séries mensais de vendas confirmadas, recebimentos e estornos."""
    today = date.today()
    months = []
    year, month = today.year, today.month
    for _ in range(month_count):
        months.append((year, month))
        month -= 1
        if month == 0:
            month, year = 12, year - 1
    months.reverse()
    first_year, first_month = months[0]
    start_date = date(first_year, first_month, 1)
    start_datetime = datetime.combine(start_date, datetime.min.time())

    sales_query = Sale.query.filter(Sale.status == "sold")
    payments_query = SalePayment.query.join(Sale).filter(SalePayment.paid_at >= start_datetime)
    refunds_query = SaleRefund.query.join(Sale).filter(SaleRefund.refunded_at >= start_datetime)
    if seller_id is not None:
        sales_query = sales_query.filter(Sale.seller_id == seller_id)
        payments_query = payments_query.filter(Sale.seller_id == seller_id)
        refunds_query = refunds_query.filter(Sale.seller_id == seller_id)

    sales_by_month = {}
    for sale in sales_query.all():
        sold_date = sale.sold_at.date() if sale.sold_at else sale.purchase_date
        if sold_date < start_date:
            continue
        key = (sold_date.year, sold_date.month)
        sales_by_month[key] = sales_by_month.get(key, Decimal("0.00")) + money(sale.total)

    received_by_month = {}
    for payment in payments_query.all():
        key = (payment.paid_at.year, payment.paid_at.month)
        received_by_month[key] = received_by_month.get(key, Decimal("0.00")) + money(payment.amount)

    refunds_by_month = {}
    for refund in refunds_query.all():
        key = (refund.refunded_at.year, refund.refunded_at.month)
        refunds_by_month[key] = refunds_by_month.get(key, Decimal("0.00")) + money(refund.amount)

    rows = []
    for year, month in months:
        key = (year, month)
        rows.append({
            "label": f"{MONTH_LABELS[month - 1]}/{str(year)[-2:]}",
            "sales": money(sales_by_month.get(key, 0)),
            "received": money(received_by_month.get(key, 0)),
            "refunds": money(refunds_by_month.get(key, 0)),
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
