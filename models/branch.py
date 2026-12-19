"""Estrutura de fundação para operação multi-filial."""
from datetime import datetime

from extensions import db


class Branch(db.Model):
    """Filial real. Visões consolidadas, como 'Todas as filiais', não são registros."""
    __tablename__ = "branch"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(30), nullable=False, unique=True, index=True)
    name = db.Column(db.String(120), nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    users = db.relationship(
        "User", back_populates="primary_branch", foreign_keys="User.primary_branch_id"
    )
    user_accesses = db.relationship(
        "UserBranchAccess", back_populates="branch", cascade="all, delete-orphan"
    )
    service_prices = db.relationship(
        "BranchServicePrice", back_populates="branch", cascade="all, delete-orphan"
    )


class UserBranchAccess(db.Model):
    """Acesso adicional de um funcionário a uma filial."""
    __tablename__ = "user_branch_access"
    __table_args__ = (
        db.UniqueConstraint("user_id", "branch_id", name="uq_user_branch_access"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="CASCADE"), nullable=False, index=True)
    branch_id = db.Column(db.Integer, db.ForeignKey("branch.id", ondelete="CASCADE"), nullable=False, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    user = db.relationship("User", back_populates="branch_accesses")
    branch = db.relationship("Branch", back_populates="user_accesses")


class UserBranchAccessHistory(db.Model):
    """Histórico imutável das alterações de filial de um colaborador."""
    __tablename__ = "user_branch_access_history"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="SET NULL"), nullable=True, index=True)
    branch_id = db.Column(db.Integer, db.ForeignKey("branch.id", ondelete="SET NULL"), nullable=True, index=True)
    action = db.Column(db.String(30), nullable=False, index=True)
    details = db.Column(db.String(500), nullable=False)
    changed_by_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="SET NULL"), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)
    user = db.relationship("User", foreign_keys=[user_id])
    branch = db.relationship("Branch", foreign_keys=[branch_id])
    changed_by = db.relationship("User", foreign_keys=[changed_by_id])


class BranchServicePrice(db.Model):
    """Preço e disponibilidade de um serviço em uma filial."""
    __tablename__ = "branch_service_price"
    __table_args__ = (
        db.UniqueConstraint("branch_id", "service_id", name="uq_branch_service_price"),
    )

    id = db.Column(db.Integer, primary_key=True)
    branch_id = db.Column(db.Integer, db.ForeignKey("branch.id", ondelete="CASCADE"), nullable=False, index=True)
    service_id = db.Column(db.Integer, db.ForeignKey("service.id", ondelete="CASCADE"), nullable=False, index=True)
    price = db.Column(db.Numeric(12, 2), nullable=False)
    active = db.Column(db.Boolean, nullable=False, default=True)
    uses_default_price = db.Column(db.Boolean, nullable=False, default=True, server_default="1")
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    branch = db.relationship("Branch", back_populates="service_prices")
    service = db.relationship("Service", back_populates="branch_prices")


class SaleBranchAssignment(db.Model):
    """Histórico auditável da atribuição de filial de origem ou responsável."""
    __tablename__ = "sale_branch_assignment"

    id = db.Column(db.Integer, primary_key=True)
    sale_id = db.Column(db.Integer, db.ForeignKey("sale.id", ondelete="CASCADE"), nullable=False, index=True)
    assignment_type = db.Column(db.String(20), nullable=False, index=True)
    from_branch_id = db.Column(db.Integer, db.ForeignKey("branch.id", ondelete="SET NULL"), nullable=True)
    to_branch_id = db.Column(db.Integer, db.ForeignKey("branch.id", ondelete="RESTRICT"), nullable=False)
    assigned_by_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="SET NULL"), nullable=True)
    reason = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)

    sale = db.relationship("Sale", back_populates="branch_assignments")
    from_branch = db.relationship("Branch", foreign_keys=[from_branch_id])
    to_branch = db.relationship("Branch", foreign_keys=[to_branch_id])
    assigned_by = db.relationship("User", foreign_keys=[assigned_by_id])
