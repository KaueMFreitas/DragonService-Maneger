"""Modelos do banco de dados DragonServiceManeger.

O objeto db é definido em extensions.py e reexportado aqui para que
as rotas possam importar db e os modelos a partir do pacote models.
"""

from extensions import db
from .branch import Branch, UserBranchAccess, UserBranchAccessHistory, BranchServicePrice, SaleBranchAssignment
from .user import User
from .permissions import Role, Permission, RolePermission, UserPermissionOverride, PermissionAuditLog
from .customer import Customer, Vehicle
from .service import Service, ServicePriceHistory, AppSetting
from .sale import Sale, SaleItem, SalePayment, SaleRefund, SaleReopenRequest, SaleCommissionHistory, SaleResponsibilityRequest, SaleDiscount, SaleDeliveryConfirmation
from .commission import CommissionPayment, CommissionPaymentItem
from .goals import MonthlyGoalRecord, MonthlyGoalOverride
from .operational import OperationalJob, OperationalTask, OperationalEvent, OperationalNotification

__all__ = [
    "db",
    "Branch",
    "UserBranchAccess",
    "UserBranchAccessHistory",
    "BranchServicePrice",
    "SaleBranchAssignment",
    "User",
    "Role",
    "Permission",
    "RolePermission",
    "UserPermissionOverride",
    "PermissionAuditLog",
    "Customer",
    "Vehicle",
    "Service",
    "ServicePriceHistory",
    "AppSetting",
    "Sale",
    "SaleItem",
    "SalePayment",
    "SaleRefund",
    "SaleReopenRequest",
    "SaleCommissionHistory",
    "SaleResponsibilityRequest",
    "SaleDiscount",
    "SaleDeliveryConfirmation",
    "CommissionPayment",
    "CommissionPaymentItem",
    "MonthlyGoalRecord",
    "MonthlyGoalOverride",
    "OperationalJob",
    "OperationalTask",
    "OperationalEvent",
    "OperationalNotification",
]
