from datetime import datetime
from extensions import db


class Service(db.Model):
    """Catálogo de serviços administrado pelo administrador."""
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), unique=True, nullable=False)
    description = db.Column(db.String(500), nullable=True)
    price = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    branch_prices = db.relationship(
        "BranchServicePrice", back_populates="service", cascade="all, delete-orphan"
    )
    price_history = db.relationship(
        "ServicePriceHistory", back_populates="service", order_by="ServicePriceHistory.created_at.desc()"
    )


class ServicePriceHistory(db.Model):
    """Registro imutável das alterações do preço padrão ou de uma filial."""
    __tablename__ = "service_price_history"

    id = db.Column(db.Integer, primary_key=True)
    service_id = db.Column(db.Integer, db.ForeignKey("service.id", ondelete="RESTRICT"), nullable=False, index=True)
    branch_id = db.Column(db.Integer, db.ForeignKey("branch.id", ondelete="SET NULL"), nullable=True, index=True)
    changed_by_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="SET NULL"), nullable=True, index=True)
    change_type = db.Column(db.String(20), nullable=False, index=True)
    previous_price = db.Column(db.Numeric(12, 2), nullable=True)
    new_price = db.Column(db.Numeric(12, 2), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)

    service = db.relationship("Service", back_populates="price_history")
    branch = db.relationship("Branch")
    changed_by = db.relationship("User")


class AppSetting(db.Model):
    """Configurações simples armazenadas como chave/valor."""
    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(80), unique=True, nullable=False)
    value = db.Column(db.String(255), nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
