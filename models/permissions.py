"""Modelos de cargos, permissões e trilha de auditoria."""
from datetime import datetime
from extensions import db


class Role(db.Model):
    __tablename__ = "role"
    id = db.Column(db.Integer, primary_key=True)
    slug = db.Column(db.String(80), unique=True, nullable=False, index=True)
    name = db.Column(db.String(120), nullable=False)
    description = db.Column(db.String(500), nullable=True)
    is_system = db.Column(db.Boolean, nullable=False, default=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)
    permissions = db.relationship("RolePermission", back_populates="role", cascade="all, delete-orphan")
    users = db.relationship("User", back_populates="access_role", foreign_keys="User.role_id")


class Permission(db.Model):
    __tablename__ = "permission"
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(120), unique=True, nullable=False, index=True)
    name = db.Column(db.String(160), nullable=False)
    module = db.Column(db.String(80), nullable=False, index=True)
    description = db.Column(db.String(500), nullable=True)
    role_links = db.relationship("RolePermission", back_populates="permission", cascade="all, delete-orphan")
    user_overrides = db.relationship("UserPermissionOverride", back_populates="permission", cascade="all, delete-orphan")


class RolePermission(db.Model):
    __tablename__ = "role_permission"
    __table_args__ = (db.UniqueConstraint("role_id", "permission_id", name="uq_role_permission"),)
    id = db.Column(db.Integer, primary_key=True)
    role_id = db.Column(db.Integer, db.ForeignKey("role.id", ondelete="CASCADE"), nullable=False, index=True)
    permission_id = db.Column(db.Integer, db.ForeignKey("permission.id", ondelete="CASCADE"), nullable=False, index=True)
    role = db.relationship("Role", back_populates="permissions")
    permission = db.relationship("Permission", back_populates="role_links")


class UserPermissionOverride(db.Model):
    __tablename__ = "user_permission_override"
    __table_args__ = (db.UniqueConstraint("user_id", "permission_id", name="uq_user_permission_override"),)
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="CASCADE"), nullable=False, index=True)
    permission_id = db.Column(db.Integer, db.ForeignKey("permission.id", ondelete="CASCADE"), nullable=False, index=True)
    effect = db.Column(db.String(10), nullable=False)
    reason = db.Column(db.String(500), nullable=True)
    updated_by_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="SET NULL"), nullable=True)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)
    permission = db.relationship("Permission", back_populates="user_overrides")
    user = db.relationship("User", foreign_keys=[user_id])
    updated_by = db.relationship("User", foreign_keys=[updated_by_id])


class PermissionAuditLog(db.Model):
    __tablename__ = "permission_audit_log"
    id = db.Column(db.Integer, primary_key=True)
    actor_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="SET NULL"), nullable=True, index=True)
    target_user_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="SET NULL"), nullable=True, index=True)
    role_id = db.Column(db.Integer, db.ForeignKey("role.id", ondelete="SET NULL"), nullable=True, index=True)
    action = db.Column(db.String(80), nullable=False, index=True)
    subject = db.Column(db.String(160), nullable=False)
    before_value = db.Column(db.Text, nullable=True)
    after_value = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)
    actor = db.relationship("User", foreign_keys=[actor_id])
    target_user = db.relationship("User", foreign_keys=[target_user_id])
    role = db.relationship("Role")
