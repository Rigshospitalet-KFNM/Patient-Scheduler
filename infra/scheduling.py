# type: ignore[reportArgumentType]
from dataclasses import replace
from datetime import date, datetime, time, timedelta

from infra.planning import (
    COPENHAGEN_TZ,
    RESCHEDULE_GRACE_DAYS,
    TREATMENT_DURATIONS,
    AppointmentMissmatchError,
    CourseBookingFailedError,
    FreeInterval,
    PlannedAppointment,
    RescheduleProposal,
    SlotUnavailableError,
    AvailableWindow,
    LateReschedulingError,
)
from infra.models import (
    AppointmentStatus,
    CourseStatus,
    TreatmentAppointment,
    TreatmentCourse,
    TreatmentSlot,
    TreatmentSpace,
    TreatmentType,
    SpaceSchedule,
    ScheduleClosure,
    ScheduleOverride,
)


from django.db import IntegrityError
from django.db.transaction import atomic


def start_course(
    patient_id: int,
    appointment_count: int,
    min_interval_days: int,
    soft_preferred_days: int,
    treatment_type: TreatmentType,
    earliest_start: date,
    Optional_space_id: int = None,
) -> tuple[TreatmentCourse, list[AvailableWindow], list[bool]] | None:
    duration = TREATMENT_DURATIONS[treatment_type]
    result = plan_course_dates(
        earliest_start,
        appointment_count,
        min_interval_days,
        soft_preferred_days,
        duration,
        Optional_space_id=Optional_space_id,
    )
    if result is None:
        return None
    windows, flagged = result

    course = TreatmentCourse(
        id=None,
        patient_id=patient_id,
        planned_treatments=appointment_count,
        status=CourseStatus.PLANNED,
    )
    return course, windows, flagged


def book_course(
    course: TreatmentCourse,
    planned_appointments: list[PlannedAppointment],
    number_of_appointments: int,
    starting_treatment_number=1,
) -> TreatmentCourse:
    if number_of_appointments <= 0:
        raise ValueError("A course must contain at least one appointment.")
    if number_of_appointments != len(planned_appointments):
        raise AppointmentMissmatchError(planned_appointments, number_of_appointments)
    with atomic():
        course.planned_treatments = number_of_appointments
        course.save()

        for i in range(number_of_appointments):
            try:
                book_appointment(
                    course.id, planned_appointments[i], starting_treatment_number
                )
                starting_treatment_number += 1
            except SlotUnavailableError as e:
                raise CourseBookingFailedError(
                    failed_at_appointment=starting_treatment_number, underlying=e
                ) from None

    return course


# SCHEDULING CHECKS: Validate only the selected window against the room schedule.
def _check_window_opening_hours(window: AvailableWindow) -> None:
    if window.start_time.utcoffset() is None or window.end_time.utcoffset() is None:
        raise SlotUnavailableError(window.space_id, window.start_time)

    start = window.start_time.astimezone(COPENHAGEN_TZ)
    end = window.end_time.astimezone(COPENHAGEN_TZ)
    if start >= end:
        raise SlotUnavailableError(window.space_id, window.start_time)

    intervals = compute_free_intervals(
        schedule_rules=SpaceSchedule.objects.filter(space_id=window.space_id).order_by(
            "weekday"
        ),
        overrides=ScheduleOverride.objects.filter(
            date__gte=start.date(), date__lte=end.date()
        ).order_by("date"),
        closures=ScheduleClosure.objects.filter(
            date__gte=start.date(), date__lte=end.date()
        ).order_by("date"),
        booked_slots=[],  # The caller already checks for overlapping bookings.
        start=start,
        end=end,
        space_ids=[window.space_id],
        space_id=window.space_id,
    )
    if not any(
        interval.start_time == start and interval.end_time == end
        for interval in intervals
    ):
        raise SlotUnavailableError(window.space_id, window.start_time)


"""Books singular appointment and returns the saved appointment with id, should always be called as a transaction"""


