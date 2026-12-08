
from uuid import UUID

from sqlalchemy.orm import Session

from app.repositories import event_repository, notification_repository
from app.schemas.notification import NotificationCreate


EVENT_TEMPLATES = {
    "measurement.abnormal": (
        "alert",
        "Mesure à vérifier",
        "Une de vos mesures nécessite votre attention. Consultez votre suivi.",
    ),
    "treatment.updated": (
        "info",
        "Traitement mis à jour",
        "Votre traitement a été mis à jour. Consultez les détails.",
    ),
    "teleconsultation.scheduled": (
        "info",
        "Téléconsultation planifiée",
        "Une téléconsultation a été planifiée. Consultez votre agenda.",
    ),
}


class UnknownEventType(Exception):
    pass


def build_notification_content(event_type: str, data: dict | None) -> tuple[str, str, str]:
    """Construit le type, le titre et le message contextualisés à partir de l'événement."""
    template = EVENT_TEMPLATES.get(event_type)
    if template is None:
        raise UnknownEventType(event_type)

    notification_type, title, message = template
    details = data or {}

    if event_type == "treatment.updated":
        med = details.get("medication_name")
        dosage = details.get("dosage")
        action = details.get("action")
        med_label = f"{med} ({dosage})" if med and dosage else med

        if action == "created" and med_label:
            title = "Nouveau traitement prescrit"
            message = f"Le traitement {med_label} a été ajouté à votre suivi."
        elif action == "stopped" and med_label:
            title = "Traitement arrêté"
            message = f"Le traitement {med_label} a été arrêté par votre médecin."
        elif action == "updated" and med_label:
            title = "Traitement mis à jour"
            message = f"Votre traitement {med_label} a été modifié. Consultez les détails."

    elif event_type == "measurement.abnormal":
        measurement = (
            details.get("measurement")
            if isinstance(details.get("measurement"), dict)
            else details
        )
        m_type = measurement.get("measurement_type")
        val = measurement.get("value")
        sec_val = measurement.get("secondary_value")
        unit = measurement.get("unit", "")
        if m_type and val is not None:
            val_label = f"{val}/{sec_val}" if sec_val is not None else f"{val}"
            suffix = f" {unit}" if unit else ""
            message = (
                f"Votre mesure ({m_type} : {val_label}{suffix}) dépasse les seuils de surveillance."
            )

    elif event_type == "teleconsultation.scheduled":
        scheduled_at = details.get("scheduled_at")
        action = details.get("action")
        if action == "requested":
            title = "Demande de téléconsultation"
            message = (
                f"Une demande de téléconsultation a été envoyée pour le {scheduled_at}."
                if scheduled_at
                else "Une nouvelle demande de téléconsultation a été envoyée."
            )
        elif scheduled_at:
            message = f"Une téléconsultation a été planifiée pour le {scheduled_at}."

    return notification_type, title, message


def process_event(
    db: Session,
    data,
    patient_user_id: UUID,
):
    notification_type, title, message = build_notification_content(
        data.event_type,
        data.data,
    )

    try:
        # 1. Enregistrer l'événement
        event = event_repository.create(db, data)

        # 2. Préparer la notification
        doctor_ids = getattr(data, "doctor_ids", None) or []
        primary_doctor_id = data.doctor_id or (doctor_ids[0] if doctor_ids else None)

        notification_data = NotificationCreate(
            patient_id=data.patient_id,
            doctor_id=primary_doctor_id,
            type=notification_type,
            title=title,
            message=message,
        )

        # 3. Créer la notification et ses destinataires
        notification = notification_repository.create(
            db=db,
            data=notification_data,
            patient_user_id=patient_user_id,
            source_event_id=event.id,
            extra_doctor_ids=doctor_ids,
        )

        # 4. Marquer l'événement comme traité
        event_repository.mark_processed(db, event)

        # Une seule validation de transaction
        db.commit()
        db.refresh(event)
        db.refresh(notification)

        return event, notification

    except Exception:
        db.rollback()
        raise