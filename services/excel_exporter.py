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


def export_sales_xlsx(sales, filters=None):
    """Gera resumo e detalhamento dos pedidos filtrados em um único arquivo."""
    sales = list(sales)
    filters = filters or {}
    workbook = Workbook()

    summary = workbook.active
    summary.title = "Resumo"
    summary.append(["RELATÓRIO DE VENDAS", ""])
    summary.append(["Filtro", "Aplicado"])
    for label, key in (
        ("Data inicial", "start_date"),
        ("Data final", "end_date"),
        ("Filial", "branch"),
        ("Responsável", "seller"),
        ("Situação", "status"),
    ):
        summary.append([label, filters.get(key, "Não informado")])

    total_orders = len(sales)
    total_order_value = sum(
        (Decimal(str(sale.total or 0)) for sale in sales),
        Decimal("0.00"),
    )
    confirmed_sales_value = sum(
        (
            Decimal(str(sale.total or 0))
            for sale in sales
            if sale.status == "sold"
        ),
        Decimal("0.00"),
    )
    summary.append(["", ""])
    summary.append(["Indicador", "Resultado"])
    summary.append(["Pedidos no relatório", total_orders])
    summary.append(["Valor total dos pedidos", float(total_order_value)])
    summary.append(["Valor das vendas confirmadas", float(confirmed_sales_value)])
    summary.append(["Pedidos criados", sum(1 for sale in sales if sale.status == "open")])
    summary.append(["Pedidos vendidos", sum(1 for sale in sales if sale.status == "sold")])
    summary.append(["Pedidos cancelados", sum(1 for sale in sales if sale.status == "cancelled")])
    for cell in summary[1] + summary[2] + summary[9]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="25282D")
        cell.alignment = Alignment(horizontal="center")
    summary.column_dimensions["A"].width = 34
    summary.column_dimensions["B"].width = 38
    for row in (11, 12):
        summary.cell(row=row, column=2).number_format = '"R$" #,##0.00'

    sheet = workbook.create_sheet("Vendas")
    headers = [
        "Pedido", "Situação", "Motivo do cancelamento", "Data do pedido",
        "Filial de origem", "Filial responsável atual", "Cliente", "Categoria",
        "CPF/CNPJ", "Telefone", "Veículo", "Cor", "Placa", "Chassi", "Serviços",
        "Subtotal", "Cortesias", "Descontos comerciais", "Descontos totais", "Total",
        "Recebido bruto", "Estornado", "Recebido líquido", "Saldo pendente",
        "Pagamento", "Forma", "Parcelas crédito", "Entrega prevista", "Entregue",
        "Vendedor original", "Responsável atual", "Comissão (%)", "Comissão (R$)",
        "Comissão paga",
    ]
    sheet.append(headers)
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="25282D")
        cell.alignment = Alignment(horizontal="center")

    for sale in sales:
        services = "; ".join(
            f"{item.service_name} x{item.quantity}"
            + (" — CORTESIA" if getattr(item, "is_courtesy", False) else "")
            for item in sale.items
        )
        courtesy_total = sum(
            (
                Decimal(str(item.discount_amount or 0))
                for item in sale.items
                if getattr(item, "is_courtesy", False)
            ),
            Decimal("0.00"),
        )
        commercial_discounts = max(
            Decimal(str(sale.item_discount_total or 0)) - courtesy_total,
            Decimal("0.00"),
        ) + Decimal(str(sale.global_discount or 0))
        discounts = courtesy_total + commercial_discounts
        active_payments = [
            payment for payment in sale.payments
            if getattr(payment, "status", "active") != "cancelled"
        ]
        gross_received = sum(
            (Decimal(str(payment.amount or 0)) for payment in active_payments),
            Decimal("0.00"),
        )
        refunded = sum(
            (Decimal(str(refund.amount or 0)) for refund in sale.refunds),
            Decimal("0.00"),
        )
        net_received = max(gross_received - refunded, Decimal("0.00"))
        balance = (
            Decimal("0.00")
            if sale.status == "cancelled"
            else max(Decimal(str(sale.total or 0)) - net_received, Decimal("0.00"))
        )
        if sale.status == "cancelled":
            payment_status = "Cancelado"
        elif balance == 0 and Decimal(str(sale.total or 0)) > 0:
            payment_status = "Quitado"
        elif net_received > 0:
            payment_status = "Parcial"
        else:
            payment_status = "Pendente"

        methods = sorted({
            PAYMENT_LABELS.get(payment.method, "")
            for payment in active_payments
            if payment.method
        })
        payment_method = PAYMENT_LABELS.get(sale.payment_method) or (
            ", ".join(methods) if methods else ("Registro anterior" if active_payments else "")
        )
        current_branch = sale.responsible_branch or sale.origin_branch
        current_responsible = sale.responsible or sale.seller
        sale_status = (
            "Cancelado" if sale.status == "cancelled"
            else "Pedido criado" if sale.status == "open"
            else "Finalizado" if sale.delivered and sale.payment_confirmed
            else "Aberto"
        )

        sheet.append([
            sale.id,
            sale_status,
            sale.cancel_reason or "",
            sale.purchase_date.strftime("%d/%m/%Y") if sale.purchase_date else "",
            sale.origin_branch.name if sale.origin_branch else "",
            current_branch.name if current_branch else "",
            sale.customer.full_name if sale.customer else "",
            f"{sale.customer_type} — {CATEGORY_LABELS.get(sale.customer_type, 'Categoria antiga')}",
            sale.customer.document or "" if sale.customer else "",
            sale.customer.phone or "" if sale.customer else "",
            sale.vehicle.model if sale.vehicle else "",
            sale.vehicle.color or "" if sale.vehicle else "",
            sale.vehicle.plate or "" if sale.vehicle else "",
            sale.vehicle.chassis or "" if sale.vehicle else "",
            services,
            float(sale.subtotal or 0),
            float(courtesy_total),
            float(commercial_discounts),
            float(discounts),
            float(sale.total or 0),
            float(gross_received),
            float(refunded),
            float(net_received),
            float(balance),
            payment_status,
            payment_method,
            sale.credit_installments or "",
            sale.delivery_date.strftime("%d/%m/%Y") if sale.delivery_date else "",
            "Sim" if sale.delivered else "Não",
            sale.seller.display_name if sale.seller else "",
            current_responsible.display_name if current_responsible else "",
            float(sale.commission_rate or 0),
            float(sale.commission_amount or 0),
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
        "Subtotal", "Cortesias", "Descontos comerciais", "Descontos totais",
        "Total", "Recebido bruto", "Estornado", "Recebido líquido",
        "Saldo pendente", "Comissão (R$)",
    }
    for row in sheet.iter_rows(min_row=2):
        for header in currency_headers:
            column = headers.index(header) + 1
            row[column - 1].number_format = '"R$" #,##0.00'
    for row in summary.iter_rows(min_row=1):
        if row[0].value in ("Valor total dos pedidos", "Valor das vendas confirmadas"):
            row[1].number_format = '"R$" #,##0.00'

    output = __import__("io").BytesIO()
    workbook.save(output)
    output.seek(0)
    return output

def export_goals_xlsx(progress_rows, cycle_start, cycle_end):
    """Gera relatório consolidado das metas no ciclo mensal informado."""
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Metas"
    headers = [
        "Vendedor", "Início do ciclo", "Fim do ciclo", "Origem da meta",
        "Serviços pagos", "1ª meta", "2ª meta", "3ª meta",
        "Nível alcançado", "Progresso da 3ª meta", "Falta para próxima meta",
    ]
    sheet.append(headers)
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="25282D")
        cell.alignment = Alignment(horizontal="center")

    for item in progress_rows:
        record = item["record"]
        target = Decimal(str(record.goal_3 or 0))
        total = Decimal(str(item["total"] or 0))
        percentage = float((total / target * 100) if target > 0 else 0)
        level = int(item.get("achieved_level", 0) or 0)
        sheet.append([
            item["user"].display_name,
            cycle_start.strftime("%d/%m/%Y"),
            cycle_end.strftime("%d/%m/%Y"),
            "Individual" if record.goal_source == "individual" else "Universal",
            float(total),
            float(record.goal_1),
            float(record.goal_2),
            float(record.goal_3),
            ("Nenhuma", "Primeira", "Segunda", "Terceira")[max(0, min(level, 3))],
            percentage / 100,
            float(item.get("remaining", 0) or 0),
        ])

    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    for col in sheet.columns:
        max_length = max(len(str(cell.value or "")) for cell in col)
        sheet.column_dimensions[get_column_letter(col[0].column)].width = min(
            max(max_length + 2, 12), 34
        )
    for row in sheet.iter_rows(min_row=2):
        for column in (5, 6, 7, 8, 11):
            row[column - 1].number_format = '"R$" #,##0.00'
        row[9].number_format = "0.0%"

    output = __import__("io").BytesIO()
    workbook.save(output)
    output.seek(0)
    return output

