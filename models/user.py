from datetime import datetime
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from extensions import db


class User(UserMixin, db.Model):
    """Conta de acesso e dados pessoais do funcionário."""
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    full_name = db.Column(db.String(160), nullable=True)
    phone = db.Column(db.String(30), nullable=True)
    email = db.Column(db.String(160), nullable=True)
    cpf = db.Column(db.String(20), nullable=True)
    role = db.Column(db.String(80), nullable=False, default="vendedor")
    role_id = db.Column(db.Integer, db.ForeignKey("role.id", ondelete="SET NULL"), nullable=True, index=True)
    active = db.Column(db.Boolean, nullable=False, default=True)
    can_manage_reopens = db.Column(db.Boolean, nullable=False, default=False)
    must_change_password = db.Column(db.Boolean, nullable=False, default=True)
    profile_photo = db.Column(db.String(255), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    primary_branch_id = db.Column(
        db.Integer, db.ForeignKey("branch.id", ondelete="SET NULL"), nullable=True, index=True
    )
    monthly_goal_1 = db.Column(db.Numeric(12, 2), nullable=True)
    monthly_goal_2 = db.Column(db.Numeric(12, 2), nullable=True)
    monthly_goal_3 = db.Column(db.Numeric(12, 2), nullable=True)

    access_role = db.relationship("Role", back_populates="users", foreign_keys=[role_id])
    primary_branch = db.relationship(
        "Branch", back_populates="users", foreign_keys=[primary_branch_id]
    )
    branch_accesses = db.relationship(
        "UserBranchAccess", back_populates="user", cascade="all, delete-orphan"
    )
    sales = db.relationship("Sale", back_populates="seller", lazy=True, foreign_keys="Sale.seller_id")

    @property
    def is_active(self):
        return self.active

    @property
    def is_admin(self):
        return self.role in ("admin", "gerencia")

    @property
    def is_operational(self):
        return self.role == "operador"

    @property
    def display_name(self):
        return self.full_name or self.username

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)
