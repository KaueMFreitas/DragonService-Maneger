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


class AppSetting(db.Model):
    """Configurações simples armazenadas como chave/valor."""
    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(80), unique=True, nullable=False)
    value = db.Column(db.String(255), nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
