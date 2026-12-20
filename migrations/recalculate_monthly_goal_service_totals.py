"""Corrige uma única vez a apuração dos ciclos históricos de metas usando somente serviços pagos."""

import sqlite3
from datetime import date, datetime, time, timezone
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import inspect, text
from extensions import db

VERSION = "2026_12_20_monthly_goal_service_totals_v1"
LOCAL_ZONE = ZoneInfo("America/Sao_Paulo")


def _utc_boundary(day):
    return datetime.combine(day, time.min).replace(
        tzinfo=LOCAL_ZONE
    ).astimezone(timezone.utc).replace(tzinfo=None)


def _money(value):
    return Decimal(str(value or 0)).quantize(Decimal("0.01"))


def _achieved_level(total, goal_1, goal_2, goal_3):
    if total >= _money(goal_3):
        return 3
    if total >= _money(goal_2):
        return 2
    if total >= _money(goal_1):
        return 1
    return 0


def apply_monthly_goal_service_totals_migration():
    """Recalcula somente o realizado e seu nível derivado nos ciclos já encerrados."""
    if db.engine.dialect.name != "sqlite":
        raise RuntimeError("A correção histórica das metas foi preparada para SQLite.")

    inspector = inspect(db.engine)
    tables = set(inspector.get_table_names())
    required = {"monthly_goal_record", "sale", "sale_item", "app_setting"}
    missing = required - tables
    if missing:
        raise RuntimeError(
            "Correção histórica das metas interrompida. Tabelas ausentes: "
            + ", ".join(sorted(missing))
        )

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

        today = datetime.now(LOCAL_ZONE).date()
        records = connection.execute(text("""
            SELECT id, user_id, cycle_start, cycle_end,
                   goal_1, goal_2, goal_3
            FROM monthly_goal_record
            WHERE cycle_end < :today
            ORDER BY cycle_start, user_id
        """), {"today": today.isoformat()}).mappings().all()

    if records:
        database_path = db.engine.url.database
        if not database_path or database_path == ":memory:":
            raise RuntimeError(
                "Não foi possível criar backup da correção histórica: banco SQLite sem caminho físico."
            )
        source_path = Path(database_path).resolve()
        if not source_path.is_file():
            raise RuntimeError(
                f"Banco SQLite não encontrado para backup: {source_path}"
            )
        backup_dir = source_path.parent / "backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.utcnow().strftime("%Y%m%dT%H%M%S%fZ")
        backup_path = backup_dir / f"pre-monthly-goal-service-totals-{stamp}.db"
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
        print(f"Backup anterior à correção histórica das metas criado em: {backup_path}")

    updated_at = datetime.utcnow()
    with db.engine.begin() as connection:
        # Soma os valores históricos das linhas de serviço, já descontados os
        # descontos por item, e deduz o desconto global uma única vez por pedido.
        # SaleItem representa exclusivamente linhas de serviços no modelo atual.
        for record in records:
            start_utc = _utc_boundary(date.fromisoformat(record["cycle_start"]))
            end_utc = _utc_boundary(date.fromisoformat(record["cycle_end"]) + __import__("datetime").timedelta(days=1))
            total_value = connection.execute(text("""
                SELECT COALESCE(SUM(
                    CASE
                        WHEN item_totals.service_total - COALESCE(s.global_discount, 0) > 0
                        THEN item_totals.service_total - COALESCE(s.global_discount, 0)
                        ELSE 0
                    END
                ), 0)
                FROM sale AS s
                JOIN (
                    SELECT sale_id, SUM(line_total) AS service_total
                    FROM sale_item
                    GROUP BY sale_id
                ) AS item_totals ON item_totals.sale_id = s.id
                WHERE s.seller_id = :seller_id
                  AND s.status = 'sold'
                  AND s.payment_confirmed = 1
                  AND s.paid_confirmed_at IS NOT NULL
                  AND s.paid_confirmed_at >= :start_utc
                  AND s.paid_confirmed_at < :end_utc
            """), {
                "seller_id": record["user_id"],
                "start_utc": start_utc,
                "end_utc": end_utc,
            }).scalar_one()

            total = _money(total_value)
            level = _achieved_level(
                total, record["goal_1"], record["goal_2"], record["goal_3"]
            )
            connection.execute(text("""
                UPDATE monthly_goal_record
                SET services_paid_total = :total,
                    achieved_level = :level,
                    updated_at = :updated_at
                WHERE id = :record_id
            """), {
                "total": str(total),
                "level": level,
                "updated_at": updated_at,
                "record_id": record["id"],
            })

        connection.execute(text("""
            INSERT INTO schema_migration (version, applied_at)
            VALUES (:version, :applied_at)
        """), {
            "version": VERSION,
            "applied_at": updated_at,
        })

    print(
        "Correção histórica das metas concluída: "
        f"{len(records)} ciclo(s) recalculado(s); metas e demais dados preservados."
    )
    return True
