"""Criação idempotente de fichas operacionais e histórico."""
from datetime import datetime
from models import db, OperationalJob, OperationalTask, OperationalEvent, OperationalNotification


def user_can_access_operational_sale(user, sale):
    """Vendedor original ou responsável atual pode acompanhar a ficha do pedido."""
    if getattr(user, "role", None) == "vendedor":
        return getattr(user, "id", None) in {
            getattr(sale, "seller_id", None),
            getattr(sale, "responsible_id", None),
        }
    return True


def ensure_operational_job(sale, actor_id=None):
    if sale.status != "sold":
        return None
    job = OperationalJob.query.filter_by(sale_id=sale.id).first()
    if job:
        return job
    job = OperationalJob(sale_id=sale.id, status="delivered" if sale.delivered else "queued",
        delivered_at=None, created_by_id=actor_id, updated_by_id=actor_id)
    db.session.add(job)
    db.session.flush()
    for position, item in enumerate(sale.items, 1):
        job.tasks.append(OperationalTask(sale_item_id=item.id, title=item.service_name,
            quantity=item.quantity, position=position, required=True, created_by_id=actor_id))
    job.events.append(OperationalEvent(actor_id=actor_id, event_type="created",
        description=f"Ficha de preparação criada a partir do pedido #{sale.id}."))
    db.session.flush()
    return job

def record_event(job, actor_id, event_type, description):
    db.session.add(OperationalEvent(job_id=job.id, actor_id=actor_id,
        event_type=event_type, description=description))

def notify_user(user_id, sale_id, title, message, kind="info"):
    if user_id:
        db.session.add(OperationalNotification(recipient_id=user_id, sale_id=sale_id,
            title=title, message=message, kind=kind))
