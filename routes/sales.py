"""Pedidos: cada pedido agrupa vários serviços contratados pelo cliente."""
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo
import re

from flask import (
    Blueprint, render_template, request, redirect, url_for, flash,
    current_app, send_file, jsonify, abort
)
from flask_login import login_required, current_user
from sqlalchemy import and_, or_, func

from models import db, Sale, SaleItem, SalePayment, SaleRefund, SaleReopenRequest, SaleCommissionHistory, SaleResponsibilityRequest, SaleDiscount, SaleDeliveryConfirmation, Customer, Vehicle, Service, User, UserBranchAccess, OperationalNotification, OperationalJob, OperationalEvent, Branch, BranchServicePrice, SaleBranchAssignment
from services.financials import sale_amounts, refresh_sale_financial_state, start_new_payment_cycle
from utils import money, admin_required
from services.authorization import has_permission, is_platform_admin, permission_required, can_access_sale as user_can_access_sale, sale_scope_query, branch_scope_query, branch_ids_for_user, can_access_branch, role_slug
from services.settings import get_setting
from services.pdf_generator import create_sale_pdf

bp = Blueprint("sales", __name__, url_prefix="/vendas")
PAYMENT_METHODS = {"cash", "pix", "credit", "debit"}


def parse_date(value):
    if not value:
        return None
    return datetime.strptime(value, "%Y-%m-%d").date()


def can_manage_order(order):
    """Aplica permissão de ação e escopo de filial em um único ponto."""
    if not user_can_access_sale(order):
        return False
    return has_permission("sales.manage") or (
        has_permission("sales.manage_own")
        and current_user.id in {order.responsible_id, order.seller_id}
    )


def can_confirm_delivery_order(order):
    """Vendedor responsável ou administrador/gerente autorizado à filial confirma a entrega."""
    if not user_can_access_sale(order):
        return False

    role = role_slug()
    if role == "admin":
        return True
    if role == "gerencia":
        branch_id = order.responsible_branch_id or order.origin_branch_id
        return can_access_branch(branch_id)
    if role == "vendedor":
        return current_user.id == (order.responsible_id or order.seller_id)
    return False


def _user_linked_to_branch(user, branch_id):
    """Administradores globais atuam em qualquer filial; demais cargos exigem vínculo explícito."""
    if not user or not branch_id:
        return False
    if is_platform_admin(user):
        return True
    if user.primary_branch_id == branch_id:
        return True
    return any(access.branch_id == branch_id for access in (user.branch_accesses or []))


def _branch_transfer_approvers(branch_id):
    """Gerentes/Administradores autorizados e explicitamente vinculados ao destino."""
    recipients = []
    for user in User.query.filter_by(active=True).all():
        if has_permission("sales.branch_transfer.approve", user) and _user_linked_to_branch(user, branch_id):
            recipients.append(user)
    return recipients


def _can_approve_discount(user, branch_id):
    """Somente Gerência vinculada à filial ou Administrador global pode aprovar."""
    if not user or not getattr(user, "active", False):
        return False
    role = getattr(getattr(user, "access_role", None), "slug", None) or getattr(user, "role", None)
    return (
        role in ("admin", "gerencia")
        and has_permission("sales.discount.approve", user)
        and _user_linked_to_branch(user, branch_id)
    )


def _discount_approvers(branch_id):
    """Lista Gerência da filial e Administradores globais aptos a aprovar."""
    return [
        user for user in User.query.filter_by(active=True).all()
        if _can_approve_discount(user, branch_id)
    ]


def _apply_sale_discount(discount, actor, approved=False):
    """Aplica o desconto sem reescrever pagamentos, estornos ou comissões já quitadas."""
    order = discount.sale
    previous_total = money(order.total)
    if discount.amount <= 0 or money(discount.amount) > previous_total:
        raise ValueError("O desconto não pode ser maior que o valor atual do pedido.")

    previous_commission = money(order.commission_amount)
    order.global_discount = money(order.global_discount) + money(discount.amount)
    order.total = money(previous_total - money(discount.amount))
    discount.previous_total = previous_total
    discount.new_total = money(order.total)
    discount.reviewed_by_id = actor.id if approved else discount.reviewed_by_id
    discount.reviewed_at = datetime.utcnow() if approved else discount.reviewed_at
    discount.applied_at = datetime.utcnow()
    discount.status = "approved" if approved else "applied"

    refresh_sale_financial_state(order)
    if money(order.commission_amount) != previous_commission:
        db.session.add(SaleCommissionHistory(
            sale_id=order.id,
            created_by_id=actor.id,
            reason="Comissão recalculada após aplicação de desconto autorizado.",
            commission_rate=money(order.commission_rate),
            previous_total=previous_total,
            new_total=money(order.total),
            previous_amount=previous_commission,
            new_amount=money(order.commission_amount),
        ))


def _apply_branch_transfer(item, actor, final_status):
    order = item.sale
    previous_branch_id = order.responsible_branch_id or order.origin_branch_id
    destination_id = item.destination_branch_id
    order.responsible_branch_id = destination_id
    # A pessoa que solicitou a transferência continua responsável pelo pedido.
    # O aprovador registra a decisão, mas não toma a responsabilidade do solicitante.
    requester_id = item.requested_by_id or actor.id
    order.responsible_id = requester_id
    # Libera a atribuição operacional da filial anterior para nova distribuição.
    operational_job = OperationalJob.query.filter_by(sale_id=order.id).first()
    if operational_job:
        operational_job.responsible_id = None
        operational_job.updated_by_id = actor.id
        db.session.add(OperationalEvent(
            job_id=operational_job.id, actor_id=actor.id,
            event_type="branch_transfer",
            description=f"Pedido transferido da filial #{previous_branch_id or 'não identificada'} para a filial #{destination_id}. A responsabilidade operacional foi liberada para nova atribuição.",
        ))
    item.previous_branch_id = previous_branch_id
    item.new_responsible_id = requester_id
    item.reviewed_by_id = actor.id
    item.reviewed_at = datetime.utcnow()
    item.status = final_status
    db.session.add(SaleBranchAssignment(
        sale_id=order.id,
        assignment_type="responsible",
        from_branch_id=previous_branch_id,
        to_branch_id=destination_id,
        assigned_by_id=actor.id,
        reason=item.reason,
    ))


def _ensure_etr_commission_notification(order):
    """Sincroniza lembretes ETR com a situação financeira atual do pedido."""
    eligible = (
        order.customer_type == "ETR"
        and order.status == "sold"
        and order.delivered
        and order.payment_confirmed
        and not order.commission_paid
        and money(order.commission_amount) > 0
    )
    existing = OperationalNotification.query.filter_by(
        sale_id=order.id, kind="etr_commission_pending", resolved_at=None
    ).all()
    if not eligible:
        for notification in existing:
            notification.resolved_at = datetime.utcnow()
        return
    if existing:
        return
    recipients = User.query.filter(
        User.active.is_(True),
        or_(User.role.in_(("admin", "gerencia")), User.can_manage_reopens.is_(True)),
    ).all()
    for recipient in recipients:
        db.session.add(OperationalNotification(
            recipient_id=recipient.id,
            sale_id=order.id,
            title="ETR aguardando comissão",
            message=f"A comissão do serviço ETR no pedido #{order.id} está pendente de pagamento.",
            kind="etr_commission_pending",
        ))


def _notify_reopen_approved(order, actor):
    """Notifica o vendedor responsável quando a reabertura é autorizada."""
    responsible_id = order.responsible_id or order.seller_id
    if responsible_id and responsible_id != actor.id:
        db.session.add(OperationalNotification(
            recipient_id=responsible_id,
            sale_id=order.id,
            title="Reabertura autorizada",
            message=f"A gerência autorizou a reabertura do pedido #{order.id}. Consulte o histórico para ver o motivo e a decisão.",
            kind="reopen_approved",
        ))


def _notify_reopen_requested(reopen_request):
    """Notifica cada administrador/gerente sobre a nova solicitação, sem duplicar destinatários."""
    recipients = User.query.filter(
        User.active.is_(True),
        or_(User.role.in_(("admin", "gerencia")), User.can_manage_reopens.is_(True)),
    ).all()
    seller_name = reopen_request.requested_by.display_name if reopen_request.requested_by else "Um vendedor"
    for recipient in recipients:
        if recipient.id == reopen_request.requested_by_id:
            continue
        db.session.add(OperationalNotification(
            recipient_id=recipient.id,
            sale_id=reopen_request.sale_id,
            title="Nova solicitação de reabertura",
            message=f"{seller_name} solicitou a reabertura do pedido #{reopen_request.sale_id}. Aguardando sua análise.",
            kind="reopen_requested",
        ))


def _initial_form_context(order=None, form_data=None):
    """Prepara dados de reexibição sem carregar listas enormes de clientes/serviços."""
    form_data = form_data or {}
    customer_id = form_data.get("customer_id") or (order.customer_id if order else None)
    vehicle_id = form_data.get("vehicle_id") or (order.vehicle_id if order else None)
    try:
        customer_id = int(customer_id) if customer_id else None
    except (TypeError, ValueError):
        customer_id = None
    try:
        vehicle_id = int(vehicle_id) if vehicle_id else None
    except (TypeError, ValueError):
        vehicle_id = None
    customer = db.session.get(Customer, customer_id) if customer_id else None
    vehicle = db.session.get(Vehicle, vehicle_id) if vehicle_id else None

    if not customer and order:
        customer = order.customer
    if not vehicle and order:
        vehicle = order.vehicle

    if form_data:
        service_ids = form_data.getlist("service_id[]")
        item_ids = form_data.getlist("item_id[]")
        labels = form_data.getlist("service_label[]")
        quantities = form_data.getlist("quantity[]")
        prices = form_data.getlist("unit_price[]")
        discounts = form_data.getlist("item_discount[]")
        courtesies = form_data.getlist("item_courtesy[]")
        count = max(len(service_ids), len(item_ids), len(labels), len(quantities), len(prices), len(discounts), len(courtesies))
        initial_items = []
        for index in range(count):
            sid = service_ids[index] if index < len(service_ids) else ""
            iid = item_ids[index] if index < len(item_ids) else ""
            label = labels[index] if index < len(labels) else ""
            existing = db.session.get(SaleItem, int(iid)) if iid.isdigit() else None
            service = db.session.get(Service, int(sid)) if sid.isdigit() else None
            initial_items.append({
                "item_id": iid,
                "service_id": sid,
                "service_name": label or (existing.service_name if existing else service.name if service else ""),
                "unit_price": prices[index] if index < len(prices) else str(existing.unit_price if existing else service.price if service else 0),
                "quantity": str(existing.quantity if existing and ((sid and str(existing.service_id or "") == sid) or (not sid and not existing.service_id and label == existing.service_name)) else 1),
                "discount_amount": discounts[index] if index < len(discounts) else "0",
                "is_courtesy": index < len(courtesies) and courtesies[index] in ("1", "on", "true"),
            })
    elif order:
        initial_items = [{
            "item_id": item.id,
            "service_id": item.service_id or "",
            "service_name": item.service_name,
            "unit_price": str(item.unit_price),
            "quantity": item.quantity,
            "discount_amount": str(item.discount_amount),
            "is_courtesy": bool(getattr(item, "is_courtesy", False)),
            "courtesy_reason": getattr(item, "courtesy_reason", "") or "",
        } for item in order.items]
    else:
        initial_items = []

    defaults = {
        "customer_type": order.customer_type if order else "",
        "purchase_date": order.purchase_date.isoformat() if order else date.today().isoformat(),
        "delivery_date": order.delivery_date.isoformat() if order and order.delivery_date else date.today().isoformat(),
        "global_discount": str(order.global_discount if order else "0"),
        "notes": order.notes if order else "",
    }
    for key in defaults:
        if key in form_data:
            defaults[key] = form_data.get(key, "")

    vehicles = customer.vehicles if customer else []
    show_branch_selector = bool(order is None and is_platform_admin())
    available_branches = (
        Branch.query.filter_by(is_active=True).order_by(Branch.name.asc(), Branch.id.asc()).all()
        if show_branch_selector else []
    )
    selected_branch_id = None
    if show_branch_selector:
        raw_branch_id = form_data.get("branch_id")
        try:
            selected_branch_id = int(raw_branch_id) if raw_branch_id else None
        except (TypeError, ValueError):
            selected_branch_id = None
        if selected_branch_id not in {branch.id for branch in available_branches}:
            selected_branch_id = None

    return render_template(
        "sale_form.html", order=order, form_data=defaults,
        initial_customer=customer, initial_vehicle=vehicle,
        initial_vehicles=vehicles, initial_items=initial_items,
        show_branch_selector=show_branch_selector,
        available_branches=available_branches,
        selected_branch_id=selected_branch_id,
    )


