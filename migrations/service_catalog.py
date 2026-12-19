"""Migração aditiva do catálogo centralizado e preços herdados por filial."""
from datetime import datetime

from sqlalchemy import inspect, text

from extensions import db

VERSION = "2026_12_19_service_catalog_branch_prices_v1"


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
