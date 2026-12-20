"""Migração aditiva do sistema de cargos e permissões (Bloco 2)."""
from datetime import datetime
import sqlite3
from pathlib import Path
from sqlalchemy import inspect, text
from extensions import db
from models import Role, Permission, RolePermission

VERSION = "2026_12_18_roles_permissions_v1"
PERMISSIONS = [
    ("dashboard.view_all", "Ver painel geral", "dashboard"),
    ("dashboard.view_own", "Ver próprio desempenho", "dashboard"),
    ("sales.view_all", "Consultar pedidos da equipe", "sales"),
    ("sales.view_own", "Consultar pedidos próprios ou atribuídos", "sales"),
    ("sales.create", "Criar pedidos", "sales"),
    ("sales.manage", "Gerenciar pedidos autorizados", "sales"),
    ("sales.manage_own", "Gerenciar pedidos próprios ou atribuídos", "sales"),
    ("sales.cancel", "Cancelar pedidos", "sales"),
    ("sales.refund", "Registrar estornos", "sales"),
    ("sales.transfer", "Transferir responsabilidade", "sales"),
    ("sales.reopen.review", "Analisar reaberturas", "sales"),
    ("customers.view", "Consultar clientes", "customers"),
    ("customers.create", "Cadastrar clientes", "customers"),
    ("customers.edit", "Editar clientes", "customers"),
    ("vehicles.view", "Consultar veículos", "vehicles"),
    ("vehicles.create", "Cadastrar veículos", "vehicles"),
    ("vehicles.edit", "Editar veículos", "vehicles"),
    ("services.view", "Consultar catálogo", "services"),
    ("services.select", "Selecionar serviços nos pedidos", "services"),
    ("services.manage", "Gerenciar catálogo e preços", "services"),
    ("finance.view_all", "Consultar financeiro geral", "finance"),
    ("finance.view_own", "Consultar próprio financeiro", "finance"),
    ("commissions.view_team", "Consultar comissões da equipe", "commissions"),
    ("commissions.view_own", "Consultar próprias comissões", "commissions"),
    ("commissions.settle", "Quitar comissões", "commissions"),
    ("users.view_team", "Consultar equipe", "users"),
    ("reports.view_all", "Consultar relatórios gerais", "reports"),
    ("branches.view_all", "Consultar todas as filiais", "branches"),
    ("branches.view", "Consultar filiais autorizadas", "branches"),
    ("branches.create", "Cadastrar filiais", "branches"),
    ("branches.edit", "Editar filiais", "branches"),
    ("profile.view", "Acessar próprio perfil", "profile"),
]
MANAGER = {
    "dashboard.view_all", "sales.view_all", "sales.create", "sales.manage",
    "sales.cancel", "sales.transfer", "sales.reopen.review",
    "customers.view", "customers.create", "customers.edit",
    "vehicles.view", "vehicles.create", "vehicles.edit",
    "services.view", "services.select", "finance.view_all",
    "commissions.view_team", "users.view_team",
    "reports.view_all", "branches.view", "profile.view",
}
SELLER = {
    "dashboard.view_own", "sales.view_own", "sales.create", "sales.manage_own",
    "customers.view", "customers.create", "customers.edit",
    "vehicles.view", "vehicles.create", "vehicles.edit",
    "services.view", "services.select", "finance.view_own",
    "commissions.view_own", "branches.view", "profile.view",
}



def _backup_database():
    if db.engine.dialect.name != "sqlite":
        return
    database = db.engine.url.database
    if not database or database == ":memory:":
        return
    source_path = Path(database)
    if not source_path.is_file():
        return
    backup_dir = source_path.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.utcnow().strftime("%Y%m%dT%H%M%S%fZ")
    backup_path = backup_dir / f"pre-roles-permissions-{stamp}.db"
    source = sqlite3.connect(str(source_path))
    destination = sqlite3.connect(str(backup_path))
    try:
        source.backup(destination)
        destination.commit()
    except Exception:
        destination.close()
        source.close()
        if backup_path.exists():
            backup_path.unlink()
        raise
    else:
        destination.close()
        source.close()


