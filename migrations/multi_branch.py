"""Migração versionada da fundação multi-filial.

A migração é aditiva: não remove tabelas, colunas, pedidos ou movimentos financeiros.
Antes da primeira aplicação em um banco SQLite existente, cria uma cópia consistente
usando a API de backup do próprio SQLite.
"""
import sqlite3
from datetime import datetime
from pathlib import Path

from sqlalchemy import inspect, text

from extensions import db

VERSION = "2026_12_18_multi_branch_foundation_v1"
SANTOS_CODE = "SANTOS"
SANTOS_NAME = "Santos"


def _migration_applied(connection):
    exists = connection.execute(text(
        "SELECT 1 FROM schema_migration WHERE version=:version LIMIT 1"
    ), {"version": VERSION}).first()
    return exists is not None


def backup_multi_branch_database():
    """Cria backup anterior à migração, sem tocar em bancos inexistentes/em memória."""
    if db.engine.dialect.name != "sqlite":
        return None

    database_path = db.engine.url.database
    if not database_path or database_path == ":memory:":
        return None

    source_path = Path(database_path)
    if not source_path.is_file():
        return None

    inspector = inspect(db.engine)
    tables = set(inspector.get_table_names())
    if not tables:
        return None

    if "schema_migration" in tables:
        with db.engine.connect() as connection:
            if _migration_applied(connection):
                return None

    backup_dir = source_path.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.utcnow().strftime("%Y%m%dT%H%M%S%fZ")
    backup_path = backup_dir / f"pre-multibranch-v3-foundation-{stamp}.db"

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

    print(f"Backup anterior à fundação multi-filial criado em: {backup_path}")
    return backup_path


