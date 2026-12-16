"""Exportação de vendas para Excel (.xlsx)."""
from io import BytesIO
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter

PAYMENT_LABELS = {"cash": "Dinheiro/à vista", "pix": "Pix", "credit": "Crédito", "debit": "Débito"}


def export_sales_xlsx(sales):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Vendas"
    headers = ["Pedido", "Situação", "Motivo do cancelamento", "Data do pedido", "Cliente", "CPF/CNPJ", "Telefone", "Veículo", "Cor", "Placa", "Chassi", "Serviços", "Subtotal", "Descontos", "Total", "Pagamento", "Forma", "Parcelas crédito", "Entrega prevista", "Entregue", "Vendedor", "Comissão (%)", "Comissão (R$)", "Comissão paga"]
    sheet.append(headers)
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="25282D")
        cell.alignment = Alignment(horizontal="center")
    for sale in sales:
        services = "; ".join(f"{item.service_name} x{item.quantity}" for item in sale.items)
        discounts = (sale.item_discount_total or 0) + (sale.global_discount or 0)
        sheet.append([
            sale.id, {"open": "Em aberto", "sold": "Vendido", "cancelled": "Cancelado"}.get(getattr(sale, "status", "sold"), "Vendido"),
            sale.cancel_reason or "", sale.purchase_date.strftime("%d/%m/%Y"), sale.customer.full_name,
            sale.customer.document or "", sale.customer.phone, sale.vehicle.model,
            sale.vehicle.color, sale.vehicle.plate or "", sale.vehicle.chassis or "", services,
            float(sale.subtotal), float(discounts), float(sale.total),
            "Pago" if sale.payment_status == "paid" else "Pendente",
            PAYMENT_LABELS.get(sale.payment_method, ""), sale.credit_installments or "",
            sale.delivery_date.strftime("%d/%m/%Y") if sale.delivery_date else "",
            "Sim" if sale.delivered else "Não", sale.seller.username,
            float(sale.commission_rate), float(sale.commission_amount),
            "Sim" if sale.commission_paid else "Não"
        ])
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    for col in sheet.columns:
        max_length = max(len(str(cell.value or "")) for cell in col)
        sheet.column_dimensions[get_column_letter(col[0].column)].width = min(max(max_length + 2, 12), 38)
    for row in sheet.iter_rows(min_row=2):
        for index in (13, 14, 15, 23):
            row[index - 1].number_format = '"R$" #,##0.00'
    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    return output
