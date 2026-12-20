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
    """Gera resumo e detalhamento das metas no ciclo mensal selecionado."""
    progress_rows = list(progress_rows)
    workbook = Workbook()
    summary = workbook.active
    summary.title = "Resumo"
    summary.append(["RELATÓRIO DE METAS", ""])
    summary.append(["Início do ciclo", cycle_start.strftime("%d/%m/%Y")])
    summary.append(["Fim do ciclo", cycle_end.strftime("%d/%m/%Y")])
    summary.append(["Vendedores no relatório", len(progress_rows)])
    total_services = sum((Decimal(str(item.get("total") or 0)) for item in progress_rows), Decimal("0.00"))
    summary.append(["Total de serviços pagos", float(total_services)])
    summary.append(["Metas de nível 1 atingidas", sum(1 for item in progress_rows if int(item.get("achieved_level", 0) or 0) >= 1)])
    summary.append(["Metas de nível 2 atingidas", sum(1 for item in progress_rows if int(item.get("achieved_level", 0) or 0) >= 2)])
    summary.append(["Metas de nível 3 atingidas", sum(1 for item in progress_rows if int(item.get("achieved_level", 0) or 0) >= 3)])
    for cell in summary[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="25282D")
    summary.column_dimensions["A"].width = 34
    summary.column_dimensions["B"].width = 24
    summary["B5"].number_format = '"R$" #,##0.00'

    sheet = workbook.create_sheet("Vendedores")
    headers = [
        "Vendedor", "Origem da meta", "Serviços pagos",
        "1ª meta", "2ª meta", "3ª meta", "Nível alcançado",
        "Progresso da 3ª meta", "Falta para próxima meta",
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
        percentage = (total / target) if target > 0 else Decimal("0")
        level = max(0, min(int(item.get("achieved_level", 0) or 0), 3))
        sheet.append([
            item["user"].display_name,
            "Individual" if record.goal_source == "individual" else "Universal",
            float(total), float(record.goal_1), float(record.goal_2), float(record.goal_3),
            ("Nenhuma", "Primeira", "Segunda", "Terceira")[level],
            float(percentage), float(item.get("remaining", 0) or 0),
        ])
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    for col in sheet.columns:
        max_length = max(len(str(cell.value or "")) for cell in col)
        sheet.column_dimensions[get_column_letter(col[0].column)].width = min(max(max_length + 2, 12), 34)
    for row in sheet.iter_rows(min_row=2):
        for column in (3, 4, 5, 6, 9):
            row[column - 1].number_format = '"R$" #,##0.00'
        row[7].number_format = "0.0%"
    output = __import__("io").BytesIO()
    workbook.save(output)
    output.seek(0)
    return output


def export_financial_xlsx(sales, payments, refunds, filters=None):
    """Gera resumo e abas detalhadas respeitando a atribuição financeira de cada evento."""
    from collections import defaultdict
    sales, payments, refunds = list(sales), list(payments), list(refunds)
    filters = filters or {}
    workbook = Workbook()
    summary = workbook.active
    summary.title = "Resumo"
    summary.append(["RELATÓRIO FINANCEIRO", ""])
    summary.append(["Filtro", "Aplicado"])
    for label, key in (("Data inicial", "start_date"), ("Data final", "end_date"), ("Filial", "branch"), ("Vendedor", "seller")):
        summary.append([label, filters.get(key, "Não informado")])
    gross_sales = sum((Decimal(str(sale.total or 0)) for sale in sales), Decimal("0.00"))
    gross_received = sum((Decimal(str(item.amount or 0)) for item in payments), Decimal("0.00"))
    refunded = sum((Decimal(str(item.amount or 0)) for item in refunds), Decimal("0.00"))
    summary.append(["", ""])
    summary.append(["Indicador", "Valor"])
    summary.append(["Faturamento bruto", float(gross_sales)])
    summary.append(["Recebimentos brutos", float(gross_received)])
    summary.append(["Estornos", float(refunded)])
    summary.append(["Total recebido líquido", float(gross_received - refunded)])
    summary.append(["Pedidos vendidos", len(sales)])
    summary.append(["Lançamentos de recebimento", len(payments)])
    summary.append(["Lançamentos de estorno", len(refunds)])
    for row_number in (1, 2, 8):
        for cell in summary[row_number]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="25282D")
    summary.column_dimensions["A"].width = 34
    summary.column_dimensions["B"].width = 38
    for row_number in range(9, 13):
        summary.cell(row=row_number, column=2).number_format = '"R$" #,##0.00'

    def style_sheet(sheet, headers):
        sheet.append(headers)
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="25282D")
            cell.alignment = Alignment(horizontal="center", vertical="center")
        sheet.freeze_panes = "A2"

    sales_sheet = workbook.create_sheet("Vendas")
    sales_headers = ["Pedido", "Data da venda", "Filial de origem", "Vendedor original", "Cliente", "Categoria", "Faturamento bruto"]
    style_sheet(sales_sheet, sales_headers)
    for sale in sales:
        sold_date = sale.sold_at.strftime("%d/%m/%Y %H:%M") if sale.sold_at else (sale.purchase_date.strftime("%d/%m/%Y") if sale.purchase_date else "")
        sales_sheet.append([sale.id, sold_date, sale.origin_branch.name if sale.origin_branch else "Não identificada", sale.seller.display_name if sale.seller else "Não identificado", sale.customer.full_name if sale.customer else "Não identificado", CATEGORY_LABELS.get(sale.customer_type, sale.customer_type or ""), float(sale.total or 0)])

    payment_sheet = workbook.create_sheet("Recebimentos")
    payment_headers = ["Recebimento", "Pedido", "Data do recebimento", "Filial que recebeu", "Vendedor original", "Cliente", "Forma", "Ciclo", "Valor recebido"]
    style_sheet(payment_sheet, payment_headers)
    for item in payments:
        sale = item.sale
        payment_sheet.append([item.id, sale.id if sale else "", item.paid_at.strftime("%d/%m/%Y %H:%M") if item.paid_at else "", item.branch.name if item.branch else "Filial não identificada", sale.seller.display_name if sale and sale.seller else "Não identificado", sale.customer.full_name if sale and sale.customer else "Não identificado", PAYMENT_LABELS.get(item.method, item.method or "Não informado"), item.payment_cycle, float(item.amount or 0)])

    refund_sheet = workbook.create_sheet("Estornos")
    refund_headers = ["Estorno", "Pagamento original", "Pedido", "Data do estorno", "Filial atribuída", "Vendedor original", "Cliente", "Forma original", "Motivo", "Valor estornado"]
    style_sheet(refund_sheet, refund_headers)
    for item in refunds:
        sale = item.sale
        refund_sheet.append([item.id, item.payment_id or "", sale.id if sale else "", item.refunded_at.strftime("%d/%m/%Y %H:%M") if item.refunded_at else "", item.branch.name if item.branch else "Filial não identificada", sale.seller.display_name if sale and sale.seller else "Não identificado", sale.customer.full_name if sale and sale.customer else "Não identificado", PAYMENT_LABELS.get(item.payment.method, item.payment.method or "Não informado") if item.payment else "Não informado", item.reason or "", float(item.amount or 0)])

    seller_totals = defaultdict(lambda: {"name": "", "sales": Decimal("0.00"), "received": Decimal("0.00"), "refunds": Decimal("0.00"), "orders": 0})
    for sale in sales:
        row = seller_totals[sale.seller_id]
        row["name"] = sale.seller.display_name if sale.seller else f"Vendedor #{sale.seller_id}"
        row["sales"] += Decimal(str(sale.total or 0))
        row["orders"] += 1
    for item in payments:
        sale = item.sale
        if sale:
            row = seller_totals[sale.seller_id]
            row["name"] = sale.seller.display_name if sale.seller else f"Vendedor #{sale.seller_id}"
            row["received"] += Decimal(str(item.amount or 0))
    for item in refunds:
        sale = item.sale
        if sale:
            row = seller_totals[sale.seller_id]
            row["name"] = sale.seller.display_name if sale.seller else f"Vendedor #{sale.seller_id}"
            row["refunds"] += Decimal(str(item.amount or 0))
    seller_sheet = workbook.create_sheet("Por vendedor")
    seller_headers = ["Vendedor original", "Pedidos vendidos", "Faturamento bruto", "Recebimentos brutos", "Estornos", "Total recebido líquido"]
    style_sheet(seller_sheet, seller_headers)
    for _, row in sorted(seller_totals.items(), key=lambda pair: str(pair[1]["name"]).casefold()):
        seller_sheet.append([row["name"], row["orders"], float(row["sales"]), float(row["received"]), float(row["refunds"]), float(row["received"] - row["refunds"])])

    currency_columns = {
        "Vendas": ["Faturamento bruto"], "Recebimentos": ["Valor recebido"],
        "Estornos": ["Valor estornado"],
        "Por vendedor": ["Faturamento bruto", "Recebimentos brutos", "Estornos", "Total recebido líquido"],
    }
    for sheet_name, names in currency_columns.items():
        sheet = workbook[sheet_name]
        headers = [cell.value for cell in sheet[1]]
        for row in sheet.iter_rows(min_row=2):
            for name in names:
                row[headers.index(name)].number_format = '"R$" #,##0.00'
        for column in sheet.columns:
            max_length = max((len(str(cell.value or "")) for cell in column), default=12)
            sheet.column_dimensions[get_column_letter(column[0].column)].width = min(max(max_length + 2, 12), 38)
        sheet.auto_filter.ref = sheet.dimensions
    output = __import__("io").BytesIO()
    workbook.save(output)
    output.seek(0)
    return output

