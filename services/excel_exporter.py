"""Exportação de vendas e movimentações financeiras para Excel (.xlsx)."""
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter

PAYMENT_LABELS = {
    "cash": "Dinheiro/à vista",
    "pix": "Pix",
    "credit": "Crédito",
    "debit": "Débito",
}
CATEGORY_LABELS = {
    "ETU": "Estética de Usados",
    "ETO": "Estética da Oficina",
    "ETN": "Estética de Novos",
    "ETR": "Estética da Rua",
}


def export_sales_xlsx(sales):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Vendas"
    headers = [
        "Pedido", "Situação", "Motivo do cancelamento", "Data do pedido",
        "Cliente", "Categoria", "CPF/CNPJ", "Telefone", "Veículo", "Cor",
        "Placa", "Chassi", "Serviços", "Subtotal", "Cortesias", "Descontos comerciais", "Descontos totais", "Total",
        "Recebido bruto", "Estornado", "Recebido líquido", "A receber",
        "Pagamento", "Forma", "Parcelas crédito", "Entrega prevista",
        "Entregue", "Vendedor", "Comissão (%)", "Comissão (R$)", "Comissão paga",
    ]
    sheet.append(headers)
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="25282D")
        cell.alignment = Alignment(horizontal="center")

    for sale in sales:
        services = "; ".join(
            f"{item.service_name} x{item.quantity}" + (" — CORTESIA" if getattr(item, "is_courtesy", False) else "")
            for item in sale.items
        )
        courtesy_total = sum((Decimal(str(item.discount_amount or 0)) for item in sale.items if getattr(item, "is_courtesy", False)), Decimal("0.00"))
        commercial_discounts = max(Decimal(str(sale.item_discount_total or 0)) - courtesy_total, Decimal("0.00")) + Decimal(str(sale.global_discount or 0))
        discounts = courtesy_total + commercial_discounts
        gross_received = sum(
            (Decimal(str(payment.amount or 0)) for payment in sale.payments),
            Decimal("0.00"),
        )
        refunded = sum(
            (Decimal(str(refund.amount or 0)) for refund in sale.refunds),
            Decimal("0.00"),
        )
        net_received = max(gross_received - refunded, Decimal("0.00"))
        balance = max(Decimal(str(sale.total or 0)) - net_received, Decimal("0.00"))

        sheet.append([
            sale.id,
            {"open": "Em aberto", "sold": "Vendido", "cancelled": "Cancelado"}.get(
                getattr(sale, "status", "sold"), "Vendido"
            ),
            sale.cancel_reason or "",
            sale.purchase_date.strftime("%d/%m/%Y"),
            sale.customer.full_name,
            f"{sale.customer_type} — {CATEGORY_LABELS.get(sale.customer_type, 'Categoria antiga')}",
            sale.customer.document or "",
            sale.customer.phone,
            sale.vehicle.model,
            sale.vehicle.color,
            sale.vehicle.plate or "",
            sale.vehicle.chassis or "",
            services,
            float(sale.subtotal),
            float(courtesy_total),
            float(commercial_discounts),
            float(discounts),
            float(sale.total),
            float(gross_received),
            float(refunded),
            float(net_received),
            float(balance),
            "Quitado" if balance == 0 and sale.total > 0 else (
                "Parcial" if net_received > 0 else "Pendente"
            ),
            PAYMENT_LABELS.get(sale.payment_method, "Registro anterior" if sale.payments else ""),
            sale.credit_installments or "",
            sale.delivery_date.strftime("%d/%m/%Y") if sale.delivery_date else "",
            "Sim" if sale.delivered else "Não",
            sale.seller.username,
            float(sale.commission_rate),
            float(sale.commission_amount),
            "Sim" if sale.commission_paid else "Não",
        ])

    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    for col in sheet.columns:
        max_length = max(len(str(cell.value or "")) for cell in col)
        sheet.column_dimensions[get_column_letter(col[0].column)].width = min(
            max(max_length + 2, 12), 38
        )
    currency_headers = {
        "Subtotal", "Cortesias", "Descontos comerciais", "Descontos totais", "Total", "Recebido bruto", "Estornado",
        "Recebido líquido", "A receber", "Comissão (R$)",
    }
    for row in sheet.iter_rows(min_row=2):
        for header in currency_headers:
            column = headers.index(header) + 1
            row[column - 1].number_format = '"R$" #,##0.00'

    output = __import__("io").BytesIO()
    workbook.save(output)
    output.seek(0)
    return output