def apply_role_permissions():
    if db.engine.dialect.name != "sqlite":
        raise RuntimeError("A migração de permissões foi preparada para o SQLite atual.")
    inspector = inspect(db.engine)
    if "schema_migration" in inspector.get_table_names():
        with db.engine.connect() as connection:
            applied = connection.execute(
                text("SELECT 1 FROM schema_migration WHERE version=:version"),
                {"version": VERSION},
            ).first()
        if applied:
            for code, name, module in PERMISSIONS:
                if code in ("branches.create", "branches.edit") and not Permission.query.filter_by(code=code).first():
                    db.session.add(Permission(code=code, name=name, module=module))
            db.session.flush()
            admin_role = Role.query.filter_by(slug="admin").first()
            if admin_role:
                for code in ("branches.create", "branches.edit"):
                    permission = Permission.query.filter_by(code=code).first()
                    if permission and not RolePermission.query.filter_by(role_id=admin_role.id, permission_id=permission.id).first():
                        db.session.add(RolePermission(role_id=admin_role.id, permission_id=permission.id))
            manager_role = Role.query.filter_by(slug="gerencia").first()
            settle_permission = Permission.query.filter_by(code="commissions.settle").first()
            if manager_role and settle_permission:
                RolePermission.query.filter_by(
                    role_id=manager_role.id, permission_id=settle_permission.id
                ).delete(synchronize_session=False)
            # Corrige bancos que já receberam a migração original: a Gerência
            # não ganha acesso global por uma permissão padrão antiga.
            branches_view_all = Permission.query.filter_by(code="branches.view_all").first()
            if manager_role and branches_view_all:
                RolePermission.query.filter_by(
                    role_id=manager_role.id, permission_id=branches_view_all.id
                ).delete(synchronize_session=False)
            db.session.commit()
            return False
    if "user" not in inspector.get_table_names():
        raise RuntimeError("Tabela user ausente; não é possível migrar os cargos.")
    columns = {c["name"] for c in inspector.get_columns("user")}
    if "role_id" not in columns:
        _backup_database()
        with db.engine.begin() as connection:
            connection.execute(text(
                "ALTER TABLE user ADD COLUMN role_id INTEGER REFERENCES role(id) ON DELETE SET NULL"
            ))
            connection.execute(text("CREATE INDEX IF NOT EXISTS ix_user_role_id ON user(role_id)"))

    with db.session.begin_nested():
        for slug, name in (("admin", "Administrador"), ("gerencia", "Gerência"), ("vendedor", "Vendedor")):
            if not Role.query.filter_by(slug=slug).first():
                db.session.add(Role(slug=slug, name=name, is_system=True, is_active=True))
        for code, name, module in PERMISSIONS:
            if not Permission.query.filter_by(code=code).first():
                db.session.add(Permission(code=code, name=name, module=module))
        db.session.flush()
        for row in db.session.execute(text("SELECT id, role FROM user WHERE role_id IS NULL")).mappings():
            role = Role.query.filter_by(slug=row["role"]).first()
            if role:
                db.session.execute(text("UPDATE user SET role_id=:rid WHERE id=:uid"),
                                    {"rid": role.id, "uid": row["id"]})
        for slug, allowed in (("admin", {p[0] for p in PERMISSIONS}), ("gerencia", MANAGER), ("vendedor", SELLER)):
            role = Role.query.filter_by(slug=slug).first()
            for permission in Permission.query.all():
                link = RolePermission.query.filter_by(role_id=role.id, permission_id=permission.id).first()
                wanted = slug == "admin" or permission.code in allowed
                if wanted and link is None:
                    db.session.add(RolePermission(role_id=role.id, permission_id=permission.id))
                elif not wanted and link is not None:
                    db.session.delete(link)
        db.session.flush()
    db.session.commit()

    with db.engine.begin() as connection:
        connection.execute(text("""
            CREATE TABLE IF NOT EXISTS schema_migration (
                version VARCHAR(100) PRIMARY KEY, applied_at DATETIME NOT NULL
            )
        """))
        connection.execute(text("""
            CREATE TRIGGER IF NOT EXISTS trg_keep_last_active_admin
            BEFORE UPDATE OF role_id, active ON user
            WHEN OLD.active=1
             AND OLD.role_id=(SELECT id FROM role WHERE slug='admin')
             AND (NEW.active=0 OR NEW.role_id IS NOT OLD.role_id)
             AND (SELECT COUNT(*) FROM user WHERE active=1 AND role_id=OLD.role_id) <= 1
            BEGIN
                SELECT RAISE(ABORT, 'O sistema precisa manter pelo menos um Administrador ativo.');
            END
        """))
        connection.execute(text("""
            INSERT OR IGNORE INTO schema_migration(version, applied_at)
            VALUES (:version, :at)
        """), {"version": VERSION, "at": datetime.utcnow().isoformat(sep=" ")})
    return True
