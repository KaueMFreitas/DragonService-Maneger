"""Valida o catálogo multi-filial em um banco local, sempre em modo somente leitura.

Uso:
    python scripts/validate_service_catalog.py "C:\\caminho\\autoservice.db"
"""
import argparse
import sqlite3
import sys
from pathlib import Path

VERSION = "2026_12_19_service_catalog_branch_prices_v1"


def open_read_only(path):
    database = Path(path).expanduser().resolve()
    if not database.is_file():
        raise FileNotFoundError(f"Banco não encontrado: {database}")
    return sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)


def main():
    parser = argparse.ArgumentParser(description="Valida catálogo e preços por filial sem modificar o banco.")
    parser.add_argument("database", help="Caminho do banco local já migrado (cópia de teste).")
    args = parser.parse_args()

    connection = open_read_only(args.database)
    try:
        quick_check = connection.execute("PRAGMA quick_check").fetchall()
        foreign_key_check = connection.execute("PRAGMA foreign_key_check").fetchall()
        tables = {
            row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        }
        required = {
            "schema_migration", "branch", "service", "branch_service_price",
            "service_price_history", "sale_item",
        }
        missing = required - tables
        if missing:
            raise RuntimeError("Tabelas ausentes: " + ", ".join(sorted(missing)))

        migration = connection.execute(
            "SELECT applied_at FROM schema_migration WHERE version=?", (VERSION,)
        ).fetchone()
        if not migration:
            raise RuntimeError("Migração do catálogo multi-filial não encontrada.")

        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(branch_service_price)")
        }
        if "uses_default_price" not in columns:
            raise RuntimeError("Coluna uses_default_price ausente.")

        missing_prices = connection.execute("""
            SELECT COUNT(*)
            FROM branch CROSS JOIN service
            LEFT JOIN branch_service_price
              ON branch_service_price.branch_id=branch.id
             AND branch_service_price.service_id=service.id
            WHERE branch_service_price.id IS NULL
        """).fetchone()[0]
        unsynchronized_defaults = connection.execute("""
            SELECT COUNT(*)
            FROM branch_service_price
            JOIN service ON service.id=branch_service_price.service_id
            WHERE branch_service_price.uses_default_price=1
              AND branch_service_price.price<>service.price
        """).fetchone()[0]
        duplicate_prices = connection.execute("""
            SELECT COUNT(*) FROM (
                SELECT branch_id, service_id
                FROM branch_service_price
                GROUP BY branch_id, service_id
                HAVING COUNT(*) > 1
            )
        """).fetchone()[0]
        orphan_history = connection.execute("""
            SELECT COUNT(*) FROM service_price_history
            LEFT JOIN service ON service.id=service_price_history.service_id
            WHERE service.id IS NULL
        """).fetchone()[0]
        branch_count = connection.execute("SELECT COUNT(*) FROM branch").fetchone()[0]
        service_count = connection.execute("SELECT COUNT(*) FROM service").fetchone()[0]
        price_count = connection.execute("SELECT COUNT(*) FROM branch_service_price").fetchone()[0]
        custom_count = connection.execute(
            "SELECT COUNT(*) FROM branch_service_price WHERE uses_default_price=0"
        ).fetchone()[0]
        history_count = connection.execute(
            "SELECT COUNT(*) FROM service_price_history"
        ).fetchone()[0]

        print("=== CATÁLOGO MULTI-FILIAL ===")
        print("Migração aplicada em:", migration[0])
        print("Filiais:", branch_count, "| serviços:", service_count)
        print("Combinações de preço:", price_count, "| preços personalizados:", custom_count)
        print("Registros de histórico:", history_count)
        print("Combinações sem preço:", missing_prices)
        print("Preços padrão fora de sincronia:", unsynchronized_defaults)
        print("Combinações duplicadas:", duplicate_prices)
        print("Históricos sem serviço:", orphan_history)
        print("quick_check:", quick_check)
        print("foreign_key_check:", foreign_key_check)

        if missing_prices or unsynchronized_defaults or duplicate_prices or orphan_history:
            raise RuntimeError("Foram encontradas inconsistências no catálogo multi-filial.")
        if quick_check != [("ok",)]:
            raise RuntimeError("quick_check não retornou ok.")
        if foreign_key_check:
            raise RuntimeError("Foram encontradas violações de chaves estrangeiras.")

        print("\nRESULTADO: validação do catálogo concluída com sucesso.")
        return 0
    finally:
        connection.close()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as error:
        print(f"FALHA NA VALIDAÇÃO: {error}", file=sys.stderr)
        sys.exit(1)
