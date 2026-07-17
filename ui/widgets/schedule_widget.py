"""
ui.widgets.schedule_widget
==============================
ScheduleOverrideWidget: the one shared "custom schedule" control used
identically in the Department, Position, and Employee dialogs. Off by
default (meaning "inherit from the level above" — see
core.schedule_service), so nothing changes for anyone until an admin
deliberately opts a specific department/position/employee into its own
shift times and/or working days.
"""
from __future__ import annotations

from datetime import time as dtime
from typing import Optional

from PyQt6.QtCore import QTime
from PyQt6.QtWidgets import QCheckBox, QGridLayout, QHBoxLayout, QLabel, QTimeEdit, QVBoxLayout, QWidget

from core.schedule_service import WORK_DAY_CODES, WORK_DAY_LABELS, format_work_days, parse_work_days
from ui import theme


class ScheduleOverrideWidget(QWidget):
    def __init__(self, inherited_hint: str = "the system default", parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        self.enable_check = QCheckBox("Use a custom schedule here instead of inheriting "
                                       f"{inherited_hint}")
        self.enable_check.toggled.connect(self._toggle_fields)
        lay.addWidget(self.enable_check)

        time_row = QHBoxLayout()
        time_row.addWidget(QLabel("Shift:"))
        self.start_edit = QTimeEdit()
        self.start_edit.setDisplayFormat("hh:mm AP")
        self.start_edit.setTime(QTime(8, 0))
        time_row.addWidget(self.start_edit)
        time_row.addWidget(QLabel("to"))
        self.end_edit = QTimeEdit()
        self.end_edit.setDisplayFormat("hh:mm AP")
        self.end_edit.setTime(QTime(17, 0))
        time_row.addWidget(self.end_edit)
        time_row.addStretch()
        lay.addLayout(time_row)

        days_wrap = QVBoxLayout()
        days_wrap.setSpacing(4)
        days_wrap.addWidget(QLabel("Work days:"))
        grid = QGridLayout()
        grid.setSpacing(4)
        self.day_checks: dict[str, QCheckBox] = {}
        for i, code in enumerate(WORK_DAY_CODES):
            cb = QCheckBox(WORK_DAY_LABELS[code])
            cb.setChecked(i < 5)  # Mon-Fri on by default
            self.day_checks[code] = cb
            grid.addWidget(cb, i // 4, i % 4)
        days_wrap.addLayout(grid)
        lay.addLayout(days_wrap)

        self._fields = [self.start_edit, self.end_edit, *self.day_checks.values()]
        self._toggle_fields(False)

    def _toggle_fields(self, checked: bool):
        for w in self._fields:
            w.setEnabled(checked)

    # ------------------------------------------------------------------
    def set_values(self, shift_start: Optional[str], shift_end: Optional[str], work_days: Optional[str]):
        """Populate from stored values. If all three are blank, the
        widget stays in its default off/inherit state."""
        has_override = bool(shift_start and shift_end)
        self.enable_check.setChecked(has_override)
        if shift_start:
            h, m = (int(x) for x in shift_start.split(":"))
            self.start_edit.setTime(QTime(h, m))
        if shift_end:
            h, m = (int(x) for x in shift_end.split(":"))
            self.end_edit.setTime(QTime(h, m))
        days = parse_work_days(work_days) if work_days else set(range(5))
        for i, code in enumerate(WORK_DAY_CODES):
            self.day_checks[code].setChecked(i in days)
        self._toggle_fields(has_override)

    def get_values(self) -> tuple[Optional[str], Optional[str], Optional[str]]:
        """Returns (shift_start, shift_end, work_days) as stored strings,
        or (None, None, None) if the override is switched off — meaning
        'inherit from the level above' once saved."""
        if not self.enable_check.isChecked():
            return None, None, None
        start = self.start_edit.time()
        end = self.end_edit.time()
        days = {i for i, code in enumerate(WORK_DAY_CODES) if self.day_checks[code].isChecked()}
        if not days:
            days = set(range(5))
        return (
            f"{start.hour():02d}:{start.minute():02d}",
            f"{end.hour():02d}:{end.minute():02d}",
            format_work_days(days),
        )