def apply_multi_branch_foundation():
    """Cria Santos, prepara vínculos e registra a versão aplicada uma única vez."""
    if db.engine.dialect.name != "sqlite":
        raise RuntimeError("A fundação multi-filial foi preparada para o SQLite atual.")

    inspector = inspect(db.engine)
    tables = set(inspector.get_table_names())
    required = {"branch", "user_branch_access", "branch_service_price", "sale_branch_assignment",
                "user", "sale", "service"}
    missing_tables = required - tables
    if missing_tables:
        raise RuntimeError(
            "Não foi possível preparar a fundação multi-filial. Tabelas ausentes: "
            + ", ".join(sorted(missing_tables))
        )

    # Lê o schema antes de abrir a transação de escrita. Isso evita uma segunda
    # conexão de inspeção enquanto o SQLite mantém o bloqueio da transação.
    user_columns = {column["name"] for column in inspect(db.engine).get_columns("user")}
    sale_columns = {column["name"] for column in inspect(db.engine).get_columns("sale")}

    with db.engine.begin() as connection:
        connection.execute(text("""
            CREATE TABLE IF NOT EXISTS schema_migration (
                version VARCHAR(100) PRIMARY KEY,
                applied_at DATETIME NOT NULL
            )
        """))
        if _migration_applied(connection):
            return False

        if "primary_branch_id" not in user_columns:
            connection.execute(text(
                "ALTER TABLE user ADD COLUMN primary_branch_id INTEGER "
                "REFERENCES branch(id) ON DELETE SET NULL"
            ))
        if "origin_branch_id" not in sale_columns:
            connection.execute(text(
                "ALTER TABLE sale ADD COLUMN origin_branch_id INTEGER "
                "REFERENCES branch(id) ON DELETE RESTRICT"
            ))
        if "responsible_branch_id" not in sale_columns:
            connection.execute(text(
                "ALTER TABLE sale ADD COLUMN responsible_branch_id INTEGER "
                "REFERENCES branch(id) ON DELETE RESTRICT"
            ))

        connection.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_user_primary_branch_id ON user(primary_branch_id)"
        ))
        connection.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_sale_origin_branch_id ON sale(origin_branch_id)"
        ))
        connection.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_sale_responsible_branch_id ON sale(responsible_branch_id)"
        ))

        now = datetime.utcnow().isoformat(sep=" ")
        connection.execute(text("""
            INSERT INTO branch (code, name, is_active, created_at)
            SELECT :code, :name, 1, :created_at
            WHERE NOT EXISTS (SELECT 1 FROM branch WHERE code=:code)
        """), {"code": SANTOS_CODE, "name": SANTOS_NAME, "created_at": now})
        santos_id = connection.execute(text(
            "SELECT id FROM branch WHERE code=:code"
        ), {"code": SANTOS_CODE}).scalar_one()

        # Administradores/gerência permanecem globais; colaboradores operacionais
        # existentes recebem Santos como filial principal inicial.
        connection.execute(text("""
            UPDATE user
            SET primary_branch_id=:branch_id
            WHERE primary_branch_id IS NULL
              AND lower(role) NOT IN ('admin', 'gerencia')
        """), {"branch_id": santos_id})

        # Todos os pedidos existentes pertencem à operação atual de Santos.
        # A origem é permanente; a filial responsável poderá mudar em etapa futura.
        connection.execute(text("""
            UPDATE sale
            SET origin_branch_id=:branch_id
            WHERE origin_branch_id IS NULL
        """), {"branch_id": santos_id})
        connection.execute(text("""
            UPDATE sale
            SET responsible_branch_id=COALESCE(
                (SELECT primary_branch_id FROM user WHERE user.id=sale.responsible_id),
                (SELECT primary_branch_id FROM user WHERE user.id=sale.seller_id),
                :branch_id
            )
            WHERE responsible_branch_id IS NULL
        """), {"branch_id": santos_id})

        # O preço atual do catálogo passa a ser o preço inicial da filial Santos.
        connection.execute(text("""
            INSERT INTO branch_service_price
                (branch_id, service_id, price, active, created_at, updated_at)
            SELECT :branch_id, service.id, service.price, service.active, :now, :now
            FROM service
            WHERE NOT EXISTS (
                SELECT 1 FROM branch_service_price AS bsp
                WHERE bsp.branch_id=:branch_id AND bsp.service_id=service.id
            )
        """), {"branch_id": santos_id, "now": now})

        # Registra a atribuição inicial para manter trilha de auditoria desde a migração.
        connection.execute(text("""
            INSERT INTO sale_branch_assignment
                (sale_id, assignment_type, from_branch_id, to_branch_id,
                 assigned_by_id, reason, created_at)
            SELECT sale.id, 'origin', NULL, :branch_id, NULL, :reason, :now
            FROM sale
            WHERE NOT EXISTS (
                SELECT 1 FROM sale_branch_assignment AS history
                WHERE history.sale_id=sale.id AND history.assignment_type='origin'
            )
        """), {
            "branch_id": santos_id,
            "reason": "Atribuição inicial à filial Santos durante a fundação multi-filial.",
            "now": now,
        })
        connection.execute(text("""
            INSERT INTO sale_branch_assignment
                (sale_id, assignment_type, from_branch_id, to_branch_id,
                 assigned_by_id, reason, created_at)
            SELECT sale.id, 'responsible', NULL, :branch_id, NULL, :reason, :now
            FROM sale
            WHERE NOT EXISTS (
                SELECT 1 FROM sale_branch_assignment AS history
                WHERE history.sale_id=sale.id AND history.assignment_type='responsible'
            )
        """), {
            "branch_id": santos_id,
            "reason": "Atribuição inicial da responsabilidade à filial Santos durante a fundação multi-filial.",
            "now": now,
        })

        unassigned_users = connection.execute(text("""
            SELECT COUNT(*) FROM user
            WHERE lower(role) NOT IN ('admin', 'gerencia') AND primary_branch_id IS NULL
        """)).scalar_one()
        unassigned_sales = connection.execute(text("""
            SELECT COUNT(*) FROM sale
            WHERE origin_branch_id IS NULL OR responsible_branch_id IS NULL
        """)).scalar_one()
        missing_prices = connection.execute(text("""
            SELECT COUNT(*) FROM service
            WHERE NOT EXISTS (
                SELECT 1 FROM branch_service_price AS bsp
                WHERE bsp.branch_id=:branch_id AND bsp.service_id=service.id
            )
        """), {"branch_id": santos_id}).scalar_one()
        if unassigned_users or unassigned_sales or missing_prices:
            raise RuntimeError(
                "Validação da fundação multi-filial falhou: "
                f"{unassigned_users} funcionário(s) sem filial, "
                f"{unassigned_sales} pedido(s) sem filial e "
                f"{missing_prices} serviço(s) sem preço inicial."
            )

        violations = connection.execute(text("PRAGMA foreign_key_check")).fetchall()
        if violations:
            raise RuntimeError(
                f"A migração multi-filial encontrou {len(violations)} violação(ões) de chave estrangeira."
            )

        connection.execute(text(
            "INSERT INTO schema_migration (version, applied_at) VALUES (:version, :applied_at)"
        ), {"version": VERSION, "applied_at": now})

    print("Fundação multi-filial aplicada: Santos, vínculos, preços iniciais e histórico.")
    return True
