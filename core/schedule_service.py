"""
core.schedule_service
=========================
Resolves the *effective* work schedule and employment type for a given
employee, honoring the override chain requested for flexible time
tracking:

    Employee  ->  Position  ->  Department  ->  global (config.settings.AttendanceConfig)

At every level, a blank/NULL value means "inherit from the next level
up". This means an admin only has to set an override at whichever
level actually differs from the default — a department can set a
9-to-6 shift for everyone in it, a specific position within that
department can run 6-to-3 instead, and one individual employee on that
position can still be pinned to a totally custom schedule, all without
touching anything else. An employee with no overrides anywhere behaves
exactly like the old single global 8-hour schedule this app shipped
with originally, so nothing that used to work changes unless someone
deliberately sets an override.

work_days is stored as a comma-separated list of 3-letter day codes
("Mon,Tue,Wed,Thu,Fri") — WORK_DAY_CODES is the one canonical
spelling/order every UI picker and every stored value agree on.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy.orm import Session

from config.settings import get_settings
from database.models import Department, Employee, Position

WORK_DAY_CODES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
WORK_DAY_LABELS = {"Mon": "Monday", "Tue": "Tuesday", "Wed": "Wednesday", "Thu": "Thursday",
                    "Fri": "Friday", "Sat": "Saturday", "Sun": "Sunday"}
DEFAULT_WORK_DAYS = "Mon,Tue,Wed,Thu,Fri"  # matches the old hardcoded Mon-Fri assumption
EMPLOYMENT_TYPES = ["full_time", "part_time", "contractual", "probationary"]


def parse_work_days(raw: Optional[str]) -> set[int]:
    """'Mon,Wed,Fri' -> {0, 2, 4} using Python's date.weekday() numbering
    (Mon=0 ... Sun=6). Blank/invalid input falls back to Mon-Fri."""
    codes = [c.strip() for c in (raw or DEFAULT_WORK_DAYS).split(",") if c.strip()]
    days = {WORK_DAY_CODES.index(c) for c in codes if c in WORK_DAY_CODES}
    return days or set(range(5))


def format_work_days(days: set[int]) -> str:
    return ",".join(WORK_DAY_CODES[d] for d in sorted(days) if 0 <= d < 7)


def _hours_between(start_hhmm: str, end_hhmm: str) -> Decimal:
    sh, sm = start_hhmm.split(":")
    eh, em = end_hhmm.split(":")
    start_min = int(sh) * 60 + int(sm)
    end_min = int(eh) * 60 + int(em)
    diff = end_min - start_min
    if diff <= 0:
        diff += 24 * 60  # overnight-shift safety net (e.g. 22:00 -> 06:00)
    return (Decimal(diff) / Decimal(60)).quantize(Decimal("0.01"))


@dataclass
class ResolvedSchedule:
    shift_start: str                # "HH:MM", 24h
    shift_end: str                  # "HH:MM", 24h
    work_days: set[int]             # date.weekday() ints, Mon=0..Sun=6
    grace_minutes: int
    standard_hours_per_day: Decimal
    source: str                     # "employee" | "position" | "department" | "global"


def resolve_schedule(session: Session, employee: Employee) -> ResolvedSchedule:
    """The single source of truth every attendance calculation should
    go through instead of reading config.settings.AttendanceConfig
    directly. Grace minutes stay global-only (nobody asked for a
    per-person grace period, and letting it vary would make "late"
    mean something different from person to person)."""
    cfg = get_settings().attendance
    position: Optional[Position] = session.get(Position, employee.position_id) if employee.position_id else None
    department: Optional[Department] = session.get(Department, position.department_id) if position else None

    shift_start, shift_end, source = employee.shift_start, employee.shift_end, "employee"
    if not shift_start or not shift_end:
        if position and position.shift_start and position.shift_end:
            shift_start, shift_end, source = position.shift_start, position.shift_end, "position"
        elif department and department.shift_start and department.shift_end:
            shift_start, shift_end, source = department.shift_start, department.shift_end, "department"
        else:
            shift_start, shift_end, source = cfg.shift_start, cfg.shift_end, "global"

    work_days_raw = employee.work_days
    if not work_days_raw:
        if position and position.work_days:
            work_days_raw = position.work_days
        elif department and department.work_days:
            work_days_raw = department.work_days
        else:
            work_days_raw = DEFAULT_WORK_DAYS

    return ResolvedSchedule(
        shift_start=shift_start, shift_end=shift_end, work_days=parse_work_days(work_days_raw),
        grace_minutes=cfg.grace_minutes, standard_hours_per_day=_hours_between(shift_start, shift_end),
        source=source,
    )


def resolve_employment_type(employee: Employee, position: Optional[Position] = None) -> str:
    """Employee.employment_type_override wins if set (a specific person
    has a different deal than everyone else on that position);
    otherwise falls back to the Position's own employment_type — the
    original, generalized-per-position behaviour, unchanged for anyone
    who's never been given an individual override."""
    if employee.employment_type_override:
        return employee.employment_type_override
    if position is not None:
        return position.employment_type
    return "full_time"


def resolve_work_mode(employee: Employee, department: Optional[Department] = None) -> str:
    """Where this employee actually works: 'onsite' | 'remote' |
    'hybrid'. A genuinely different axis from employment_type (that's
    contract status; this is location) — Employee.work_mode wins if
    explicitly set, otherwise falls back to the Department's default."""
    if employee.work_mode:
        return employee.work_mode
    if department is not None:
        return department.work_mode_default
    return "onsite"


def resolve_qr_rotation(employee: Employee, department: Optional[Department] = None) -> bool:
    """Whether this employee's attendance QR rotates daily instead of
    staying permanent. Employee.qr_rotation wins if explicitly set
    (True or False); NULL falls back to the Department's default."""
    if employee.qr_rotation is not None:
        return employee.qr_rotation
    if department is not None:
        return department.qr_rotation_default
    return False


def count_scheduled_days(session: Session, employee: Employee, start: date, end: date) -> int:
    """Replaces the old blanket Mon-Fri assumption in payroll's standard-
    days calculation with this specific employee's resolved work_days —
    so a 6-day-a-week warehouse crew or a Tue-Sat retail shift is paid
    against its actual number of working days in the period, not a
    generic 5-day week that doesn't apply to them."""
    schedule = resolve_schedule(session, employee)
    n = 0
    d = start
    while d <= end:
        if d.weekday() in schedule.work_days:
            n += 1
        d += timedelta(days=1)
    return n


def schedule_label(schedule: ResolvedSchedule) -> str:
    """Human-readable one-liner for UI previews, e.g.
    '8:00 AM – 5:00 PM · Mon, Tue, Wed, Thu, Fri (from Position)'."""
    from core.utils import format_time
    from datetime import datetime as _dt, time as _t
    sh, sm = (int(x) for x in schedule.shift_start.split(":"))
    eh, em = (int(x) for x in schedule.shift_end.split(":"))
    start_txt = format_time(_dt.combine(date.today(), _t(sh, sm)))
    end_txt = format_time(_dt.combine(date.today(), _t(eh, em)))
    days_txt = ", ".join(WORK_DAY_CODES[d] for d in sorted(schedule.work_days))
    source_txt = {"employee": "custom for this employee", "position": "from Position",
                  "department": "from Department", "global": "system default"}[schedule.source]
    return f"{start_txt} \u2013 {end_txt} \u00b7 {days_txt} ({source_txt})"