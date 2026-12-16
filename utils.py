"""Funções auxiliares compartilhadas pelas rotas."""
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from functools import wraps
from flask import abort
from flask_login import current_user, login_required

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
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if not current_user.is_admin:
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def can_access_sale(sale):
    return current_user.is_admin or sale.seller_id == current_user.id


def require_sale_access(sale):
    if not can_access_sale(sale):
        abort(403)
