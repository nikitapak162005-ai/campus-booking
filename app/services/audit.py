import uuid

from sqlalchemy.orm import Session

from app.models import AuditLog


def audit(db: Session, actor_id: uuid.UUID | None, action: str, entity_id, **details) -> None:
    """Write an audit record in the caller's transaction (saved only if the change itself is saved)."""
    db.add(AuditLog(actor_id=actor_id, action=action, entity_id=str(entity_id),
                    details={k: str(v) for k, v in details.items()} or None))
