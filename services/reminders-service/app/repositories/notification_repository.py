
import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.notification import Notification
from app.models.notification_recipient import NotificationRecipient
from app.schemas.notification import NotificationCreate


def create(
    db: Session,
    data: NotificationCreate,
    patient_user_id: uuid.UUID,
    source_event_id: uuid.UUID | None = None,
    extra_doctor_ids: list[uuid.UUID] | None = None,
) -> Notification:
    notification = Notification(
        **data.model_dump(),
        source_event_id=source_event_id,
    )
    db.add(notification)
    db.flush()

    # Destinataire patient : User.id provenant du service Patients
    db.add(
        NotificationRecipient(
            notification_id=notification.id,
            user_id=patient_user_id,
            role="PATIENT",
        )
    )

    # Destinataires médecins : doctor_id / doctor_ids sont déjà des User.id dans Auth
    doctor_recipients: list[uuid.UUID] = []
    if data.doctor_id:
        doctor_recipients.append(data.doctor_id)
    for doc_id in extra_doctor_ids or []:
        if doc_id and doc_id not in doctor_recipients:
            doctor_recipients.append(doc_id)

    for doc_id in doctor_recipients:
        db.add(
            NotificationRecipient(
                notification_id=notification.id,
                user_id=doc_id,
                role="ADMIN",
            )
        )

    db.flush()
    return notification


def get(db: Session, notification_id: uuid.UUID):
    return db.get(Notification, notification_id)


def _list_for_recipient(
    db: Session,
    user_id: uuid.UUID,
    role: str,
    limit: int,
    offset: int,
    unread_only: bool,
    patient_id: uuid.UUID | None = None,
):
    query = (
        select(Notification)
        .join(
            NotificationRecipient,
            NotificationRecipient.notification_id == Notification.id,
        )
        .where(
            NotificationRecipient.user_id == user_id,
            NotificationRecipient.role == role,
            NotificationRecipient.is_deleted.is_(False),
        )
    )

    if unread_only:
        query = query.where(NotificationRecipient.is_read.is_(False))

    if patient_id is not None:
        query = query.where(Notification.patient_id == patient_id)

    count_query = select(func.count()).select_from(query.subquery())
    total = db.scalar(count_query) or 0

    items = db.scalars(
        query.order_by(Notification.created_at.desc())
        .limit(limit)
        .offset(offset)
    ).all()

    return items, total


def list_for_patient(
    db: Session,
    patient_user_id: uuid.UUID,
    limit: int = 20,
    offset: int = 0,
    unread_only: bool = False,
):
    return _list_for_recipient(
        db, patient_user_id, "PATIENT", limit, offset, unread_only
    )


def list_for_doctor(
    db: Session,
    doctor_user_id: uuid.UUID,
    limit: int = 20,
    offset: int = 0,
    unread_only: bool = False,
    patient_id: uuid.UUID | None = None,
):
   return _list_for_recipient(
    db,
    doctor_user_id,
    "ADMIN",
    limit,
    offset,
    unread_only,
    patient_id,
)


def mark_as_read(
    db: Session,
    notification_id: uuid.UUID,
    user_id: uuid.UUID,
    role: str,
):
    recipient = db.scalar(
        select(NotificationRecipient).where(
            NotificationRecipient.notification_id == notification_id,
            NotificationRecipient.user_id == user_id,
            NotificationRecipient.role == role,
            NotificationRecipient.is_deleted.is_(False),
        )
    )

    if recipient is None:
        return None

    if not recipient.is_read:
        recipient.is_read = True
        recipient.read_at = datetime.now(timezone.utc)
        db.flush()

    return recipient


def count_unread(
    db: Session,
    user_id: uuid.UUID,
    role: str,
    patient_id: uuid.UUID | None = None,
) -> int:
    query = (
        select(func.count(NotificationRecipient.id))
        .join(
            Notification,
            Notification.id == NotificationRecipient.notification_id,
        )
        .where(
            NotificationRecipient.user_id == user_id,
            NotificationRecipient.role == role,
            NotificationRecipient.is_read.is_(False),
            NotificationRecipient.is_deleted.is_(False),
        )
    )

    if patient_id is not None:
        query = query.where(Notification.patient_id == patient_id)

    return db.scalar(query) or 0


def mark_all_as_read(
    db: Session,
    user_id: uuid.UUID,
    role: str,
    patient_id: uuid.UUID | None = None,
) -> int:
    query = (
        select(NotificationRecipient)
        .join(
            Notification,
            Notification.id == NotificationRecipient.notification_id,
        )
        .where(
            NotificationRecipient.user_id == user_id,
            NotificationRecipient.role == role,
            NotificationRecipient.is_read.is_(False),
            NotificationRecipient.is_deleted.is_(False),
        )
    )

    if patient_id is not None:
        query = query.where(Notification.patient_id == patient_id)

    recipients = db.scalars(query).all()
    now = datetime.now(timezone.utc)

    for recipient in recipients:
        recipient.is_read = True
        recipient.read_at = now

    if recipients:
        db.flush()

    return len(recipients)


def delete_for_recipient(
    db: Session,
    notification_id: uuid.UUID,
    user_id: uuid.UUID,
    role: str,
) -> bool:
    recipient = db.scalar(
        select(NotificationRecipient).where(
            NotificationRecipient.notification_id == notification_id,
            NotificationRecipient.user_id == user_id,
            NotificationRecipient.role == role,
            NotificationRecipient.is_deleted.is_(False),
        )
    )

    if recipient is None:
        return False

    recipient.is_deleted = True
    recipient.deleted_at = datetime.now(timezone.utc)
    db.flush()

    return True


def get_patient_recipients_map(
    db: Session,
    notification_ids: list[uuid.UUID],
) -> dict[uuid.UUID, NotificationRecipient]:
    if not notification_ids:
        return {}

    recipients = db.scalars(
        select(NotificationRecipient).where(
            NotificationRecipient.notification_id.in_(notification_ids),
            NotificationRecipient.role == "PATIENT",
        )
    ).all()

    return {r.notification_id: r for r in recipients}