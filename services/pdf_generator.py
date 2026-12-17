"""Geração do pedido do cliente com papel timbrado claro e faixa DragonService em todas as páginas."""
from io import BytesIO
from pathlib import Path
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader, simpleSplit
from reportlab.pdfgen import canvas

PAYMENT_LABELS = {"cash": "Dinheiro / à vista", "pix": "Pix", "credit": "Cartão de crédito", "debit": "Cartão de débito"}


def brl(value):
    number = float(value or 0)
    return ("R$ {:,.2f}".format(number).replace(",", "X").replace(".", ",").replace("X", "."))


def create_sale_pdf(sale, logo_path=None):
    """PDF do cliente; cabeçalho DragonService e rodapé se repetem em todas as páginas."""
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4
    pdf.setTitle(f"Pedido #{sale.id} - {sale.customer.full_name}")
    pdf.setAuthor("DragonService - Estética automotiva")
    orange, dark = colors.HexColor("#E96532"), colors.HexColor("#25282D")
    left, right = 42, width - 42
    logo = Path(logo_path) if logo_path else None

    def letterhead():
        pdf.setFillColor(dark)
        pdf.setFillColor(colors.HexColor("#F4F5F6"))
        pdf.rect(0, height - 104, width, 104, fill=1, stroke=0)
        pdf.setFillColor(orange)
        pdf.rect(0, height - 108, width, 4, fill=1, stroke=0)
        if logo and logo.exists():
            try:
                pdf.drawImage(ImageReader(str(logo)), left, height - 83, width=52, height=52, preserveAspectRatio=True, mask="auto")
            except Exception:
                pass
        pdf.setFillColor(dark)
        pdf.setFont("Helvetica-Bold", 16)
        pdf.drawString(left + 62, height - 42, "DragonService - Estética automotiva")
        pdf.setFillColor(colors.HexColor("#B84D28"))
        pdf.setFont("Helvetica", 8)
        pdf.drawString(left + 62, height - 59, "PEDIDO DE CONTRATAÇÃO DE SERVIÇOS")
        pdf.setFillColor(dark)
        pdf.setFont("Helvetica-Bold", 10)
        pdf.drawRightString(right, height - 42, f"Pedido #{sale.id}")
        pdf.setFont("Helvetica", 8)
        pdf.drawRightString(right, height - 59, sale.purchase_date.strftime("%d/%m/%Y"))

    def footer():
        pdf.setStrokeColor(colors.HexColor("#D5D7DA"))
        pdf.line(left, 42, right, 42)
        pdf.setFillColor(colors.HexColor("#777777"))
        pdf.setFont("Helvetica-Oblique", 7)
        pdf.drawCentredString(width / 2, 28, "Documento emitido por DragonService - Estética automotiva.")
        pdf.drawRightString(right, 28, f"Página {pdf.getPageNumber()}")

    letterhead()
    y = height - 120

    def ensure_space(required=24):
        nonlocal y
        if y - required < 62:
            footer()
            pdf.showPage()
            letterhead()
            y = height - 120

    def section(title):
        nonlocal y
        ensure_space(30)
        pdf.setFillColor(dark)
        pdf.setFont("Helvetica-Bold", 10)
        pdf.drawString(left, y, title)
        y -= 17

    def line(text, bold=False, color=dark, size=8.5, indent=0):
        nonlocal y
        font = "Helvetica-Bold" if bold else "Helvetica"
        for part in simpleSplit(str(text), font, size, right - left - indent):
            ensure_space(14)
            pdf.setFillColor(color)
            pdf.setFont(font, size)
            pdf.drawString(left + indent, y, part)
            y -= 12

    section("DADOS DO CLIENTE")
    line(f"Nome: {sale.customer.full_name}")
    category_labels = {"ETU": "ETU - Estética de Usados", "ETO": "ETO - Estética da Oficina", "ETN": "ETN - Estética de Novos", "ETR": "ETR - Estética da Rua"}
    line(f"Categoria: {category_labels.get(sale.customer_type, sale.customer_type)}")
    doc = sale.customer.document or "Não informado"
    if doc.startswith("SEM-DOC-"):
        doc = "Não informado"
    line(f"CPF/CNPJ: {doc}    Telefone: {sale.customer.phone}")
    line(f"E-mail: {sale.customer.email or 'Não informado'}")

    section("DADOS DO VEÍCULO")
    line(f"Modelo: {sale.vehicle.model}    Cor: {sale.vehicle.color}")
    line(f"Placa: {sale.vehicle.plate or 'Não informada'}    Chassi: {sale.vehicle.chassis or 'Não informado'}")

    section("SERVIÇOS CONTRATADOS")
    pdf.setFillColor(colors.HexColor("#F0F1F2"))
    pdf.rect(left, y - 5, right - left, 18, fill=1, stroke=0)
    pdf.setFillColor(dark)
    pdf.setFont("Helvetica-Bold", 7.5)
    pdf.drawString(left + 5, y, "SERVIÇO")
    pdf.drawRightString(right - 165, y, "QTD.")
    pdf.drawRightString(right - 80, y, "UNITÁRIO")
    pdf.drawRightString(right - 5, y, "TOTAL")
    y -= 20

    for item in sale.items:
        courtesy = bool(getattr(item, "is_courtesy", False))
        ensure_space(40 if courtesy else 25)
        pdf.setFillColor(dark)
        pdf.setFont("Helvetica-Bold" if courtesy else "Helvetica", 8)
        pdf.drawString(left + 5, y, item.service_name[:55])
        pdf.drawRightString(right - 165, y, str(item.quantity))
        pdf.drawRightString(right - 80, y, brl(item.unit_price))
        pdf.drawRightString(right - 5, y, brl(item.line_total))
        y -= 13
        if courtesy:
            original = float(item.unit_price or 0) * int(item.quantity or 1)
            line(f"CORTESIA — valor original: {brl(original)} | desconto integral: {brl(item.discount_amount)} | valor cobrado: {brl(item.line_total)}", color=colors.HexColor("#B84D28"), size=7.5, indent=10)
        elif item.discount_amount:
            line(f"Desconto comercial: {brl(item.discount_amount)}", color=colors.HexColor("#666666"), size=7.5, indent=10)

    ensure_space(100)
    y -= 4
    pdf.setStrokeColor(colors.HexColor("#D5D7DA"))
    pdf.line(left, y, right, y)
    y -= 17
    courtesy_total = sum(float(item.discount_amount or 0) for item in sale.items if getattr(item, "is_courtesy", False))
    commercial_item_discount = max(float(sale.item_discount_total or 0) - courtesy_total, 0)
    pdf.setFillColor(dark)
    pdf.setFont("Helvetica", 8.5)
    pdf.drawRightString(right - 5, y, f"Subtotal: {brl(sale.subtotal)}")
    y -= 13
    pdf.drawRightString(right - 5, y, f"Cortesias: - {brl(courtesy_total)}")
    y -= 13
    pdf.drawRightString(right - 5, y, f"Descontos comerciais: - {brl(commercial_item_discount + float(sale.global_discount or 0))}")
    y -= 19
    pdf.setFont("Helvetica-Bold", 12)
    pdf.drawRightString(right - 5, y, f"TOTAL A PAGAR: {brl(sale.total)}")
    y -= 25

    section("PAGAMENTO E ENTREGA")
    gross_received = sum(float(payment.amount or 0) for payment in sale.payments)
    refunded = sum(float(refund.amount or 0) for refund in sale.refunds)
    net_received = max(gross_received - refunded, 0.0)
    balance = max(float(sale.total or 0) - net_received, 0.0)
    status = "QUITADO" if balance == 0 and float(sale.total or 0) > 0 else ("PARCIAL" if net_received else "PENDENTE")
    method = PAYMENT_LABELS.get(sale.payment_method, "Registro anterior" if sale.payments else "Não informado")
    if sale.payment_method == "credit" and sale.credit_installments:
        method += f" em {sale.credit_installments}x"
    line(f"Situação: {status}    Última forma: {method}")
    line(f"Recebido líquido: {brl(net_received)}    Estornado: {brl(refunded)}    A receber: {brl(balance)}")
    line(f"Previsão de entrega: {sale.delivery_date.strftime('%d/%m/%Y') if sale.delivery_date else 'A combinar'}")
    if getattr(sale, "status", "sold") == "cancelled":
        line(f"PEDIDO CANCELADO: {sale.cancel_reason or 'Motivo não informado'}", bold=True, color=colors.HexColor("#B84D28"))
    if sale.notes:
        section("OBSERVAÇÕES")
        for note_line in sale.notes.splitlines():
            line(note_line)

    ensure_space(75)
    y = min(y - 30, 95)
    pdf.setStrokeColor(colors.HexColor("#777777"))
    pdf.line(left + 15, y, left + 220, y)
    pdf.line(right - 220, y, right - 15, y)
    pdf.setFillColor(dark)
    pdf.setFont("Helvetica", 8)
    pdf.drawCentredString(left + 117, y - 13, "Assinatura do cliente")
    pdf.drawCentredString(right - 117, y - 13, "DragonService - Estética automotiva")
    footer()
    pdf.save()
    buffer.seek(0)
    return buffer
