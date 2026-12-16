from datetime import datetime, date
from extensions import db


class Sale(db.Model):
    """Venda/ordem de serviço. Guarda snapshots de valores e comissão."""
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"), nullable=False)
    vehicle_id = db.Column(db.Integer, db.ForeignKey("vehicle.id"), nullable=False)
    seller_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    customer_type = db.Column(db.String(20), nullable=False, default="street")  # street / dealership
    purchase_date = db.Column(db.Date, nullable=False, default=date.today)
    delivery_date = db.Column(db.Date, nullable=True)
    delivered = db.Column(db.Boolean, nullable=False, default=False)
    subtotal = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    item_discount_total = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    global_discount = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    total = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    payment_status = db.Column(db.String(20), nullable=False, default="pending")  # pending / paid
    payment_method = db.Column(db.String(20), nullable=True)  # cash / pix / credit / debit
    credit_installments = db.Column(db.Integer, nullable=True)
    paid_at = db.Column(db.DateTime, nullable=True)
    commission_rate = db.Column(db.Numeric(6, 2), nullable=False, default=0)
    commission_amount = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    commission_paid = db.Column(db.Boolean, nullable=False, default=False)
    commission_paid_at = db.Column(db.DateTime, nullable=True)
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    customer = db.relationship("Customer", back_populates="sales")
    vehicle = db.relationship("Vehicle", back_populates="sales")
    seller = db.relationship("User", back_populates="sales")
    items = db.relationship("SaleItem", back_populates="sale", cascade="all, delete-orphan", order_by="SaleItem.id")


class SaleItem(db.Model):
    """Linha da venda; mantém nome e preço históricos mesmo se o serviço mudar."""
    id = db.Column(db.Integer, primary_key=True)
    sale_id = db.Column(db.Integer, db.ForeignKey("sale.id", ondelete="CASCADE"), nullable=False)
    service_id = db.Column(db.Integer, db.ForeignKey("service.id", ondelete="SET NULL"), nullable=True)
    service_name = db.Column(db.String(120), nullable=False)
    quantity = db.Column(db.Integer, nullable=False, default=1)
    unit_price = db.Column(db.Numeric(12, 2), nullable=False)
    discount_amount = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    line_total = db.Column(db.Numeric(12, 2), nullable=False)

    sale = db.relationship("Sale", back_populates="items")
    service = db.relationship("Service")
