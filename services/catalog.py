"""Regras centralizadas do catálogo e dos preços por filial."""
from decimal import Decimal

from models import db, Branch, BranchServicePrice, Service, ServicePriceHistory


def ensure_branch_service_prices(branch, changed_by_id=None):
    """Cria na nova filial os preços padrão de todos os serviços cadastrados."""
    services = Service.query.order_by(Service.id).all()
    for service in services:
        row = BranchServicePrice.query.filter_by(
            branch_id=branch.id, service_id=service.id
        ).first()
        if row is None:
            row = BranchServicePrice(
                branch_id=branch.id,
                service_id=service.id,
                price=service.price,
                active=service.active,
                uses_default_price=True,
            )
            db.session.add(row)
    return len(services)


def create_service_prices_for_all_branches(service):
    """Aplica o preço inicial do serviço a todas as filiais reais já cadastradas."""
    branches = Branch.query.order_by(Branch.id).all()
    for branch in branches:
        db.session.add(BranchServicePrice(
            branch_id=branch.id,
            service_id=service.id,
            price=service.price,
            active=service.active,
            uses_default_price=True,
        ))
    return len(branches)


def update_service_default_price(service, new_price, changed_by_id=None):
    """Atualiza o padrão e sincroniza apenas filiais que ainda o acompanham."""
    new_price = Decimal(new_price).quantize(Decimal("0.01"))
    previous_default = Decimal(service.price).quantize(Decimal("0.01"))
    if previous_default == new_price:
        return 0

    service.price = new_price
    db.session.add(ServicePriceHistory(
        service_id=service.id,
        branch_id=None,
        changed_by_id=changed_by_id,
        change_type="default",
        previous_price=previous_default,
        new_price=new_price,
    ))

    synchronized = 0
    rows = BranchServicePrice.query.filter_by(
        service_id=service.id, uses_default_price=True
    ).all()
    for row in rows:
        previous = Decimal(row.price).quantize(Decimal("0.01"))
        if previous == new_price:
            continue
        row.price = new_price
        db.session.add(ServicePriceHistory(
            service_id=service.id,
            branch_id=row.branch_id,
            changed_by_id=changed_by_id,
            change_type="default_sync",
            previous_price=previous,
            new_price=new_price,
        ))
        synchronized += 1
    return synchronized


def set_branch_service_price(service, branch, new_price, changed_by_id=None):
    """Define preço personalizado para uma filial sem afetar as demais."""
    new_price = Decimal(new_price).quantize(Decimal("0.01"))
    row = BranchServicePrice.query.filter_by(
        branch_id=branch.id, service_id=service.id
    ).first()
    if row is None:
        row = BranchServicePrice(
            branch_id=branch.id, service_id=service.id,
            price=service.price, active=service.active, uses_default_price=True,
        )
        db.session.add(row)
        db.session.flush()

    previous = Decimal(row.price).quantize(Decimal("0.01"))
    was_default = row.uses_default_price
    row.price = new_price
    row.uses_default_price = False
    if previous != new_price or was_default:
        db.session.add(ServicePriceHistory(
            service_id=service.id,
            branch_id=branch.id,
            changed_by_id=changed_by_id,
            change_type="branch",
            previous_price=previous,
            new_price=new_price,
        ))
    return row


def reset_branch_service_price(service, branch, changed_by_id=None):
    """Faz a filial voltar a acompanhar o preço padrão vigente."""
    row = BranchServicePrice.query.filter_by(
        branch_id=branch.id, service_id=service.id
    ).first()
    if row is None:
        row = BranchServicePrice(
            branch_id=branch.id, service_id=service.id,
            price=service.price, active=service.active, uses_default_price=True,
        )
        db.session.add(row)
        return row

    previous = Decimal(row.price).quantize(Decimal("0.01"))
    current_default = Decimal(service.price).quantize(Decimal("0.01"))
    if previous != current_default or not row.uses_default_price:
        db.session.add(ServicePriceHistory(
            service_id=service.id,
            branch_id=branch.id,
            changed_by_id=changed_by_id,
            change_type="reset_default",
            previous_price=previous,
            new_price=current_default,
        ))
    row.price = current_default
    row.uses_default_price = True
    return row
