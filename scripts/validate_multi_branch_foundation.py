"""Valida a fundação multi-filial em um banco local, sempre em modo somente leitura.

Uso:
    python scripts/validate_multi_branch_foundation.py "C:\\caminho\\autoservice.db"
    python scripts/validate_multi_branch_foundation.py "C:\\caminho\\autoservice.db" --baseline "C:\\backup\\antes.db"
"""
import argparse
import sqlite3
import sys
from pathlib import Path

VERSION = "2026_12_18_multi_branch_foundation_v1"
GLOBAL_ROLES = ("admin", "gerencia")


def open_read_only(path):
    database = Path(path).expanduser().resolve()
    if not database.is_file():
        raise FileNotFoundError(f"Banco não encontrado: {database}")
    return sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)


def table_names(connection):
    return {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )
    }


def count_rows(connection, table):
    quoted = '"' + table.replace('"', '""') + '"'
    return connection.execute(f"SELECT COUNT(*) FROM {quoted}").fetchone()[0]


def main():
    parser = argparse.ArgumentParser(description="Valida a fundação multi-filial sem modificar o banco.")
    parser.add_argument("database", help="Caminho do banco local já migrado (cópia de teste).")
    parser.add_argument("--baseline", help="Opcional: backup anterior à migração para comparar contagens.")
    args = parser.parse_args()

    connection = open_read_only(args.database)
    baseline = None
    try:
        print("=== INTEGRIDADE ===")
        quick_check = connection.execute("PRAGMA quick_check").fetchall()
        foreign_key_check = connection.execute("PRAGMA foreign_key_check").fetchall()
        print("quick_check:", quick_check)
        print("foreign_key_check:", foreign_key_check)

        tables = table_names(connection)
        required_tables = {
            "schema_migration", "branch", "user_branch_access",
            "branch_service_price", "sale_branch_assignment",
            "user", "sale", "service",
        }
        missing = required_tables - tables
        if missing:
            raise RuntimeError("Tabelas ausentes: " + ", ".join(sorted(missing)))

        migration = connection.execute(
            "SELECT applied_at FROM schema_migration WHERE version=?",
            (VERSION,),
        ).fetchone()
        if not migration:
            raise RuntimeError("Versão da migração multi-filial não encontrada.")

        branches = connection.execute(
            "SELECT code, name, is_active FROM branch ORDER BY id"
        ).fetchall()
        santos = connection.execute(
            "SELECT id FROM branch WHERE code='SANTOS' AND is_active=1"
        ).fetchone()
        if not santos:
            raise RuntimeError("Filial Santos ativa não encontrada.")
        santos_id = santos[0]

        unassigned_users = connection.execute(
            "SELECT COUNT(*) FROM user WHERE lower(role) NOT IN (?, ?) AND primary_branch_id IS NULL",
            GLOBAL_ROLES,
        ).fetchone()[0]
        unassigned_sales = connection.execute(
            "SELECT COUNT(*) FROM sale WHERE origin_branch_id IS NULL OR responsible_branch_id IS NULL"
        ).fetchone()[0]
        service_count = count_rows(connection, "service")
        price_count = connection.execute(
            "SELECT COUNT(*) FROM branch_service_price WHERE branch_id=?",
            (santos_id,),
        ).fetchone()[0]
        sale_count = count_rows(connection, "sale")
        history = connection.execute(
            "SELECT assignment_type, COUNT(*) FROM sale_branch_assignment GROUP BY assignment_type ORDER BY assignment_type"
        ).fetchall()
        history_counts = dict(history)
        missing_origin_history = max(sale_count - history_counts.get("origin", 0), 0)
        missing_responsible_history = max(sale_count - history_counts.get("responsible", 0), 0)

        print("\n=== FUNDAÇÃO MULTI-FILIAL ===")
        print("Migração aplicada em:", migration[0])
        print("Filiais:", branches)
        print("Funcionários operacionais sem filial:", unassigned_users)
        print("Pedidos sem filial de origem/responsável:", unassigned_sales)
        print("Serviços:", service_count, "| preços cadastrados em Santos:", price_count)
        print("Pedidos:", sale_count, "| histórico de atribuições:", history)

        if (
            unassigned_users or unassigned_sales or service_count != price_count
            or missing_origin_history or missing_responsible_history
        ):
            raise RuntimeError(
                "Existem vínculos, preços iniciais ou históricos de atribuição incompletos."
            )
        if quick_check != [("ok",)]:
            raise RuntimeError("quick_check não retornou ok.")
        if foreign_key_check:
            raise RuntimeError("Foram encontradas violações de chaves estrangeiras.")

        if args.baseline:
            baseline = open_read_only(args.baseline)
            common_tables = (table_names(baseline) & tables) - {"schema_migration"}
            differences = []
            for table in sorted(common_tables):
                before = count_rows(baseline, table)
                after = count_rows(connection, table)
                if before != after:
                    differences.append((table, before, after))
            print("\n=== COMPARAÇÃO COM BACKUP ANTERIOR ===")
            print("Tabelas comparadas:", len(common_tables))
            print("Diferenças de quantidade:", differences)
            if differences:
                raise RuntimeError("A quantidade de registros de tabelas originais mudou.")

        print("\nRESULTADO: validação concluída com sucesso.")
        return 0
    finally:
        if baseline is not None:
            baseline.close()
        connection.close()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as error:
        print(f"FALHA NA VALIDAÇÃO: {error}", file=sys.stderr)
        sys.exit(1)
