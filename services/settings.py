"""Leitura e gravação das configurações do sistema."""
from extensions import db
from models import AppSetting

DEFAULTS = {
    "commission_street": "10.00",
    "commission_dealership": "5.00",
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