@atomic
def book_appointment(
    course_id: int, planned_appointment: PlannedAppointment, treatment_number: int
) -> TreatmentAppointment:

    if treatment_number <= 0:
        raise ValueError("treatment_number must be above 0")

    # SCHEDULING CHECKS: Course and cascade bookings also use this method.
    _check_window_opening_hours(planned_appointment.window)

    PA_space_id = planned_appointment.window.space_id
    PA_start_time = planned_appointment.window.start_time
    PA_end_time = planned_appointment.window.end_time

    overlapping = TreatmentSlot.objects.filter(
        space_id=PA_space_id,
        is_active=True,
        start_time__lt=PA_end_time,
        end_time__gt=PA_start_time,
    ).order_by("start_time")
    if overlapping:
        raise SlotUnavailableError(PA_space_id, PA_start_time)

    slot = TreatmentSlot(
        id=None, space_id=PA_space_id, start_time=PA_start_time, end_time=PA_end_time
    )
    # Create the slot first so its id can be linked to the appointment.
    try:
        with atomic():
            slot.save()
    except IntegrityError:
        raise SlotUnavailableError(PA_space_id, PA_start_time) from None

    appointment = TreatmentAppointment(
        id=None,
        course_id=course_id,
        slot_id=slot.id,
        treatment_number=treatment_number,
        status=AppointmentStatus.SCHEDULED,
        treatment_type=planned_appointment.treatment_type,
        note=planned_appointment.note,
    )
    appointment.save()
    return appointment


"""Method to find the earliest available window from a given date, expands search in increments of 3 weeks with a max of 180 days"""


def find_earliest_available_on_or_after(
    earliest: date,
    duration_minutes: int,
    space_ids: list[int],
    initial_window_days: int = 21,
    max_search_days: int = 180,
    Optional_space_id: int = None,
) -> AvailableWindow | None:
    window_days = initial_window_days
    search_start_date = earliest

    while window_days <= max_search_days:  # To avoid extreme intervals
        search_end_date = search_start_date + timedelta(days=window_days)
        search_start = datetime.combine(search_start_date, time.min, COPENHAGEN_TZ)
        search_end = datetime.combine(search_end_date, time.min, COPENHAGEN_TZ)

        # Fetch the room schedules for this search window.
        rules = SpaceSchedule.objects.filter(space_id__in=space_ids).order_by("weekday")
        overrides = ScheduleOverride.objects.filter(
            date__gte=search_start_date, date__lte=search_end_date
        ).order_by("date")
        closures = ScheduleClosure.objects.filter(
            date__gte=search_start_date, date__lte=search_end_date
        ).order_by("date")
        booked = TreatmentSlot.objects.filter(
            space_id__in=space_ids,
            is_active=True,
            start_time__lt=search_end,
            end_time__gt=search_start,
        ).order_by("start_time")

        free = compute_free_intervals(
            rules,
            overrides,
            closures,
            booked,
            search_start,
            search_end,
            space_ids,
            Optional_space_id,
        )
        windows = find_windows_for_duration(free, duration_minutes)

        if windows:  # Already sorted earliest first
            return windows[0]

        window_days += 21  # expand search by 3 weeks

    return None


def plan_course_dates(
    earliest_start: date,
    appointment_count: int,
    min_interval_days: int,  # 56 (8 weeks) hard floor
    soft_preferred_days: int,  # 77 (11 weeks) informational, not a ceiling
    duration_minutes: int,
    Optional_space_id: int = None,
) -> tuple[list[AvailableWindow], list[bool]] | None:

    windows: list[AvailableWindow] = []
    flagged: list[bool] = []  # Flag to indicate if we've gone above soft cealing
    next_earliest = earliest_start
    space_ids = [s.id for s in TreatmentSpace.objects.all()]

    if appointment_count <= 0:
        raise ValueError("Appointment_count must be a nonzero positive")
    if min_interval_days <= 0:
        raise ValueError("min_interval_days must be a nonzero positive integer")

    for _ in range(appointment_count):
        found = find_earliest_available_on_or_after(
            next_earliest,
            duration_minutes,
            space_ids,
            Optional_space_id=Optional_space_id,
        )
        if found is None:
            return None

        found_date = found.start_time.date()
        soft_limit = next_earliest + timedelta(
            days=(soft_preferred_days - min_interval_days)
        )
        flagged.append(found_date > soft_limit)

        windows.append(found)
        next_earliest = found_date + timedelta(days=min_interval_days)

    return windows, flagged


