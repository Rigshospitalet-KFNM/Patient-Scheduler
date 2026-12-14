"""Normal app entry points use the same Django records as booking and exports."""
from io import BytesIO
from zipfile import ZipFile

import pytest
from django.urls import reverse

from infra import models, scheduling
from infra.planning import AvailableWindow, PlannedAppointment

pytestmark = pytest.mark.django_db


def test_full_export_reads_patient_primary_key_after_model_simplification(staff_client, appointment):
    response = staff_client.get(reverse("export_scheduling_data"))
    assert response.status_code == 200
    with ZipFile(BytesIO(response.content)) as workbook:
        strings = workbook.read("xl/sharedStrings.xml").decode()
        assert appointment.course.patient.CPR_number in strings
        assert "Patients" in workbook.read("xl/workbook.xml").decode()


def test_single_booking_failure_rolls_back_its_slot(course, room, monkeypatch):
    from datetime import datetime, timedelta
    from django.db import IntegrityError
    from infra.planning import COPENHAGEN_TZ

    start = datetime(2026, 10, 26, 8, tzinfo=COPENHAGEN_TZ)
    planned = PlannedAppointment(
        AvailableWindow(room.pk, start, start + timedelta(minutes=270)),
        models.TreatmentType.V1,
    )

    def fail(*args, **kwargs):
        raise IntegrityError("injected appointment save failure")

    monkeypatch.setattr(models.TreatmentAppointment, "save", fail)
    with pytest.raises(IntegrityError):
        scheduling.book_appointment(course.pk, planned, 1)
    assert not models.TreatmentSlot.objects.exists()
