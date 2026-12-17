"""Fluxo operacional de preparação, agenda, serviços extras e entrega."""
from datetime import date, datetime, time, timedelta
from sqlalchemy import or_
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort
from flask_login import login_required, current_user
from models import db, Sale, User, Service, OperationalJob, OperationalTask, ExtraServiceRequest, OperationalNotification
from services.operational import ensure_operational_job, record_event, notify_user
from services.settings import get_setting

bp = Blueprint("operational", __name__, url_prefix="/operacional")

def guard():
    if not (current_user.is_admin or current_user.is_operational or current_user.role == "vendedor"):
        abort(403)


def get_job(sale_id):
    sale = db.get_or_404(Sale, sale_id)
    if sale.status != "sold":
        abort(404)
    if current_user.role == "vendedor" and sale.seller_id != current_user.id:
        abort(403)
    job = ensure_operational_job(sale, current_user.id)
    return sale, job


def assigned(job):
    if current_user.is_operational and not current_user.is_admin and job.responsible_id not in (None, current_user.id):
        abort(403)


def operator_write_required():
    if not (current_user.is_admin or current_user.is_operational):
        abort(403)


@bp.route("/")
@login_required
def index():
    guard()
    sales_query = Sale.query.filter_by(status="sold")
    if current_user.role == "vendedor":
        sales_query = sales_query.filter_by(seller_id=current_user.id)
    sales = sales_query.all()
    for sale in sales:
        ensure_operational_job(sale, current_user.id)
    db.session.commit()

    try:
        selected = date.fromisoformat(request.args.get("data", date.today().isoformat()))
    except ValueError:
        selected = date.today()
    mode = request.args.get("modo", "semana")
    if mode == "dia":
        start, end = selected, selected + timedelta(days=1)
    elif mode == "mes":
        start = selected.replace(day=1)
        end = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
    else:
        mode = "semana"
        start = selected - timedelta(days=selected.weekday())
        end = start + timedelta(days=7)

    query = OperationalJob.query.join(Sale).filter(
        Sale.status == "sold",
        OperationalJob.scheduled_at >= datetime.combine(start, time.min),
        OperationalJob.scheduled_at < datetime.combine(end, time.min))
    pending_query = OperationalJob.query.join(Sale).filter(
        Sale.status == "sold", OperationalJob.status != "delivered")
    if current_user.role == "vendedor":
        query = query.filter(Sale.seller_id == current_user.id)
        pending_query = pending_query.filter(Sale.seller_id == current_user.id)
    if current_user.is_operational and not current_user.is_admin:
        query = query.filter(or_(OperationalJob.responsible_id == current_user.id, OperationalJob.responsible_id.is_(None)))
        pending_query = pending_query.filter(or_(OperationalJob.responsible_id == current_user.id, OperationalJob.responsible_id.is_(None)))
    jobs = query.order_by(OperationalJob.scheduled_at).all()
    pending = pending_query.order_by(Sale.delivery_date.asc(), Sale.id.desc()).all()

    extras_query = ExtraServiceRequest.query.filter_by(status="pending")
    if current_user.role == "vendedor":
        extras_query = extras_query.join(Sale).filter(Sale.seller_id == current_user.id)
    extras = extras_query.order_by(ExtraServiceRequest.created_at).all()
    notifications = OperationalNotification.query.filter_by(recipient_id=current_user.id).order_by(
        OperationalNotification.created_at.desc()).limit(25).all()
    unread_count = OperationalNotification.query.filter_by(recipient_id=current_user.id, read_at=None).count()
    operators = User.query.filter_by(role="operador", active=True).order_by(User.full_name).all()
    metric_query = OperationalJob.query.join(Sale).filter(Sale.status == "sold")
    if current_user.role == "vendedor":
        metric_query = metric_query.filter(Sale.seller_id == current_user.id)
    today = date.today()
    try:
        cycle_start = date.fromisoformat(get_setting("operational_cycle_start") or today.replace(day=1).isoformat())
        cycle_end = date.fromisoformat(get_setting("operational_cycle_end") or today.isoformat())
        if cycle_start > cycle_end:
            raise ValueError
    except ValueError:
        cycle_start, cycle_end = today.replace(day=1), today
    metrics = {
        "pending": metric_query.filter(OperationalJob.status.notin_(("ready", "delivered"))).count(),
        "ready": metric_query.filter_by(status="ready").count(),
        "delivered": metric_query.filter(
            OperationalJob.delivered_at >= datetime.combine(cycle_start, time.min),
            OperationalJob.delivered_at < datetime.combine(cycle_end + timedelta(days=1), time.min)).count(),
    }
    return render_template("operational/index.html", jobs=jobs, pending=pending, extras=extras,
        notifications=notifications, unread_count=unread_count, operators=operators,
        selected=selected, mode=mode, start=start, end=end, metrics=metrics,
        cycle_start=cycle_start, cycle_end=cycle_end,
        can_operate=current_user.is_admin or current_user.is_operational)