def Check_Reschedulability(app_slot_id: int):
    now = datetime.now(tz=COPENHAGEN_TZ)
    appointment_slot = TreatmentSlot.objects.filter(pk=app_slot_id).first()
    if appointment_slot is None:
        raise ValueError(
            "Could not find the slot for the appointment being rescheduled"
        )

    if appointment_slot.start_time < (now - timedelta(days=RESCHEDULE_GRACE_DAYS)):
        raise LateReschedulingError(appointment_slot.start_time)


def cascade_reschedule(
    appointment_id: int,
    min_interval_days: int,
    soft_preferred_days: int,
    earliest_start: date | None = None,
    today: date | None = None,
) -> tuple[list[RescheduleProposal], list[bool]] | None:
    flagged: list[bool] = []
    proposals: list[RescheduleProposal] = []
    old_treatment_number_to_appointment: dict[int, TreatmentAppointment] = {}
    MIN_BOOKING_LEAD_DAYS = (
        1  # patients need at least this much notice before an appointment
    )

    old_appointment = TreatmentAppointment.objects.filter(
        pk=appointment_id, is_active=True
    ).first()

    if old_appointment is None:
        raise ValueError("Must give a real appoinment id to reschedule")

    Check_Reschedulability(
        old_appointment.slot_id
    )  # If the first isn't too old, neither is the rest

    if earliest_start is None:
        old_appointment_slot = TreatmentSlot.objects.filter(
            pk=old_appointment.slot_id
        ).first()

        original_date = old_appointment_slot.start_time.date()
        if today is None:
            today = date.today()

        lead_time_floor = today + timedelta(days=MIN_BOOKING_LEAD_DAYS)

        if (
            original_date >= today
        ):  # if we're rescheduling an appointment that's planned for today or in the future
            collision_avoidance_floor = (
                original_date
                + timedelta(days=1)
                + timedelta(days=MIN_BOOKING_LEAD_DAYS)
            )
            earliest_start = max(
                collision_avoidance_floor, lead_time_floor
            )  # To ensure that it adheres to MIN_BOOKING_LEAD_DAYS
        else:
            earliest_start = lead_time_floor  # if we rescheduling an old appointment

    space_ids = [s.id for s in TreatmentSpace.objects.all()]
    course = TreatmentCourse.objects.filter(
        pk=old_appointment.course_id, is_active=True
    ).first()
    course_appointments = TreatmentAppointment.objects.filter(
        course_id=course.id, is_active=True, status=AppointmentStatus.SCHEDULED
    ).order_by("treatment_number")

    current_treatment_number = old_appointment.treatment_number
    for app in course_appointments:
        if app.treatment_number >= current_treatment_number:
            old_treatment_number_to_appointment[app.treatment_number] = app

    reschedule_number = len(old_treatment_number_to_appointment)
    duration = TREATMENT_DURATIONS[
        TreatmentType(old_appointment.treatment_type)
    ]  # Treatment is always the same for a course
    next_earliest = earliest_start

    for _ in range(reschedule_number):
        found = find_earliest_available_on_or_after(next_earliest, duration, space_ids)
        if found is None:
            return None

        found_date = found.start_time.date()
        soft_limit = next_earliest + timedelta(
            days=(soft_preferred_days - min_interval_days)
        )
        flagged.append(found_date > soft_limit)

        # build RescheduleProposal
        current_appointment = old_treatment_number_to_appointment.get(
            current_treatment_number
        )
        if current_appointment is None:
            raise ValueError(
                f"No scheduled appointment found for treatment_number {current_treatment_number}"
            )
        planned_appointment = PlannedAppointment(
            found,
            TreatmentType(current_appointment.treatment_type),
            current_appointment.note,
        )
        proposals.append(
            RescheduleProposal(
                current_appointment.id,
                current_appointment.slot_id,
                planned_appointment,
                course.id,
                current_treatment_number,
            )
        )
        current_treatment_number += 1

        next_earliest = found_date + timedelta(days=min_interval_days)

    return proposals, flagged


