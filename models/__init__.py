from extensions import db

from .user import User
from .customer import Customer, Vehicle
from .service import Service, AppSetting
from .sale import Sale, SaleItem

__all__ = [
    "db",
    "User",
    "Customer",
    "Vehicle",
    "Service",
    "AppSetting",
    "Sale",
    "SaleItem",
]