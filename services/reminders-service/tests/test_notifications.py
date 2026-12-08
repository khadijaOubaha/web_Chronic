
import time
import uuid

import jwt

PATIENT_ID = "11111111-1111-1111-1111-111111111111"
PATIENT_USER_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
DOCTOR_ID = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
URL = "/api/v1/notifications"
EVENT_URL = "/api/v1/events"

JWT_SECRET = "chroniccare-test-secret-key-32-bytes-minimum"


def make_token(user_id, role):
    user_id = str(user_id)
    now = int(time.time())

    payload = {
        "sub": user_id,
        "role": role,
        "iat": now,
        "exp": now + 3600,
    }

    token = jwt.encode(
        payload,
        JWT_SECRET,
        algorithm="HS256"
    )

    return {"Authorization": f"Bearer {token}"}


def create_event(client, mock_patients_service, title="Mesure anormale"):
    return client.post(
        EVENT_URL,
        json={
            "event_type": "measurement.abnormal",
            "patient_id": PATIENT_ID,
            "doctor_id": DOCTOR_ID,
            "data": {"title": title},
        },
        headers=make_token(DOCTOR_ID, "ADMIN"),
    )


def test_event_creates_notification_for_patient_and_doctor(
    client,
    mock_patients_service,
):
    response = create_event(client, mock_patients_service)

    assert response.status_code == 201

    # Le médecin doit recevoir sa propre notification.
    doctor_response = client.get(
        URL,
        headers=make_token(DOCTOR_ID, "ADMIN"),
    )

    assert doctor_response.status_code == 200
    assert doctor_response.json()["total"] == 1

    # Le patient doit également recevoir la notification.
    patient_response = client.get(
        URL,
        headers=make_token(PATIENT_USER_ID, "PATIENT"),
    )

    assert patient_response.status_code == 200
    assert patient_response.json()["total"] == 1


def test_patient_and_doctor_have_independent_read_states(
    client,
    mock_patients_service,
):
    created = create_event(client, mock_patients_service)
    assert created.status_code == 201

    notification_id = created.json()["notification_id"]

    # Le médecin marque sa notification comme lue.
    doctor_read = client.patch(
        f"{URL}/{notification_id}/read",
        headers=make_token(DOCTOR_ID, "ADMIN"),
    )

    assert doctor_read.status_code == 200
    assert doctor_read.json()["is_read"] is True

    # Le patient conserve son état non lu.
    patient_notification = client.get(
        f"{URL}/{notification_id}",
        headers=make_token(PATIENT_USER_ID, "PATIENT"),
    )

    assert patient_notification.status_code == 200
    assert patient_notification.json()["is_read"] is False


def test_get_unknown_notification_returns_404(client):
    response = client.get(
        f"{URL}/{uuid.uuid4()}",
        headers=make_token(DOCTOR_ID, "ADMIN"),
    )

    assert response.status_code == 404


def test_unread_only_filter(
    client,
    mock_patients_service,
):
    first = create_event(client, mock_patients_service)
    second = create_event(client, mock_patients_service)

    assert first.status_code == 201
    assert second.status_code == 201

    client.patch(
        f"{URL}/{first.json()['notification_id']}/read",
        headers=make_token(DOCTOR_ID, "ADMIN"),
    )

    response = client.get(
        URL,
        params={"unread_only": True},
        headers=make_token(DOCTOR_ID, "ADMIN"),
    )

    assert response.status_code == 200
    assert response.json()["total"] == 1


def test_notification_is_not_accessible_to_another_user(
    client,
    mock_patients_service,
):
    created = create_event(client, mock_patients_service)
    assert created.status_code == 201

    another_user = uuid.uuid4()

    response = client.get(
        f"{URL}/{created.json()['notification_id']}",
        headers=make_token(another_user, "ADMIN"),
    )

    assert response.status_code == 403


def test_doctor_can_create_manual_notification(
    client,
    mock_patients_service,
):
    response = client.post(
        URL,
        json={
            "patient_id": PATIENT_ID,
            "type": "reminder",
            "title": "Rappel rendez-vous",
            "message": "N'oubliez pas de prendre votre tension ce matin.",
        },
        headers=make_token(DOCTOR_ID, "ADMIN"),
    )

    assert response.status_code == 201
    body = response.json()
    assert body["title"] == "Rappel rendez-vous"
    assert body["source_event_id"] is None
    assert body["doctor_id"] == DOCTOR_ID

    patient_list = client.get(
        URL,
        headers=make_token(PATIENT_USER_ID, "PATIENT"),
    )
    assert patient_list.status_code == 200
    assert patient_list.json()["total"] == 1


def test_patient_cannot_create_manual_notification(client):
    response = client.post(
        URL,
        json={
            "patient_id": PATIENT_ID,
            "type": "reminder",
            "title": "Test",
            "message": "Interdit aux patients",
        },
        headers=make_token(PATIENT_USER_ID, "PATIENT"),
    )

    assert response.status_code == 403