@bp.route("/pedidos/<int:sale_id>")
@login_required
def detail(sale_id):
    guard()
    sale, job = get_job(sale_id)
    assigned(job)
    requests = ExtraServiceRequest.query.filter_by(sale_id=sale.id).order_by(ExtraServiceRequest.created_at.desc()).all()
    services = Service.query.filter_by(active=True).order_by(Service.name).all()
    operators = User.query.filter_by(role="operador", active=True).order_by(User.full_name).all()
    return render_template("operational/detail.html", sale=sale, job=job, requests=requests,
        services=services, operators=operators,
        can_operate=current_user.is_admin or current_user.is_operational)


@bp.route("/pedidos/<int:sale_id>/agenda", methods=["POST"])
@login_required
def schedule(sale_id):
    guard(); operator_write_required()
    sale, job = get_job(sale_id); assigned(job)
    raw = request.form.get("scheduled_at", "").strip()
    try:
        new_date = datetime.fromisoformat(raw) if raw else None
    except ValueError:
        flash("Data e horário inválidos.", "danger")
        return redirect(url_for("operational.detail", sale_id=sale.id))
    old = job.scheduled_at
    job.scheduled_at = new_date
    if current_user.is_admin:
        raw_id = request.form.get("responsible_id", "").strip()
        target = db.session.get(User, int(raw_id)) if raw_id.isdigit() else None
        if raw_id and (not target or not target.active or not target.is_operational):
            flash("Responsável operacional inválido.", "danger")
            return redirect(url_for("operational.detail", sale_id=sale.id))
        job.responsible_id = target.id if target else None
    job.updated_by_id = current_user.id
    if old != new_date:
        record_event(job, current_user.id, "schedule", f"Agenda alterada para {new_date.strftime('%d/%m/%Y %H:%M') if new_date else 'sem data'}.")
    if job.responsible_id:
        notify_user(job.responsible_id, sale.id, "Agenda atualizada", f"Pedido #{sale.id}: agenda ou responsável atualizado.")
    db.session.commit()
    flash("Agenda atualizada.", "success")
    return redirect(url_for("operational.detail", sale_id=sale.id))


@bp.route("/tarefas/<int:task_id>", methods=["POST"])
@login_required
def task_status(task_id):
    guard(); operator_write_required()
    task = db.get_or_404(OperationalTask, task_id); job = task.job; assigned(job)
    status = request.form.get("status")
    if status not in ("pending", "in_progress", "done"):
        abort(400)
    if job.status == "delivered":
        abort(403)
    task.status = status
    if status == "in_progress" and job.status in ("queued", "review"):
        job.status = "in_progress"
    if status != "done" and job.status == "ready":
        job.status = "in_progress"
        job.ready_at = None
        notify_user(job.sale.seller_id, job.sale_id, "Preparação reaberta",
            f"A etapa {task.title} foi reaberta no pedido #{job.sale_id}. O veículo não está mais pronto para entrega.", "warning")
    task.completed_by_id = current_user.id if status == "done" else None
    task.completed_at = datetime.utcnow() if status == "done" else None
    job.updated_by_id = current_user.id
    record_event(job, current_user.id, "task", f'Etapa "{task.title}" atualizada para {status}.')
    db.session.commit()
    flash("Etapa atualizada.", "success")
    return redirect(url_for("operational.detail", sale_id=job.sale_id))


@bp.route("/pedidos/<int:sale_id>/tarefas", methods=["POST"])
@login_required
def add_task(sale_id):
    guard(); operator_write_required()
    sale, job = get_job(sale_id); assigned(job)
    title = request.form.get("title", "").strip()
    if not title or len(title) > 160 or job.status in ("ready", "delivered"):
        flash("Não foi possível adicionar a etapa.", "danger")
    else:
        db.session.add(OperationalTask(job_id=job.id, title=title, position=len(job.tasks)+1,
            required=request.form.get("required") == "on", created_by_id=current_user.id))
        if job.status in ("queued", "review"):
            job.status = "in_progress"
        record_event(job, current_user.id, "task_added", f'Etapa "{title}" adicionada.')
        db.session.commit()
        flash("Etapa adicionada.", "success")
    return redirect(url_for("operational.detail", sale_id=sale.id))


