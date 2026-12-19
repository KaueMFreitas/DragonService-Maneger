"""Funções auxiliares compartilhadas pelas rotas."""
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from functools import wraps
from flask import abort
from flask_login import current_user, login_required
from services.authorization import is_platform_admin

CENT = Decimal("0.01")


def money(value):
    """Converte valores para Decimal com duas casas, sem depender de float."""
    try:
        return Decimal(str(value or "0")).quantize(CENT, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError, TypeError):
        return Decimal("0.00")


def normalize_document(value):
    return re.sub(r"\D", "", value or "")


def normalize_identifier(value):
    return re.sub(r"[^0-9A-Za-z]", "", value or "").upper()


def admin_required(view):
    """Acesso exclusivo ao cargo Administrador; Gerência não herda poderes administrativos."""
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if not is_platform_admin(current_user):
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def can_access_sale(sale):
    from services.authorization import can_access_sale as check_sale
    return check_sale(sale)


def require_sale_access(sale):
    if not can_access_sale(sale):
        abort(403)
