"""
ui.admin.attendance_kiosk_tab
=================================
The automatic-attendance answer to "tapping Time In/Out for every
employee doesn't scale to hundreds or a thousand people": a kiosk
screen where each employee scans (or types) their own attendance code
once on the way in and once on the way out, and the app figures out
which one it is.

Two ways to feed a code in, both landing on the same record_scan()
pipeline:
  1. The manual/scanner input box — always available. Works by typing,
     or with any off-the-shelf USB QR/barcode scanner, since those
     scanners just "type" the decoded text + Enter into whatever field
     has keyboard focus (a "keyboard wedge"). No camera, no extra
     drivers, no PyInstaller headaches — this alone is enough to run a
     real kiosk.
  2. An optional live webcam panel for admins who don't have a
     dedicated scanner but do have a laptop camera — decoded with
     OpenCV's own built-in QR detector (cv2.QRCodeDetector), so there's
     no separate native library to load beyond OpenCV itself. It's
     wrapped in its own try/except so a machine without a working
     camera, or without the optional opencv-python-headless package
     installed, simply shows "Camera not available" and the manual box
     keeps working — the feature never hard-crashes the tab either way.

     (An earlier version of this used the pyzbar package instead. It
     was dropped: pyzbar ships its own libzbar/libiconv DLLs but
     Python 3.8+ changed how Windows resolves a loaded DLL's own
     dependencies, so pyzbar reliably fails to load on modern Windows —
     a real bug in pyzbar itself, not a setup problem. cv2's built-in
     detector needs no separate native library at all, so it sidesteps
     the issue entirely instead of working around it.)
"""
from __future__ import annotations

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QImage, QPixmap
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QVBoxLayout, QWidget

import core.attendance_service as ats
from core.session import current_session
from database.db_manager import get_db
from ui import theme
from ui.widgets.common import make_button
from ui.widgets.table import DataTable

_SCAN_DEBOUNCE_SECONDS = 5.0


