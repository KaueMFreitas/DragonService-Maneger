"""Migração aditiva do catálogo centralizado e preços herdados por filial."""
from datetime import datetime
import sqlite3
from pathlib import Path

from sqlalchemy import inspect, text

from extensions import db

VERSION = "2026_12_19_service_catalog_branch_prices_v1"



def backup_service_catalog_database():
    """Cria cópia consistente antes da migração de preços por filial."""
    if db.engine.dialect.name != "sqlite":
        return None
    database_path = db.engine.url.database
    if not database_path or database_path == ":memory:":
        return None
    source_path = Path(database_path)
    if not source_path.is_file():
        return None
    tables = set(inspect(db.engine).get_table_names())
    if not tables:
        return None
    if "schema_migration" in tables:
        with db.engine.connect() as connection:
            applied = connection.execute(
                text("SELECT 1 FROM schema_migration WHERE version=:version"),
                {"version": VERSION},
            ).first()
        if applied:
            return None

    backup_dir = source_path.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.utcnow().strftime("%Y%m%dT%H%M%S%fZ")
    backup_path = backup_dir / f"pre-service-catalog-v3-{stamp}.db"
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
    print(f"Backup anterior ao catálogo multi-filial criado em: {backup_path}")
    return backup_path


def apply_service_catalog_migration():
    """Marca preços existentes como padrão e completa a matriz serviço/filial."""
    if db.engine.dialect.name != "sqlite":
        raise RuntimeError("A migração do catálogo foi preparada para o SQLite atual.")

    inspector = inspect(db.engine)
    tables = set(inspector.get_table_names())
    required = {"branch", "branch_service_price", "service"}
    missing = required - tables
    if missing:
        raise RuntimeError(
            "Não foi possível preparar o catálogo multi-filial. Tabelas ausentes: "
            + ", ".join(sorted(missing))
        )

    columns = {column["name"] for column in inspector.get_columns("branch_service_price")}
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

        if "uses_default_price" not in columns:
            connection.execute(text(
                "ALTER TABLE branch_service_price ADD COLUMN uses_default_price BOOLEAN "
                "NOT NULL DEFAULT 1"
            ))

        now = datetime.utcnow().isoformat(sep=" ")
        connection.execute(text("""
            INSERT INTO branch_service_price
                (branch_id, service_id, price, active, uses_default_price, created_at, updated_at)
            SELECT branch.id, service.id, service.price, service.active, 1, :now, :now
            FROM branch CROSS JOIN service
            WHERE NOT EXISTS (
                SELECT 1 FROM branch_service_price AS existing
                WHERE existing.branch_id=branch.id AND existing.service_id=service.id
            )
        """), {"now": now})

        missing_prices = connection.execute(text("""
            SELECT COUNT(*) FROM branch CROSS JOIN service
            WHERE NOT EXISTS (
                SELECT 1 FROM branch_service_price AS existing
                WHERE existing.branch_id=branch.id AND existing.service_id=service.id
            )
        """)).scalar_one()
        if missing_prices:
            raise RuntimeError(
                f"Validação do catálogo falhou: {missing_prices} combinação(ões) sem preço por filial."
            )

        connection.execute(text(
            "INSERT INTO schema_migration (version, applied_at) VALUES (:version, :applied_at)"
        ), {"version": VERSION, "applied_at": now})

    return True
