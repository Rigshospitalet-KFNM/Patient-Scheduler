import pytest
from infra.models import TreatmentSlot as ORMSlot
from datetime import datetime
from zoneinfo import ZoneInfo

COPENHAGEN_TZ = ZoneInfo("Europe/Copenhagen")

@pytest.mark.django_db
def test_slot_round_trip_preserves_fields(space):
    start = datetime(2026, 9, 1, 9, 0, tzinfo=COPENHAGEN_TZ)
    end = datetime(2026, 9, 1, 10, 0, tzinfo=COPENHAGEN_TZ)
    slot = ORMSlot(id=None, space_id=space.id, start_time=start,
                          end_time=end)

    slot.save()
    saved = slot
    fetched = ORMSlot.objects.get(pk=saved.pk)

    assert fetched.space_id == slot.space_id
    assert fetched.start_time == slot.start_time
    assert fetched.end_time == slot.end_time