@bp.route("/pedidos/<int:sale_id>/liberar", methods=["POST"])
@login_required
def ready(sale_id):
    guard(); operator_write_required()
    sale, job = get_job(sale_id); assigned(job)
    unfinished = [t for t in job.tasks if t.required and t.status != "done"]
    if unfinished:
        names = ", ".join(t.title for t in unfinished[:4])
        flash(f"Não foi possível liberar. Etapas obrigatórias pendentes: {names}.", "danger")
    elif job.status == "delivered":
        flash("O veículo já foi entregue.", "warning")
    elif job.status == "ready":
        flash("O veículo já está marcado como pronto para entrega.", "info")
    else:
        job.status = "ready"; job.ready_at = datetime.utcnow(); job.updated_by_id = current_user.id
        record_event(job, current_user.id, "ready", "Veículo pronto para entrega.")
        notify_user(sale.seller_id, sale.id, "Veículo pronto para entrega",
            f"O veículo do pedido #{sale.id} está pronto. A entrega deve ser confirmada pelo vendedor.", "success")
        db.session.commit()
        flash("Veículo marcado como pronto para entrega. O vendedor deverá confirmar a entrega no pedido.", "success")
    return redirect(url_for("operational.detail", sale_id=sale.id))


@bp.route("/pedidos/<int:sale_id>/extras", methods=["POST"])
@login_required
def extra_request(sale_id):
    guard(); operator_write_required()
    sale, job = get_job(sale_id); assigned(job)
    service_id = request.form.get("service_id", type=int)
    service = db.session.get(Service, service_id) if service_id else None
    reason = request.form.get("reason", "").strip()
    if not service or not service.active or len(reason) < 8:
        flash("Selecione um serviço ativo do catálogo e informe uma justificativa (mínimo de 8 caracteres).", "danger")
    else:
        req = ExtraServiceRequest(sale_id=sale.id, service_id=service.id,
            service_name=service.name, reason=reason, requested_by_id=current_user.id)
        db.session.add(req)
        record_event(job, current_user.id, "extra_requested", f'Solicitado serviço extra "{service.name}".')
        notify_user(sale.seller_id, sale.id, "Aprovação de serviço extra",
            f"Há uma solicitação de {service.name} no pedido #{sale.id}.", "warning")
        db.session.commit()
        flash("Solicitação encaminhada ao vendedor responsável.", "success")
    return redirect(url_for("operational.detail", sale_id=sale.id))


@bp.route("/extras/<int:request_id>/decidir", methods=["POST"])
@login_required
def decide_extra(request_id):
    req = db.get_or_404(ExtraServiceRequest, request_id)
    if not (current_user.is_admin or req.sale.seller_id == current_user.id):
        abort(403)
    if req.status != "pending":
        flash("Solicitação já decidida.", "warning")
    else:
        decision = request.form.get("decision")
        if decision not in ("approved", "rejected"):
            abort(400)
        req.status = decision; req.decided_by_id = current_user.id; req.decided_at = datetime.utcnow()
        req.decision_note = request.form.get("decision_note", "").strip() or None
        job = ensure_operational_job(req.sale, current_user.id)
        if decision == "approved":
            if job.status == "ready":
                job.status = "in_progress"; job.ready_at = None
            db.session.add(OperationalTask(job_id=job.id, title=req.service_name,
                quantity=1, position=len(job.tasks)+1, required=True, created_by_id=current_user.id))
        message = f'Serviço extra "{req.service_name}" {"aprovado" if decision == "approved" else "recusado"}.'
        record_event(job, current_user.id, "extra_decision", message)
        notify_user(req.requested_by_id, req.sale_id, "Decisão de serviço extra", message,
            "success" if decision == "approved" else "warning")
        db.session.commit()
        flash(message, "success")
    return redirect(url_for("operational.detail", sale_id=req.sale_id))


@bp.route("/notificacoes/<int:notification_id>/ler", methods=["POST"])
@login_required
def read_notification(notification_id):
    guard()
    item = db.get_or_404(OperationalNotification, notification_id)
    if item.recipient_id != current_user.id: abort(403)
    item.read_at = datetime.utcnow(); db.session.commit()
    return redirect(url_for("operational.index"))
