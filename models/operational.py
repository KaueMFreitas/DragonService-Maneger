"""Modelos do módulo operacional."""
from datetime import datetime
from extensions import db

class OperationalJob(db.Model):
    __tablename__ = "operational_job"
    id = db.Column(db.Integer, primary_key=True)
    sale_id = db.Column(db.Integer, db.ForeignKey("sale.id", ondelete="RESTRICT"), nullable=False, unique=True, index=True)
    status = db.Column(db.String(20), nullable=False, default="queued", index=True)
    responsible_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="SET NULL"))
    scheduled_at = db.Column(db.DateTime, index=True)
    ready_at = db.Column(db.DateTime)
    delivered_at = db.Column(db.DateTime)
    created_by_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="SET NULL"))
    updated_by_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="SET NULL"))
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)
    sale = db.relationship("Sale", backref=db.backref("operational_job", uselist=False))
    responsible = db.relationship("User", foreign_keys=[responsible_id])
    tasks = db.relationship("OperationalTask", back_populates="job", cascade="all, delete-orphan", order_by="OperationalTask.position, OperationalTask.id")
    events = db.relationship("OperationalEvent", back_populates="job", cascade="all, delete-orphan", order_by="OperationalEvent.created_at.desc()")

class OperationalTask(db.Model):
    __tablename__ = "operational_task"
    id = db.Column(db.Integer, primary_key=True)
    job_id = db.Column(db.Integer, db.ForeignKey("operational_job.id", ondelete="CASCADE"), nullable=False, index=True)
    sale_item_id = db.Column(db.Integer, db.ForeignKey("sale_item.id", ondelete="SET NULL"))
    title = db.Column(db.String(160), nullable=False)
    quantity = db.Column(db.Integer, nullable=False, default=1)
    position = db.Column(db.Integer, nullable=False, default=0)
    required = db.Column(db.Boolean, nullable=False, default=True)
    status = db.Column(db.String(20), nullable=False, default="pending")
    notes = db.Column(db.Text)
    created_by_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="SET NULL"))
    completed_by_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="SET NULL"))
    completed_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    job = db.relationship("OperationalJob", back_populates="tasks")
    sale_item = db.relationship("SaleItem")
    completed_by = db.relationship("User", foreign_keys=[completed_by_id])

class OperationalEvent(db.Model):
    __tablename__ = "operational_event"
    id = db.Column(db.Integer, primary_key=True)
    job_id = db.Column(db.Integer, db.ForeignKey("operational_job.id", ondelete="CASCADE"), nullable=False, index=True)
    actor_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="SET NULL"))
    event_type = db.Column(db.String(40), nullable=False)
    description = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)
    job = db.relationship("OperationalJob", back_populates="events")
    actor = db.relationship("User")

class ExtraServiceRequest(db.Model):
    __tablename__ = "extra_service_request"
    id = db.Column(db.Integer, primary_key=True)
    sale_id = db.Column(db.Integer, db.ForeignKey("sale.id", ondelete="RESTRICT"), nullable=False, index=True)
    service_id = db.Column(db.Integer, db.ForeignKey("service.id", ondelete="SET NULL"))
    service_name = db.Column(db.String(160), nullable=False)
    reason = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(20), nullable=False, default="pending", index=True)
    requested_by_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="SET NULL"))
    decided_by_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="SET NULL"))
    decision_note = db.Column(db.Text)
    decided_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    sale = db.relationship("Sale")
    service = db.relationship("Service")
    requested_by = db.relationship("User", foreign_keys=[requested_by_id])
    decided_by = db.relationship("User", foreign_keys=[decided_by_id])

class OperationalNotification(db.Model):
    __tablename__ = "operational_notification"
    id = db.Column(db.Integer, primary_key=True)
    recipient_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="CASCADE"), nullable=False, index=True)
    sale_id = db.Column(db.Integer, db.ForeignKey("sale.id", ondelete="SET NULL"))
    title = db.Column(db.String(140), nullable=False)
    message = db.Column(db.String(500), nullable=False)
    kind = db.Column(db.String(30), nullable=False, default="info")
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)
    read_at = db.Column(db.DateTime)
    recipient = db.relationship("User")
    sale = db.relationship("Sale")