def _service_branch_for_order(order=None):
    """Retorna a filial efetiva do pedido ou a filial principal do vendedor."""
    if order is not None:
        branch_id = order.responsible_branch_id or order.origin_branch_id
        branch = db.session.get(Branch, branch_id) if branch_id else None
        if not branch or not branch.is_active or not can_access_branch(branch.id):
            return None
        return branch

    branch = db.session.get(Branch, current_user.primary_branch_id) if current_user.primary_branch_id else None
    if not branch or not branch.is_active:
        active_branches = Branch.query.filter_by(is_active=True).order_by(Branch.id).all()
        branch = active_branches[0] if len(active_branches) == 1 else None
    if branch and not can_access_branch(branch.id):
        return None
    return branch


def _read_order_lines(form, order=None):
    """Valida as linhas. Preço/descrição históricos são preservados ao editar."""
    service_ids = form.getlist("service_id[]")
    item_ids = form.getlist("item_id[]")
    labels = form.getlist("service_label[]")
    quantities = form.getlist("quantity[]")
    prices = form.getlist("unit_price[]")
    discounts = form.getlist("item_discount[]")
    courtesies = form.getlist("item_courtesy[]")

    lengths = {len(service_ids), len(item_ids), len(labels), len(quantities), len(prices), len(discounts), len(courtesies)}
    if len(lengths) != 1:
        raise ValueError("As linhas de serviços estão incompletas. Confira o pedido.")

    existing_items = {item.id: item for item in order.items} if order else {}
    if order is not None:
        order_branch = _service_branch_for_order(order)
    elif is_platform_admin():
        try:
            selected_branch_id = int(form.get("branch_id", "0"))
        except (TypeError, ValueError):
            selected_branch_id = 0
        order_branch = db.session.get(Branch, selected_branch_id) if selected_branch_id else None
        if not order_branch or not order_branch.is_active or not can_access_branch(order_branch.id):
            order_branch = None
    else:
        order_branch = _service_branch_for_order()
    new_lines = []
    used_existing_ids = set()
    subtotal = Decimal("0.00")
    discounts_total = Decimal("0.00")

    for row_index, (item_id_text, service_id_text, service_label, quantity_text, price_text, discount_text) in enumerate(zip(item_ids, service_ids, labels, quantities, prices, discounts)):
        item_id_text = item_id_text.strip()
        service_id_text = service_id_text.strip()
        service_label = service_label.strip()

        if not item_id_text and not service_id_text and not service_label:
            continue

        existing = None
        if item_id_text:
            try:
                existing = existing_items.get(int(item_id_text))
            except ValueError:
                existing = None
            if not existing:
                raise ValueError("Uma linha do pedido não pertence a este pedido. Atualize a página e tente novamente.")
            used_existing_ids.add(existing.id)

        selected_service_id = int(service_id_text) if service_id_text.isdigit() else None
        preserve_snapshot = bool(
            existing and (
                selected_service_id == existing.service_id
                or (not selected_service_id and not existing.service_id and service_label == existing.service_name)
            )
        )

        if preserve_snapshot:
            service_id = existing.service_id
            service_name = existing.service_name
            unit_price = money(existing.unit_price)
        else:
            if not selected_service_id:
                raise ValueError("Escolha um serviço válido na busca antes de salvar o pedido.")
            service = db.session.get(Service, selected_service_id)
            if not service or not service.active:
                raise ValueError("Um dos serviços selecionados não está disponível no catálogo.")
            if not order_branch:
                raise ValueError("Não foi possível identificar uma filial autorizada para este pedido.")
            branch_price = BranchServicePrice.query.filter_by(
                branch_id=order_branch.id, service_id=service.id
            ).first()
            if not branch_price or not branch_price.active:
                raise ValueError(f"O serviço {service.name} não está disponível na filial {order_branch.name}.")
            service_id = service.id
            service_name = service.name
            unit_price = money(branch_price.price)

        # Quantidades históricas são preservadas; novos serviços recebem quantidade 1.
        quantity = existing.quantity if preserve_snapshot else 1
        # Novos itens usam sempre o preço cadastrado para a filial.
        # Itens já existentes preservam o snapshot histórico do pedido.
        unit_price = money(unit_price)
        if unit_price < 0:
            raise ValueError(f"Valor inválido para {service_name}.")
        discount = money(discount_text)
        gross = money(unit_price * quantity)
        is_courtesy = courtesies[row_index] in ("1", "on", "true")
        courtesy_reason = None
        if is_courtesy:
            discount = gross
        if discount < 0 or discount > gross:
            raise ValueError(f"Desconto inválido para {service_name}.")
        line_total = money(gross - discount)
        subtotal += gross
        discounts_total += discount
        new_lines.append({
            "existing": existing,
            "service_id": service_id,
            "service_name": service_name,
            "quantity": quantity,
            "unit_price": unit_price,
            "discount": discount,
            "is_courtesy": is_courtesy,
            "courtesy_reason": courtesy_reason,
            "line_total": line_total,
        })

    if not new_lines:
        raise ValueError("Adicione pelo menos um serviço ao pedido.")

    global_discount = money(form.get("global_discount", "0"))
    available = money(subtotal - discounts_total)
    if global_discount < 0 or global_discount > available:
        raise ValueError("O desconto geral não pode superar o saldo do pedido.")
    total = money(available - global_discount)
    return new_lines, subtotal, discounts_total, global_discount, total, used_existing_ids


def _save_order_from_form(order=None, commit=True):
    try:
        customer_id = int(request.form.get("customer_id", "0"))
        vehicle_id = int(request.form.get("vehicle_id", "0"))
    except (TypeError, ValueError):
        raise ValueError("Selecione um cliente e um veículo.")

    customer = db.session.get(Customer, customer_id)
    vehicle = db.session.get(Vehicle, vehicle_id)
    if not customer or not vehicle or vehicle.customer_id != customer.id:
        raise ValueError("Selecione um veículo pertencente ao cliente escolhido.")

    previous_customer_type = order.customer_type if order else None
    previous_commission_amount = money(order.commission_amount) if order else Decimal("0.00")
    previous_order_total = money(order.total) if order else Decimal("0.00")

    customer_type = request.form.get("customer_type", "")
    if customer_type not in ("ETU", "ETO", "ETN", "ETR"):
        raise ValueError("Selecione uma categoria válida: ETU, ETO, ETN ou ETR.")

    purchase_date = parse_date(request.form.get("purchase_date")) or date.today()
    delivery_date = parse_date(request.form.get("delivery_date"))
    lines, subtotal, discounts_total, global_discount, total, used_ids = _read_order_lines(request.form, order)
    if order is None:
        if is_platform_admin():
            try:
                selected_branch_id = int(request.form.get("branch_id", "0"))
            except (TypeError, ValueError):
                selected_branch_id = 0
            branch = db.session.get(Branch, selected_branch_id) if selected_branch_id else None
            if not branch or not branch.is_active:
                raise ValueError("Selecione uma filial ativa para o pedido.")
        else:
            branch = current_user.primary_branch
            if not branch or not branch.is_active:
                active_branches = Branch.query.filter_by(is_active=True).order_by(Branch.id).all()
                branch = active_branches[0] if len(active_branches) == 1 else None
            if not branch:
                raise ValueError("Não foi possível identificar a filial deste pedido. Verifique a filial principal do funcionário.")
        if not can_access_branch(branch.id):
            raise ValueError("Você não tem acesso à filial selecionada.")
        order = Sale(
            customer_id=customer.id, vehicle_id=vehicle.id,
            seller_id=current_user.id, responsible_id=current_user.id,
            origin_branch_id=branch.id, responsible_branch_id=branch.id,
            status="open"
        )
        order.branch_assignments.extend([
            SaleBranchAssignment(
                assignment_type="origin", to_branch_id=branch.id,
                assigned_by_id=current_user.id,
                reason="Atribuição inicial do pedido à filial de origem."
            ),
            SaleBranchAssignment(
                assignment_type="responsible", to_branch_id=branch.id,
                assigned_by_id=current_user.id,
                reason="Atribuição inicial da responsabilidade à filial."
            ),
        ])
        db.session.add(order)
    else:
        # Linhas retiradas do formulário também são removidas do pedido.
        for old_item in list(order.items):
            if old_item.id not in used_ids:
                order.items.remove(old_item)

    order.customer_id = customer.id
    order.vehicle_id = vehicle.id
    order.customer_type = customer_type
    order.purchase_date = purchase_date
    order.delivery_date = delivery_date
    order.subtotal = money(subtotal)
    order.item_discount_total = money(discounts_total)
    order.global_discount = global_discount
    order.total = total
    order.notes = request.form.get("notes", "").strip() or None

    # Ao retirar a categoria ETR, cancela somente a comissão ainda não quitada.
    # A quitação já realizada nunca é alterada e o histórico financeiro permanece intacto.
    if previous_customer_type == "ETR" and customer_type != "ETR" and not order.commission_paid:
        # Recalcula pela regra da nova categoria (ex.: ETN), sem manter a taxa ETR.
        new_commission_rate = money(get_setting(f"commission_{customer_type.lower()}"))
        order.commission_rate = new_commission_rate
        # A alteração de categoria não antecipa a aquisição: o novo valor
        # só será calculado quando pagamento e entrega estiverem confirmados.
        new_commission_amount = Decimal("0.00")
        order.commission_amount = new_commission_amount

        resolved_at = datetime.utcnow()
        pending_notifications = OperationalNotification.query.filter_by(
            sale_id=order.id, kind="etr_commission_pending", resolved_at=None
        ).all()
        for notification in pending_notifications:
            notification.resolved_at = resolved_at

        if previous_commission_amount > 0:
            db.session.add(SaleCommissionHistory(
                sale_id=order.id,
                created_by_id=current_user.id,
                reason="Categoria alterada de ETR para "
                    f"{customer_type}: comissão recalculada e lembrete ETR encerrado.",
                commission_rate=new_commission_rate,
                previous_total=previous_order_total,
                new_total=money(order.total),
                previous_amount=previous_commission_amount,
                new_amount=new_commission_amount,
            ))

    # Pedidos em aberto ainda não têm comissão adquirida. Em ajustes autorizados
    # de vendas, a rota de edição atualiza o estado financeiro e registra a auditoria.

    kept_objects = []
    for line in lines:
        item = line["existing"] or SaleItem()
        item.service_id = line["service_id"]
        item.service_name = line["service_name"]
        item.quantity = line["quantity"]
        item.unit_price = line["unit_price"]
        item.discount_amount = line["discount"]
        item.is_courtesy = line["is_courtesy"]
        item.courtesy_reason = line["courtesy_reason"]
        item.line_total = line["line_total"]
        if item not in order.items:
            order.items.append(item)
        kept_objects.append(item)

    if commit:
        db.session.commit()
    return order


