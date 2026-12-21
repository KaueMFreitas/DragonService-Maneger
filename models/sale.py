from datetime import datetime, date
from extensions import db


class Sale(db.Model):
    """Pedido de serviços. Cada pedido reúne vários itens/serviços."""
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"), nullable=False)
    vehicle_id = db.Column(db.Integer, db.ForeignKey("vehicle.id"), nullable=False)
    seller_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    # Responsável atual pode mudar sem alterar a autoria financeira/comissão original.
    responsible_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="SET NULL"), nullable=True, index=True)
    origin_branch_id = db.Column(
        db.Integer, db.ForeignKey("branch.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    responsible_branch_id = db.Column(
        db.Integer, db.ForeignKey("branch.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    customer_type = db.Column(db.String(20), nullable=False, default="ETR")
    purchase_date = db.Column(db.Date, nullable=False, default=date.today)
    delivery_date = db.Column(db.Date, nullable=True)
    delivered = db.Column(db.Boolean, nullable=False, default=False)

    # open = orçamento/pedido aberto; sold = venda confirmada; cancelled = cancelado.
    status = db.Column(db.String(20), nullable=False, default="open")
    sold_at = db.Column(db.DateTime, nullable=True)
    cancelled_at = db.Column(db.DateTime, nullable=True)
    cancel_reason = db.Column(db.Text, nullable=True)

    subtotal = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    item_discount_total = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    global_discount = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    total = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    payment_status = db.Column(db.String(20), nullable=False, default="pending")
    # Confirmação explícita do pagamento após considerar os recebimentos do pedido.
    # O livro financeiro (pagamentos/estornos) permanece histórico e não é apagado na reabertura.
    payment_confirmed = db.Column(db.Boolean, nullable=False, default=False)
    payment_cycle = db.Column(db.Integer, nullable=False, default=1, server_default="1")
    payment_method = db.Column(db.String(20), nullable=True)
    credit_installments = db.Column(db.Integer, nullable=True)
    paid_at = db.Column(db.DateTime, nullable=True)
    paid_confirmed_at = db.Column(db.DateTime, nullable=True, index=True)
    commission_rate = db.Column(db.Numeric(6, 2), nullable=False, default=0)
    commission_amount = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    # Destinatário e momento de aquisição são separados do criador original (seller_id).
    # A conclusão é congelada mesmo quando o responsável final não é vendedor.
    commission_user_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="SET NULL"), nullable=True, index=True)
    commission_finalized_at = db.Column(db.DateTime, nullable=True, index=True)
    commission_paid = db.Column(db.Boolean, nullable=False, default=False)
    commission_paid_at = db.Column(db.DateTime, nullable=True)
    commission_earned_at = db.Column(db.DateTime, nullable=True, index=True)
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    customer = db.relationship("Customer", back_populates="sales")
    vehicle = db.relationship("Vehicle", back_populates="sales")
    seller = db.relationship("User", back_populates="sales", foreign_keys=[seller_id])
    responsible = db.relationship("User", foreign_keys=[responsible_id])
    commission_recipient = db.relationship("User", foreign_keys=[commission_user_id])
    origin_branch = db.relationship("Branch", foreign_keys=[origin_branch_id])
    responsible_branch = db.relationship("Branch", foreign_keys=[responsible_branch_id])
    branch_assignments = db.relationship(
        "SaleBranchAssignment", back_populates="sale", cascade="all, delete-orphan",
        order_by="SaleBranchAssignment.created_at.desc()"
    )
    items = db.relationship(
        "SaleItem", back_populates="sale", cascade="all, delete-orphan",
        order_by="SaleItem.id"
    )
    payments = db.relationship(
        "SalePayment", back_populates="sale", cascade="all, delete-orphan",
        order_by="SalePayment.paid_at"
    )
    refunds = db.relationship(
        "SaleRefund", back_populates="sale", cascade="all, delete-orphan",
        order_by="SaleRefund.refunded_at"
    )
    reopen_requests = db.relationship(
        "SaleReopenRequest", back_populates="sale", cascade="all, delete-orphan",
        order_by="SaleReopenRequest.requested_at.desc()"
    )
    commission_history = db.relationship(
        "SaleCommissionHistory", back_populates="sale", cascade="all, delete-orphan",
        order_by="SaleCommissionHistory.created_at.desc()"
    )
    delivery_confirmations = db.relationship(
        "SaleDeliveryConfirmation", back_populates="sale", cascade="all, delete-orphan",
        order_by="SaleDeliveryConfirmation.confirmed_at.desc()"
    )


class SaleDeliveryConfirmation(db.Model):
    """Registro histórico de cada confirmação de entrega do veículo."""
    __tablename__ = "sale_delivery_confirmation"

    id = db.Column(db.Integer, primary_key=True)
    sale_id = db.Column(db.Integer, db.ForeignKey("sale.id", ondelete="CASCADE"), nullable=False, index=True)
    confirmed_by_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="SET NULL"), nullable=True)
    confirmed_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    sale = db.relationship("Sale", back_populates="delivery_confirmations")
    confirmed_by = db.relationship("User")


