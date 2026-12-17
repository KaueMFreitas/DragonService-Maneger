"""Modelos do banco de dados DragonServiceManeger.

O objeto db é definido em extensions.py e reexportado aqui para que
as rotas possam importar db e os modelos a partir do pacote models.
"""

from extensions import db
from .user import User
from .customer import Customer, Vehicle
from .service import Service, AppSetting
from .sale import Sale, SaleItem, SalePayment, SaleRefund
from .operational import OperationalJob, OperationalTask, OperationalEvent, ExtraServiceRequest, OperationalNotification

__all__ = [
    "db",
    "User",
    "Customer",
    "Vehicle",
    "Service",
    "AppSetting",
    "Sale",
    "SaleItem",
    "SalePayment",
    "SaleRefund",
    "OperationalJob",
    "OperationalTask",
    "OperationalEvent",
    "ExtraServiceRequest",
    "OperationalNotification",
]