def book_cascade(
    propsals: list[RescheduleProposal],
) -> TreatmentCourse:  # commit RescheduleProposals to db
    if not propsals:
        raise ValueError("Must provide non-empty list of RescheduleProposals")
    course_id = propsals[0].course_id
    course = TreatmentCourse.objects.filter(pk=course_id, is_active=True).first()
    if course is None:
        raise ValueError(f"Could not fetch course wiht id: {course_id}")
    with atomic():
        for p in propsals:
            try:
                # CASCADE CHECK: Verify the appointment still uses the slot in the proposal.
                current = TreatmentAppointment.objects.filter(
                    pk=p.existing_appointment_id, is_active=True
                ).first()
                if current is None or current.slot_id != p.old_slot_id:
                    raise ValueError(
                        "An appointment in this proposal has changed. Replan the cascade."
                    )
                TreatmentAppointment.objects.filter(
                    pk=p.existing_appointment_id
                ).update(
                    is_active=False, status=AppointmentStatus.CANCELLED
                )  # leaves logging trail
                TreatmentSlot.objects.filter(pk=p.old_slot_id).update(
                    is_active=False
                )  # just pure cleanup
                book_appointment(p.course_id, p.planned, p.treatment_number)
            except SlotUnavailableError as e:
                raise CourseBookingFailedError(
                    failed_at_appointment=p.treatment_number, underlying=e
                ) from None

    return course


def reschedule_single_appointment(
    appointment_id: int,
    new_window: AvailableWindow,
) -> TreatmentAppointment:
    appt = TreatmentAppointment.objects.filter(
        pk=appointment_id, is_active=True
    ).first()
    if appt is None:
        raise ValueError("Must give a real appointment id to reschedule")

    old_slot_id = appt.slot_id
    Check_Reschedulability(old_slot_id)

    with atomic():
        # Recheck the replacement before writing the new slot.
        _check_window_opening_hours(new_window)

        overlapping = TreatmentSlot.objects.filter(
            space_id=new_window.space_id,
            is_active=True,
            start_time__lt=new_window.end_time,
            end_time__gt=new_window.start_time,
        ).order_by("start_time")
        if any(slot.id != old_slot_id for slot in overlapping):
            raise SlotUnavailableError(new_window.space_id, new_window.start_time)

        TreatmentSlot.objects.filter(pk=old_slot_id).update(is_active=False)

        new_slot = TreatmentSlot(
            id=None,
            space_id=new_window.space_id,
            start_time=new_window.start_time,
            end_time=new_window.end_time,
        )
        try:
            with atomic():
                new_slot.save()
        except IntegrityError:
            raise SlotUnavailableError(
                new_window.space_id, new_window.start_time
            ) from None

        appt.slot_id = new_slot.id
        appt.save()

        return appt


"""Function to find all unbooked free time per day, per room. this doesn't check if that time is actually useable, 
(ex: could return 10 minutes for a room on thursday if that is within open hours and unbooked), but can be fed to find_windows_for_duration
To find actually usable windows for a given treatment lenght. """