class KioskTab(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._last_code = None
        self._last_scan_time = 0.0
        self._cap = None  # cv2.VideoCapture, opened lazily in _try_start_camera
        self._qr_detector = None  # cv2.QRCodeDetector, created alongside the camera

        lay = QVBoxLayout(self)
        lay.setSpacing(14)

        intro = QLabel(
            "Employees scan (or an admin types) their attendance code here once on the way in "
            "and once on the way out — no need to tap through the employee list by hand."
        )
        intro.setWordWrap(True)
        intro.setProperty("role", "muted")
        lay.addWidget(intro)

        # ---- Manual / keyboard-wedge scanner input ------------------
        input_row = QHBoxLayout()
        input_row.addWidget(QLabel("Scan or enter code:"))
        self.code_input = QLineEdit()
        self.code_input.setPlaceholderText("PPRO-XXXXXXXXXXXX")
        self.code_input.returnPressed.connect(self._on_manual_submit)
        input_row.addWidget(self.code_input, 1)
        submit_btn = make_button("Submit", "primary")
        submit_btn.clicked.connect(self._on_manual_submit)
        input_row.addWidget(submit_btn)
        lay.addLayout(input_row)

        # ---- Big result banner ---------------------------------------
        self.result_banner = QLabel("Waiting for a scan\u2026")
        self.result_banner.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.result_banner.setWordWrap(True)
        self.result_banner.setMinimumHeight(64)
        self._style_banner(theme.TEXT_MUTED)
        lay.addWidget(self.result_banner)

        # ---- Optional camera panel ------------------------------------
        cam_row = QHBoxLayout()
        self.camera_label = QLabel("Camera not started.")
        self.camera_label.setFixedSize(320, 240)
        self.camera_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.camera_label.setStyleSheet(
            f"background:{theme.BG_ELEVATED}; border:1px solid {theme.BORDER_LIGHT}; "
            f"border-radius:8px; color:{theme.TEXT_MUTED};"
        )
        cam_row.addWidget(self.camera_label)

        side = QVBoxLayout()
        self.camera_status = QLabel("Checking for a camera\u2026")
        self.camera_status.setWordWrap(True)
        self.camera_status.setProperty("role", "muted")
        side.addWidget(self.camera_status)
        self.camera_toggle = make_button("Start Camera Scanning", "ghost")
        self.camera_toggle.clicked.connect(self._toggle_camera)
        side.addWidget(self.camera_toggle)
        side.addStretch()
        cam_row.addLayout(side, 1)
        lay.addLayout(cam_row)

        # ---- Recent scans this session --------------------------------
        lay.addWidget(QLabel("<b>Recent scans (this session)</b>"))
        self.log_table = DataTable(["Time", "Employee", "Department", "Action"])
        self.log_table.setMaximumHeight(180)
        lay.addWidget(self.log_table)

        self._frame_timer = QTimer(self)
        self._frame_timer.timeout.connect(self._grab_frame)
        self.code_input.setFocus()

    # ------------------------------------------------------------------
    def _style_banner(self, color: str):
        self.result_banner.setStyleSheet(
            f"background:{theme.rgba(color, 0.14)}; border:1px solid {theme.rgba(color, 0.4)}; "
            f"border-radius:10px; font-size:16px; font-weight:700; color:{theme.TEXT}; padding:14px;"
        )

    def _on_manual_submit(self):
        code = self.code_input.text().strip()
        self.code_input.clear()
        if not code:
            return
        self._process_code(code)
        self.code_input.setFocus()

    def _process_code(self, raw_code: str):
        import time as _time
        now = _time.time()
        if raw_code == self._last_code and (now - self._last_scan_time) < _SCAN_DEBOUNCE_SECONDS:
            return  # same badge scanned again almost immediately — ignore, don't double-toggle
        self._last_code = raw_code
        self._last_scan_time = now

        db = get_db()
        with db.session() as s:
            result = ats.record_scan(s, raw_code, current_session.user_id)

        if result.outcome == "time_in":
            self._style_banner(theme.SUCCESS)
            self.result_banner.setText(f"\u2713 TIME IN \u2014 {result.employee_name}"
                                        + (f" \u00b7 {result.status.upper()}" if result.status else ""))
            self._log_scan(result, "Time In")
        elif result.outcome == "time_out":
            self._style_banner(theme.CYAN)
            self.result_banner.setText(f"\u2713 TIME OUT \u2014 {result.employee_name}")
            self._log_scan(result, "Time Out")
        elif result.outcome == "already_done":
            self._style_banner(theme.WARNING)
            self.result_banner.setText(f"\u26A0 {result.message}")
        else:
            self._style_banner(theme.DANGER)
            self.result_banner.setText(f"\u2717 {result.message}")

    def _log_scan(self, result, action_label: str):
        from datetime import datetime
        r = self.log_table.add_row([
            datetime.now().strftime("%I:%M:%S %p"), result.employee_name or "\u2014",
            result.department_name or "\u2014", action_label,
        ])
        self.log_table.selectRow(r)

    # ------------------------------------------------------------------
    #  Optional webcam scanning — entirely best-effort.
    # ------------------------------------------------------------------
    def _toggle_camera(self):
        if self._cap is not None:
            self._stop_camera()
        else:
            self._try_start_camera()

    def _try_start_camera(self):
        try:
            import cv2  # noqa: F401
        except Exception:
            self.camera_status.setText(
                "Optional camera scanning isn't available (the 'opencv-python-headless' package "
                "isn't installed). The scan/type box above works either way \u2014 this panel is a "
                "convenience, not a requirement."
            )
            self.camera_toggle.setEnabled(False)
            return

        import cv2
        cap = cv2.VideoCapture(0)
        if not cap.isOpened():
            self.camera_status.setText("No camera detected on this device. Use the scan/type box above instead.")
            self.camera_toggle.setEnabled(False)
            cap.release()
            return

        self._cap = cap
        self._qr_detector = cv2.QRCodeDetector()
        self.camera_status.setText("Scanning\u2026 hold a QR badge steady in front of the camera.")
        self.camera_toggle.setText("Stop Camera Scanning")
        self._frame_timer.start(250)

    def _stop_camera(self):
        self._frame_timer.stop()
        if self._cap is not None:
            self._cap.release()
            self._cap = None
        self._qr_detector = None
        self.camera_label.clear()
        self.camera_label.setText("Camera stopped.")
        self.camera_toggle.setText("Start Camera Scanning")
        self.camera_status.setText("Camera scanning stopped.")

    def _grab_frame(self):
        if self._cap is None:
            return
        try:
            import cv2
        except Exception:
            self._stop_camera()
            return

        ok, frame = self._cap.read()
        if not ok:
            return

        try:
            text, _points, _straight = self._qr_detector.detectAndDecode(frame)
        except Exception:
            text = ""
        if text:
            self._process_code(text)

        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb.shape
        qimg = QImage(rgb.data, w, h, ch * w, QImage.Format.Format_RGB888)
        pix = QPixmap.fromImage(qimg).scaled(
            self.camera_label.width(), self.camera_label.height(), Qt.AspectRatioMode.KeepAspectRatio
        )
        self.camera_label.setPixmap(pix)

    def closeEvent(self, event):  # noqa: N802 — Qt override
        self._stop_camera()
        super().closeEvent(event)

    def hideEvent(self, event):  # noqa: N802 — Qt override, stop the camera when navigating away
        self._stop_camera()
        super().hideEvent(event)