def test_unread_count_and_mark_all_as_read(
    client,
    mock_patients_service,
):
    assert create_event(client, mock_patients_service).status_code == 201
    assert create_event(client, mock_patients_service).status_code == 201

    count_before = client.get(
        f"{URL}/unread-count",
        headers=make_token(PATIENT_USER_ID, "PATIENT"),
    )
    assert count_before.status_code == 200
    assert count_before.json()["unread_count"] == 2

    mark_all = client.patch(
        f"{URL}/read-all",
        headers=make_token(PATIENT_USER_ID, "PATIENT"),
    )
    assert mark_all.status_code == 200
    assert mark_all.json()["updated_count"] == 2

    count_after = client.get(
        f"{URL}/unread-count",
        headers=make_token(PATIENT_USER_ID, "PATIENT"),
    )
    assert count_after.status_code == 200
    assert count_after.json()["unread_count"] == 0


def test_delete_notification_for_recipient(
    client,
    mock_patients_service,
):
    created = create_event(client, mock_patients_service)
    assert created.status_code == 201
    notification_id = created.json()["notification_id"]

    deleted = client.delete(
        f"{URL}/{notification_id}",
        headers=make_token(PATIENT_USER_ID, "PATIENT"),
    )
    assert deleted.status_code == 204

    # Le patient ne la voit plus, mais le médecin la conserve.
    patient_list = client.get(
        URL,
        headers=make_token(PATIENT_USER_ID, "PATIENT"),
    )
    assert patient_list.json()["total"] == 0

    doctor_list = client.get(
        URL,
        headers=make_token(DOCTOR_ID, "ADMIN"),
    )
    assert doctor_list.json()["total"] == 1


def test_contextual_treatment_event_message(
    client,
    mock_patients_service,
):
    response = client.post(
        EVENT_URL,
        json={
            "event_type": "treatment.updated",
            "patient_id": PATIENT_ID,
            "doctor_id": DOCTOR_ID,
            "data": {
                "action": "stopped",
                "medication_name": "Metformine",
                "dosage": "500mg",
            },
        },
        headers=make_token(DOCTOR_ID, "ADMIN"),
    )
    assert response.status_code == 201

    notif_id = response.json()["notification_id"]
    detail = client.get(
        f"{URL}/{notif_id}",
        headers=make_token(PATIENT_USER_ID, "PATIENT"),
    )
    assert detail.status_code == 200
    assert detail.json()["title"] == "Traitement arrêté"
    assert "Metformine (500mg)" in detail.json()["message"]


def test_doctor_sees_patient_read_status(
    client,
    mock_patients_service,
):
    created = create_event(client, mock_patients_service)
    assert created.status_code == 201
    notif_id = created.json()["notification_id"]

    doctor_before = client.get(
        f"{URL}/{notif_id}",
        headers=make_token(DOCTOR_ID, "ADMIN"),
    )
    assert doctor_before.status_code == 200
    assert doctor_before.json()["patient_is_read"] is False
    assert doctor_before.json()["patient_read_at"] is None

    # Le patient lit la notification.
    patient_read = client.patch(
        f"{URL}/{notif_id}/read",
        headers=make_token(PATIENT_USER_ID, "PATIENT"),
    )
    assert patient_read.status_code == 200

    # Le médecin voit que le patient a lu la notification, tout en gardant son propre is_read.
    doctor_after = client.get(
        f"{URL}/{notif_id}",
        headers=make_token(DOCTOR_ID, "ADMIN"),
    )
    assert doctor_after.status_code == 200
    assert doctor_after.json()["patient_is_read"] is True
    assert doctor_after.json()["patient_read_at"] is not None
    assert doctor_after.json()["is_read"] is False

    doctor_list = client.get(URL, headers=make_token(DOCTOR_ID, "ADMIN"))
    assert doctor_list.status_code == 200
    assert doctor_list.json()["items"][0]["patient_is_read"] is True


def test_soft_delete_keeps_notification_in_database(
    client,
    mock_patients_service,
):
    from app.core.database import get_db
    from app.main import app
    from app.models.notification import Notification
    from app.models.notification_recipient import NotificationRecipient

    created = create_event(client, mock_patients_service)
    assert created.status_code == 201
    notif_id = uuid.UUID(created.json()["notification_id"])

    # Suppression côté patient et côté médecin.
    assert (
        client.delete(
            f"{URL}/{notif_id}",
            headers=make_token(PATIENT_USER_ID, "PATIENT"),
        ).status_code
        == 204
    )
    assert (
        client.delete(
            f"{URL}/{notif_id}",
            headers=make_token(DOCTOR_ID, "ADMIN"),
        ).status_code
        == 204
    )

    # Plus aucune notification visible dans les APIs.
    assert client.get(URL, headers=make_token(PATIENT_USER_ID, "PATIENT")).json()["total"] == 0
    assert client.get(URL, headers=make_token(DOCTOR_ID, "ADMIN")).json()["total"] == 0
    assert (
        client.get(
            f"{URL}/unread-count",
            headers=make_token(PATIENT_USER_ID, "PATIENT"),
        ).json()["unread_count"]
        == 0
    )

    # Mais la notification et ses destinataires restent bien en base de données.
    db_gen = app.dependency_overrides[get_db]()
    db = next(db_gen)
    try:
        notif = db.get(Notification, notif_id)
        assert notif is not None
        recipients = (
            db.query(NotificationRecipient)
            .filter(NotificationRecipient.notification_id == notif_id)
            .all()
        )
        assert len(recipients) == 2
        assert all(r.is_deleted is True and r.deleted_at is not None for r in recipients)
    finally:
        db_gen.close()