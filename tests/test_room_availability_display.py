from datetime import datetime
from types import SimpleNamespace

from infra.views import _room_availability_events
from infra.planning import COPENHAGEN_TZ, FreeInterval


def interval(room, start, end):
    return FreeInterval(room, datetime(2026, 10, 26, start, tzinfo=COPENHAGEN_TZ),
                        datetime(2026, 10, 26, end, tzinfo=COPENHAGEN_TZ))


ROOMS = [SimpleNamespace(id=1, name="Room A"), SimpleNamespace(id=2, name="Room B")]


def test_identical_hours_produce_one_unlabelled_block():
    events = _room_availability_events([interval(1, 8, 18), interval(2, 8, 18)], ROOMS)
    assert len(events) == 1
    assert events[0]["title"] == ""
    assert events[0]["extendedProps"]["room_ids"] == [1, 2]
    assert events[0]["classNames"] == ["room-availability"]


def test_different_hours_only_split_at_changed_room_sets():
    events = _room_availability_events([interval(1, 8, 18), interval(2, 10, 16)], ROOMS)
    assert [event["title"] for event in events] == ["Room A", "Room A, Room B", "Room A"]
    assert [datetime.fromisoformat(event["start"]).hour for event in events] == [8, 10, 16]
    assert all("room-availability-difference" in event["classNames"] for event in events)


def test_disjoint_hours_preserve_unavailable_gap():
    events = _room_availability_events([interval(1, 8, 10), interval(2, 12, 16)], ROOMS)
    assert len(events) == 2
    assert datetime.fromisoformat(events[0]["end"]).hour == 10
    assert datetime.fromisoformat(events[1]["start"]).hour == 12


def test_adjacent_identical_room_sets_merge():
    events = _room_availability_events([interval(1, 8, 10), interval(1, 10, 16)], ROOMS[:1])
    assert len(events) == 1 and events[0]["title"] == ""
    assert datetime.fromisoformat(events[0]["end"]).hour == 16


def test_no_availability_produces_no_blocks():
    assert _room_availability_events([], ROOMS) == []


def test_one_room_closed_all_day_labels_the_available_room():
    event, = _room_availability_events([interval(1, 8, 18)], ROOMS)
    assert event["title"] == "Room A"
