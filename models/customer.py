from datetime import datetime
from extensions import db


class Customer(db.Model):
    """Cadastro de pessoa/empresa. Nome e telefone são os únicos obrigatórios."""
    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(160), nullable=False)
    # Documento é opcional na versão atual. Em banco antigo há compatibilidade
    # usando um identificador interno quando o cliente não informa CPF/CNPJ.
    document = db.Column(db.String(40), unique=True, nullable=True)
    phone = db.Column(db.String(30), nullable=False)
    email = db.Column(db.String(160), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    vehicles = db.relationship("Vehicle", back_populates="customer", cascade="all, delete-orphan", order_by="Vehicle.id")
    sales = db.relationship("Sale", back_populates="customer", order_by="Sale.purchase_date.desc()")


class Vehicle(db.Model):
    """Veículo vinculado ao cliente. Placa ou chassi é obrigatório ao criar."""
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id", ondelete="CASCADE"), nullable=False)
    model = db.Column(db.String(100), nullable=False)
    color = db.Column(db.String(50), nullable=False)
    plate = db.Column(db.String(15), unique=True, nullable=True)
    chassis = db.Column(db.String(40), unique=True, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    customer = db.relationship("Customer", back_populates="vehicles")
    sales = db.relationship("Sale", back_populates="vehicle")
