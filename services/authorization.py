"""Resolução central de permissões e escopo de filial."""
from datetime import datetime, time, timedelta, timezone
from functools import wraps
from zoneinfo import ZoneInfo

from flask import abort
from flask_login import current_user, login_required
from sqlalchemy import or_
from models import Permission, RolePermission, UserPermissionOverride, Sale, User, UserBranchAccess, CommissionPayment

LOCAL_ZONE = ZoneInfo("America/Sao_Paulo")


def role_slug(user=None):
    user = user or current_user
    role = getattr(user, "access_role", None)
    return role.slug if role else (getattr(user, "role", None) or "vendedor")


def is_platform_admin(user=None):
    return role_slug(user) == "admin"


def has_permission(code, user=None):
    user = user or current_user
    if not getattr(user, "is_authenticated", False) or not getattr(user, "active", False):
        return False
    if code == "commissions.settle":
        return is_platform_admin(user)
    if is_platform_admin(user):
        return True
    permission = Permission.query.filter_by(code=code).first()
    if not permission:
        return False
    override = UserPermissionOverride.query.filter_by(
        user_id=user.id, permission_id=permission.id
    ).first()
    if override:
        return override.effect == "allow"
    role = getattr(user, "access_role", None)
    if role is None or not role.is_active:
        return False
    return RolePermission.query.filter_by(
        role_id=role.id, permission_id=permission.id
    ).first() is not None


def branch_ids_for_user(user=None):
    user = user or current_user
    if is_platform_admin(user):
        return None
    # A Gerência permanece restrita às filiais vinculadas, mesmo que receba
    # uma permissão individual de consulta global por configuração legada.
    if role_slug(user) != "gerencia" and has_permission("branches.view_all", user):
        return None
    ids = set()
    primary_branch = getattr(user, "primary_branch", None)
    if primary_branch and primary_branch.is_active:
        ids.add(primary_branch.id)
    for access in getattr(user, "branch_accesses", []) or []:
        if access.branch and access.branch.is_active:
            ids.add(access.branch_id)
    return ids


def _goal_cycle_boundary(day):
    return datetime.combine(day, time.min).replace(
        tzinfo=LOCAL_ZONE
    ).astimezone(timezone.utc).replace(tzinfo=None)


def goal_seller_scope_query(query, user=None, cycle_start=None, cycle_end=None):
    """Restringe vendedores para visões consolidadas de metas.

    Como o total da meta agrega todas as filiais, um gerente só pode consultar
    vendedores vinculados exclusivamente a filiais dentro do seu próprio escopo.
    Também não expõe um ciclo que contenha vendas quitadas originadas fora desse
    escopo. Assim, o valor continua consolidado quando todas as filiais do vendedor
    estão autorizadas, sem revelar resultados de filiais externas.
    """
    user = user or current_user
    branch_ids = branch_ids_for_user(user)
    if branch_ids is None:
        return query
    if not branch_ids:
        return query.filter(User.id == -1)

    query = query.filter(
        User.primary_branch_id.in_(branch_ids)
        | User.branch_accesses.any(UserBranchAccess.branch_id.in_(branch_ids))
    )
    query = query.filter(
        or_(User.primary_branch_id.is_(None), User.primary_branch_id.in_(branch_ids))
    )
    query = query.filter(
        ~User.branch_accesses.any(UserBranchAccess.branch_id.notin_(branch_ids))
    )

    if cycle_start is not None and cycle_end is not None:
        start_utc = _goal_cycle_boundary(cycle_start)
        end_utc = _goal_cycle_boundary(cycle_end + timedelta(days=1))
        outside_scope_sales = Sale.query.filter(
            Sale.seller_id == User.id,
            Sale.status == "sold",
            Sale.payment_confirmed.is_(True),
            Sale.paid_confirmed_at.isnot(None),
            Sale.paid_confirmed_at >= start_utc,
            Sale.paid_confirmed_at < end_utc,
            or_(Sale.origin_branch_id.is_(None), Sale.origin_branch_id.notin_(branch_ids)),
        ).exists()
        query = query.filter(~outside_scope_sales)

    return query


def branch_scope_query(query, user=None):
    """Limita consultas por filial sem depender da permissão específica do módulo."""
    user = user or current_user
    branch_ids = branch_ids_for_user(user)
    if branch_ids is None:
        return query
    if not branch_ids:
        return query.filter(Sale.id == -1)
    return query.filter(
        Sale.responsible_branch_id.in_(branch_ids)
        | ((Sale.responsible_branch_id.is_(None)) & Sale.origin_branch_id.in_(branch_ids))
    )


