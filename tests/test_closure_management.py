from datetime import date

import pytest
from django.test import Client
from django.urls import reverse

from infra import models

pytestmark = pytest.mark.django_db


@pytest.fixture
def closure(room):
    return models.ScheduleClosure.objects.create(
        space=room, date=date(2026, 10, 26), reason="Maintenance",
    )


def test_schedule_lists_closures_with_edit_and_remove_links(staff_client, closure):
    response = staff_client.get(reverse("schedule_management"))
    assert response.status_code == 200
    assert b"Maintenance" in response.content
    assert reverse("edit_closure", args=[closure.pk]) in response.content.decode()
    assert reverse("delete_closure", args=[closure.pk]) in response.content.decode()


def test_hospital_closure_is_accessible_without_any_rooms(staff_client):
    closure = models.ScheduleClosure.objects.create(date=date(2026, 10, 26), reason="Holiday")
    response = staff_client.get(reverse("schedule_management"))
    assert b"Holiday" in response.content and b"All spaces" in response.content
    assert reverse("edit_closure", args=[closure.pk]) in response.content.decode()


def test_closures_are_paginated_and_include_past_entries(staff_client, room):
    models.ScheduleClosure.objects.bulk_create([
        models.ScheduleClosure(date=date(2026, 1, day), reason=f"Past closure {day}")
        for day in range(1, 23)
    ])
    url = reverse("schedule_management")
    first = staff_client.get(url)
    assert len(first.context["closures"]) == 20
    assert first.context["closures"].paginator.count == 22
    second = staff_client.get(url, {"closures_page": 2, "space_id": room.pk})
    assert len(second.context["closures"]) == 2
    assert b"Past closure 1" in second.content


def test_edit_get_prefills_without_changing_closure(staff_client, closure):
    response = staff_client.get(reverse("edit_closure", args=[closure.pk]))
    assert response.status_code == 200
    assert response.context["form"].initial["reason"] == "Maintenance"
    assert b'value="2026-10-26"' in response.content
    closure.refresh_from_db()
    assert closure.reason == "Maintenance"


@pytest.mark.parametrize("hospital_wide", [False, True])
def test_edit_changes_date_room_and_reason(staff_client, closure, hospital_wide):
    other = models.TreatmentSpace.objects.create(name="Other room")
    response = staff_client.post(reverse("edit_closure", args=[closure.pk]), {
        "date": "2026-10-27", "space": "" if hospital_wide else other.pk, "reason": "Updated reason",
    })
    assert response.status_code == 302
    closure.refresh_from_db()
    assert closure.date == date(2026, 10, 27)
    assert closure.space_id == (None if hospital_wide else other.pk)
    assert closure.reason == "Updated reason"
    assert models.ScheduleClosure.objects.count() == 1


@pytest.mark.parametrize("field,value", [
    ("date", "invalid"), ("date", ""), ("space", "999999"),
    ("reason", "x" * 201),
])
def test_invalid_edit_keeps_saved_closure(staff_client, closure, field, value):
    values = {"date": "2026-10-27", "space": closure.space_id, "reason": "Changed"}
    values[field] = value
    response = staff_client.post(reverse("edit_closure", args=[closure.pk]), values)
    assert response.status_code == 400
    assert response.context["form"].errors
    closure.refresh_from_db()
    assert closure.date == date(2026, 10, 26) and closure.reason == "Maintenance"


def test_delete_requires_confirmation_and_preserves_other_records(staff_client, closure, appointment):
    other = models.ScheduleClosure.objects.create(date=date(2026, 10, 27), reason="Keep")
    url = reverse("delete_closure", args=[closure.pk])
    response = staff_client.get(url)
    assert response.status_code == 200
    assert b"Confirm removal" in response.content
    assert models.ScheduleClosure.objects.filter(pk=closure.pk).exists()

    assert staff_client.post(url).status_code == 302
    assert not models.ScheduleClosure.objects.filter(pk=closure.pk).exists()
    assert models.ScheduleClosure.objects.filter(pk=other.pk).exists()
    appointment.refresh_from_db()
    appointment.slot.refresh_from_db()
    assert appointment.is_active and appointment.slot.is_active


def test_calendar_and_availability_reflect_edit_and_removal(staff_client, closure):
    query = {"start": "2026-10-26T00:00:00+01:00", "end": "2026-10-27T00:00:00+01:00"}
    assert staff_client.get(reverse("calendar_availability"), query).json() == []
    staff_client.post(reverse("edit_closure", args=[closure.pk]), {
        "date": "2026-10-27", "space": "", "reason": "Rescheduled closure",
    })
    assert staff_client.get(reverse("calendar_events"), query).json() == []
    assert staff_client.get(reverse("calendar_availability"), query).json()

    next_day = {"start": "2026-10-27T00:00:00+01:00", "end": "2026-10-28T00:00:00+01:00"}
    event, = staff_client.get(reverse("calendar_events"), next_day).json()
    assert event["title"] == "Hospital closed: Rescheduled closure"
    assert staff_client.get(reverse("calendar_availability"), next_day).json() == []
    staff_client.post(reverse("delete_closure", args=[closure.pk]))
    assert staff_client.get(reverse("calendar_events"), next_day).json() == []
    assert staff_client.get(reverse("calendar_availability"), next_day).json()


@pytest.mark.parametrize("route", ["edit_closure", "delete_closure"])
def test_closure_changes_require_booking_permission(viewer_client, closure, route):
    url = reverse(route, args=[closure.pk])
    assert Client().get(url).status_code == 302
    assert viewer_client.get(url).status_code == 403
    assert viewer_client.post(url, {}).status_code == 403
    assert models.ScheduleClosure.objects.filter(pk=closure.pk).exists()


@pytest.mark.parametrize("route", ["edit_closure", "delete_closure"])
def test_closure_changes_require_csrf(staff_client, closure, route):
    client = Client(enforce_csrf_checks=True)
    client.cookies = staff_client.cookies.copy()
    url = reverse(route, args=[closure.pk])
    assert b"csrfmiddlewaretoken" in client.get(url).content
    assert client.post(url, {}).status_code == 403
    assert models.ScheduleClosure.objects.filter(pk=closure.pk).exists()


@pytest.mark.parametrize("route", ["edit_closure", "delete_closure"])
def test_missing_closure_and_wrong_method_are_handled(staff_client, closure, route):
    assert staff_client.get(reverse(route, args=[999999])).status_code == 404
    assert staff_client.post(reverse(route, args=[999999]), {}).status_code == 404
    assert staff_client.put(reverse(route, args=[closure.pk])).status_code == 405