class SaleItem(db.Model):
    """Serviço/linha pertencente a um pedido, com preço histórico."""
    id = db.Column(db.Integer, primary_key=True)
    sale_id = db.Column(db.Integer, db.ForeignKey("sale.id", ondelete="CASCADE"), nullable=False)
    service_id = db.Column(db.Integer, db.ForeignKey("service.id", ondelete="SET NULL"), nullable=True)
    service_name = db.Column(db.String(120), nullable=False)
    quantity = db.Column(db.Integer, nullable=False, default=1)
    unit_price = db.Column(db.Numeric(12, 2), nullable=False)
    discount_amount = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    is_courtesy = db.Column(db.Boolean, nullable=False, default=False)
    courtesy_reason = db.Column(db.Text, nullable=True)
    line_total = db.Column(db.Numeric(12, 2), nullable=False)

    sale = db.relationship("Sale", back_populates="items")
    service = db.relationship("Service")


class SalePayment(db.Model):
    """Recebimento individual vinculado a uma venda."""
    __tablename__ = "sale_payment"

    id = db.Column(db.Integer, primary_key=True)
    sale_id = db.Column(db.Integer, db.ForeignKey("sale.id", ondelete="CASCADE"), nullable=False, index=True)
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    payment_cycle = db.Column(db.Integer, nullable=False, default=1, server_default="1")
    method = db.Column(db.String(20), nullable=True)
    credit_installments = db.Column(db.Integer, nullable=True)
    paid_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)
    # A filial do recebimento é imutável, mesmo após transferência do pedido.
    branch_id = db.Column(db.Integer, db.ForeignKey("branch.id", ondelete="RESTRICT"), nullable=True, index=True)
    status = db.Column(db.String(20), nullable=False, default="active", server_default="active")
    cancelled_at = db.Column(db.DateTime, nullable=True)
    cancelled_by_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="SET NULL"), nullable=True)
    cancel_reason = db.Column(db.Text, nullable=True)
    notes = db.Column(db.Text, nullable=True)  # Mantido para compatibilidade com lançamentos antigos.
    created_by_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="SET NULL"), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    sale = db.relationship("Sale", back_populates="payments")
    branch = db.relationship("Branch")
    created_by = db.relationship("User", foreign_keys=[created_by_id])
    cancelled_by = db.relationship("User", foreign_keys=[cancelled_by_id])


class SaleRefund(db.Model):
    """Estorno parcial ou total. O pagamento original nunca é apagado."""
    __tablename__ = "sale_refund"

    id = db.Column(db.Integer, primary_key=True)
    sale_id = db.Column(db.Integer, db.ForeignKey("sale.id", ondelete="CASCADE"), nullable=False, index=True)
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    payment_cycle = db.Column(db.Integer, nullable=False, default=1, server_default="1")
    # Estorno sempre referencia o recebimento original e herda sua filial.
    payment_id = db.Column(db.Integer, db.ForeignKey("sale_payment.id", ondelete="RESTRICT"), nullable=True, index=True)
    branch_id = db.Column(db.Integer, db.ForeignKey("branch.id", ondelete="RESTRICT"), nullable=True, index=True)
    reason = db.Column(db.Text, nullable=False)
    refunded_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)
    created_by_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="SET NULL"), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    sale = db.relationship("Sale", back_populates="refunds")
    payment = db.relationship("SalePayment")
    branch = db.relationship("Branch")
    created_by = db.relationship("User")



