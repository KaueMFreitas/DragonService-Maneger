"""Geração do comprovante/ordem de serviço em PDF."""
from io import BytesIO
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.pdfgen import canvas
from reportlab.lib.utils import ImageReader
from pathlib import Path

PAYMENT_LABELS = {"cash": "Dinheiro / à vista", "pix": "Pix", "credit": "Cartão de crédito", "debit": "Cartão de débito"}


def brl(value):
    number = float(value or 0)
    return ("R$ {:,.2f}".format(number).replace(",", "X").replace(".", ",").replace("X", "."))


def create_sale_pdf(sale, logo_path=None):
    """Retorna um PDF em memória; não grava arquivos temporários no projeto."""
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4
    # Metadados ajudam a identificar o documento ao salvá-lo ou pesquisá-lo.
    pdf.setTitle(f"Pedido #{sale.id} - {sale.customer.full_name}")
    pdf.setAuthor("DragonService - Estética automotiva")
    orange = colors.HexColor("#E96532")
    dark = colors.HexColor("#25282D")
    left, right = 42, width - 42

    # Cabeçalho e identidade visual.
    pdf.setFillColor(dark)
    pdf.rect(0, height - 105, width, 105, fill=1, stroke=0)
    if logo_path and Path(logo_path).exists():
        try:
            pdf.drawImage(ImageReader(str(logo_path)), left, height - 88, width=57, height=57, preserveAspectRatio=True, mask="auto")
        except Exception:
            pass
    pdf.setFillColor(colors.white)
    pdf.setFont("Helvetica-Bold", 18)
    pdf.drawString(left + 70, height - 48, "DragonService - Estética automotiva")
    pdf.setFillColor(orange)
    pdf.setFont("Helvetica", 9)
    pdf.drawString(left + 70, height - 65, "PEDIDO DE CONTRATACAO DE SERVICOS")
    pdf.setFillColor(colors.white)
    pdf.setFont("Helvetica-Bold", 11)
    pdf.drawRightString(right, height - 48, f"Pedido #{sale.id}")
    pdf.setFont("Helvetica", 9)
    pdf.drawRightString(right, height - 65, sale.purchase_date.strftime("%d/%m/%Y"))

    y = height - 132
    pdf.setFillColor(dark)
    pdf.setFont("Helvetica-Bold", 11)
    pdf.drawString(left, y, "DADOS DO CLIENTE")
    y -= 20
    pdf.setFont("Helvetica", 9)
    pdf.drawString(left, y, f"Nome: {sale.customer.full_name}")
    y -= 15
    category_labels = {
        "ETU": "ETU - Estetica de Usados",
        "ETO": "ETO - Estetica da Oficina",
        "ETN": "ETN - Estetica de Novos",
        "ETR": "ETR - Estetica da Rua",
    }
    pdf.drawString(left, y, f"Categoria: {category_labels.get(sale.customer_type, sale.customer_type)}")
    y -= 15
    doc = sale.customer.document or "Nao informado"
    if doc.startswith("SEM-DOC-"):
        doc = "Nao informado"
    pdf.drawString(left, y, f"CPF/CNPJ: {doc}    Telefone: {sale.customer.phone}")
    y -= 15
    pdf.drawString(left, y, f"E-mail: {sale.customer.email or 'Nao informado'}")

    y -= 30
    pdf.setFont("Helvetica-Bold", 11)
    pdf.drawString(left, y, "DADOS DO VEICULO")
    y -= 20
    pdf.setFont("Helvetica", 9)
    pdf.drawString(left, y, f"Modelo: {sale.vehicle.model}    Cor: {sale.vehicle.color}")
    y -= 15
    pdf.drawString(left, y, f"Placa: {sale.vehicle.plate or 'Nao informada'}    Chassi: {sale.vehicle.chassis or 'Nao informado'}")
    y -= 30

    # Tabela de itens.
    pdf.setFont("Helvetica-Bold", 11)
    pdf.drawString(left, y, "SERVICOS CONTRATADOS")
    y -= 18
    pdf.setFillColor(colors.HexColor("#F0F1F2"))
    pdf.rect(left, y - 5, right - left, 22, fill=1, stroke=0)
    pdf.setFillColor(dark)
    pdf.setFont("Helvetica-Bold", 8)
    pdf.drawString(left + 6, y + 2, "SERVICO")
    pdf.drawRightString(right - 170, y + 2, "QTD.")
    pdf.drawRightString(right - 85, y + 2, "VALOR UNIT.")
    pdf.drawRightString(right - 6, y + 2, "TOTAL")
    y -= 20
    pdf.setFont("Helvetica", 8.5)
    for item in sale.items:
        if y < 125:
            pdf.showPage()
            y = height - 55
        pdf.drawString(left + 6, y, item.service_name[:52])
        pdf.drawRightString(right - 170, y, str(item.quantity))
        pdf.drawRightString(right - 85, y, brl(item.unit_price))
        pdf.drawRightString(right - 6, y, brl(item.line_total))
        y -= 17
        if item.discount_amount:
            pdf.setFillColor(colors.HexColor("#777777"))
            pdf.setFont("Helvetica-Oblique", 7.5)
            pdf.drawString(left + 12, y, f"Desconto aplicado: {brl(item.discount_amount)}")
            pdf.setFillColor(dark)
            pdf.setFont("Helvetica", 8.5)
            y -= 14

    y -= 5
    pdf.setStrokeColor(colors.HexColor("#D5D7DA"))
    pdf.line(left, y, right, y)
    y -= 20
    pdf.setFont("Helvetica", 9)
    pdf.drawRightString(right - 6, y, f"Subtotal: {brl(sale.subtotal)}")
    y -= 15
    total_discounts = (sale.item_discount_total or 0) + (sale.global_discount or 0)
    pdf.setFillColor(colors.HexColor("#B84D28"))
    pdf.drawRightString(right - 6, y, f"Descontos: - {brl(total_discounts)}")
    y -= 21
    pdf.setFillColor(dark)
    pdf.setFont("Helvetica-Bold", 13)
    pdf.drawRightString(right - 6, y, f"TOTAL: {brl(sale.total)}")

    y -= 34
    pdf.setFont("Helvetica-Bold", 10)
    pdf.drawString(left, y, "PAGAMENTO E ENTREGA")
    y -= 17
    pdf.setFont("Helvetica", 9)
    gross_received = sum((float(payment.amount or 0) for payment in sale.payments), 0.0)
    refunded = sum((float(refund.amount or 0) for refund in sale.refunds), 0.0)
    net_received = max(gross_received - refunded, 0.0)
    balance = max(float(sale.total or 0) - net_received, 0.0)
    status = "QUITADO" if balance == 0 and float(sale.total or 0) > 0 else ("PARCIAL" if net_received else "PENDENTE")
    method = PAYMENT_LABELS.get(sale.payment_method, "Registro anterior" if sale.payments else "Nao informado")
    if sale.payment_method == "credit" and sale.credit_installments:
        method += f" em {sale.credit_installments}x"
    pdf.drawString(left, y, f"Situacao: {status}    Ultima forma: {method}")
    y -= 15
    pdf.drawString(left, y, f"Recebido liquido: {brl(net_received)}    Estornado: {brl(refunded)}    A receber: {brl(balance)}")
    y -= 15
    delivery = sale.delivery_date.strftime("%d/%m/%Y") if sale.delivery_date else "A combinar"
    pdf.drawString(left, y, f"Previsao de entrega: {delivery}")
    if getattr(sale, "status", "sold") == "cancelled":
        y -= 15
        pdf.setFillColor(colors.HexColor("#B84D28"))
        pdf.drawString(left, y, f"PEDIDO CANCELADO: {(sale.cancel_reason or 'Motivo nao informado')[:100]}")
        pdf.setFillColor(dark)
    if sale.notes:
        y -= 20
        pdf.setFont("Helvetica-Bold", 9)
        pdf.drawString(left, y, "Observacoes:")
        y -= 13
        pdf.setFont("Helvetica", 8.5)
        for line in sale.notes.splitlines()[:4]:
            pdf.drawString(left, y, line[:110])
            y -= 12

    y = min(y - 45, 95)
    pdf.setStrokeColor(colors.HexColor("#777777"))
    pdf.line(left + 15, y, left + 220, y)
    pdf.line(right - 220, y, right - 15, y)
    pdf.setFont("Helvetica", 8)
    pdf.setFillColor(dark)
    pdf.drawCentredString(left + 117, y - 13, "Assinatura do cliente")
    pdf.drawCentredString(right - 117, y - 13, "DragonService - Estética automotiva")
    pdf.setFillColor(colors.HexColor("#777777"))
    pdf.setFont("Helvetica-Oblique", 7)
    pdf.drawCentredString(width / 2, 28, "Documento emitido por DragonService - Estética automotiva.")
    pdf.save()
    buffer.seek(0)
    return buffer
