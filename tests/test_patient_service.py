import pytest
from infra.models import Gender, Patient
from infra.patients import register_or_reactivate

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("value,expected", [("male", Gender.MALE), ("female", Gender.FEMALE), ("unassigned", Gender.UNASSIGNED)])
def test_new_patient_maps_gender_and_persists(value, expected):
    result = register_or_reactivate("Test", "Patient", "0000000000", value)
    result.refresh_from_db()
    assert result.gender == expected and result.is_active


@pytest.mark.parametrize("active", [True, False])
def test_existing_patient_reused_or_reactivated_without_duplicate(active):
    patient = Patient.objects.create(first_name="Test", last_name="Patient", CPR_number="0000000000", is_active=active)
    result = register_or_reactivate("Other", "Name", patient.CPR_number, "unassigned")
    assert result.pk == patient.pk and result.is_active
    assert result.first_name == "Test"
    assert Patient.objects.count() == 1


def test_invalid_gender_does_not_write():
    with pytest.raises(ValueError):
        register_or_reactivate("Test", "Patient", "0000000000", "invalid")
    assert not Patient.objects.exists()
