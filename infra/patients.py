"""Patient operations that are shared by views."""

from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from infra.models import CourseStatus, Gender, Patient, TreatmentCourse


def active_patients(search=""):
    patients = Patient.objects.filter(is_active=True)
    if search:
        name_match = Q()
        for word in search.split():
            name_match &= Q(first_name__icontains=word) | Q(last_name__icontains=word)
        cpr = "".join(search.split()).replace("-", "")
        patients = patients.filter(name_match | Q(CPR_number__icontains=cpr))
    return patients.order_by("last_name", "first_name", "pk")


def patients_without_active_course():
    courses = TreatmentCourse.objects.filter(
        patient_id=OuterRef("pk"),
        is_active=True,
        status__in=[CourseStatus.PLANNED, CourseStatus.ACTIVE],
    )
    return Patient.objects.filter(is_active=True).filter(~Exists(courses))


@transaction.atomic
def register_or_reactivate(first_name, last_name, cpr, gender):
    genders = {
        "male": Gender.MALE,
        "female": Gender.FEMALE,
        "unassigned": Gender.UNASSIGNED,
    }
    if gender not in genders:
        raise ValueError(f"Invalid gender: {gender}")
    patient, _ = Patient.objects.get_or_create(
        CPR_number=cpr,
        defaults={
            "first_name": first_name,
            "last_name": last_name,
            "gender": genders[gender],
        },
    )
    if not patient.is_active:
        patient.is_active = True
        patient.save(update_fields=["is_active", "updated_at"])
    return patient
