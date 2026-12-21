"""Fluxo operacional de preparação, agenda e acompanhamento da entrega."""
from datetime import date, datetime, time, timedelta
from sqlalchemy import or_
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort
from flask_login import login_required, current_user
from models import db, Sale, User, OperationalJob, OperationalTask, OperationalNotification
from services.operational import (
    ensure_operational_job, record_event, notify_user,
    user_can_access_operational_sale,
)
from services.settings import get_cycle_period
from services.authorization import branch_scope_query, can_access_branch, has_permission

bp = Blueprint("operational", __name__, url_prefix="/operacional")

def guard():
    seller_access = (
        current_user.role == "vendedor"
        and (
            has_permission("sales.view_own")
            or has_permission("sales.view_all")
        )
    )
    if not (current_user.is_admin or current_user.is_operational or seller_access):
        abort(403)


def get_job(sale_id):
    sale = db.get_or_404(Sale, sale_id)
    if sale.status != "sold":
        abort(404)
    if (
        current_user.role == "vendedor"
        and not has_permission("sales.view_all")
        and not user_can_access_operational_sale(current_user, sale)
    ):
        abort(403)
    job = ensure_operational_job(sale, current_user.id)
    return sale, job


def assigned(job):
    branch_id = job.sale.responsible_branch_id or job.sale.origin_branch_id
    if not can_access_branch(branch_id):
        abort(403)
    if current_user.is_operational and not current_user.is_admin and job.responsible_id not in (None, current_user.id):
        abort(403)


def operator_write_required():
    if not (current_user.is_admin or current_user.is_operational):
        abort(403)


@bp.route("/")
@login_required
def index():
    guard()
    sales_query = branch_scope_query(Sale.query.filter_by(status="sold"))
    if current_user.role == "vendedor" and not has_permission("sales.view_all"):
        sales_query = sales_query.filter(or_(
            Sale.seller_id == current_user.id,
            Sale.responsible_id == current_user.id,
        ))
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

    query = branch_scope_query(OperationalJob.query.join(Sale).filter(
        Sale.status == "sold",
        OperationalJob.scheduled_at >= datetime.combine(start, time.min),
        OperationalJob.scheduled_at < datetime.combine(end, time.min)))
    pending_query = branch_scope_query(OperationalJob.query.join(Sale).filter(
        Sale.status == "sold", OperationalJob.status.notin_(("ready", "delivered"))))
    ready_query = branch_scope_query(OperationalJob.query.join(Sale).filter(
        Sale.status == "sold", OperationalJob.status == "ready"))
    if current_user.role == "vendedor" and not has_permission("sales.view_all"):
        seller_scope = or_(
            Sale.seller_id == current_user.id,
            Sale.responsible_id == current_user.id,
        )
        query = query.filter(seller_scope)
        pending_query = pending_query.filter(seller_scope)
        ready_query = ready_query.filter(seller_scope)
    if current_user.is_operational and not current_user.is_admin:
        query = query.filter(or_(OperationalJob.responsible_id == current_user.id, OperationalJob.responsible_id.is_(None)))
        pending_query = pending_query.filter(or_(OperationalJob.responsible_id == current_user.id, OperationalJob.responsible_id.is_(None)))
        ready_query = ready_query.filter(or_(OperationalJob.responsible_id == current_user.id, OperationalJob.responsible_id.is_(None)))
    jobs = query.order_by(OperationalJob.scheduled_at).all()
    pending = pending_query.order_by(Sale.delivery_date.asc(), Sale.id.desc()).all()
    ready_jobs = ready_query.order_by(Sale.delivery_date.asc(), OperationalJob.ready_at.asc()).all()

    operators = User.query.filter_by(role="operador", active=True).order_by(User.full_name).all()
    metric_query = branch_scope_query(
        OperationalJob.query.join(Sale).filter(Sale.status == "sold")
    )
    if current_user.role == "vendedor" and not has_permission("sales.view_all"):
        metric_query = metric_query.filter(or_(
            Sale.seller_id == current_user.id,
            Sale.responsible_id == current_user.id,
        ))
    if current_user.is_operational and not current_user.is_admin:
        metric_query = metric_query.filter(or_(OperationalJob.responsible_id == current_user.id, OperationalJob.responsible_id.is_(None)))
    cycle_start, cycle_end = get_cycle_period()
    today_start = datetime.combine(date.today(), time.min)
    tomorrow_start = today_start + timedelta(days=1)
    metrics = {
        "pending": metric_query.filter_by(status="queued").count(),
        "in_progress": metric_query.filter_by(status="in_progress").count(),
        "review": metric_query.filter_by(status="review").count(),
        "ready": metric_query.filter_by(status="ready").count(),
        "today": metric_query.filter(OperationalJob.scheduled_at >= today_start, OperationalJob.scheduled_at < tomorrow_start).count(),
        "overdue": metric_query.filter(Sale.delivery_date < date.today(), Sale.delivered.is_(False)).count(),
        "delivered": metric_query.filter(
            OperationalJob.delivered_at >= datetime.combine(cycle_start, time.min),
            OperationalJob.delivered_at < datetime.combine(cycle_end + timedelta(days=1), time.min)).count(),
    }
    return render_template("operational/index.html", jobs=jobs, pending=pending, ready_jobs=ready_jobs, operators=operators,
        selected=selected, mode=mode, start=start, end=end, metrics=metrics,
        cycle_start=cycle_start, cycle_end=cycle_end,
        can_operate=current_user.is_admin or current_user.is_operational)


@bp.route("/pedidos/<int:sale_id>")
@login_required
def detail(sale_id):
    guard()
    sale, job = get_job(sale_id)
    assigned(job)
    operators = User.query.filter_by(role="operador", active=True).order_by(User.full_name).all()
    return render_template("operational/detail.html", sale=sale, job=job, operators=operators,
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


@bp.route("/notificacoes/<int:notification_id>/ler", methods=["POST"])
@login_required
def read_notification(notification_id):
    guard()
    item = db.get_or_404(OperationalNotification, notification_id)
    if item.recipient_id != current_user.id: abort(403)
    item.read_at = datetime.utcnow(); db.session.commit()
    return redirect(url_for("operational.index"))


@bp.route("/notificacoes/limpar", methods=["POST"])
@login_required
def clear_notifications():
    guard()
    OperationalNotification.query.filter_by(recipient_id=current_user.id).delete(synchronize_session=False)
    db.session.commit()
    flash("Notificações limpas.", "success")
    return redirect(request.referrer or url_for("operational.index"))