@bp.route("/")
@login_required
def list_sales():
    """Todos os usuários autenticados podem consultar pedidos."""
    search_id = request.args.get("id", "").strip()
    search_customer = request.args.get("customer", "").strip()
    search_phone = request.args.get("phone", "").strip()
    search_document = request.args.get("document", "").strip()
    search_vehicle = request.args.get("vehicle", "").strip()
    legacy_search = request.args.get("q", "").strip()
    status_filter = request.args.get("status", "active")
    seller_filter = request.args.get("seller", "")
    branch_filter = request.args.get("branch", "").strip()
    category_filter = request.args.get("category", "").upper()
    start_date_filter = request.args.get("start_date", "").strip()
    end_date_filter = request.args.get("end_date", "").strip()
    try:
        start_date = parse_date(start_date_filter) if start_date_filter else None
        end_date = parse_date(end_date_filter) if end_date_filter else None
    except ValueError:
        abort(400)
    if start_date and end_date and start_date > end_date:
        abort(400)

    branches = [
        branch for branch in Branch.query.filter_by(is_active=True).order_by(Branch.name).all()
        if can_access_branch(branch.id)
    ]
    allowed_branch_ids = {branch.id for branch in branches}
    if branch_filter.isdigit() and int(branch_filter) in allowed_branch_ids:
        selected_branch_id = int(branch_filter)
    else:
        selected_branch_id = None
        branch_filter = ""

    query = sale_scope_query(Sale.query.join(Customer).join(Vehicle))
    if selected_branch_id is not None:
        query = query.filter(
            (Sale.responsible_branch_id == selected_branch_id)
            | ((Sale.responsible_branch_id.is_(None)) & (Sale.origin_branch_id == selected_branch_id))
        )
    if category_filter in {"ETU", "ETO", "ETN", "ETR"}:
        query = query.filter(Sale.customer_type == category_filter)
    else:
        category_filter = ""
    if start_date:
        query = query.filter(Sale.purchase_date >= start_date)
    if end_date:
        query = query.filter(Sale.purchase_date <= end_date)

    finalized = Sale.delivered.is_(True) & Sale.payment_confirmed.is_(True)
    if status_filter == "active":
        query = query.filter(Sale.status != "cancelled")
    elif status_filter == "created":
        query = query.filter(Sale.status == "open")
    elif status_filter in {"open", "sold"}:
        query = query.filter(Sale.status == "sold", ~finalized)
    elif status_filter in {"finalized", "delivered"}:
        query = query.filter(Sale.status == "sold", finalized)
    elif status_filter == "cancelled":
        query = query.filter(Sale.status == "cancelled")
    elif status_filter == "pending_payment":
        query = query.filter(Sale.status == "sold", Sale.payment_confirmed.is_(False))
    elif status_filter == "paid":
        query = query.filter(Sale.status == "sold", Sale.payment_confirmed.is_(True))
    elif status_filter != "all":
        status_filter = "active"
        query = query.filter(Sale.status != "cancelled")

    if search_id:
        query = query.filter(Sale.id == (int(search_id) if search_id.isdigit() else -1))
    if search_customer:
        query = query.filter(Customer.full_name.ilike(f"%{search_customer}%"))
    if search_phone:
        phone_digits = re.sub(r"\D", "", search_phone)
        normalized_phone = func.replace(
            func.replace(
                func.replace(
                    func.replace(
                        func.replace(func.replace(Customer.phone, "(", ""), ")", ""),
                        "-", ""
                    ),
                    " ", ""
                ),
                "+", ""
            ),
            ".", ""
        )
        query = query.filter(or_(
            Customer.phone.ilike(f"%{search_phone}%"),
            normalized_phone.ilike(f"%{phone_digits}%") if phone_digits else Customer.phone.ilike(f"%{search_phone}%"),
        ))
    if search_document:
        document_digits = re.sub(r"\D", "", search_document)
        normalized_document = func.replace(
            func.replace(
                func.replace(
                    func.replace(func.replace(Customer.document, ".", ""), "/", ""),
                    "-", ""
                ),
                " ", ""
            ),
            "+", ""
        )
        query = query.filter(or_(
            Customer.document.ilike(f"%{search_document}%"),
            normalized_document.ilike(f"%{document_digits}%") if document_digits else Customer.document.ilike(f"%{search_document}%"),
        ))
    if search_vehicle:
        term = f"%{search_vehicle}%"
        query = query.filter(or_(
            Vehicle.model.ilike(term), Vehicle.plate.ilike(term), Vehicle.chassis.ilike(term)
        ))
    if legacy_search:
        term = f"%{legacy_search}%"
        query = query.filter(or_(
            Customer.full_name.ilike(term), Customer.phone.ilike(term),
            Customer.document.ilike(term), Vehicle.model.ilike(term),
            Vehicle.plate.ilike(term), Vehicle.chassis.ilike(term),
            Sale.items.any(SaleItem.service_name.ilike(term)),
            Sale.responsible.has(or_(User.full_name.ilike(term), User.username.ilike(term))),
            Sale.id == (int(legacy_search) if legacy_search.isdigit() else -1),
        ))

    if seller_filter.isdigit() and has_permission("sales.view_all"):
        selected_seller_id = int(seller_filter)
        query = query.filter(
            (Sale.responsible_id == selected_seller_id)
            | (
                Sale.responsible_id.is_(None)
                & (Sale.seller_id == selected_seller_id)
            )
        )

    page = max(request.args.get("page", 1, type=int) or 1, 1)
    if request.args.get("reset_page") == "1":
        page = 1
    pagination = query.order_by(Sale.created_at.desc(), Sale.id.desc()).paginate(
        page=page, per_page=20, error_out=False
    )
    if pagination.pages and page > pagination.pages:
        pagination = query.order_by(Sale.created_at.desc(), Sale.id.desc()).paginate(
            page=pagination.pages, per_page=20, error_out=False
        )
    sales = pagination.items
    sellers_query = User.query.filter(User.active.is_(True)).order_by(User.full_name, User.username)
    accessible_branch_ids = branch_ids_for_user()
    if accessible_branch_ids is not None:
        if accessible_branch_ids:
            sellers_query = sellers_query.filter(
                User.primary_branch_id.in_(accessible_branch_ids)
                | User.branch_accesses.any(
                    UserBranchAccess.branch_id.in_(accessible_branch_ids)
                )
            )
        else:
            sellers_query = sellers_query.filter(User.id == -1)
    sellers = sellers_query.all()
    count_query = sale_scope_query(Sale.query)
    if selected_branch_id is not None:
        count_query = count_query.filter(
            (Sale.responsible_branch_id == selected_branch_id)
            | ((Sale.responsible_branch_id.is_(None)) & (Sale.origin_branch_id == selected_branch_id))
        )
    if start_date:
        count_query = count_query.filter(Sale.purchase_date >= start_date)
    if end_date:
        count_query = count_query.filter(Sale.purchase_date <= end_date)
    if seller_filter.isdigit() and has_permission("sales.view_all"):
        selected_seller_id = int(seller_filter)
        count_query = count_query.filter(
            (Sale.responsible_id == selected_seller_id)
            | (
                Sale.responsible_id.is_(None)
                & (Sale.seller_id == selected_seller_id)
            )
        )
    counts = {
        "created": count_query.filter(Sale.status == "open").count(),
        "open": count_query.filter(
            Sale.status == "sold",
            or_(Sale.delivered.is_(False), Sale.payment_confirmed.is_(False)),
        ).count(),
        "finalized": count_query.filter(
            Sale.status == "sold", Sale.delivered.is_(True),
            Sale.payment_confirmed.is_(True),
        ).count(),
        "cancelled": count_query.filter(Sale.status == "cancelled").count(),
    }
    pending_reopen_count = (
        branch_scope_query(SaleReopenRequest.query.join(Sale).filter(
            SaleReopenRequest.status == "pending"
        )).count()
        if can_review_reopen() else 0
    )
    unread_reopen_notifications = OperationalNotification.query.filter(
        OperationalNotification.recipient_id == current_user.id,
        or_(
            and_(
                OperationalNotification.kind.in_(("reopen_approved", "reopen_requested", "responsibility_transferred", "sale_discount_approved", "sale_discount_rejected")),
                OperationalNotification.read_at.is_(None),
            ),
            and_(
                OperationalNotification.kind.in_(("responsibility_requested", "branch_transfer_requested", "sale_discount_requested")),
                OperationalNotification.resolved_at.is_(None),
            ),
        ),
    ).order_by(OperationalNotification.created_at.desc()).all()
    return render_template(
        "sales.html", sales=sales, search=legacy_search,
        search_id=search_id, search_customer=search_customer,
        search_phone=search_phone, search_document=search_document,
        search_vehicle=search_vehicle,
        start_date_filter=start_date_filter, end_date_filter=end_date_filter,
        status_filter=status_filter, seller_filter=seller_filter,
        branch_filter=branch_filter, branches=branches,
        sellers=sellers, counts=counts, pending_reopen_count=pending_reopen_count,
        unread_reopen_notifications=unread_reopen_notifications,
        pagination=pagination, category_filter=category_filter,
        customer_categories=[
            ("ETU", "Estética de Usados"), ("ETO", "Estética da Oficina"),
            ("ETN", "Estética de Novos"), ("ETR", "Estética da Rua"),
        ],
    )


