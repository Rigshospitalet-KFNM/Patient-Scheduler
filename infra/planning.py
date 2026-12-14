"""Temporary planning values and scheduling errors; stored records use infra.models."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from infra.models import TreatmentType

COPENHAGEN_TZ = ZoneInfo("Europe/Copenhagen")
RESCHEDULE_GRACE_DAYS = 7
TREATMENT_DURATIONS = {TreatmentType.V1: 270, TreatmentType.V2: 510}


def _require_aware(*values):
    if any(value.utcoffset() is None for value in values):
        raise ValueError("Planning dates must be timezone-aware.")


@dataclass(
    frozen=True
)  # Evaluated time that adheres to a treatment length, exists only domain side, not persisted
class AvailableWindow:
    space_id: int
    start_time: datetime
    end_time: datetime

    def __post_init__(self):
        _require_aware(self.start_time, self.end_time)
        if self.end_time <= self.start_time:
            raise ValueError("end_time must be after start_time")


@dataclass(
    frozen=True
)  # Evaluated arbitrary length of time existing within open hours, exists only domain side, not persisted
class FreeInterval:
    space_id: int
    start_time: datetime
    end_time: datetime

    def __post_init__(self):
        _require_aware(self.start_time, self.end_time)
        if self.end_time <= self.start_time:
            raise ValueError("end_time must be after start_time")


@dataclass(frozen=True)  # User input
class PlannedAppointment:
    window: AvailableWindow
    treatment_type: TreatmentType
    note: str = ""

    def __post_init__(self):
        window_duration = self.window.end_time - self.window.start_time
        required = timedelta(minutes=TREATMENT_DURATIONS[self.treatment_type])
        if window_duration < required:
            raise ValueError(
                f"window duration {window_duration} is too short for "
                f"{self.treatment_type.name} (needs {required})"
            )


@dataclass(frozen=True)  # used as an intermediary when rescheduling appoinments
class RescheduleProposal:
    existing_appointment_id: int
    old_slot_id: int
    planned: PlannedAppointment
    course_id: int
    treatment_number: int


class SlotUnavailableError(Exception):
    # Raised when attempting to book a space-time window that's already taken.
    def __init__(self, space_id: int, start_time: datetime):
        self.space_id = space_id
        self.start_time = start_time
        super().__init__(
            f"Slot at space {space_id}, {start_time} is no longer available"
        )


class AppointmentMissmatchError(Exception):
    # Raised when wrong amount of appointments are attempted booked
    def __init__(self, p_appointments: list[PlannedAppointment], appointments: int):
        self.p_appointments = p_appointments
        self.appointments = appointments

        p_appointment_str = ", ".join(
            f"space {p.window.space_id}: "
            f"{p.window.start_time:%Y-%m-%d %H:%M} - "
            f"{p.window.end_time:%H:%M}"
            for p in p_appointments
        )

        treatment_label = (
            p_appointments[0].treatment_type.name if p_appointments else "unknown"
        )
        super().__init__(
            f"Could not book {appointments} of type {treatment_label} appointments in timeslots: {p_appointment_str}"
        )


class CourseBookingFailedError(Exception):
    # Raised to propagate a bit more info up the chain on a booking failure
    def __init__(self, failed_at_appointment: int, underlying: SlotUnavailableError):
        self.failed_at_appointment = failed_at_appointment
        self.space_id = underlying.space_id
        self.start_time = underlying.start_time
        super().__init__(
            f"Booking failed at appointment {failed_at_appointment}: "
            f"slot at space {underlying.space_id}, {underlying.start_time} is no longer available"
        )


class LateReschedulingError(Exception):
    def __init__(self, appointment_date: datetime):
        self.appointment_date = appointment_date
        super().__init__(
            f"Could not rebook appointment at: {appointment_date} - it is more than {RESCHEDULE_GRACE_DAYS} days ago"
        )
