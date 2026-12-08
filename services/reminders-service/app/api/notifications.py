
from uuid import UUID

from app.models.event import EventReceived
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import CurrentUser, get_current_user, require_admin
from app.models.notification import Notification
from app.models.notification_recipient import NotificationRecipient
from app.repositories import notification_repository
from app.schemas.notification import (
    MarkAllReadResponse,
    NotificationCreate,
    NotificationDetail,
    NotificationList,
    NotificationRead,
    UnreadCountResponse,
)
from app.services.patient_client import get_authorized_patient


router = APIRouter(
    prefix="/api/v1/notifications",
    tags=["notifications"],
)


def _get_recipient(
    db: Session,
    notification_id: UUID,
    current_user: CurrentUser,
):
    return db.scalar(
        select(NotificationRecipient).where(
            NotificationRecipient.notification_id == notification_id,
            NotificationRecipient.user_id == current_user.id,
            NotificationRecipient.role == current_user.role,
            NotificationRecipient.is_deleted.is_(False),
        )
    )


def _notification_response(
    notification: Notification,
    recipient: NotificationRecipient,
    patient_recipient: NotificationRecipient | None = None,
) -> NotificationRead:
    response = NotificationRead.model_validate(notification)
    updates = {
        "is_read": recipient.is_read,
        "read_at": recipient.read_at,
    }
    if patient_recipient is not None:
        updates["patient_is_read"] = patient_recipient.is_read
        updates["patient_read_at"] = patient_recipient.read_at

    return response.model_copy(update=updates)


@router.get("", response_model=NotificationList)
def list_notifications(
    patient_id: UUID | None = None,
    unread_only: bool = False,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    if current_user.role == "PATIENT":
        identity = get_authorized_patient(current_user)

        if patient_id is not None and patient_id != identity.patient_id:
            raise HTTPException(
                status_code=403,
                detail="Accès interdit à ce patient",
            )

        items, total = notification_repository.list_for_patient(
            db,
            current_user.id,
            limit,
            offset,
            unread_only,
        )

    elif current_user.role == "ADMIN":
        items, total = notification_repository.list_for_doctor(
            db,
            current_user.id,
            limit,
            offset,
            unread_only,
            patient_id,
        )

    else:
        raise HTTPException(status_code=403, detail="Accès interdit")

    patient_recipients = (
        notification_repository.get_patient_recipients_map(
            db, [n.id for n in items]
        )
        if current_user.role == "ADMIN"
        else {}
    )

    result = []

    for notification in items:
        recipient = _get_recipient(db, notification.id, current_user)

        if recipient is not None:
            result.append(
                _notification_response(
                    notification,
                    recipient,
                    patient_recipients.get(notification.id),
                )
            )

    return NotificationList(
        items=result,
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("", response_model=NotificationRead, status_code=status.HTTP_201_CREATED)
def create_manual_notification(
    payload: NotificationCreate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    """Permet au médecin d'envoyer un rappel ou une notification manuelle à un patient."""
    identity = get_authorized_patient(current_user, payload.patient_id)

    data = payload.model_copy(update={"doctor_id": current_user.id})
    notification = notification_repository.create(
        db=db,
        data=data,
        patient_user_id=identity.user_id,
        source_event_id=None,
    )
    db.commit()
    db.refresh(notification)

    recipient = _get_recipient(db, notification.id, current_user)
    if recipient is not None:
        return _notification_response(notification, recipient)
    return NotificationRead.model_validate(notification)


@router.get("/unread-count", response_model=UnreadCountResponse)
def get_unread_count(
    patient_id: UUID | None = None,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Retourne le nombre de notifications non lues pour l'utilisateur connecté."""
    if current_user.role == "PATIENT":
        identity = get_authorized_patient(current_user)
        if patient_id is not None and patient_id != identity.patient_id:
            raise HTTPException(status_code=403, detail="Accès interdit à ce patient")
        count = notification_repository.count_unread(db, current_user.id, "PATIENT")
    elif current_user.role == "ADMIN":
        count = notification_repository.count_unread(
            db, current_user.id, "ADMIN", patient_id
        )
    else:
        raise HTTPException(status_code=403, detail="Accès interdit")

    return UnreadCountResponse(unread_count=count)


@router.patch("/read-all", response_model=MarkAllReadResponse)
def mark_all_notifications_as_read(
    patient_id: UUID | None = None,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Marque toutes les notifications non lues comme lues pour l'utilisateur connecté."""
    if current_user.role == "PATIENT":
        identity = get_authorized_patient(current_user)
        if patient_id is not None and patient_id != identity.patient_id:
            raise HTTPException(status_code=403, detail="Accès interdit à ce patient")
        updated = notification_repository.mark_all_as_read(
            db, current_user.id, "PATIENT"
        )
    elif current_user.role == "ADMIN":
        updated = notification_repository.mark_all_as_read(
            db, current_user.id, "ADMIN", patient_id
        )
    else:
        raise HTTPException(status_code=403, detail="Accès interdit")

    db.commit()
    return MarkAllReadResponse(updated_count=updated)


@router.get("/{notification_id}", response_model=NotificationDetail)
def get_notification(
    notification_id: UUID,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    notification = notification_repository.get(db, notification_id)

    if notification is None:
        raise HTTPException(
            status_code=404,
            detail="Notification introuvable",
        )

    recipient = _get_recipient(db, notification_id, current_user)

    if recipient is None:
        raise HTTPException(
            status_code=403,
            detail="Accès interdit à cette notification",
        )
    event_details = None
    if notification.source_event_id:
        event = db.get(EventReceived, notification.source_event_id)

        if event is not None:
            payload = event.payload or {}

            event_details = {
                "event_type": event.event_type,
                "occurred_at": payload.get("occurred_at"),
                "data": payload.get("data") or {},
                "received_at": event.received_at,
            }

    patient_recipient = (
        notification_repository.get_patient_recipients_map(db, [notification.id]).get(
            notification.id
        )
        if current_user.role == "ADMIN"
        else None
    )
    response = _notification_response(notification, recipient, patient_recipient)

    return NotificationDetail(
        **response.model_dump(),
        event_details=event_details,
    )

@router.patch("/{notification_id}/read", response_model=NotificationRead)
def mark_notification_as_read(
    notification_id: UUID,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    notification = notification_repository.get(db, notification_id)

    if notification is None:
        raise HTTPException(
            status_code=404,
            detail="Notification introuvable",
        )

    recipient = notification_repository.mark_as_read(
        db,
        notification_id,
        current_user.id,
        current_user.role,
    )

    if recipient is None:
        raise HTTPException(
            status_code=403,
            detail="Accès interdit à cette notification",
        )

    db.commit()
    db.refresh(recipient)

    return _notification_response(notification, recipient)


@router.delete("/{notification_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_notification(
    notification_id: UUID,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Supprime la notification pour l'utilisateur connecté."""
    notification = notification_repository.get(db, notification_id)
    if notification is None:
        raise HTTPException(
            status_code=404,
            detail="Notification introuvable",
        )

    deleted = notification_repository.delete_for_recipient(
        db,
        notification_id,
        current_user.id,
        current_user.role,
    )
    if not deleted:
        raise HTTPException(
            status_code=403,
            detail="Accès interdit à cette notification",
        )

    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)