@bp.route("/notificacoes/<int:notification_id>")
@login_required
def open_notification(notification_id):
    notification = db.get_or_404(OperationalNotification, notification_id)
    if notification.recipient_id != current_user.id:
        abort(403)
    notification.read_at = notification.read_at or datetime.utcnow()
    db.session.commit()
    if notification.kind == "reopen_requested":
        return redirect(url_for("sales.reopen_requests"))
    if notification.kind == "branch_transfer_requested":
        return redirect(url_for("sales.branch_transfer_requests"))
    if notification.kind == "sale_discount_requested" and notification.sale_id:
        return redirect(url_for("sales.detail", sale_id=notification.sale_id) + "#discount-management-panel")
    if notification.kind in ("sale_discount_approved", "sale_discount_rejected") and notification.sale_id:
        return redirect(url_for("sales.detail", sale_id=notification.sale_id) + "#discount-management-panel")
    if notification.kind == "branch_transfer_approved":
        # O solicitante pode não ter acesso à filial de destino após a aprovação.
        return redirect(url_for("sales.list_sales"))
    if notification.kind == "branch_transfer_rejected" and notification.sale_id:
        return redirect(url_for("sales.detail", sale_id=notification.sale_id) + "#branch-transfer-history")
    if notification.kind == "responsibility_requested" and notification.sale_id:
        return redirect(url_for("sales.detail", sale_id=notification.sale_id) + "#responsibility-history")
    if notification.sale_id:
        return redirect(url_for("sales.detail", sale_id=notification.sale_id))
    return redirect(url_for("sales.list_sales"))


@bp.route("/api/notificacoes/atualizacoes")
@login_required
def notification_updates():
    """Entrega notificações novas e contadores apenas ao usuário autenticado."""
    try:
        after_id = max(0, int(request.args.get("after_id", "0")))
    except (TypeError, ValueError):
        after_id = 0

    recipient_filter = OperationalNotification.recipient_id == current_user.id
    notifications = OperationalNotification.query.filter(
        recipient_filter,
        OperationalNotification.id > after_id,
    ).order_by(OperationalNotification.id.asc()).limit(30).all()

    unread_orders = OperationalNotification.query.filter(
        recipient_filter,
        or_(
            and_(
                OperationalNotification.kind.in_((
                    "reopen_approved", "reopen_requested", "responsibility_transferred",
                    "branch_transfer_requested", "branch_transfer_approved", "branch_transfer_rejected",
                    "sale_discount_approved", "sale_discount_rejected"
                )),
                OperationalNotification.read_at.is_(None),
            ),
            and_(
                OperationalNotification.kind.in_(("responsibility_requested", "sale_discount_requested")),
                OperationalNotification.resolved_at.is_(None),
            ),
        ),
    ).count()
    pending_commissions = OperationalNotification.query.filter(
        recipient_filter,
        OperationalNotification.kind == "etr_commission_pending",
        OperationalNotification.resolved_at.is_(None),
    ).count()

    return jsonify({
        "orders_count": unread_orders,
        "finance_count": pending_commissions,
        "notifications": [{
            "id": item.id,
            "title": item.title,
            "message": item.message,
            "url": url_for("sales.open_notification", notification_id=item.id),
        } for item in notifications],
    })


@bp.route("/api/clientes")
@permission_required("customers.view")
def search_customers():
    term = request.args.get("q", "").strip()
    if len(term) < 2:
        return jsonify([])
    pattern = f"%{term}%"
    customers = Customer.query.filter(or_(
        Customer.full_name.ilike(pattern),
        Customer.phone.ilike(pattern),
        Customer.document.ilike(pattern),
    )).order_by(Customer.full_name.asc()).limit(12).all()
    return jsonify([{"id": c.id, "name": c.full_name, "phone": c.phone} for c in customers])


@bp.route("/api/clientes/<int:customer_id>/veiculos")
@permission_required("vehicles.view")
def customer_vehicles(customer_id):
    customer = db.get_or_404(Customer, customer_id)
    return jsonify([{
        "id": v.id,
        "label": f"{v.model} — {v.color} — {v.plate or v.chassis or 'Identificação não informada'}",
    } for v in customer.vehicles])


@bp.route("/api/servicos")
@login_required
def search_services():
    if not (has_permission("services.view") or has_permission("services.manage")):
        abort(403)
    term = request.args.get("q", "").strip()
    if len(term) < 2:
        return jsonify([])
    requested_branch_id = request.args.get("branch_id", type=int)
    branch = (
        db.session.get(Branch, requested_branch_id)
        if requested_branch_id else _service_branch_for_order()
    )
    if not branch or not branch.is_active or not can_access_branch(branch.id):
        return jsonify([])
    services = Service.query.join(
        BranchServicePrice,
        BranchServicePrice.service_id == Service.id,
    ).filter(
        Service.active.is_(True),
        BranchServicePrice.branch_id == branch.id,
        BranchServicePrice.active.is_(True),
        Service.name.ilike(f"%{term}%"),
    ).order_by(Service.name.asc()).limit(12).all()
    prices = {
        row.service_id: row
        for row in BranchServicePrice.query.filter_by(branch_id=branch.id).all()
    }
    return jsonify([{
        "id": service.id,
        "name": service.name,
        "price": str(prices[service.id].price),
        "uses_default_price": prices[service.id].uses_default_price,
    } for service in services])


@bp.route("/nova", methods=["GET", "POST"])
@login_required
def new_sale():
    if not has_permission("sales.create"):
        abort(403)
    if request.method == "POST":
        try:
            order = _save_order_from_form()
            flash("Pedido criado. Confira os dados e use Abrir pedido quando estiver pronto para iniciar o acompanhamento.", "success")
            return redirect(url_for("sales.detail", sale_id=order.id))
        except (ValueError, TypeError, ArithmeticError) as error:
            db.session.rollback()
            flash(str(error) or "Confira os dados informados.", "danger")
            return _initial_form_context(form_data=request.form)
    return _initial_form_context(form_data=request.args)


@bp.route("/<int:sale_id>/editar", methods=["GET", "POST"])
@login_required
def edit_sale(sale_id):
    order = db.get_or_404(Sale, sale_id)
    if not can_manage_order(order):
        abort(403)
    approved_reopen = SaleReopenRequest.query.filter_by(
        sale_id=order.id, status="approved", applied_at=None
    ).order_by(SaleReopenRequest.reviewed_at.desc()).first()
    if order.status == "cancelled":
        flash("Pedidos cancelados não podem ser editados.", "warning")
        return redirect(url_for("sales.detail", sale_id=order.id))
    if order.status == "sold" and not approved_reopen:
        flash("Pedidos em acompanhamento só podem ser alterados após a conclusão e uma reabertura autorizada.", "warning")
        return redirect(url_for("sales.detail", sale_id=order.id))
    if (order.payment_status == "paid" or order.payments or order.refunds) and not approved_reopen and order.status != "open":
        flash("Este pedido possui movimentação financeira. A edição exige uma reabertura autorizada.", "warning")
        return redirect(url_for("sales.detail", sale_id=order.id))
    if order.commission_paid:
        flash("A comissão já foi paga. Este pedido não pode receber ajustes de valor.", "warning")
        return redirect(url_for("sales.detail", sale_id=order.id))

    if request.method == "POST":
        previous_total = money(order.total)
        previous_commission = money(order.commission_amount)
        try:
            _save_order_from_form(order, commit=False)
            previous_reopen = next(
                (entry for entry in order.reopen_requests if entry.status == "approved"),
                None,
            )
            reopened_draft = order.status == "open" and previous_reopen is not None
            if approved_reopen or reopened_draft:
                refresh_sale_financial_state(order)
                if order.payment_confirmed:
                    _ensure_etr_commission_notification(order)
                reopen_reason = (
                    approved_reopen.reason if approved_reopen
                    else previous_reopen.reason
                )
                db.session.add(SaleCommissionHistory(
                    sale_id=order.id,
                    created_by_id=current_user.id,
                    reason="Ajuste após reabertura: " + reopen_reason,
                    commission_rate=money(order.commission_rate),
                    previous_total=previous_total,
                    new_total=money(order.total),
                    previous_amount=previous_commission,
                    new_amount=money(order.commission_amount),
                ))
                if approved_reopen:
                    approved_reopen.applied_at = datetime.utcnow()
            db.session.commit()
            flash("Pedido atualizado com sucesso. O histórico financeiro e a comissão foram recalculados sem apagar lançamentos anteriores.", "success")
            return redirect(url_for("sales.detail", sale_id=order.id))
        except (ValueError, TypeError, ArithmeticError) as error:
            db.session.rollback()
            flash(str(error) or "Confira os dados informados.", "danger")
            order = db.session.get(Sale, sale_id)
            return _initial_form_context(order=order, form_data=request.form)
    return _initial_form_context(order=order)


@bp.route("/<int:sale_id>")
@login_required
def detail(sale_id):
    """Qualquer funcionário autenticado pode visualizar o pedido."""
    order = db.get_or_404(Sale, sale_id)
    if not user_can_access_sale(order):
        abort(403)
    sellers = User.query.filter(User.active.is_(True)).order_by(User.full_name, User.username).all() if has_permission("sales.transfer") else []
    pending_reopen = SaleReopenRequest.query.filter_by(sale_id=order.id, status="pending").first()
    approved_reopen = SaleReopenRequest.query.filter_by(sale_id=order.id, status="approved", applied_at=None).first()
    is_finalized = bool(order.status == "sold" and order.delivered and order.payment_confirmed)
    responsibility_requests = SaleResponsibilityRequest.query.filter_by(sale_id=order.id).order_by(SaleResponsibilityRequest.requested_at.desc()).all()
    pending_responsibility = next((
        entry for entry in responsibility_requests
        if entry.status == "pending" and not entry.destination_branch_id
    ), None)
    available_transfer_branches = (
        Branch.query.filter_by(is_active=True).order_by(Branch.name).all()
        if has_permission("sales.branch_transfer.request") else []
    )
    return render_template(
        "sale_detail.html", sale=order, can_edit=can_manage_order(order),
        can_confirm_delivery=can_confirm_delivery_order(order),
        can_cancel=can_manage_order(order) and has_permission("sales.cancel"),
        can_transfer=has_permission("sales.transfer"),
        can_review_reopen=can_review_reopen(), is_finalized=is_finalized,
        pending_reopen=pending_reopen, approved_reopen=approved_reopen,
        sellers=sellers, responsibility_requests=responsibility_requests,
        pending_responsibility=pending_responsibility,
        responsibility_history=[entry for entry in responsibility_requests if not entry.destination_branch_id],
        branch_transfer_history=[entry for entry in responsibility_requests if entry.destination_branch_id],
        can_request_branch_transfer=has_permission("sales.branch_transfer.request"),
        available_transfer_branches=available_transfer_branches,
        pending_branch_transfer=next((
            entry for entry in responsibility_requests
            if entry.status == "pending" and entry.destination_branch_id
        ), None),
        financial=sale_amounts(order), today=datetime.now(ZoneInfo("America/Sao_Paulo")).date(),
        discount_history=order.discount_entries,
        pending_discount=next((entry for entry in order.discount_entries if entry.status == "pending"), None),
        can_apply_discount=can_manage_order(order) and has_permission("sales.discount.apply"),
        can_review_discount=_can_approve_discount(
            current_user, order.responsible_branch_id or order.origin_branch_id
        ),
    )


