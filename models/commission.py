from datetime import datetime
from extensions import db


class CommissionPayment(db.Model):
    """Quitação integral de comissões de um funcionário, em um único lançamento."""
    __tablename__ = "commission_payment"

    id = db.Column(db.Integer, primary_key=True)
    employee_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    paid_by_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    paid_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    employee = db.relationship("User", foreign_keys=[employee_id])
    paid_by = db.relationship("User", foreign_keys=[paid_by_id])
    items = db.relationship("CommissionPaymentItem", back_populates="payment", cascade="all, delete-orphan")


class CommissionPaymentItem(db.Model):
    """Comissão de um pedido contemplada por uma quitação integral."""
    __tablename__ = "commission_payment_item"
    __table_args__ = (db.UniqueConstraint("sale_id", name="uq_commission_payment_item_sale"),)

    id = db.Column(db.Integer, primary_key=True)
    payment_id = db.Column(db.Integer, db.ForeignKey("commission_payment.id", ondelete="RESTRICT"), nullable=False, index=True)
    sale_id = db.Column(db.Integer, db.ForeignKey("sale.id", ondelete="RESTRICT"), nullable=False, unique=True, index=True)
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    # Filial imutável da venda que originou esta comissão.
    branch_id = db.Column(db.Integer, db.ForeignKey("branch.id", ondelete="RESTRICT"), nullable=False, index=True)

    payment = db.relationship("CommissionPayment", back_populates="items")
    branch = db.relationship("Branch")
    sale = db.relationship("Sale")
