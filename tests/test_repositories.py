from datetime import date, time
import pytest
from django.db import IntegrityError, transaction
from infra import models
from infra.patients import active_patients

pytestmark = pytest.mark.django_db


def test_active_patient_query_excludes_inactive(patient):
    assert active_patients().get(pk=patient.pk) == patient
    patient.is_active = False
    patient.save()
    assert not active_patients().filter(pk=patient.pk).exists()


def test_override_save_and_read_roundtrip(room):
    override = models.ScheduleOverride.objects.create(
        space=room, date=date(2026, 10, 26), open_time=time(10), close_time=time(14),
    )
    stored = models.ScheduleOverride.objects.get(pk=override.pk)
    assert stored.space_id == room.pk and stored.open_time == time(10)


def test_active_treatment_number_unique_but_cancelled_history_allowed(appointment):
    from datetime import timedelta
    slot = models.TreatmentSlot.objects.create(
        space=appointment.slot.space,
        start_time=appointment.slot.start_time + timedelta(days=56),
        end_time=appointment.slot.end_time + timedelta(days=56),
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        models.TreatmentAppointment.objects.create(course=appointment.course, slot=slot, treatment_number=1)
    appointment.is_active = False
    appointment.save()
    assert models.TreatmentAppointment.objects.create(course=appointment.course, slot=slot, treatment_number=1).pk
