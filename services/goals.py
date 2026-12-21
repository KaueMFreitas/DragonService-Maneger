"""Apuração das metas mensais por colaborador."""
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo
from sqlalchemy import func

from models import db, MonthlyGoalRecord, MonthlyGoalOverride, Sale, SaleItem
from services.settings import get_cycle_period, get_setting
from utils import money

LOCAL_ZONE = ZoneInfo("America/Sao_Paulo")


def _utc_boundary(day):
    return datetime.combine(day, time.min).replace(
        tzinfo=LOCAL_ZONE
    ).astimezone(timezone.utc).replace(tzinfo=None)


def _targets_for_user(user):
    individual = MonthlyGoalOverride.query.filter_by(user_id=user.id).first()
    if individual:
        return (
            money(individual.goal_1), money(individual.goal_2), money(individual.goal_3)
        ), "individual"
    defaults = (
        get_setting("monthly_goal_1") or "60000.00",
        get_setting("monthly_goal_2") or "65000.00",
        get_setting("monthly_goal_3") or "70000.00",
    )
    return tuple(money(value) for value in defaults), "universal"


def _level(total, targets):
    if total >= targets[2]:
        return 3
    if total >= targets[1]:
        return 2
    if total >= targets[0]:
        return 1
    return 0


def sync_monthly_goals(users, today=None):
    """Atualiza o ciclo atual e fecha registros anteriores sem reescrever seu histórico."""
    today = today or datetime.now(LOCAL_ZONE).date()
    cycle_start, cycle_end = get_cycle_period(today)
    users = [user for user in users if getattr(user, "role", None) == "vendedor"]
    user_ids = [user.id for user in users]

    now = datetime.utcnow()
    # Fecha todos os registros anteriores, inclusive de colaboradores inativos.
    previous_records = MonthlyGoalRecord.query.filter(
        MonthlyGoalRecord.cycle_start < cycle_start,
        MonthlyGoalRecord.is_closed.is_(False),
    ).all()
    for previous in previous_records:
        previous.is_closed = True
        previous.closed_at = now

    if not user_ids:
        db.session.commit()
        return [], cycle_start, cycle_end

    start_utc = _utc_boundary(cycle_start)
    end_utc = _utc_boundary(cycle_end + timedelta(days=1))
    rows = []
    for user in users:
        record = MonthlyGoalRecord.query.filter_by(
            user_id=user.id, cycle_start=cycle_start
        ).first()
        targets, source = _targets_for_user(user)
        if record is None:
            record = MonthlyGoalRecord(
                user_id=user.id, cycle_start=cycle_start, cycle_end=cycle_end,
                goal_1=targets[0], goal_2=targets[1], goal_3=targets[2],
                goal_source=source,
            )
            db.session.add(record)
            db.session.flush()

        if not record.is_closed:
            # O ciclo atual acompanha imediatamente a meta individual ou universal.
            # Registros de ciclos encerrados permanecem como fotografia histórica.
            record.goal_1, record.goal_2, record.goal_3 = targets
            record.goal_source = source

            service_totals = db.session.query(
                SaleItem.sale_id.label("sale_id"),
                func.sum(SaleItem.line_total).label("service_total"),
            ).group_by(SaleItem.sale_id).subquery()
            paid_total = db.session.query(func.coalesce(func.sum(
                service_totals.c.service_total - func.coalesce(Sale.global_discount, 0)
            ), 0)).select_from(service_totals).join(
                Sale, Sale.id == service_totals.c.sale_id
            ).filter(
                Sale.seller_id == user.id,
                Sale.status == "sold",
                Sale.payment_confirmed.is_(True),
                Sale.paid_confirmed_at.isnot(None),
                Sale.paid_confirmed_at >= start_utc,
                Sale.paid_confirmed_at < end_utc,
            ).scalar()
            record.services_paid_total = money(paid_total)
            record.achieved_level = _level(
                money(record.services_paid_total),
                (money(record.goal_1), money(record.goal_2), money(record.goal_3)),
            )
            record.updated_at = now

        targets = (money(record.goal_1), money(record.goal_2), money(record.goal_3))
        total, level = money(record.services_paid_total), record.achieved_level
        next_target = targets[level] if level < 3 else None
        remaining = max(money(next_target - total), Decimal("0.00")) if next_target is not None else Decimal("0.00")
        rows.append({
            "user": user, "record": record, "total": total,
            "achieved_level": level,
            "achievement_label": (
                ("Primeira", "Segunda", "Terceira")[level - 1] + " meta atingida"
                if level else "Em andamento"
            ),
            "next_target": next_target, "remaining": remaining,
        })

    db.session.commit()
    return rows, cycle_start, cycle_end
