"""Geração do PDF comercial do pedido, sem dados ou movimentações de pagamento."""
from io import BytesIO
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader, simpleSplit
from reportlab.pdfgen import canvas


def brl(value):
    number = float(value or 0)
    return ("R$ {:,.2f}".format(number).replace(",", "X").replace(".", ",").replace("X", "."))


def create_sale_pdf(sale, logo_path=None):
    """Gera uma proposta/ordem de serviços com dados do cliente, veículo e entrega."""
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4
    pdf.setTitle(f"Pedido #{sale.id} - {sale.customer.full_name}")
    pdf.setAuthor("DragonService - Estética automotiva")

    orange = colors.HexColor("#E96532")
    dark = colors.HexColor("#25282D")
    muted = colors.HexColor("#687078")
    light = colors.HexColor("#F3F4F5")
    border = colors.HexColor("#D9DDE1")
    left, right = 42, width - 42
    content_width = right - left
    logo = Path(logo_path) if logo_path else None
    y = height - 126

    def letterhead():
        pdf.setFillColor(light)
        pdf.rect(0, height - 104, width, 104, fill=1, stroke=0)
        pdf.setFillColor(orange)
        pdf.rect(0, height - 108, width, 4, fill=1, stroke=0)
        if logo and logo.exists():
            try:
                pdf.drawImage(
                    ImageReader(str(logo)), left, height - 83,
                    width=52, height=52, preserveAspectRatio=True, mask="auto"
                )
            except Exception:
                pass
        pdf.setFillColor(dark)
        pdf.setFont("Helvetica-Bold", 15)
        pdf.drawString(left + 62, height - 42, "DragonService")
        pdf.setFont("Helvetica", 8)
        pdf.setFillColor(muted)
        pdf.drawString(left + 62, height - 58, "ESTÉTICA AUTOMOTIVA")
        pdf.setFillColor(colors.HexColor("#B84D28"))
        pdf.setFont("Helvetica-Bold", 8)
        pdf.drawString(left + 62, height - 74, "PEDIDO DE CONTRATAÇÃO DE SERVIÇOS")
        pdf.setFillColor(dark)
        pdf.setFont("Helvetica-Bold", 10)
        pdf.drawRightString(right, height - 42, f"Pedido #{sale.id}")
        pdf.setFont("Helvetica", 8)
        pdf.drawRightString(right, height - 58, sale.purchase_date.strftime("%d/%m/%Y"))

    def footer():
        pdf.setStrokeColor(border)
        pdf.line(left, 42, right, 42)
        pdf.setFillColor(muted)
        pdf.setFont("Helvetica-Oblique", 7)
        pdf.drawCentredString(width / 2, 28, "Documento emitido por DragonService - Estética automotiva.")
        pdf.drawRightString(right, 28, f"Página {pdf.getPageNumber()}")

    def new_page():
        nonlocal y
        footer()
        pdf.showPage()
        letterhead()
        y = height - 126

    def ensure_space(required=24):
        if y - required < 62:
            new_page()

    def section(title):
        nonlocal y
        ensure_space(34)
        pdf.setFillColor(dark)
        pdf.setFont("Helvetica-Bold", 9)
        pdf.drawString(left, y, title.upper())
        y -= 7
        pdf.setStrokeColor(orange)
        pdf.setLineWidth(1.5)
        pdf.line(left, y, left + 34, y)
        pdf.setLineWidth(1)
        y -= 15

    def text_line(value, bold=False, color=dark, size=8.5, indent=0, available=None):
        nonlocal y
        font = "Helvetica-Bold" if bold else "Helvetica"
        max_width = available if available is not None else content_width - indent
        parts = simpleSplit(str(value), font, size, max_width)
        for part in parts or [""]:
            ensure_space(14)
            pdf.setFillColor(color)
            pdf.setFont(font, size)
            pdf.drawString(left + indent, y, part)
            y -= 12

    def draw_table_header():
        nonlocal y
        ensure_space(28)
        pdf.setFillColor(light)
        pdf.roundRect(left, y - 5, content_width, 20, 3, fill=1, stroke=0)
        pdf.setFillColor(dark)
        pdf.setFont("Helvetica-Bold", 7)
        pdf.drawString(left + 7, y + 2, "SERVIÇO")
        pdf.drawRightString(right - 151, y + 2, "QTD.")
        pdf.drawRightString(right - 78, y + 2, "UNITÁRIO")
        pdf.drawRightString(right - 7, y + 2, "TOTAL")
        y -= 20

    letterhead()

    section("Dados do cliente")
    text_line(f"Nome: {sale.customer.full_name}", bold=True)
    category_labels = {
        "ETU": "ETU - Estética de Usados",
        "ETO": "ETO - Estética da Oficina",
        "ETN": "ETN - Estética de Novos",
        "ETR": "ETR - Estética da Rua",
    }
    text_line(f"Categoria: {category_labels.get(sale.customer_type, sale.customer_type)}")
    document = sale.customer.document or "Não informado"
    if document.startswith("SEM-DOC-"):
        document = "Não informado"
    text_line(f"CPF/CNPJ: {document}    Telefone: {sale.customer.phone or 'Não informado'}")
    text_line(f"E-mail: {sale.customer.email or 'Não informado'}")

    y -= 7
    section("Dados do veículo")
    text_line(f"Modelo: {sale.vehicle.model or 'Não informado'}    Cor: {sale.vehicle.color or 'Não informada'}")
    text_line(f"Placa: {sale.vehicle.plate or 'Não informada'}")
    text_line(f"Chassi: {sale.vehicle.chassis or 'Não informado'}")

    y -= 7
    section("Serviços contratados")
    draw_table_header()
    for item in sale.items:
        name = item.service_name or "Serviço"
        name_lines = simpleSplit(name, "Helvetica-Bold" if getattr(item, "is_courtesy", False) else "Helvetica", 8, 245)
        detail_lines = []
        if getattr(item, "is_courtesy", False):
            original = float(item.unit_price or 0) * int(item.quantity or 1)
            detail_lines.append(
                f"CORTESIA - valor original: {brl(original)} | desconto: {brl(item.discount_amount)}"
            )
        elif item.discount_amount:
            detail_lines.append(f"Desconto no serviço: {brl(item.discount_amount)}")
        required = max(len(name_lines), 1) * 11 + len(detail_lines) * 10 + 8
        if y - required < 62:
            new_page()
            section("Serviços contratados - continuação")
            draw_table_header()
        pdf.setFillColor(dark)
        pdf.setFont("Helvetica-Bold" if getattr(item, "is_courtesy", False) else "Helvetica", 8)
        for part in name_lines:
            pdf.drawString(left + 7, y, part)
            y -= 11
        pdf.setFont("Helvetica", 7.5)
        pdf.drawRightString(right - 151, y + 11 * len(name_lines), str(item.quantity))
        pdf.drawRightString(right - 78, y + 11 * len(name_lines), brl(item.unit_price))
        pdf.drawRightString(right - 7, y + 11 * len(name_lines), brl(item.line_total))
        for detail in detail_lines:
            text_line(detail, color=muted, size=7.2, indent=10)
        y -= 4
        pdf.setStrokeColor(border)
        pdf.line(left + 5, y, right - 5, y)
        y -= 10

    # Resumo comercial: descontos discriminados, sem exibir forma, status ou histórico financeiro.
    courtesy_discount = sum(
        float(item.discount_amount or 0)
        for item in sale.items if getattr(item, "is_courtesy", False)
    )
    item_discount = max(float(sale.item_discount_total or 0) - courtesy_discount, 0)
    global_discount = float(sale.global_discount or 0)
    total_discount = courtesy_discount + item_discount + global_discount

    ensure_space(105)
    y -= 3
    pdf.setStrokeColor(border)
    pdf.line(left, y, right, y)
    y -= 17
    pdf.setFillColor(muted)
    pdf.setFont("Helvetica", 8)
    pdf.drawRightString(right - 7, y, f"Subtotal dos serviços: {brl(sale.subtotal)}")
    y -= 13
    if courtesy_discount:
        pdf.drawRightString(right - 7, y, f"Cortesias: - {brl(courtesy_discount)}")
        y -= 13
    if item_discount:
        pdf.drawRightString(right - 7, y, f"Descontos nos serviços: - {brl(item_discount)}")
        y -= 13
    if global_discount:
        pdf.drawRightString(right - 7, y, f"Desconto geral: - {brl(global_discount)}")
        y -= 13
    pdf.setFillColor(dark)
    pdf.setFont("Helvetica-Bold", 12)
    pdf.drawRightString(right - 7, y - 3, f"VALOR TOTAL DO PEDIDO: {brl(sale.total)}")
    y -= 29

    section("Entrega")
    delivery = sale.delivery_date.strftime("%d/%m/%Y") if sale.delivery_date else "A combinar"
    text_line(f"Previsão de entrega: {delivery}", bold=True)
    if sale.notes:
        y -= 7
        section("Observações")
        for note_line in sale.notes.splitlines():
            text_line(note_line)

    ensure_space(82)
    y -= 12
    pdf.setStrokeColor(muted)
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