def branch_origin_scope_query(query, user=None):
    """Limita consultas de comissões à filial de origem permanente da venda."""
    user = user or current_user
    branch_ids = branch_ids_for_user(user)
    if branch_ids is None:
        return query
    if not branch_ids:
        return query.filter(Sale.id == -1)
    return query.filter(Sale.origin_branch_id.in_(branch_ids))


def commission_branch_scope_query(query, user=None):
    """Limita comissões pela filial principal atual do titular, sem alterar a origem da venda."""
    user = user or current_user
    branch_ids = branch_ids_for_user(user)
    if branch_ids is None:
        return query
    if not branch_ids:
        return query.filter(Sale.id == -1)
    return query.join(User, Sale.commission_user_id == User.id).filter(
        User.primary_branch_id.in_(branch_ids)
    )


def commission_payment_branch_scope_query(query, user=None):
    """Limita quitações pela filial atual do funcionário, preservando a filial histórica dos itens."""
    user = user or current_user
    branch_ids = branch_ids_for_user(user)
    if branch_ids is None:
        return query
    if not branch_ids:
        return query.filter(CommissionPayment.id == -1)
    return query.join(User, CommissionPayment.employee_id == User.id).filter(
        User.primary_branch_id.in_(branch_ids)
    )


def branch_movement_scope_query(query, movement_model, user=None):
    """Filtra recebimentos/estornos pela filial imutável do lançamento financeiro."""
    user = user or current_user
    branch_ids = branch_ids_for_user(user)
    if branch_ids is None:
        return query
    if not branch_ids:
        return query.filter(movement_model.id == -1)
    return query.filter(movement_model.branch_id.in_(branch_ids))


def can_access_branch(branch_id, user=None):
    if not branch_id:
        return False
    ids = branch_ids_for_user(user)
    return True if ids is None else branch_id in ids


def can_access_sale(sale, user=None):
    user = user or current_user
    if not getattr(user, "is_authenticated", False):
        return False
    if is_platform_admin(user):
        return True
    branch_ids = branch_ids_for_user(user)
    current_branch = sale.responsible_branch_id or sale.origin_branch_id
    if branch_ids is not None and current_branch not in branch_ids:
        is_responsible_seller = (
            role_slug(user) == "vendedor"
            and has_permission("sales.view_own", user)
            and sale.responsible_id == user.id
        )
        if not is_responsible_seller:
            return False
    if has_permission("sales.view_all", user):
        return True
    return has_permission("sales.view_own", user) and user.id in {
        sale.seller_id, sale.responsible_id
    }


def sale_scope_query(query, user=None):
    user = user or current_user
    if is_platform_admin(user):
        return query
    branch_ids = branch_ids_for_user(user)
    if branch_ids is not None:
        if not branch_ids:
            if role_slug(user) == "vendedor" and has_permission("sales.view_own", user):
                return query.filter(Sale.responsible_id == user.id)
            return query.filter(Sale.id == -1)
        branch_filter = (
            Sale.responsible_branch_id.in_(branch_ids)
            | ((Sale.responsible_branch_id.is_(None)) & Sale.origin_branch_id.in_(branch_ids))
        )
        if role_slug(user) == "vendedor" and has_permission("sales.view_own", user):
            branch_filter = branch_filter | (Sale.responsible_id == user.id)
        query = query.filter(branch_filter)
    if has_permission("sales.view_all", user):
        return query
    if has_permission("sales.view_own", user):
        return query.filter(
            (Sale.seller_id == user.id) | (Sale.responsible_id == user.id)
        )
    return query.filter(Sale.id == -1)


def report_export_required(code):
    """Permite exportações somente a perfis não vendedores com a permissão exigida."""
    def decorator(view):
        @wraps(view)
        @login_required
        def wrapped(*args, **kwargs):
            if role_slug() == "vendedor" or not has_permission(code):
                abort(403)
            return view(*args, **kwargs)
        return wrapped
    return decorator


def permission_required(code):
    def decorator(view):
        @wraps(view)
        @login_required
        def wrapped(*args, **kwargs):
            if not has_permission(code):
                abort(403)
            return view(*args, **kwargs)
        return wrapped
    return decorator
