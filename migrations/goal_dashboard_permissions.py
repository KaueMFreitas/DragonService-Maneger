"""Permissões independentes para visualização, edição e exportação de metas."""
from datetime import datetime

from sqlalchemy import text

from extensions import db
from models import Permission, Role, RolePermission

VERSION = "2026_12_20_goal_dashboard_permissions_v1"

PERMISSIONS = (
    ("goals.view", "Visualizar aba de metas", "goals"),
    ("goals.edit", "Editar metas", "goals"),
    ("goals.export", "Exportar relatório de metas", "goals"),
    ("dashboard.goals.view", "Exibir seção de metas na dashboard", "dashboard"),
)

DEFAULT_ROLE_PERMISSIONS = {
    "gerencia": {"goals.view", "goals.edit", "dashboard.goals.view"},
    "vendedor": {"goals.view", "dashboard.goals.view"},
}


def apply_goal_dashboard_permissions_migration():
    """Adiciona permissões e concessões padrão uma única vez, sem alterar exceções."""
    if db.engine.dialect.name != "sqlite":
        raise RuntimeError("A migração das permissões de metas foi preparada para SQLite.")

    with db.engine.begin() as connection:
        connection.execute(text("""
            CREATE TABLE IF NOT EXISTS schema_migration (
                version VARCHAR(100) PRIMARY KEY,
                applied_at DATETIME NOT NULL
            )
        """))
        applied = connection.execute(
            text("SELECT 1 FROM schema_migration WHERE version=:version"),
            {"version": VERSION},
        ).first()
    if applied:
        return False

    for code, name, module in PERMISSIONS:
        if not Permission.query.filter_by(code=code).first():
            db.session.add(Permission(code=code, name=name, module=module))
    db.session.flush()

    for slug, codes in DEFAULT_ROLE_PERMISSIONS.items():
        role = Role.query.filter_by(slug=slug).first()
        if not role:
            continue
        for code in codes:
            permission = Permission.query.filter_by(code=code).first()
            if permission and not RolePermission.query.filter_by(
                role_id=role.id, permission_id=permission.id
            ).first():
                db.session.add(RolePermission(
                    role_id=role.id, permission_id=permission.id
                ))

    db.session.commit()
    with db.engine.begin() as connection:
        connection.execute(
            text("""
                INSERT OR IGNORE INTO schema_migration(version, applied_at)
                VALUES (:version, :applied_at)
            """),
            {"version": VERSION, "applied_at": datetime.utcnow().isoformat(sep=" ")},
        )
    return True
