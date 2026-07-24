"""
ui.employee.attendance_page
===============================
Employee's own daily attendance log — read-only (attendance is recorded
by the admin, front-desk style; see ui/admin/attendance_page.py), with
a monthly summary and full daily breakdown so employees can see exactly
what days/hours are feeding into their next payslip.
"""
from __future__ import annotations

import calendar
from datetime import date

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QSpinBox, QVBoxLayout, QWidget

import core.attendance_service as ats
import core.schedule_service as ss
from core.session import current_session
from core.utils import format_time
from database.db_manager import get_db
from ui import theme
from ui.widgets.common import Badge, SectionHeader, StatCard, make_button
from ui.widgets.table import DataTable

MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July",
               "August", "September", "October", "November", "December"]


class SelfCheckInSection(QWidget):
    """Shown above the read-only log for remote/hybrid employees only —
    onsite employees keep using the physical Attendance Kiosk, so this
    section simply doesn't render for them at all (checked once on
    load via core.schedule_service.resolve_work_mode)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 12)
        lay.setSpacing(10)

        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        lay.addWidget(self.status_label)

        btn_row = QHBoxLayout()
        self.checkin_btn = make_button("\u2705 Check In", "primary")
        self.checkin_btn.clicked.connect(lambda: self._do_checkin())
        btn_row.addWidget(self.checkin_btn)
        self.checkout_btn = make_button("\U0001F51A Check Out", "ghost")
        self.checkout_btn.clicked.connect(lambda: self._do_checkin())
        btn_row.addWidget(self.checkout_btn)
        btn_row.addStretch()
        lay.addLayout(btn_row)

        hint = QLabel("One button either way \u2014 the system knows whether you're checking in or out "
                       "based on today's record. A quick webcam snapshot is saved alongside each one, "
                       "purely so it can be reviewed later if anything ever looks off; it's never used "
                       "for automatic face-matching.")
        hint.setWordWrap(True)
        hint.setProperty("role", "muted")
        lay.addWidget(hint)
        self._refresh_button_state()

    def _refresh_button_state(self):
        db = get_db()
        with db.session() as s:
            row = ats.get_day(s, current_session.employee_id, date.today())
        if row is None or not row.is_time_in_locked:
            self.status_label.setText("Not checked in yet today.")
            self.checkin_btn.setEnabled(True)
            self.checkout_btn.setEnabled(False)
        elif not row.is_time_out_locked:
            self.status_label.setText(f"Checked in at {format_time(row.time_in)} \u2014 don't forget to check out later.")
            self.checkin_btn.setEnabled(False)
            self.checkout_btn.setEnabled(True)
        else:
            self.status_label.setText(
                f"Done for today: in at {format_time(row.time_in)}, out at {format_time(row.time_out)}.")
            self.checkin_btn.setEnabled(False)
            self.checkout_btn.setEnabled(False)

    def _do_checkin(self):
        import os
        from core.qr_service import capture_snapshot
        from config.settings import APP_ROOT

        save_dir = os.path.join(str(APP_ROOT), "attendance_photos")
        photo_path = capture_snapshot(save_dir, current_session.username or "employee",
                                       "in" if self.checkin_btn.isEnabled() else "out")
        db = get_db()
        with db.session() as s:
            result = ats.record_self_checkin(s, current_session.employee_id, photo_path=photo_path)
        self.status_label.setText(result.message)
        self._refresh_button_state()


class TodayQrSection(QWidget):
    """Shown only for employees whose attendance QR rotates daily —
    everyone else's badge is permanent and already in their hands (a
    printed card, or whatever they saved from the admin), so there's
    nothing new to show them here."""

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 12)
        lay.setSpacing(8)
        lay.addWidget(QLabel("<b>Today's Attendance QR</b>"))

        self.qr_label = QLabel()
        self.qr_label.setFixedSize(180, 180)
        self.qr_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.qr_label)

        note = QLabel(f"Valid only for {date.today().strftime('%A, %B %d')} \u2014 a new one appears "
                       f"automatically tomorrow. Scan this at the Attendance Kiosk the same way as always.")
        note.setWordWrap(True)
        note.setProperty("role", "muted")
        lay.addWidget(note)
        self._render()

    def _render(self):
        from core.qr_service import daily_code, generate_qr_png_bytes, qr_available
        if not qr_available():
            self.qr_label.setText("QR generation unavailable\n(qrcode package missing)")
            return
        db = get_db()
        with db.session() as s:
            from database.models import Employee
            emp = s.get(Employee, current_session.employee_id)
            code = daily_code(emp)
        png_bytes = generate_qr_png_bytes(code, box_size=6, border=2)
        pix = QPixmap()
        pix.loadFromData(png_bytes, "PNG")
        self.qr_label.setPixmap(pix.scaled(170, 170, Qt.AspectRatioMode.KeepAspectRatio))


class AttendancePage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setSpacing(16)
        lay.addWidget(SectionHeader("My Attendance", "Your daily time-in/time-out record"))

        db = get_db()
        with db.session() as s:
            from database.models import Department, Employee
            emp = s.get(Employee, current_session.employee_id)
            dept = s.get(Department, emp.department_id) if emp else None
            resolved_work_mode = ss.resolve_work_mode(emp, dept) if emp else "onsite"
            resolved_qr_rotation = ss.resolve_qr_rotation(emp, dept) if emp else False

        if resolved_work_mode in ("remote", "hybrid"):
            lay.addWidget(SelfCheckInSection())
        if resolved_qr_rotation:
            lay.addWidget(TodayQrSection())

        filter_row = QHBoxLayout()
        filter_row.addWidget(QLabel("Month:"))
        self.month_combo = QComboBox()
        self.month_combo.addItems(MONTH_NAMES)
        self.month_combo.setCurrentIndex(date.today().month - 1)
        filter_row.addWidget(self.month_combo)
        self.year_spin = QSpinBox()
        self.year_spin.setRange(2020, 2035)
        self.year_spin.setValue(date.today().year)
        filter_row.addWidget(self.year_spin)
        view_btn = make_button("View", "primary")
        view_btn.clicked.connect(self.refresh)
        filter_row.addWidget(view_btn)
        filter_row.addStretch()
        lay.addLayout(filter_row)

        cards_row = QHBoxLayout()
        cards_row.setSpacing(14)
        self.card_present = StatCard("Days Present", "0", "\u2705", theme.SUCCESS)
        self.card_late = StatCard("Days Late", "0", "\u23F0", theme.WARNING)
        self.card_absent = StatCard("Days Absent", "0", "\U0001F6AB", theme.DANGER)
        self.card_hours = StatCard("Total Hours", "0", "\U0001F550", theme.CYAN)
        self.card_ot = StatCard("Overtime Hours", "0", "\u26A1", theme.PURPLE)
        for c in (self.card_present, self.card_late, self.card_absent, self.card_hours, self.card_ot):
            cards_row.addWidget(c)
        lay.addLayout(cards_row)

        self.table = DataTable(["Date", "Day", "Time In", "Time Out", "Hours", "OT Hours", "Status"])
        lay.addWidget(self.table, 1)

        self.refresh()

    def refresh(self):
        emp_id = current_session.employee_id
        if not emp_id:
            return
        year = self.year_spin.value()
        month = self.month_combo.currentIndex() + 1
        start = date(year, month, 1)
        end = date(year, month, calendar.monthrange(year, month)[1])

        db = get_db()
        with db.session() as s:
            rows = ats.list_range(s, emp_id, start, end)
            summary = ats.compute_period_summary(s, emp_id, start, end)

        self.card_present.set_value(f"{summary.days_worked:g}")
        self.card_late.set_value(f"{summary.days_late:g}")
        self.card_absent.set_value(f"{summary.days_absent:g}")
        self.card_hours.set_value(f"{summary.total_hours:.1f}")
        self.card_ot.set_value(f"{summary.overtime_hours:.1f}")

        self.table.clear_rows()
        if not rows:
            self.table.add_row(["No attendance recorded for this month yet.", "", "", "", "", "", None])
            return
        for rec in rows:
            r = self.table.add_row([
                rec.work_date.strftime("%b %d, %Y"), rec.work_date.strftime("%A"),
                format_time(rec.time_in), format_time(rec.time_out),
                f"{rec.hours_worked:.2f}" if rec.hours_worked else "—",
                f"{rec.overtime_hours:.2f}" if rec.overtime_hours else "—",
                None,
            ])
            self.table.set_widget(r, 6, Badge(rec.status))