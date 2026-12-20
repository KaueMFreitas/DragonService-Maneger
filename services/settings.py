"""Leitura e gravação das configurações do sistema e do ciclo mensal."""
from datetime import date, timedelta
from extensions import db
from models import AppSetting

DEFAULTS = {
    "commission_etu": "0.00",
    "commission_eto": "0.00",
    "commission_etn": "5.00",
    "commission_etr": "10.00",
    "monthly_goal_1": "60000.00",
    "monthly_goal_2": "65000.00",
    "monthly_goal_3": "70000.00",
}


def get_setting(key):
    item = AppSetting.query.filter_by(key=key).first()
    return item.value if item else DEFAULTS.get(key, "")


def set_setting(key, value):
    item = AppSetting.query.filter_by(key=key).first()
    if item is None:
        item = AppSetting(key=key, value=str(value))
        db.session.add(item)
    else:
        item.value = str(value)
    return item


def get_cycle_period(today=None):
    """Retorna o ciclo mensal único vigente, definido pelo dia de início configurado."""
    today = today or date.today()
    try:
        cycle_day = int(get_setting("cycle_start_day") or 1)
    except (TypeError, ValueError):
        cycle_day = 1
    cycle_day = max(1, min(31, cycle_day))

    def month_start(year, month):
        next_month = 1 if month == 12 else month + 1
        next_year = year + (month == 12)
        last_day = (date(next_year, next_month, 1) - timedelta(days=1)).day
        return date(year, month, min(cycle_day, last_day))

    start = month_start(today.year, today.month)
    if today < start:
        previous_month = 12 if today.month == 1 else today.month - 1
        previous_year = today.year - 1 if today.month == 1 else today.year
        start = month_start(previous_year, previous_month)
    next_month = 1 if start.month == 12 else start.month + 1
    next_year = start.year + (start.month == 12)
    end = month_start(next_year, next_month) - timedelta(days=1)
    return start, end