class SaleReopenRequest(db.Model):
    """Solicitação auditável para reabrir uma venda já confirmada."""
    __tablename__ = "sale_reopen_request"

    id = db.Column(db.Integer, primary_key=True)
    sale_id = db.Column(db.Integer, db.ForeignKey("sale.id"), nullable=False, index=True)
    requested_by_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    reviewed_by_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    reason = db.Column(db.Text, nullable=False)
    decision_note = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(20), nullable=False, default="pending", index=True)
    requested_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    reviewed_at = db.Column(db.DateTime, nullable=True)
    applied_at = db.Column(db.DateTime, nullable=True)
    was_delivered = db.Column(db.Boolean, nullable=False, default=False)
    was_payment_confirmed = db.Column(db.Boolean, nullable=False, default=False)

    sale = db.relationship("Sale", back_populates="reopen_requests")
    requested_by = db.relationship("User", foreign_keys=[requested_by_id])
    reviewed_by = db.relationship("User", foreign_keys=[reviewed_by_id])


class SaleCommissionHistory(db.Model):
    """Auditoria de ajustes de comissão após alteração autorizada do pedido."""
    __tablename__ = "sale_commission_history"

    id = db.Column(db.Integer, primary_key=True)
    sale_id = db.Column(db.Integer, db.ForeignKey("sale.id"), nullable=False, index=True)
    created_by_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    reason = db.Column(db.Text, nullable=False)
    commission_rate = db.Column(db.Numeric(6, 2), nullable=False, default=0)
    previous_total = db.Column(db.Numeric(12, 2), nullable=False)
    new_total = db.Column(db.Numeric(12, 2), nullable=False)
    previous_amount = db.Column(db.Numeric(12, 2), nullable=False)
    new_amount = db.Column(db.Numeric(12, 2), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    sale = db.relationship("Sale", back_populates="commission_history")
    created_by = db.relationship("User")


class SaleResponsibilityRequest(db.Model):
    """Histórico de transferência direta e solicitações de responsabilidade."""
    __tablename__ = "sale_responsibility_request"

    id = db.Column(db.Integer, primary_key=True)
    sale_id = db.Column(db.Integer, db.ForeignKey("sale.id"), nullable=False, index=True)
    requested_by_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    previous_responsible_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    new_responsible_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    reviewed_by_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    # Campos de transferência entre filiais; NULL identifica registros antigos
    # de solicitação de responsabilidade sem movimentação de filial.
    previous_branch_id = db.Column(db.Integer, db.ForeignKey("branch.id", ondelete="SET NULL"), nullable=True)
    destination_branch_id = db.Column(db.Integer, db.ForeignKey("branch.id", ondelete="RESTRICT"), nullable=True, index=True)
    reason = db.Column(db.Text, nullable=False)
    decision_note = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(20), nullable=False, default="pending", index=True)
    requested_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    reviewed_at = db.Column(db.DateTime, nullable=True)

    sale = db.relationship("Sale")
    previous_branch = db.relationship("Branch", foreign_keys=[previous_branch_id])
    destination_branch = db.relationship("Branch", foreign_keys=[destination_branch_id])
    requested_by = db.relationship("User", foreign_keys=[requested_by_id])
    previous_responsible = db.relationship("User", foreign_keys=[previous_responsible_id])
    new_responsible = db.relationship("User", foreign_keys=[new_responsible_id])
    reviewed_by = db.relationship("User", foreign_keys=[reviewed_by_id])


class SaleDiscount(db.Model):
    """Desconto aplicado ou aguardando aprovação, com filial e auditoria imutáveis."""
    __tablename__ = "sale_discount"

    id = db.Column(db.Integer, primary_key=True)
    sale_id = db.Column(db.Integer, db.ForeignKey("sale.id", ondelete="RESTRICT"), nullable=False, index=True)
    branch_id = db.Column(db.Integer, db.ForeignKey("branch.id", ondelete="RESTRICT"), nullable=False, index=True)
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    previous_total = db.Column(db.Numeric(12, 2), nullable=False)
    new_total = db.Column(db.Numeric(12, 2), nullable=True)
    requested_by_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="SET NULL"), nullable=True)
    reviewed_by_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="SET NULL"), nullable=True)
    reason = db.Column(db.Text, nullable=False)
    decision_note = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(20), nullable=False, default="applied", index=True)
    requested_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)
    reviewed_at = db.Column(db.DateTime, nullable=True)
    applied_at = db.Column(db.DateTime, nullable=True)

    sale = db.relationship("Sale", backref=db.backref("discount_entries", order_by="SaleDiscount.requested_at.desc()"))
    branch = db.relationship("Branch")
    requested_by = db.relationship("User", foreign_keys=[requested_by_id])
    reviewed_by = db.relationship("User", foreign_keys=[reviewed_by_id])
