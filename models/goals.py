"""Histórico imutável das metas mensais por colaborador."""
from datetime import datetime
from extensions import db


class MonthlyGoalRecord(db.Model):
    __tablename__ = "monthly_goal_record"
    __table_args__ = (
        db.UniqueConstraint("user_id", "cycle_start", name="uq_monthly_goal_user_cycle"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="RESTRICT"), nullable=False, index=True)
    cycle_start = db.Column(db.Date, nullable=False, index=True)
    cycle_end = db.Column(db.Date, nullable=False)
    goal_1 = db.Column(db.Numeric(12, 2), nullable=False)
    goal_2 = db.Column(db.Numeric(12, 2), nullable=False)
    goal_3 = db.Column(db.Numeric(12, 2), nullable=False)
    goal_source = db.Column(db.String(20), nullable=False, default="universal")
    services_paid_total = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    achieved_level = db.Column(db.Integer, nullable=False, default=0)
    is_closed = db.Column(db.Boolean, nullable=False, default=False, index=True)
    closed_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    user = db.relationship("User")


class MonthlyGoalOverride(db.Model):
    """Personalização permanente das três metas de um vendedor."""
    __tablename__ = "monthly_goal_override"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("user.id", ondelete="CASCADE"),
        nullable=False, unique=True, index=True,
    )
    goal_1 = db.Column(db.Numeric(12, 2), nullable=False)
    goal_2 = db.Column(db.Numeric(12, 2), nullable=False)
    goal_3 = db.Column(db.Numeric(12, 2), nullable=False)
    configured_by_id = db.Column(
        db.Integer, db.ForeignKey("user.id", ondelete="SET NULL"), nullable=True,
    )
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow,
    )

    user = db.relationship("User", foreign_keys=[user_id])
    configured_by = db.relationship("User", foreign_keys=[configured_by_id])