@bp.route("/<int:sale_id>/confirmar", methods=["POST"])
@login_required
def confirm_sale(sale_id):
    order = db.get_or_404(Sale, sale_id)
    if not can_manage_order(order):
        abort(403)
    unused_approval = SaleReopenRequest.query.filter_by(
        sale_id=order.id, status="approved", applied_at=None
    ).first()
    if order.status != "open":
        flash("Somente pedidos em Pedido criado podem ser abertos.", "warning")
    elif unused_approval:
        flash("Realize primeiro o ajuste autorizado antes de abrir novamente o pedido.", "warning")
    elif not order.items:
        flash("Adicione pelo menos um serviço antes de confirmar a venda.", "danger")
    else:
        rate_key = f"commission_{order.customer_type.lower()}"
        order.commission_rate = money(get_setting(rate_key))
        order.commission_amount = Decimal("0.00")
        order.status = "sold"
        order.delivered = False
        order.payment_confirmed = False
        order.sold_at = datetime.utcnow()
        amounts = refresh_sale_financial_state(order)
        if amounts["balance"] == 0 and money(order.total) > 0:
            order.payment_confirmed = True
            refresh_sale_financial_state(order)
        if order.payment_confirmed:
            _ensure_etr_commission_notification(order)
        db.session.commit()
        if order.payment_confirmed:
            flash("Pedido aberto. Os pagamentos anteriores cobrem o valor atual; falta confirmar a entrega.", "success")
        else:
            flash("Pedido aberto. Registre o saldo restante e confirme a entrega para finalizá-lo.", "success")
    return redirect(url_for("sales.detail", sale_id=order.id))


@bp.route("/<int:sale_id>/pagamento/confirmar", methods=["POST"])
@login_required
def confirm_payment(sale_id):
    order = db.get_or_404(Sale, sale_id)
    if not can_manage_order(order):
        abort(403)
    if order.status != "sold":
        flash("O pagamento só pode ser confirmado depois de abrir o pedido.", "warning")
    elif sale_amounts(order)["balance"] > 0:
        flash("Ainda existe saldo a receber. Registre os pagamentos antes de confirmar.", "warning")
    elif order.payment_confirmed:
        flash("O pagamento deste mês já foi confirmado.", "info")
    else:
        previous_commission = money(order.commission_amount)
        order.payment_confirmed = True
        refresh_sale_financial_state(order)
        if money(order.commission_amount) != previous_commission:
            db.session.add(SaleCommissionHistory(
                sale_id=order.id,
                created_by_id=current_user.id,
                reason="Comissão atualizada após confirmação do pagamento.",
                commission_rate=money(order.commission_rate),
                previous_total=money(order.total),
                new_total=money(order.total),
                previous_amount=previous_commission,
                new_amount=money(order.commission_amount),
            ))
        _ensure_etr_commission_notification(order)
        db.session.commit()
        flash("Pagamento confirmado. A finalização ocorrerá quando a entrega também estiver confirmada.", "success")
    return redirect(url_for("sales.detail", sale_id=order.id))


@bp.route("/<int:sale_id>/cancelar", methods=["POST"])
@login_required
def cancel_sale(sale_id):
    order = db.get_or_404(Sale, sale_id)
    if not can_manage_order(order) or not has_permission("sales.cancel"):
        abort(403)
    reason = request.form.get("cancel_reason", "").strip()
    if order.status == "cancelled":
        flash("Este pedido já está cancelado.", "warning")
    elif order.delivered:
        flash("Um pedido já entregue não pode ser cancelado por esta tela.", "danger")
    elif order.payment_status == "paid" and not is_platform_admin(current_user):
        flash("Este pedido já possui pagamento integral. Somente o administrador pode cancelá-lo.", "danger")
    elif len(reason) < 5:
        flash("Informe um motivo de cancelamento com pelo menos 5 caracteres.", "danger")
    else:
        refund_amount = money(request.form.get("refund_amount", "0"))
        if refund_amount > 0 and not (
            has_permission("sales.refund") or has_permission("sales.payments.manage")
        ):
            abort(403)
        refund_reason = request.form.get("refund_reason", "").strip() or reason
        refund_payment = db.session.get(SalePayment, request.form.get("refund_payment_id", type=int)) if refund_amount > 0 else None
        available_to_refund = sale_amounts(order)["lifetime_net_received"]
        if refund_amount < 0 or refund_amount > available_to_refund:
            flash("O estorno não pode superar o valor líquido já recebido.", "danger")
        elif refund_amount > 0 and (
            not refund_payment or refund_payment.sale_id != order.id
            or refund_payment.status == "cancelled"
            or not can_access_branch(refund_payment.branch_id)
        ):
            flash("Selecione o pagamento original que será estornado.", "danger")
        elif refund_amount > 0 and len(refund_reason) < 5:
            flash("Informe um motivo válido para o estorno.", "danger")
        elif refund_amount > 0 and refund_amount > money(
            refund_payment.amount - sum(
                (money(row.amount) for row in SaleRefund.query.filter_by(payment_id=refund_payment.id).all()),
                Decimal("0.00"),
            )
        ):
            flash("O estorno supera o saldo disponível do pagamento selecionado.", "danger")
        else:
            if refund_amount > 0:
                order.refunds.append(SaleRefund(
                    amount=refund_amount,
                    payment_cycle=order.payment_cycle,
                    payment_id=refund_payment.id,
                    branch_id=refund_payment.branch_id or order.responsible_branch_id or order.origin_branch_id,
                    reason=refund_reason,
                    created_by_id=current_user.id,
                ))
            order.status = "cancelled"
            order.cancel_reason = reason
            order.cancelled_at = datetime.utcnow()
            order.delivered = False
            refresh_sale_financial_state(order)
            db.session.commit()
            flash("Pedido cancelado. O histórico de pagamentos e eventual estorno foi preservado.", "success")
    return redirect(url_for("sales.detail", sale_id=order.id))


@bp.route("/transferencias-filiais")
@login_required
def branch_transfer_requests():
    if not has_permission("sales.branch_transfer.approve"):
        abort(403)
    linked_branch_ids = branch_ids_for_user()
    transfer_query = SaleResponsibilityRequest.query.filter(
        SaleResponsibilityRequest.status == "pending",
        SaleResponsibilityRequest.destination_branch_id.isnot(None),
    )
    if linked_branch_ids is not None:
        if linked_branch_ids:
            transfer_query = transfer_query.filter(
                SaleResponsibilityRequest.destination_branch_id.in_(linked_branch_ids)
            )
        else:
            transfer_query = transfer_query.filter(SaleResponsibilityRequest.id == -1)
    requests_list = transfer_query.order_by(
        SaleResponsibilityRequest.requested_at.desc()
    ).all()
    return render_template("branch_transfer_requests.html", transfer_requests=requests_list)


@bp.route("/<int:sale_id>/transferencia-filial", methods=["POST"])
@login_required
def request_branch_transfer(sale_id):
    order = db.get_or_404(Sale, sale_id)
    if not has_permission("sales.branch_transfer.request") or not user_can_access_sale(order):
        abort(403)
    destination = db.session.get(Branch, request.form.get("destination_branch_id", type=int))
    reason = request.form.get("reason", "").strip()
    current_branch_id = order.responsible_branch_id or order.origin_branch_id
    pending = SaleResponsibilityRequest.query.filter(
        SaleResponsibilityRequest.sale_id == order.id,
        SaleResponsibilityRequest.status == "pending",
        SaleResponsibilityRequest.destination_branch_id.isnot(None),
    ).first()
    pending_discount = SaleDiscount.query.filter_by(sale_id=order.id, status="pending").first()

    if not destination or not destination.is_active:
        flash("Selecione uma filial de destino ativa.", "danger")
    elif destination.id == current_branch_id:
        flash("O pedido já pertence à filial selecionada.", "info")
    elif pending:
        flash("Este pedido já possui uma transferência aguardando autorização.", "warning")
    elif pending_discount:
        flash("Resolva o desconto pendente antes de transferir o pedido para outra filial.", "warning")
    elif len(reason) < 5 or len(reason) > 500:
        flash("Informe o motivo da transferência com pelo menos 5 e no máximo 500 caracteres.", "danger")
    else:
        direct = (
            has_permission("sales.branch_transfer.approve")
            and _user_linked_to_branch(current_user, destination.id)
        )
        item = SaleResponsibilityRequest(
            sale_id=order.id,
            requested_by_id=current_user.id,
            previous_responsible_id=order.responsible_id or order.seller_id,
            previous_branch_id=current_branch_id,
            destination_branch_id=destination.id,
            reason=reason,
            status="transferred" if direct else "pending",
            requested_at=datetime.utcnow(),
        )
        db.session.add(item)
        db.session.flush()
        if direct:
            _apply_branch_transfer(item, current_user, "transferred")
            flash(f"Pedido transferido diretamente para {destination.name}. Você agora é o responsável.", "success")
        else:
            recipients = _branch_transfer_approvers(destination.id)
            for recipient in recipients:
                if recipient.id == current_user.id:
                    continue
                db.session.add(OperationalNotification(
                    recipient_id=recipient.id,
                    sale_id=order.id,
                    title="Transferência de pedido aguardando autorização",
                    message=f"{current_user.display_name} solicitou transferir o pedido #{order.id} para {destination.name}.",
                    kind="branch_transfer_requested",
                ))
            if not recipients:
                db.session.rollback()
                flash("Não há Gerente ou Administrador autorizado e vinculado à filial de destino para analisar esta solicitação.", "danger")
                return redirect(url_for("sales.detail", sale_id=order.id))
            flash("Solicitação enviada aos responsáveis da filial de destino. Você só assumirá o pedido após a aprovação.", "success")
        db.session.commit()
    return redirect(url_for("sales.detail", sale_id=order.id))


