"""Audit the real ORM write paths, including commit, rollback and request actor."""
import json
import logging
from datetime import date

import pytest
from django.db import IntegrityError, transaction
from django.db.models import F
from django.urls import reverse

from infra import models
from infra.audit import JsonLogFormatter
from infra.planning import AvailableWindow

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def audit_log(tmp_path, monkeypatch):
    path = tmp_path / "changes.log"
    handler = logging.FileHandler(path, encoding="utf-8")
    handler.setFormatter(JsonLogFormatter())
    logger = logging.getLogger("audit")
    monkeypatch.setattr(logger, "handlers", [handler])

    def events():
        handler.flush()
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    yield events
    handler.close()


def test_create_edit_and_delete_include_record_and_real_differences(audit_log):
    room = models.TreatmentSpace.objects.create(name="Room Æ", location="First floor")
    room.location = "Second floor"
    room.save(update_fields=["location"])
    room.delete()
    events = audit_log()
    assert [event["action"] for event in events] == ["create", "update", "delete"]
    assert all(event["model"] == "infra.treatmentspace" for event in events)
    assert events[1]["changes"] == {"location": {"before": "First floor", "after": "Second floor"}}
    assert events[0]["changes"]["name"]["after"] == "Room Æ"
    assert all(event["timestamp"] and event["actor"]["source"] == "system" for event in events)


def test_update_fields_logs_saved_values_and_noop_is_silent(audit_log):
    room = models.TreatmentSpace.objects.create(name="Original", location="Original location")
    room.name = "Not saved"
    room.location = "New location"
    room.save(update_fields=["location"])
    room.refresh_from_db()
    room.save()
    assert len(audit_log()) == 2
    assert set(audit_log()[1]["changes"]) == {"location"}
    assert room.name == "Original"


def test_private_values_are_redacted_but_changed_fields_recorded(audit_log):
    patient = models.Patient.objects.create(
        first_name="PrivateFirst", last_name="PrivateLast", CPR_number="0011223344",
    )
    patient.first_name = "DifferentPrivateName"
    patient.save()
    events = audit_log()
    serialized = json.dumps(events)
    assert not any(value in serialized for value in ("PrivateFirst", "PrivateLast", "0011223344", "DifferentPrivateName"))
    assert events[1]["changes"]["first_name"] == {"before": "[redacted]", "after": "[redacted]"}
    assert events[1]["record_id"] == patient.pk


def test_queryset_update_logs_each_changed_patient_without_noop_events(audit_log):
    first = models.Patient.objects.create(first_name="A", last_name="B", CPR_number="0000000000")
    second = models.Patient.objects.create(first_name="C", last_name="D", CPR_number="1111111111")
    assert models.Patient.objects.filter(pk__in=[first.pk, second.pk]).update(is_active=False) == 2
    changes = [event for event in audit_log() if event["action"] == "update"]
    assert {event["record_id"] for event in changes} == {first.pk, second.pk}
    assert all(event["changes"]["is_active"] == {"before": True, "after": False} for event in changes)
    models.Patient.objects.filter(pk=first.pk).update(is_active=False)
    assert len(audit_log()) == 4


def test_bulk_update_records_actual_database_values(audit_log):
    patient = models.Patient.objects.create(first_name="Test", last_name="Patient", CPR_number="0000000000")
    course = models.TreatmentCourse.objects.create(patient=patient, planned_treatments=2)
    course.planned_treatments = F("planned_treatments") + 1
    models.TreatmentCourse.objects.bulk_update([course], ["planned_treatments"])
    event = audit_log()[-1]
    assert event["changes"]["planned_treatments"] == {"before": 2, "after": 3}


def test_commit_delays_entries_and_rollback_discards_them(audit_log):
    with transaction.atomic():
        room = models.TreatmentSpace.objects.create(name="Committed")
        assert audit_log() == []
    assert len(audit_log()) == 1

    with pytest.raises(ValueError):
        with transaction.atomic():
            room.name = "Rolled back"
            room.save()
            models.TreatmentSpace.objects.filter(pk=room.pk).update(location="Rolled back")
            room.delete()
            raise ValueError("Cancel transaction")
    assert len(audit_log()) == 1
    assert models.TreatmentSpace.objects.get().name == "Committed"


def test_nested_savepoint_rollback_discards_only_its_changes(audit_log):
    with transaction.atomic():
        room = models.TreatmentSpace.objects.create(name="Committed")
        with pytest.raises(ValueError):
            with transaction.atomic():
                room.location = "Discard"
                room.save()
                raise ValueError
        models.TreatmentSpace.objects.filter(pk=room.pk).update(location="Keep")
    assert [event["action"] for event in audit_log()] == ["create", "update"]
    assert audit_log()[1]["changes"]["location"]["after"] == "Keep"


def test_request_logs_user_and_context_is_cleared_after_request(staff_client, audit_log):
    response = staff_client.post(reverse("add_room"), {"name": "New room"})
    assert response.status_code == 302
    event, = audit_log()
    assert event["actor"]["username"] == "test_admin"
    assert event["actor"]["user_id"] is not None
    assert event["actor"]["path"] == reverse("add_room")
    assert event["actor"]["method"] == "POST"
    models.TreatmentSpace.objects.create(name="System room")
    assert audit_log()[-1]["actor"] == {"source": "system", "user_id": None}


def test_bulk_deactivation_and_closure_removal_are_attributed(staff_client, patient, audit_log):
    response = staff_client.post(reverse("deactivate_patients_without_course"), {"confirm": "yes"})
    assert response.status_code == 200
    event, = audit_log()
    assert event["model"] == "infra.patient" and event["record_id"] == patient.pk
    assert event["changes"]["is_active"]["after"] is False
    assert event["actor"]["username"] == "test_admin"
    closure = models.ScheduleClosure.objects.create(date=date(2026, 10, 26), reason="Closed")
    staff_client.post(reverse("delete_closure", args=[closure.pk]))
    assert audit_log()[-1]["action"] == "delete"
    assert audit_log()[-1]["actor"]["username"] == "test_admin"


def test_failed_reschedule_has_no_changes_in_log(service, appointment, now, audit_log, monkeypatch):
    def fail(*args, **kwargs):
        raise IntegrityError("injected failure")

    monkeypatch.setattr(models.TreatmentAppointment, "save", fail)
    slot = appointment.slot
    from datetime import timedelta

    with pytest.raises(IntegrityError):
        service.reschedule_single_appointment(
            appointment.pk,
            AvailableWindow(slot.space_id, slot.start_time + timedelta(days=1), slot.end_time + timedelta(days=1)),
        )
    assert audit_log() == []
    slot.refresh_from_db()
    assert slot.is_active


def test_patient_notes_are_redacted(appointment, audit_log):
    appointment.note = "ConfidentialPatientNote"
    appointment.save()
    assert "ConfidentialPatientNote" not in json.dumps(audit_log())
    assert audit_log()[0]["changes"]["note"]["after"] == "[redacted]"


def test_json_formatter_keeps_exception_on_single_line():
    formatter = JsonLogFormatter()
    record = logging.LogRecord("django", logging.ERROR, __file__, 1, "Error\nmessage", (), None)
    formatted = formatter.format(record)
    assert len(formatted.splitlines()) == 1
    assert json.loads(formatted)["message"] == "Error\nmessage"