def compute_free_intervals(
    schedule_rules: list[SpaceSchedule],
    overrides: list[ScheduleOverride],
    closures: list[ScheduleClosure],
    booked_slots: list[TreatmentSlot],
    start: datetime,
    end: datetime,
    space_ids: list[int],
    space_id: int | None = None,
) -> list[FreeInterval]:
    # If space is given, reduce parameters to only search for the relevent
    if space_id is not None:
        space_ids = [space_id]
        schedule_rules = [r for r in schedule_rules if r.space_id == space_id]
        overrides = [
            o for o in overrides if o.space_id == space_id or o.space_id is None
        ]
        booked_slots = [s for s in booked_slots if s.space_id == space_id]

    # Build dicts for easier lookup
    rules_by_space_and_weekday: dict[tuple[int, int], SpaceSchedule] = {
        (r.space_id, r.weekday): r for r in schedule_rules
    }

    overrides_by_space_and_date: dict[tuple[int, date], ScheduleOverride] = {
        (o.space_id, o.date): o for o in overrides if o.space_id is not None
    }

    global_overrides_by_date: dict[date, ScheduleOverride] = {
        o.date: o for o in overrides if o.space_id is None
    }

    closures_by_date: dict[date, list[ScheduleClosure]] = {}
    for c in closures:
        closures_by_date.setdefault(c.date, []).append(c)

    booked_by_space: dict[int, list[TreatmentSlot]] = {}
    for s in booked_slots:
        booked_by_space.setdefault(s.space_id, []).append(s)

    intervals: list[FreeInterval] = []
    current_date = start.date()
    last_date = end.date()

    # Outer day loop
    while current_date <= last_date:
        weekday = current_date.weekday()
        day_closures = closures_by_date.get(current_date, [])
        hospital_wide_closure = any(c.space_id is None for c in day_closures)

        # Check if hospital is closed today, hierarchy goes: hospital wide closure -> room closure -> schedule override -> weekly schedule
        if not hospital_wide_closure:
            # Inner loop (is only a loop if space wasn't defined)
            for sp_id in space_ids:
                if any(c.space_id == sp_id for c in day_closures):
                    continue  # This space specifically closed today

                override = overrides_by_space_and_date.get(
                    (sp_id, current_date)
                )  # specific space ovverrides take priority
                if override is None:
                    override = global_overrides_by_date.get(current_date)

                if override is not None:
                    day_open_time, day_close_time = (
                        override.open_time,
                        override.close_time,
                    )
                else:  # If no override refer to usual schedule
                    rule = rules_by_space_and_weekday.get((sp_id, weekday))
                    if rule is None:
                        continue  # Space not open on this weekday at all, no override either
                    day_open_time, day_close_time = rule.open_time, rule.close_time

                day_open = datetime.combine(
                    current_date, day_open_time, tzinfo=COPENHAGEN_TZ
                )
                day_close = datetime.combine(
                    current_date, day_close_time, tzinfo=COPENHAGEN_TZ
                )

                # Clip to the caller's requested range
                day_open = max(day_open, start)
                day_close = min(day_close, end)
                if day_open >= day_close:
                    continue

                # Adding unbooked time to the intervals
                intervals.extend(
                    _subtract_booked(
                        sp_id, day_open, day_close, booked_by_space.get(sp_id, [])
                    )
                )

        current_date += timedelta(days=1)

    # intervals.sort(key=lambda i: (i.space_id, i.start_time)) # Redundant sort
    return intervals


def _subtract_booked(
    space_id: int,
    day_open: datetime,
    day_close: datetime,
    booked: list[TreatmentSlot],
) -> list[FreeInterval]:
    # only care about bookings that actually fall within today's open window
    relevant = sorted(
        (b for b in booked if b.start_time < day_close and b.end_time > day_open),
        key=lambda b: b.start_time,
    )

    free: list[FreeInterval] = []
    cursor = day_open

    for booking in relevant:
        booked_start = max(booking.start_time, day_open)
        booked_end = min(booking.end_time, day_close)

        # Free time before/inbetween bookings
        if booked_start > cursor:
            free.append(
                FreeInterval(
                    space_id=space_id, start_time=cursor, end_time=booked_start
                )
            )

        cursor = max(cursor, booked_end)
    # Free time after all bookings
    if cursor < day_close:
        free.append(
            FreeInterval(space_id=space_id, start_time=cursor, end_time=day_close)
        )

    return free


"""Returns a list of windows with a viable lenght for a given duration"""


def find_windows_for_duration(
    free_intervals: list[FreeInterval],
    duration_minutes: int,
    granularity_minutes: int = 15,  # To avoid wierd times like 8:43
) -> list[AvailableWindow]:
    duration = timedelta(minutes=duration_minutes)
    step = timedelta(minutes=granularity_minutes)

    windows: list[AvailableWindow] = []
    for interval in free_intervals:
        start = interval.start_time
        midnight = start.replace(hour=0, minute=0, second=0, microsecond=0)

        # Rounds up, preserving starts already on a boundary.
        elapsed = start - midnight
        remainder = elapsed % step
        candidate_start = (
            start if remainder == timedelta(0) else start + step - remainder
        )

        while candidate_start + duration <= interval.end_time:
            windows.append(
                AvailableWindow(
                    space_id=interval.space_id,
                    start_time=candidate_start,
                    end_time=candidate_start + duration,
                )
            )
            candidate_start += step

    windows.sort(key=lambda w: (w.start_time, w.space_id))
    return windows


def edit_planned_appointment(
    planned: PlannedAppointment,
    new_window: AvailableWindow | None = None,
    new_note: str | None = None,
) -> PlannedAppointment:
    changes = {}

    if new_window is not None:
        changes["window"] = new_window

    if new_note is not None:
        changes["note"] = new_note

    return replace(planned, **changes)