@bp.route("/transferencias-filiais/<int:request_id>/decidir", methods=["POST"])
@login_required
def decide_branch_transfer(request_id):
    item = db.get_or_404(SaleResponsibilityRequest, request_id)
    if (
        not has_permission("sales.branch_transfer.approve")
        or not _user_linked_to_branch(current_user, item.destination_branch_id)
    ):
        abort(403)
    if item.status != "pending":
        flash("Esta transferência já foi analisada.", "warning")
        return redirect(url_for("sales.branch_transfer_requests"))

    decision = request.form.get("decision")
    note = request.form.get("decision_note", "").strip() or None
    if decision not in ("approve", "reject"):
        flash("Decisão inválida.", "danger")
    else:
        order = item.sale
        current_branch_id = order.responsible_branch_id or order.origin_branch_id
        item.decision_note = note
        if (
            decision == "approve"
            and item.destination_branch
            and item.destination_branch.is_active
            and current_branch_id == item.previous_branch_id
        ):
            _apply_branch_transfer(item, current_user, "approved")
            db.session.add(OperationalNotification(
                recipient_id=item.requested_by_id,
                sale_id=order.id,
                title="Transferência de filial aprovada",
                message=f"A transferência do pedido #{order.id} foi aprovada para a filial {item.destination_branch.name}. A responsabilidade inicial foi assumida por {current_user.display_name}.",
                kind="branch_transfer_approved",
            ))
            flash("Transferência aprovada. A filial e o responsável pelo pedido foram atualizados.", "success")
        elif decision == "approve":
            item.status = "rejected"
            item.reviewed_by_id = current_user.id
            item.reviewed_at = datetime.utcnow()
            if not item.destination_branch or not item.destination_branch.is_active:
                item.decision_note = note or "A filial de destino foi desativada antes da análise."
            else:
                item.decision_note = note or "A filial responsável mudou antes da análise."
            db.session.add(OperationalNotification(
                recipient_id=item.requested_by_id, sale_id=order.id,
                title="Transferência não aplicada",
                message=f"A solicitação do pedido #{order.id} não pôde ser aplicada porque a filial responsável mudou.",
                kind="branch_transfer_rejected",
            ))
            flash("A filial responsável mudou desde a solicitação. Nenhuma transferência foi aplicada.", "warning")
        else:
            item.status = "rejected"
            item.reviewed_by_id = current_user.id
            item.reviewed_at = datetime.utcnow()
            db.session.add(OperationalNotification(
                recipient_id=item.requested_by_id,
                sale_id=order.id,
                title="Transferência de filial recusada",
                message=f"A transferência do pedido #{order.id} para {item.destination_branch.name} foi recusada.",
                kind="branch_transfer_rejected",
            ))
            flash("Transferência recusada. O pedido continua na filial e com o responsável atuais.", "info")
        OperationalNotification.query.filter_by(
            sale_id=item.sale_id, kind="branch_transfer_requested", resolved_at=None
        ).update({"resolved_at": datetime.utcnow()}, synchronize_session=False)
        db.session.commit()
    return redirect(url_for("sales.branch_transfer_requests"))


@bp.route("/<int:sale_id>/transferir", methods=["POST"])
@login_required
def transfer_sale(sale_id):
    order = db.get_or_404(Sale, sale_id)
    if not has_permission("sales.transfer") or not user_can_access_sale(order):
        abort(403)
    target = db.session.get(User, request.form.get("seller_id", type=int))
    if not target or not target.active or not (
        has_permission("sales.create", target) or has_permission("sales.view_own", target)
    ) or not can_access_branch(order.responsible_branch_id or order.origin_branch_id, target):
        flash("Selecione um colaborador ativo que tenha acesso à filial responsável pelo pedido.", "danger")
    elif target.id == (order.responsible_id or order.seller_id):
        flash("Este colaborador já é o responsável pelo pedido.", "info")
    else:
        previous_id = order.responsible_id or order.seller_id
        pending_requests = SaleResponsibilityRequest.query.filter_by(
            sale_id=order.id, status="pending"
        ).all()
        for pending_item in pending_requests:
            pending_item.status = "rejected"
            pending_item.reviewed_by_id = current_user.id
            pending_item.reviewed_at = datetime.utcnow()
            pending_item.decision_note = "Encerrada por transferência direta realizada antes da análise."
        OperationalNotification.query.filter_by(
            sale_id=order.id, kind="responsibility_requested", resolved_at=None
        ).update({"resolved_at": datetime.utcnow()}, synchronize_session=False)
        db.session.add(SaleResponsibilityRequest(
            sale_id=order.id, requested_by_id=current_user.id,
            previous_responsible_id=previous_id, new_responsible_id=target.id,
            reviewed_by_id=current_user.id, reason="Transferência direta realizada pela Administração/Gerência.",
            decision_note="Transferência direta.", status="transferred",
            requested_at=datetime.utcnow(), reviewed_at=datetime.utcnow(),
        ))
        order.responsible_id = target.id
        db.session.add(OperationalNotification(
            recipient_id=target.id,
            sale_id=order.id,
            title="Pedido transferido para você",
            message=f"A responsabilidade pelo pedido #{order.id} foi transferida para você por {current_user.display_name}.",
            kind="responsibility_transferred",
        ))
        db.session.commit()
        flash(f"Responsável pelo pedido alterado para {target.display_name}.", "success")
    return redirect(url_for("sales.detail", sale_id=order.id))


@bp.route("/<int:sale_id>/solicitar-responsabilidade", methods=["POST"])
@login_required
def request_responsibility(sale_id):
    order = db.get_or_404(Sale, sale_id)
    if not can_access_branch(order.responsible_branch_id or order.origin_branch_id):
        abort(403)
    if has_permission("sales.transfer") or current_user.is_operational or (order.responsible_id or order.seller_id) == current_user.id:
        abort(403)
    reason = request.form.get("reason", "").strip()
    pending = SaleResponsibilityRequest.query.filter_by(sale_id=order.id, status="pending").first()
    if len(reason) < 5 or len(reason) > 350:
        flash("Explique o motivo com pelo menos 5 e no máximo 350 caracteres.", "danger")
    elif pending:
        flash("Este pedido já possui uma solicitação de responsabilidade aguardando análise.", "warning")
    else:
        item = SaleResponsibilityRequest(
            sale_id=order.id, requested_by_id=current_user.id,
            previous_responsible_id=order.responsible_id or order.seller_id, reason=reason,
        )
        db.session.add(item)
        db.session.flush()
        recipients = [
            user for user in User.query.filter_by(active=True).all()
            if has_permission("sales.transfer", user)
        ]
        for recipient in recipients:
            db.session.add(OperationalNotification(
                recipient_id=recipient.id, sale_id=order.id,
                title="Solicitação para assumir pedido",
                message=f"{current_user.display_name[:100]} deseja assumir o pedido #{order.id}. Motivo: {reason}",
                kind="responsibility_requested",
            ))
        db.session.commit()
        flash("Solicitação enviada à Administração e à Gerência.", "success")
    return redirect(url_for("sales.detail", sale_id=order.id))


@bp.route("/responsabilidade/<int:request_id>/decidir", methods=["POST"])
@login_required
def decide_responsibility(request_id):
    item = db.get_or_404(SaleResponsibilityRequest, request_id)
    if not has_permission("sales.transfer") or not user_can_access_sale(item.sale):
        abort(403)
    if item.status != "pending":
        flash("Esta solicitação já foi analisada.", "warning")
        return redirect(url_for("sales.detail", sale_id=item.sale_id))
    decision = request.form.get("decision")
    if decision not in ("approve", "reject"):
        flash("Decisão inválida.", "danger")
    else:
        order = item.sale
        item.reviewed_by_id = current_user.id
        item.reviewed_at = datetime.utcnow()
        item.decision_note = request.form.get("decision_note", "").strip() or None
        if decision == "approve":
            current_branch_id = order.responsible_branch_id or order.origin_branch_id
            if not can_access_branch(current_branch_id, item.requested_by):
                item.status = "rejected"
                item.decision_note = item.decision_note or "O solicitante não possui mais acesso à filial responsável."
                flash("O solicitante não possui mais acesso à filial do pedido. A solicitação foi recusada.", "warning")
            elif (order.responsible_id or order.seller_id) != item.previous_responsible_id:
                flash("O responsável foi alterado desde a solicitação. A solicitação não foi aplicada.", "warning")
                item.status = "rejected"
                item.decision_note = item.decision_note or "Responsável alterado antes da análise."
            else:
                order.responsible_id = item.requested_by_id
                item.new_responsible_id = item.requested_by_id
                item.status = "approved"
                db.session.add(OperationalNotification(
                    recipient_id=item.requested_by_id,
                    sale_id=order.id,
                    title="Pedido transferido para você",
                    message=f"A solicitação foi aprovada. Agora você é o responsável pelo pedido #{order.id}.",
                    kind="responsibility_transferred",
                ))
                flash(f"Responsabilidade do pedido #{order.id} transferida para {item.requested_by.display_name}.", "success")
        else:
            item.status = "rejected"
            flash("Solicitação recusada. O responsável atual foi mantido.", "info")
        OperationalNotification.query.filter_by(
            sale_id=item.sale_id, kind="responsibility_requested", resolved_at=None
        ).update({"resolved_at": datetime.utcnow()}, synchronize_session=False)
        db.session.commit()
    return redirect(url_for("sales.detail", sale_id=item.sale_id))


@bp.route("/<int:sale_id>/pagamento", methods=["POST"])
@login_required
def update_payment(sale_id):
    order = db.get_or_404(Sale, sale_id)
    if not can_manage_order(order):
        abort(403)
    if order.status != "sold":
        flash("O pagamento só pode ser atualizado depois da confirmação da venda.", "warning")
        return redirect(url_for("sales.detail", sale_id=order.id))

    amounts_text = request.form.getlist("amount[]") or [request.form.get("amount", "0")]
    methods = request.form.getlist("payment_method[]") or [request.form.get("payment_method", "")]
    installments_text = request.form.getlist("credit_installments[]") or [request.form.get("credit_installments", "")]
    if not (len(amounts_text) == len(methods) == len(installments_text)):
        flash("Confira os dados de cada forma de pagamento.", "danger")
        return redirect(url_for("sales.detail", sale_id=order.id))

    entries = []
    total_to_receive = Decimal("0.00")
    try:
        for index, amount_text in enumerate(amounts_text):
            amount = money(amount_text)
            method = methods[index]
            if amount <= 0:
                raise ValueError("Todos os valores de pagamento precisam ser maiores que zero.")
            if method not in PAYMENT_METHODS:
                raise ValueError("Selecione uma forma de pagamento válida em cada lançamento.")
            installments = None
            if method == "credit":
                installments = int(installments_text[index] or "0")
                if not 1 <= installments <= 24:
                    raise ValueError("Informe de 1 a 24 parcelas para cada pagamento no crédito.")
            entries.append((amount, method, installments))
            total_to_receive += amount
    except (ValueError, TypeError, ArithmeticError) as error:
        flash(str(error) or "Confira os valores informados.", "danger")
        return redirect(url_for("sales.detail", sale_id=order.id))

    available = sale_amounts(order)["balance"]
    if not entries:
        flash("Adicione pelo menos uma forma de pagamento.", "danger")
    elif total_to_receive > available:
        flash("A soma dos pagamentos supera o saldo restante do pedido.", "danger")
    else:
        previous_commission = money(order.commission_amount)
        branch_id = order.responsible_branch_id or order.origin_branch_id
        if not branch_id:
            flash("Não foi possível identificar a filial responsável pelo recebimento.", "danger")
            return redirect(url_for("sales.detail", sale_id=order.id))
        for amount, method, installments in entries:
            order.payments.append(SalePayment(
                amount=amount,
                payment_cycle=order.payment_cycle,
                method=method,
                credit_installments=installments,
                branch_id=branch_id,
                status="active",
                created_by_id=current_user.id,
            ))
        amounts_after_payment = refresh_sale_financial_state(order)
        if money(order.commission_amount) != previous_commission:
            db.session.add(SaleCommissionHistory(
                sale_id=order.id,
                created_by_id=current_user.id,
                reason="Comissão atualizada após registro dos recebimentos.",
                commission_rate=money(order.commission_rate),
                previous_total=money(order.total),
                new_total=money(order.total),
                previous_amount=previous_commission,
                new_amount=money(order.commission_amount),
            ))
        if amounts_after_payment["balance"] == 0 and money(order.total) > 0:
            order.payment_confirmed = True
            refresh_sale_financial_state(order)
            _ensure_etr_commission_notification(order)
            flash("Pagamentos registrados e saldo quitado. A entrega ainda precisa estar confirmada para finalizar o pedido.", "success")
        else:
            flash("Pagamentos parciais registrados. O saldo restante foi atualizado.", "success")
        db.session.commit()
    return redirect(url_for("sales.detail", sale_id=order.id))


@bp.route("/<int:sale_id>/pagamento/<int:payment_id>/cancelar", methods=["POST"])
@login_required
def cancel_payment(sale_id, payment_id):
    order = db.get_or_404(Sale, sale_id)
    payment = db.get_or_404(SalePayment, payment_id)
    if not has_permission("sales.payments.manage") or not user_can_access_sale(order):
        abort(403)
    if payment.sale_id != order.id:
        abort(404)
    if not can_access_branch(payment.branch_id):
        abort(403)
    reason = request.form.get("cancel_reason", "").strip()
    if payment.status == "cancelled":
        flash("Este lançamento já está cancelado.", "info")
    elif len(reason) < 5:
        flash("Informe o motivo do cancelamento com pelo menos 5 caracteres.", "danger")
    elif SaleRefund.query.filter_by(payment_id=payment.id).first():
        flash("Este pagamento já possui estorno vinculado. Não é possível cancelá-lo como lançamento incorreto.", "warning")
    else:
        previous_commission = money(order.commission_amount)
        payment.status = "cancelled"
        payment.cancelled_at = datetime.utcnow()
        payment.cancelled_by_id = current_user.id
        payment.cancel_reason = reason
        refresh_sale_financial_state(order)
        if money(order.commission_amount) != previous_commission:
            db.session.add(SaleCommissionHistory(
                sale_id=order.id, created_by_id=current_user.id,
                reason="Comissão recalculada após cancelamento de recebimento incorreto.",
                commission_rate=money(order.commission_rate),
                previous_total=money(order.total), new_total=money(order.total),
                previous_amount=previous_commission,
                new_amount=money(order.commission_amount),
            ))
        db.session.commit()
        flash("Lançamento cancelado. O registro foi preservado no histórico e o saldo foi recalculado.", "success")
    return redirect(url_for("sales.detail", sale_id=order.id))


@bp.route("/<int:sale_id>/estornar", methods=["POST"])
@login_required
def refund_sale(sale_id):
    order = db.get_or_404(Sale, sale_id)
    if not (
        has_permission("sales.refund") or has_permission("sales.payments.manage")
    ) or not user_can_access_sale(order):
        abort(403)
    if order.status not in ("sold", "cancelled"):
        flash("Somente pedidos vendidos ou cancelados podem receber estornos.", "warning")
        return redirect(url_for("sales.detail", sale_id=order.id))

    payment = db.session.get(SalePayment, request.form.get("payment_id", type=int))
    amount = money(request.form.get("refund_amount", "0"))
    reason = request.form.get("refund_reason", "").strip()
    if not payment or payment.sale_id != order.id or payment.status == "cancelled":
        flash("Selecione um pagamento ativo deste pedido.", "danger")
    elif not can_access_branch(payment.branch_id):
        abort(403)
    else:
        already_refunded = sum(
            (money(item.amount) for item in SaleRefund.query.filter_by(payment_id=payment.id).all()),
            Decimal("0.00"),
        )
        payment_remaining = money(payment.amount - already_refunded)
        lifetime_available = sale_amounts(order)["lifetime_net_received"]
        if amount <= 0:
            flash("Informe um valor de estorno maior que zero.", "danger")
        elif amount > payment_remaining or amount > lifetime_available:
            flash("O estorno não pode superar o saldo ainda disponível do pagamento selecionado.", "danger")
        elif len(reason) < 5:
            flash("Informe o motivo do estorno com pelo menos 5 caracteres.", "danger")
        else:
            order.refunds.append(SaleRefund(
                amount=amount,
                payment_cycle=order.payment_cycle,
                payment_id=payment.id,
                branch_id=payment.branch_id or order.responsible_branch_id or order.origin_branch_id,
                reason=reason,
                created_by_id=current_user.id,
            ))
            previous_commission = money(order.commission_amount)
            refresh_sale_financial_state(order)
            if money(order.commission_amount) != previous_commission:
                db.session.add(SaleCommissionHistory(
                    sale_id=order.id, created_by_id=current_user.id,
                    reason="Comissão recalculada após estorno de recebimento.",
                    commission_rate=money(order.commission_rate),
                    previous_total=money(order.total), new_total=money(order.total),
                    previous_amount=previous_commission,
                    new_amount=money(order.commission_amount),
                ))
            db.session.commit()
            flash("Estorno registrado e vinculado ao pagamento original. A filial do recebimento foi preservada.", "success")
    return redirect(url_for("sales.detail", sale_id=order.id))

@bp.route("/<int:sale_id>/desconto", methods=["POST"])
@login_required
def request_sale_discount(sale_id):
    order = db.get_or_404(Sale, sale_id)
    if not can_manage_order(order) or not has_permission("sales.discount.apply"):
        abort(403)
    if order.status != "sold":
        flash("Descontos adicionais só podem ser registrados em pedidos vendidos.", "warning")
        return redirect(url_for("sales.detail", sale_id=order.id))

    amount = money(request.form.get("discount_amount", "0"))
    reason = request.form.get("discount_reason", "").strip()
    branch_id = order.responsible_branch_id or order.origin_branch_id
    balance = sale_amounts(order)["balance"]
    pending = SaleDiscount.query.filter_by(sale_id=order.id, status="pending").first()
    pending_transfer = SaleResponsibilityRequest.query.filter(
        SaleResponsibilityRequest.sale_id == order.id,
        SaleResponsibilityRequest.status == "pending",
        SaleResponsibilityRequest.destination_branch_id.isnot(None),
    ).first()

    if pending:
        flash("Este pedido já possui um desconto aguardando autorização.", "warning")
    elif pending_transfer:
        flash("Resolva a transferência pendente antes de solicitar um desconto.", "warning")
    elif amount <= 0 or amount > money(order.total):
        flash("Informe um desconto maior que zero e que não ultrapasse o valor atual do pedido.", "danger")
    elif len(reason) < 5 or len(reason) > 500:
        flash("Informe o motivo do desconto com pelo menos 5 e no máximo 500 caracteres.", "danger")
    elif not branch_id:
        flash("Não foi possível identificar a filial responsável pelo pedido.", "danger")
    else:
        discount = SaleDiscount(
            sale_id=order.id,
            branch_id=branch_id,
            amount=amount,
            previous_total=money(order.total),
            requested_by_id=current_user.id,
            reason=reason,
            status="pending" if amount > balance else "applied",
            requested_at=datetime.utcnow(),
        )
        db.session.add(discount)
        db.session.flush()

        if amount > balance:
            approvers = _discount_approvers(branch_id)
            if not approvers:
                db.session.rollback()
                flash("Não há Gerente ou Administrador autorizado e vinculado à filial para aprovar este desconto.", "danger")
                return redirect(url_for("sales.detail", sale_id=order.id))
            for recipient in approvers:
                if recipient.id == current_user.id:
                    continue
                db.session.add(OperationalNotification(
                    recipient_id=recipient.id,
                    sale_id=order.id,
                    title="Desconto aguardando autorização",
                    message=f"{current_user.display_name} solicitou desconto de R$ {amount:.2f} no pedido #{order.id}. A aprovação é necessária porque o desconto supera o saldo devedor.",
                    kind="sale_discount_requested",
                ))
            flash("Desconto enviado para aprovação da Gerência/Administração da filial responsável.", "success")
        else:
            try:
                _apply_sale_discount(discount, current_user)
            except ValueError as error:
                db.session.rollback()
                flash(str(error), "danger")
                return redirect(url_for("sales.detail", sale_id=order.id))
            flash("Desconto aplicado. O saldo do pedido foi atualizado.", "success")
        db.session.commit()
    return redirect(url_for("sales.detail", sale_id=order.id))


@bp.route("/descontos/<int:discount_id>/decidir", methods=["POST"])
@login_required
def decide_sale_discount(discount_id):
    discount = db.get_or_404(SaleDiscount, discount_id)
    order = discount.sale
    if (
        not _can_approve_discount(current_user, discount.branch_id)
        or not user_can_access_sale(order)
    ):
        abort(403)
    if discount.status != "pending":
        flash("Esta solicitação de desconto já foi analisada.", "warning")
        return redirect(url_for("sales.detail", sale_id=order.id))

    decision = request.form.get("decision")
    note = request.form.get("decision_note", "").strip() or None
    current_branch_id = order.responsible_branch_id or order.origin_branch_id
    if decision not in ("approve", "reject"):
        flash("Decisão inválida.", "danger")
    else:
        discount.reviewed_by_id = current_user.id
        discount.reviewed_at = datetime.utcnow()
        discount.decision_note = note
        if decision == "approve" and current_branch_id != discount.branch_id:
            discount.status = "rejected"
            discount.decision_note = note or "A filial responsável mudou antes da análise."
            db.session.add(OperationalNotification(
                recipient_id=discount.requested_by_id,
                sale_id=order.id,
                title="Desconto não aplicado",
                message=f"A solicitação de desconto do pedido #{order.id} foi encerrada porque a filial responsável mudou.",
                kind="sale_discount_rejected",
            ))
            flash("A filial responsável mudou. O desconto não foi aplicado.", "warning")
        elif decision == "approve" and money(order.total) != money(discount.previous_total):
            discount.status = "rejected"
            discount.decision_note = note or "O valor do pedido mudou antes da análise."
            db.session.add(OperationalNotification(
                recipient_id=discount.requested_by_id,
                sale_id=order.id,
                title="Desconto não aplicado",
                message=f"A solicitação de desconto do pedido #{order.id} foi encerrada porque o valor do pedido mudou.",
                kind="sale_discount_rejected",
            ))
            flash("O valor do pedido mudou desde a solicitação. Faça uma nova solicitação com o saldo atualizado.", "warning")
        elif decision == "approve":
            try:
                _apply_sale_discount(discount, current_user, approved=True)
                db.session.add(OperationalNotification(
                    recipient_id=discount.requested_by_id,
                    sale_id=order.id,
                    title="Desconto aprovado",
                    message=f"O desconto de R$ {money(discount.amount):.2f} do pedido #{order.id} foi aprovado e aplicado.",
                    kind="sale_discount_approved",
                ))
                flash("Desconto aprovado e aplicado. Eventual valor excedente permanece como crédito do cliente.", "success")
            except ValueError as error:
                discount.status = "rejected"
                discount.decision_note = str(error)
                flash(str(error), "warning")
        else:
            discount.status = "rejected"
            db.session.add(OperationalNotification(
                recipient_id=discount.requested_by_id,
                sale_id=order.id,
                title="Desconto recusado",
                message=f"A solicitação de desconto do pedido #{order.id} foi recusada.",
                kind="sale_discount_rejected",
            ))
            flash("Desconto recusado. O pedido permaneceu inalterado.", "info")
        OperationalNotification.query.filter_by(
            sale_id=order.id,
            kind="sale_discount_requested",
            resolved_at=None,
        ).update({"resolved_at": datetime.utcnow()}, synchronize_session=False)
        db.session.commit()
    return redirect(url_for("sales.detail", sale_id=order.id))


@bp.route("/<int:sale_id>/entrega/confirmar", methods=["POST"])
@login_required
def confirm_delivery(sale_id):
    order = db.get_or_404(Sale, sale_id)
    if not can_confirm_delivery_order(order):
        abort(403)
    if order.status != "sold":
        flash("Somente pedidos vendidos podem ter a entrega confirmada.", "warning")
    elif order.delivered:
        flash("A entrega deste veículo já foi confirmada.", "warning")
    else:
        db.session.add(SaleDeliveryConfirmation(
            sale_id=order.id,
            confirmed_by_id=current_user.id,
            confirmed_at=datetime.utcnow(),
        ))
        previous_commission = money(order.commission_amount)
        order.delivered = True
        refresh_sale_financial_state(order)
        if money(order.commission_amount) != previous_commission:
            db.session.add(SaleCommissionHistory(
                sale_id=order.id,
                created_by_id=current_user.id,
                reason="Comissão adquirida após confirmação da entrega e do pagamento integral.",
                commission_rate=money(order.commission_rate),
                previous_total=money(order.total),
                new_total=money(order.total),
                previous_amount=previous_commission,
                new_amount=money(order.commission_amount),
            ))
        _ensure_etr_commission_notification(order)
        db.session.commit()
        flash("Entrega confirmada. A comissão foi definida conforme o responsável pelo pedido no momento da conclusão, se houver direito.", "success")
    return redirect(url_for("sales.detail", sale_id=order.id))


@bp.route("/<int:sale_id>/entrega", methods=["POST"])
@login_required
def update_delivery(sale_id):
    order = db.get_or_404(Sale, sale_id)
    if not can_manage_order(order):
        abort(403)
    if order.status != "sold":
        flash("A previsão só pode ser atualizada depois da confirmação da venda.", "warning")
        return redirect(url_for("sales.detail", sale_id=order.id))
    try:
        order.delivery_date = parse_date(request.form.get("delivery_date"))
    except ValueError:
        flash("Data de entrega inválida.", "danger")
        return redirect(url_for("sales.detail", sale_id=order.id))
    db.session.commit()
    flash("Previsão comercial de entrega atualizada.", "success")
    return redirect(url_for("sales.detail", sale_id=order.id))


def _safe_pdf_filename_part(value):
    """Remove caracteres proibidos em nomes de arquivos, preservando acentos."""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", value or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    # Evita nomes excessivamente longos em caminhos do Windows.
    return cleaned[:100].rstrip(" .") or "Cliente"


@bp.route("/<int:sale_id>/pdf")
@login_required
def pdf(sale_id):
    order = db.get_or_404(Sale, sale_id)
    if not user_can_access_sale(order):
        abort(403)
    logo = current_app.root_path + "/static/img/dragonservice-logo.png"
    output = create_sale_pdf(order, logo)
    customer_name = _safe_pdf_filename_part(order.customer.full_name)
    filename = f"Pedido #{order.id} - {customer_name}.pdf"
    return send_file(
        output,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=filename,
    )


def can_review_reopen():
    return has_permission("sales.reopen.review") or bool(current_user.can_manage_reopens)


@bp.route("/reaberturas")
@login_required
def reopen_requests():
    if not can_review_reopen():
        abort(403)
    requests_list = branch_scope_query(SaleReopenRequest.query.join(Sale).filter(
        SaleReopenRequest.status == "pending"
    )).order_by(SaleReopenRequest.requested_at.desc()).all()
    return render_template("reopen_requests.html", reopen_requests=requests_list)


@bp.route("/<int:sale_id>/solicitar-reabertura", methods=["POST"])
@login_required
def request_reopen(sale_id):
    order = db.get_or_404(Sale, sale_id)
    if not can_manage_order(order):
        abort(403)
    reason = request.form.get("reason", "").strip()
    pending = SaleReopenRequest.query.filter_by(sale_id=order.id, status="pending").first()
    unused_approval = SaleReopenRequest.query.filter_by(sale_id=order.id, status="approved", applied_at=None).first()
    if not (order.status == "sold" and order.delivered and order.payment_confirmed):
        flash("A reabertura só fica disponível depois da confirmação do pagamento e da entrega.", "warning")
    elif can_review_reopen():
        flash("Sua conta já tem permissão para gerenciar reaberturas. Use a opção de reabertura direta.", "warning")
    elif order.customer_type == "ETR" and order.commission_paid:
        flash("Este pedido ETR não pode ser reaberto porque a comissão ETR já foi paga.", "danger")
    elif order.commission_paid:
        flash("A comissão já foi paga. Não é possível reabrir este pedido para alterar valores.", "danger")
    elif pending or unused_approval:
        flash("Este pedido já possui uma solicitação pendente ou uma autorização de ajuste ainda não utilizada.", "warning")
    elif len(reason) < 5:
        flash("Explique o motivo da reabertura com pelo menos 5 caracteres.", "danger")
    else:
        reopen_request = SaleReopenRequest(
            sale_id=order.id, requested_by_id=current_user.id, reason=reason
        )
        db.session.add(reopen_request)
        db.session.flush()
        _notify_reopen_requested(reopen_request)
        db.session.commit()
        flash("Solicitação enviada para aprovação da gerência.", "success")
    return redirect(url_for("sales.detail", sale_id=order.id))


@bp.route("/<int:sale_id>/reabrir-direto", methods=["POST"])
@login_required
def reopen_directly(sale_id):
    order = db.get_or_404(Sale, sale_id)
    if not can_review_reopen() or not can_manage_order(order):
        abort(403)
    reason = request.form.get("reason", "").strip()
    pending = SaleReopenRequest.query.filter_by(sale_id=order.id, status="pending").first()
    unused_approval = SaleReopenRequest.query.filter_by(
        sale_id=order.id, status="approved", applied_at=None
    ).first()
    if not (order.status == "sold" and order.delivered and order.payment_confirmed):
        flash("Só é possível reabrir um pedido finalizado, com pagamento e entrega confirmados.", "warning")
    elif pending or unused_approval:
        flash("Este pedido já possui uma solicitação pendente ou autorização de reabertura não utilizada.", "warning")
    elif order.customer_type == "ETR" and order.commission_paid:
        flash("Este pedido ETR não pode ser reaberto porque a comissão ETR já foi paga.", "danger")
    elif order.commission_paid:
        flash("A comissão já foi paga. Este pedido não pode ser reaberto para ajustes.", "danger")
    elif len(reason) < 5:
        flash("Informe o motivo da reabertura com pelo menos 5 caracteres.", "danger")
    else:
        now = datetime.utcnow()
        db.session.add(SaleReopenRequest(
            sale_id=order.id, requested_by_id=current_user.id,
            reviewed_by_id=current_user.id, reason=reason,
            decision_note="Reabertura direta realizada por usuário autorizado.",
            status="approved", requested_at=now, reviewed_at=now,
            applied_at=now, was_delivered=bool(order.delivered),
            was_payment_confirmed=bool(order.payment_confirmed),
        ))
        if money(order.commission_amount) > 0:
            db.session.add(SaleCommissionHistory(
                sale_id=order.id, created_by_id=current_user.id,
                reason="Reabertura: comissão aguardando nova confirmação de pagamento.",
                commission_rate=money(order.commission_rate),
                previous_total=money(order.total), new_total=money(order.total),
                previous_amount=money(order.commission_amount), new_amount=Decimal("0.00"),
            ))
        start_new_payment_cycle(order)
        order.status = "open"
        order.delivered = False
        _notify_reopen_approved(order, current_user)
        db.session.commit()
        flash("Pedido reaberto e retornou para Pedido criado. Pagamentos, estornos e históricos anteriores foram mantidos.", "success")
    return redirect(url_for("sales.detail", sale_id=order.id))


@bp.route("/reaberturas/<int:request_id>/decidir", methods=["POST"])
@login_required
def decide_reopen(request_id):
    if not can_review_reopen():
        abort(403)
    reopen = db.get_or_404(SaleReopenRequest, request_id)
    if not user_can_access_sale(reopen.sale):
        abort(403)
    if reopen.status != "pending":
        flash("Esta solicitação já foi analisada.", "warning")
        return redirect(url_for("sales.reopen_requests"))
    decision = request.form.get("decision")
    note = request.form.get("decision_note", "").strip()
    order = reopen.sale
    if decision not in ("approve", "reject"):
        flash("Decisão inválida.", "danger")
    elif decision == "approve" and order.customer_type == "ETR" and order.commission_paid:
        flash("Este pedido ETR não pode ser reaberto porque a comissão ETR já foi paga.", "danger")
    elif decision == "approve" and (
        order.status != "sold" or not order.delivered
        or not order.payment_confirmed or order.commission_paid
    ):
        flash("O pedido não pode ser reaberto: pagamento e entrega precisam estar confirmados e a comissão não pode estar baixada.", "danger")
    else:
        reopen.status = "approved" if decision == "approve" else "rejected"
        reopen.reviewed_by_id = current_user.id
        reopen.reviewed_at = datetime.utcnow()
        reopen.decision_note = note or None
        if decision == "approve":
            reopen.was_delivered = bool(order.delivered)
            reopen.was_payment_confirmed = bool(order.payment_confirmed)
            if money(order.commission_amount) > 0:
                db.session.add(SaleCommissionHistory(
                    sale_id=order.id, created_by_id=current_user.id,
                    reason="Reabertura: comissão aguardando nova confirmação de pagamento.",
                    commission_rate=money(order.commission_rate),
                    previous_total=money(order.total), new_total=money(order.total),
                    previous_amount=money(order.commission_amount), new_amount=Decimal("0.00"),
                ))
            start_new_payment_cycle(order)
            order.status = "open"
            order.delivered = False
            _notify_reopen_approved(order, current_user)
            flash("Reabertura aprovada. O pedido voltou para Pedido criado; pagamentos, estornos e históricos foram preservados.", "success")
        else:
            flash("Solicitação de reabertura recusada.", "info")
        db.session.commit()
    return redirect(url_for("sales.reopen_requests"))


@bp.route("/gerencia/reaberturas/<int:user_id>/alternar", methods=["POST"])
@admin_required
def toggle_reopen_manager(user_id):
    target = db.get_or_404(User, user_id)
    if target.is_operational:
        flash("Contas do antigo setor operacional não podem receber permissões.", "warning")
    else:
        target.can_manage_reopens = not bool(target.can_manage_reopens)
        db.session.commit()
        flash(
            "Permissão para aprovar reaberturas " + ("concedida" if target.can_manage_reopens else "retirada") + ".",
            "success",
        )
    return redirect(url_for("admin.users"))
