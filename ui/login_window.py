"""
ui.login_window
==================
The pre-login screen: a single centered floating glass card over an
abstract dark gradient backdrop (deliberately fixed dark/brand-toned
regardless of the active theme — same precedent the old BrandPanel
already followed), with three flows:

    * Sign In  — now gated by an explicit Admin/Employee picker so the
      admin portal can never authenticate an employee account (or the
      reverse), even with fully correct credentials for the other role.
    * Activate Account (passcode -> email/phone -> done)
    * Forgot Password (passcode+contact -> OTP -> new password)

Activate/Forgot are unchanged in behaviour (they were already
employee-only at the auth-service layer) — only Sign In needed the new
role gate, since it's the only screen where both roles are plausible.
"""
from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QConicalGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient
from PyQt6.QtWidgets import (
    QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QStackedWidget, QVBoxLayout, QWidget,
)

from config.settings import get_settings
from core.session import current_session
from database.db_manager import get_db
from ui import theme
from ui.widgets.common import make_button

PASSCODE_PLACEHOLDER = "ABCD-1234"


def _pw_field() -> QLineEdit:
    e = QLineEdit()
    e.setEchoMode(QLineEdit.EchoMode.Password)
    e.setMinimumHeight(40)
    return e


def _text_field(placeholder: str = "") -> QLineEdit:
    e = QLineEdit()
    e.setPlaceholderText(placeholder)
    e.setMinimumHeight(40)
    return e


# ─────────────────────────────────────────────────────────────────────────
#  Backdrop: soft colored blobs over a dark base — the "holo glass" look
# ─────────────────────────────────────────────────────────────────────────
_PHOTO_PATH = Path(__file__).resolve().parent.parent / "assets" / "photos" / "login_bg.jpg"


def _pil_to_qpixmap(pil_img) -> QPixmap:
    from PIL.ImageQt import ImageQt
    return QPixmap.fromImage(ImageQt(pil_img.convert("RGBA")))


class HoloBackdrop(QWidget):
    """The full-window backdrop behind the glass card. Two layers,
    composed once per resize (not per frame — nothing here animates,
    so there's no reason to redo this work every paint):

      1. A real photo (assets/photos/login_bg.jpg, Pexels-licensed —
         see CHANGES for the license note), heavily blurred and
         darkened so it reads as mood/texture rather than a sharp
         picture — exactly the "some photo, but with caution, not the
         whole background" balance that was asked for.
      2. The original soft colored blobs on top of that, so the result
         still feels like the holo reference images rather than "a
         login screen with a photo behind it."

    Also caches a further-blurred copy of the *whole composed result*
    at full window size — this is what GlassCard crops from to fake a
    real backdrop-blur-behind effect, since Qt has no built-in live
    blur-behind for arbitrary widgets."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._composed: QPixmap | None = None
        self._blurred: QPixmap | None = None
        self._last_size = (0, 0)

    def resizeEvent(self, event):
        self._rebuild(self.width(), self.height())
        super().resizeEvent(event)

    def _rebuild(self, w: int, h: int):
        if w <= 0 or h <= 0 or (w, h) == self._last_size:
            return
        self._last_size = (w, h)
        try:
            photo_layer = self._compose_photo_layer(w, h)
        except Exception:
            photo_layer = None  # missing Pillow/photo -> falls back to a plain dark base, never crashes
        self._composed = self._compose_full_backdrop(w, h, photo_layer)
        self._blurred = self._blur_pixmap(self._composed, radius=28)

    def _compose_full_backdrop(self, w: int, h: int, photo_layer: "QPixmap | None") -> QPixmap:
        """Photo + color blobs + vignette, baked into one pixmap — used
        both for the live paintEvent (fast: one drawPixmap instead of
        redoing gradient math every repaint) and as the source for the
        glass card's blurred crop, so the card reads as genuinely
        see-through to the *same* colorful backdrop, not just the
        plain photo texture behind it."""
        pixmap = QPixmap(w, h)
        p = QPainter(pixmap)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(0, 0, w, h, QColor("#0a0912"))
        if photo_layer is not None:
            p.drawPixmap(0, 0, photo_layer)

        blobs = [
            (theme.PINK, 0.18, 0.22, 0.62),
            (theme.PURPLE, 0.82, 0.28, 0.55),
            (theme.CYAN, 0.30, 0.86, 0.50),
            (theme.PURPLE, 0.88, 0.90, 0.45),
        ]
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
        for hex_color, fx, fy, frel in blobs:
            cx, cy = w * fx, h * fy
            radius = h * frel
            grad = QRadialGradient(cx, cy, radius)
            c = QColor(hex_color)
            c_mid = QColor(hex_color)
            c_mid.setAlpha(55)
            c_edge = QColor(hex_color)
            c_edge.setAlpha(0)
            c.setAlpha(95)
            grad.setColorAt(0.0, c)
            grad.setColorAt(0.55, c_mid)
            grad.setColorAt(1.0, c_edge)
            p.setBrush(grad)
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QRectF(cx - radius, cy - radius, radius * 2, radius * 2))
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)

        vign = QRadialGradient(w / 2, h / 2, max(w, h) * 0.75)
        vign.setColorAt(0.0, QColor(0, 0, 0, 0))
        vign.setColorAt(1.0, QColor(0, 0, 0, 130))
        p.setBrush(vign)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRect(0, 0, w, h)
        p.end()
        return pixmap

    @staticmethod
    def _compose_photo_layer(w: int, h: int) -> QPixmap:
        from PIL import Image, ImageEnhance, ImageFilter
        img = Image.open(_PHOTO_PATH).convert("RGB")
        # Cover-fit crop to the widget's aspect ratio.
        src_ratio, dst_ratio = img.width / img.height, w / h
        if src_ratio > dst_ratio:
            new_w = int(img.height * dst_ratio)
            x0 = (img.width - new_w) // 2
            img = img.crop((x0, 0, x0 + new_w, img.height))
        else:
            new_h = int(img.width / dst_ratio)
            y0 = (img.height - new_h) // 2
            img = img.crop((0, y0, img.width, y0 + new_h))
        img = img.resize((w, h), Image.LANCZOS)
        img = img.filter(ImageFilter.GaussianBlur(18))
        img = ImageEnhance.Brightness(img).enhance(0.34)   # heavily darkened — texture, not a picture
        img = ImageEnhance.Color(img).enhance(0.75)        # slightly desaturated so accent colors pop on top
        return _pil_to_qpixmap(img)

    @staticmethod
    def _blur_pixmap(pixmap: QPixmap, radius: int) -> QPixmap:
        from PIL import Image, ImageFilter
        from PyQt6.QtGui import QImage
        qimg = pixmap.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
        buf = bytes(qimg.bits().asarray(qimg.sizeInBytes()))
        pil_img = Image.frombuffer("RGBA", (qimg.width(), qimg.height()), buf, "raw", "RGBA", 0, 1)
        pil_img = pil_img.filter(ImageFilter.GaussianBlur(radius))
        return _pil_to_qpixmap(pil_img)

    def blurred_crop(self, rect) -> QPixmap | None:
        """Used by GlassCard: returns the pre-blurred backdrop cropped
        to `rect` (in this widget's coordinates), or None if the photo
        layer isn't available (Pillow missing, file missing, etc.) —
        callers fall back to a flat tint in that case."""
        if self._blurred is None:
            return None
        return self._blurred.copy(rect)

    def paintEvent(self, event):
        p = QPainter(self)
        if self._composed is not None:
            p.drawPixmap(0, 0, self._composed)
        else:
            p.fillRect(self.rect(), QColor("#0a0912"))


class RoleToggle(QWidget):
    """Two-segment pill: Admin Login / Employee Login. This is the
    actual gate — not just a label — whichever segment is active is
    what gets sent to auth as role_filter, and a wrong-portal login is
    rejected identically to a wrong username, never distinguishable
    from the outside."""
    changed = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.role = "admin"
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.setStyleSheet(f"""
            QWidget#roleWrap {{
                background: {theme.rgba('#000000', 0.28)};
                border: 1px solid {theme.rgba('#ffffff', 0.10)};
                border-radius: 12px;
            }}
            QPushButton {{
                background: transparent; border: none; border-radius: 10px;
                color: {theme.TEXT_DIM}; font-weight: 700; font-size: 12.5px;
                padding: 9px 0px;
            }}
            QPushButton:checked {{
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                    stop:0 {theme.PINK}, stop:1 {theme.mix(theme.PINK, theme.PURPLE, 0.55)});
                color: {theme.TEXT_ON_ACCENT};
            }}
        """)
        self.setObjectName("roleWrap")
        self.setProperty("id", "roleWrap")
        self.admin_btn = QPushButton("\U0001F6E0\uFE0F  Admin Login")
        self.employee_btn = QPushButton("\U0001F464  Employee Login")
        for b in (self.admin_btn, self.employee_btn):
            b.setCheckable(True)
            b.setMinimumHeight(38)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            lay.addWidget(b, 1)
        self.admin_btn.setChecked(True)
        self.admin_btn.clicked.connect(lambda: self._select("admin"))
        self.employee_btn.clicked.connect(lambda: self._select("employee"))

    def _select(self, role: str):
        self.role = role
        self.admin_btn.setChecked(role == "admin")
        self.employee_btn.setChecked(role == "employee")
        self.changed.emit(role)


class GlassCard(QFrame):
    """The floating panel — a real blurred crop of whatever's behind it
    (see HoloBackdrop.blurred_crop), a light frosted tint over that, and
    a slowly rotating pink/purple/cyan gradient ring around the edge.
    Everything else (logo, role toggle, tab switcher, the three auth
    pages) lives inside this."""

    CORNER_RADIUS = 22

    def __init__(self, backdrop: "HoloBackdrop", parent=None):
        super().__init__(parent)
        self.backdrop = backdrop
        self._angle = 0.0
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(60)
        shadow.setOffset(0, 18)
        shadow.setColor(QColor(0, 0, 0, 160))
        self.setGraphicsEffect(shadow)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(45)  # ~22fps — smooth enough for a slow rotation, light on CPU

    def _tick(self):
        self._angle = (self._angle + 0.7) % 360
        self.update()

    def _card_rect_in_backdrop(self) -> "tuple[int, int, int, int]":
        top_left = self.mapTo(self.backdrop, self.rect().topLeft())
        return top_left.x(), top_left.y(), self.width(), self.height()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h, r = self.width(), self.height(), self.CORNER_RADIUS

        path = QPainterPath()
        path.addRoundedRect(0.5, 0.5, w - 1, h - 1, r, r)
        p.setClipPath(path)

        x, y, cw, ch = self._card_rect_in_backdrop()
        from PyQt6.QtCore import QRect
        cropped = self.backdrop.blurred_crop(QRect(x, y, cw, ch)) if cw > 0 and ch > 0 else None
        if cropped and not cropped.isNull():
            p.drawPixmap(0, 0, cropped)
        else:
            p.fillRect(self.rect(), QColor("#171225"))

        # Frosted tint — translucent enough that the blurred backdrop
        # underneath clearly still reads through (this was the main
        # complaint with the previous version: too solid/opaque).
        p.fillRect(self.rect(), QColor(23, 18, 37, 118))

        p.setClipping(False)
        pen = QPen(self._border_gradient(w, h), 1.6)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(0.8, 0.8, w - 1.6, h - 1.6), r, r)

    def _border_gradient(self, w: int, h: int) -> QBrush:
        grad = QConicalGradient(w / 2, h / 2, self._angle)
        stops = [(0.0, theme.PINK), (0.33, theme.PURPLE), (0.66, theme.CYAN), (1.0, theme.PINK)]
        for pos, hex_color in stops:
            c = QColor(hex_color)
            c.setAlpha(190)
            grad.setColorAt(pos, c)
        return QBrush(grad)


class LoginPage(QWidget):
    submit_login = pyqtSignal(str, str, str)  # role, username, password

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setSpacing(6)

        self.role_toggle = RoleToggle()
        lay.addWidget(self.role_toggle)
        lay.addSpacing(18)

        title = QLabel("Welcome back")
        title.setStyleSheet(f"font-size: 24px; font-weight: 800; color: {theme.TEXT_STRONG};")
        lay.addWidget(title)
        self.sub = QLabel("Sign in to your PayrollPro admin account")
        self.sub.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-size: 13px;")
        lay.addWidget(self.sub)
        self.role_toggle.changed.connect(self._on_role_changed)
        lay.addSpacing(20)

        lay.addWidget(QLabel("Username"))
        self.username = _text_field("your.username")
        lay.addWidget(self.username)
        lay.addSpacing(10)

        lay.addWidget(QLabel("Password"))
        self.password = _pw_field()
        self.password.returnPressed.connect(self._submit)
        lay.addWidget(self.password)
        lay.addSpacing(6)

        self.error_lbl = QLabel("")
        self.error_lbl.setProperty("role", "error")
        self.error_lbl.setWordWrap(True)
        self.error_lbl.setVisible(False)
        lay.addWidget(self.error_lbl)

        lay.addSpacing(8)
        self.login_btn = make_button("Sign In", "primary")
        self.login_btn.setMinimumHeight(42)
        self.login_btn.clicked.connect(self._submit)
        lay.addWidget(self.login_btn)
        lay.addStretch()

    def _on_role_changed(self, role: str):
        self.sub.setText(f"Sign in to your PayrollPro {role} account")
        self.error_lbl.setVisible(False)

    def _submit(self):
        self.error_lbl.setVisible(False)
        if not self.username.text().strip() or not self.password.text():
            self.show_error("Please enter your username and password.")
            return
        self.submit_login.emit(self.role_toggle.role, self.username.text().strip(), self.password.text())

    def show_error(self, msg: str):
        self.error_lbl.setText("\u26A0  " + msg)
        self.error_lbl.setVisible(True)


class ActivatePage(QWidget):
    validate_passcode = pyqtSignal(str, str)
    do_activate = pyqtSignal(int, str, str)
    back_to_login = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.pending_user_id = None
        self.stack = QStackedWidget()
        lay = QVBoxLayout(self)

        title = QLabel("Activate Your Account")
        title.setStyleSheet(f"font-size: 24px; font-weight: 800; color: {theme.TEXT_STRONG};")
        lay.addWidget(title)
        sub = QLabel("Use the passcode provided by your HR administrator")
        sub.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-size: 13px;")
        lay.addWidget(sub)
        lay.addSpacing(16)
        lay.addWidget(self.stack)

        # Step 1: username + passcode
        step1 = QWidget()
        s1 = QVBoxLayout(step1)
        s1.setContentsMargins(0, 0, 0, 0)
        s1.addWidget(QLabel("Username"))
        self.act_username = _text_field("your.username")
        s1.addWidget(self.act_username)
        s1.addSpacing(10)
        s1.addWidget(QLabel("Passcode"))
        self.act_passcode = _text_field(PASSCODE_PLACEHOLDER)
        s1.addWidget(self.act_passcode)
        self.err1 = QLabel("")
        self.err1.setProperty("role", "error")
        self.err1.setWordWrap(True)
        self.err1.setVisible(False)
        s1.addWidget(self.err1)
        s1.addSpacing(8)
        next_btn = make_button("Verify Passcode", "primary")
        next_btn.setMinimumHeight(42)
        next_btn.clicked.connect(self._submit_step1)
        s1.addWidget(next_btn)
        s1.addStretch()
        self.stack.addWidget(step1)

        # Step 2: email + phone
        step2 = QWidget()
        s2 = QVBoxLayout(step2)
        s2.setContentsMargins(0, 0, 0, 0)
        self.step2_welcome = QLabel("")
        self.step2_welcome.setStyleSheet(f"color: {theme.SUCCESS}; font-weight: 700;")
        self.step2_welcome.setWordWrap(True)
        s2.addWidget(self.step2_welcome)
        s2.addSpacing(8)
        s2.addWidget(QLabel("Personal Email"))
        self.act_email = _text_field("you@example.com")
        s2.addWidget(self.act_email)
        s2.addSpacing(10)
        s2.addWidget(QLabel("Mobile Number"))
        self.act_phone = _text_field("09171234567")
        s2.addWidget(self.act_phone)
        self.err2 = QLabel("")
        self.err2.setProperty("role", "error")
        self.err2.setWordWrap(True)
        self.err2.setVisible(False)
        s2.addWidget(self.err2)
        s2.addSpacing(8)
        activate_btn = make_button("Activate Account", "primary")
        activate_btn.setMinimumHeight(42)
        activate_btn.clicked.connect(self._submit_step2)
        s2.addWidget(activate_btn)
        s2.addStretch()
        self.stack.addWidget(step2)

        # Step 3: done
        step3 = QWidget()
        s3 = QVBoxLayout(step3)
        s3.setContentsMargins(0, 0, 0, 0)
        done_icon = QLabel("\u2705")
        done_icon.setStyleSheet("font-size: 40px;")
        s3.addWidget(done_icon)
        self.done_msg = QLabel("")
        self.done_msg.setWordWrap(True)
        self.done_msg.setStyleSheet(f"color: {theme.TEXT}; font-size: 13px; line-height:150%;")
        s3.addWidget(self.done_msg)
        s3.addSpacing(12)
        back_btn = make_button("Back to Login", "primary")
        back_btn.setMinimumHeight(42)
        back_btn.clicked.connect(lambda: self.back_to_login.emit())
        s3.addWidget(back_btn)
        s3.addStretch()
        self.stack.addWidget(step3)

        lay.addStretch()

    def reset(self):
        self.stack.setCurrentIndex(0)
        self.act_username.clear()
        self.act_passcode.clear()
        self.act_email.clear()
        self.act_phone.clear()
        self.err1.setVisible(False)
        self.err2.setVisible(False)

    def _submit_step1(self):
        self.err1.setVisible(False)
        u = self.act_username.text().strip()
        p = self.act_passcode.text().strip()
        if not u or not p:
            self.show_error1("Please enter both your username and passcode.")
            return
        self.validate_passcode.emit(u, p)

    def show_error1(self, msg: str):
        self.err1.setText("\u26A0  " + msg)
        self.err1.setVisible(True)

    def on_passcode_valid(self, user_id: int, full_name: str, existing_email: str = "", existing_phone: str = ""):
        self.pending_user_id = user_id
        if existing_email or existing_phone:
            self.step2_welcome.setText(
                f"Welcome, {full_name}! We've pre-filled the contact info HR already has on file — "
                f"feel free to change it if you'd rather use something else."
            )
        else:
            self.step2_welcome.setText(f"Welcome, {full_name}! Now let's set up your contact info.")
        self.act_email.setText(existing_email)
        self.act_phone.setText(existing_phone)
        self.stack.setCurrentIndex(1)

    def _submit_step2(self):
        self.err2.setVisible(False)
        email = self.act_email.text().strip()
        phone = self.act_phone.text().strip()
        if not email or not phone:
            self.show_error2("Please provide both an email and a mobile number.")
            return
        self.do_activate.emit(self.pending_user_id, email, phone)

    def show_error2(self, msg: str):
        self.err2.setText("\u26A0  " + msg)
        self.err2.setVisible(True)

    def on_activated(self, username: str, default_password: str, email_ok: bool, sms_ok: bool):
        msg = (f"<b>{username}</b> is now active!<br><br>"
               f"Your temporary password is <b>{default_password}</b> "
               f"(please change it after logging in from My Profile).<br><br>")
        if email_ok:
            msg += "\u2713 A welcome email was sent.<br>"
        if sms_ok:
            msg += "\u2713 A welcome SMS was sent.<br>"
        self.done_msg.setText(msg)
        self.stack.setCurrentIndex(2)


class ForgotPasswordPage(QWidget):
    do_find_user = pyqtSignal(str, str, str)
    do_verify_otp = pyqtSignal(int, str)
    do_reset = pyqtSignal(int, str)
    resend_otp = pyqtSignal(int)
    back_to_login = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.pending_user_id = None
        self.stack = QStackedWidget()
        lay = QVBoxLayout(self)

        title = QLabel("Reset Your Password")
        title.setStyleSheet(f"font-size: 24px; font-weight: 800; color: {theme.TEXT_STRONG};")
        lay.addWidget(title)
        sub = QLabel("Verify your identity to receive a one-time password")
        sub.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-size: 13px;")
        lay.addWidget(sub)
        lay.addSpacing(16)
        lay.addWidget(self.stack)

        # Step 1
        step1 = QWidget()
        s1 = QVBoxLayout(step1)
        s1.setContentsMargins(0, 0, 0, 0)
        s1.addWidget(QLabel("Username"))
        self.fp_username = _text_field("your.username")
        s1.addWidget(self.fp_username)
        s1.addSpacing(10)
        s1.addWidget(QLabel("Passcode"))
        self.fp_passcode = _text_field(PASSCODE_PLACEHOLDER)
        s1.addWidget(self.fp_passcode)
        s1.addSpacing(10)
        s1.addWidget(QLabel("Registered Email or Mobile Number"))
        self.fp_contact = _text_field("email@example.com or 09171234567")
        s1.addWidget(self.fp_contact)
        self.fp_err1 = QLabel("")
        self.fp_err1.setProperty("role", "error")
        self.fp_err1.setWordWrap(True)
        self.fp_err1.setVisible(False)
        s1.addWidget(self.fp_err1)
        s1.addSpacing(8)
        send_btn = make_button("Send OTP", "primary")
        send_btn.setMinimumHeight(42)
        send_btn.clicked.connect(self._submit_step1)
        s1.addWidget(send_btn)
        s1.addStretch()
        self.stack.addWidget(step1)

        # Step 2: OTP
        step2 = QWidget()
        s2 = QVBoxLayout(step2)
        s2.setContentsMargins(0, 0, 0, 0)
        self.otp_info = QLabel("")
        self.otp_info.setWordWrap(True)
        self.otp_info.setStyleSheet(f"color: {theme.TEXT_DIM}; font-size: 12.5px;")
        s2.addWidget(self.otp_info)
        s2.addSpacing(8)
        s2.addWidget(QLabel("Enter OTP Code"))
        self.otp_code = _text_field("123456")
        s2.addWidget(self.otp_code)
        self.fp_err2 = QLabel("")
        self.fp_err2.setProperty("role", "error")
        self.fp_err2.setWordWrap(True)
        self.fp_err2.setVisible(False)
        s2.addWidget(self.fp_err2)
        s2.addSpacing(8)
        verify_btn = make_button("Verify OTP", "primary")
        verify_btn.setMinimumHeight(42)
        verify_btn.clicked.connect(self._submit_otp)
        s2.addWidget(verify_btn)
        resend_btn = make_button("Resend OTP", "ghost")
        resend_btn.clicked.connect(lambda: self.resend_otp.emit(self.pending_user_id))
        s2.addWidget(resend_btn)
        s2.addStretch()
        self.stack.addWidget(step2)

        # Step 3: new password
        step3 = QWidget()
        s3 = QVBoxLayout(step3)
        s3.setContentsMargins(0, 0, 0, 0)
        s3.addWidget(QLabel("New Password"))
        self.new_pw1 = _pw_field()
        s3.addWidget(self.new_pw1)
        s3.addSpacing(10)
        s3.addWidget(QLabel("Confirm New Password"))
        self.new_pw2 = _pw_field()
        s3.addWidget(self.new_pw2)
        self.fp_err3 = QLabel("")
        self.fp_err3.setProperty("role", "error")
        self.fp_err3.setWordWrap(True)
        self.fp_err3.setVisible(False)
        s3.addWidget(self.fp_err3)
        s3.addSpacing(8)
        reset_btn = make_button("Reset Password", "primary")
        reset_btn.setMinimumHeight(42)
        reset_btn.clicked.connect(self._submit_reset)
        s3.addWidget(reset_btn)
        s3.addStretch()
        self.stack.addWidget(step3)

        # Step 4: done
        step4 = QWidget()
        s4 = QVBoxLayout(step4)
        s4.setContentsMargins(0, 0, 0, 0)
        done_icon = QLabel("\u2705")
        done_icon.setStyleSheet("font-size: 40px;")
        s4.addWidget(done_icon)
        done_lbl = QLabel("Your password has been reset successfully. You may now sign in.")
        done_lbl.setWordWrap(True)
        s4.addWidget(done_lbl)
        s4.addSpacing(12)
        back_btn2 = make_button("Back to Login", "primary")
        back_btn2.setMinimumHeight(42)
        back_btn2.clicked.connect(lambda: self.back_to_login.emit())
        s4.addWidget(back_btn2)
        s4.addStretch()
        self.stack.addWidget(step4)

        lay.addStretch()

    def reset(self):
        self.stack.setCurrentIndex(0)
        for f in (self.fp_username, self.fp_passcode, self.fp_contact, self.otp_code, self.new_pw1, self.new_pw2):
            f.clear()
        self.fp_err1.setVisible(False)
        self.fp_err2.setVisible(False)
        self.fp_err3.setVisible(False)

    def _submit_step1(self):
        self.fp_err1.setVisible(False)
        u, p, c = self.fp_username.text().strip(), self.fp_passcode.text().strip(), self.fp_contact.text().strip()
        if not u or not p or not c:
            self.show_error1("Please fill in all fields.")
            return
        self.do_find_user.emit(u, p, c)

    def show_error1(self, msg: str):
        self.fp_err1.setText("\u26A0  " + msg)
        self.fp_err1.setVisible(True)

    def on_otp_sent(self, user_id: int, email_sent: bool, sms_sent: bool):
        self.pending_user_id = user_id
        parts = []
        if email_sent:
            parts.append("email")
        if sms_sent:
            parts.append("SMS")
        via = " and ".join(parts) if parts else "your registered contact"
        self.otp_info.setText(f"A one-time password was sent via {via}. It expires in "
                               f"{get_settings().otp.expiry_minutes} minutes.")
        self.stack.setCurrentIndex(1)

    def _submit_otp(self):
        self.fp_err2.setVisible(False)
        if not self.otp_code.text().strip():
            self.show_error2("Please enter the OTP code.")
            return
        self.do_verify_otp.emit(self.pending_user_id, self.otp_code.text().strip())

    def show_error2(self, msg: str):
        self.fp_err2.setText("\u26A0  " + msg)
        self.fp_err2.setVisible(True)

    def on_otp_verified(self):
        self.stack.setCurrentIndex(2)

    def _submit_reset(self):
        self.fp_err3.setVisible(False)
        p1, p2 = self.new_pw1.text(), self.new_pw2.text()
        if len(p1) < 6:
            self.show_error3("Password must be at least 6 characters.")
            return
        if p1 != p2:
            self.show_error3("Passwords do not match.")
            return
        self.do_reset.emit(self.pending_user_id, p1)

    def show_error3(self, msg: str):
        self.fp_err3.setText("\u26A0  " + msg)
        self.fp_err3.setVisible(True)

    def on_reset_done(self):
        self.stack.setCurrentIndex(3)


class LoginWindow(QWidget):
    """Top-level pre-auth widget: full-window holo backdrop with a
    single centered glass card holding the branded header, tab
    switcher, and the three auth forms."""
    login_success = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.backdrop = HoloBackdrop()
        outer.addWidget(self.backdrop)

        center_lay = QVBoxLayout(self.backdrop)
        center_lay.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        row.addStretch(1)

        self.card = GlassCard(self.backdrop)
        self.card.setFixedWidth(480)
        card_lay = QVBoxLayout(self.card)
        card_lay.setContentsMargins(44, 40, 44, 36)
        card_lay.setSpacing(0)

        header = QHBoxLayout()
        logo = QLabel("\U0001F4BC")
        logo.setFixedSize(52, 52)
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logo.setStyleSheet(f"font-size: 26px; background: {theme.rgba(theme.PINK, 0.16)}; "
                            f"border-radius: 14px; border: 1px solid {theme.rgba(theme.PINK, 0.35)};")
        header.addWidget(logo)
        header.addSpacing(12)
        title_wrap = QVBoxLayout()
        title_wrap.setSpacing(0)
        name_lbl = QLabel("PayrollPro")
        name_lbl.setStyleSheet(f"font-size: 21px; font-weight: 900; color: {theme.TEXT_STRONG};")
        title_wrap.addWidget(name_lbl)
        tag_lbl = QLabel("PAYROLL & WORKFORCE MANAGEMENT")
        tag_lbl.setStyleSheet(f"font-size: 10.5px; color: {theme.PINK}; font-weight: 700; letter-spacing: 0.08em;")
        title_wrap.addWidget(tag_lbl)
        header.addLayout(title_wrap)
        header.addStretch()
        card_lay.addLayout(header)
        card_lay.addSpacing(26)

        # Tab switcher
        tabs_row = QHBoxLayout()
        tabs_row.setSpacing(6)
        self.tab_buttons: dict[str, QPushButton] = {}
        for key, label in [("login", "Sign In"), ("activate", "Activate Account"), ("forgot", "Forgot Password")]:
            b = make_button(label, "ghost")
            b.setCheckable(True)
            b.clicked.connect(lambda _, k=key: self._switch_tab(k))
            tabs_row.addWidget(b)
            self.tab_buttons[key] = b
        card_lay.addLayout(tabs_row)
        card_lay.addSpacing(22)

        self.stack = QStackedWidget()
        self.login_page = LoginPage()
        self.activate_page = ActivatePage()
        self.forgot_page = ForgotPasswordPage()
        self.stack.addWidget(self.login_page)
        self.stack.addWidget(self.activate_page)
        self.stack.addWidget(self.forgot_page)
        card_lay.addWidget(self.stack, 1)

        row.addWidget(self.card)
        row.addStretch(1)
        center_lay.addStretch(1)
        center_lay.addLayout(row)
        center_lay.addStretch(1)

        # pyqtSignal wiring
        self.login_page.submit_login.connect(self._handle_login)
        self.activate_page.validate_passcode.connect(self._handle_validate_passcode)
        self.activate_page.do_activate.connect(self._handle_activate)
        self.activate_page.back_to_login.connect(lambda: self._switch_tab("login"))
        self.forgot_page.do_find_user.connect(self._handle_find_user)
        self.forgot_page.do_verify_otp.connect(self._handle_verify_otp)
        self.forgot_page.do_reset.connect(self._handle_reset)
        self.forgot_page.resend_otp.connect(self._handle_resend_otp)
        self.forgot_page.back_to_login.connect(lambda: self._switch_tab("login"))

        self._switch_tab("login")

    def _switch_tab(self, key: str):
        for k, b in self.tab_buttons.items():
            b.setChecked(k == key)
        index = {"login": 0, "activate": 1, "forgot": 2}[key]
        self.stack.setCurrentIndex(index)
        if key == "activate":
            self.activate_page.reset()
        elif key == "forgot":
            self.forgot_page.reset()

    # ------------------------------------------------------------------
    def _handle_login(self, role: str, username: str, password: str):
        import core.auth_service as auth
        db = get_db()
        with db.session() as s:
            result = auth.login_user(s, username, password, role_filter=role)
            if result.success:
                user = result.user
                current_session.login(
                    user_id=user.user_id, username=user.username, role=user.role,
                    employee_id=result.extra.get("employee_id"), full_name=result.extra.get("full_name"),
                )
        if not result.success:
            msg = result.error or "Invalid credentials."
            if result.locked:
                msg += " Too many failed attempts \u2014 use Forgot Password to reset, or wait 30 minutes."
            self.login_page.show_error(msg)
            return
        self.login_success.emit()

    def _handle_validate_passcode(self, username: str, passcode: str):
        import core.auth_service as auth
        from sqlalchemy import select
        from database.models import Employee
        db = get_db()
        with db.session() as s:
            result = auth.validate_passcode(s, username, passcode)
            if result.success:
                emp = s.execute(select(Employee).where(Employee.user_id == result.user.user_id)).scalar_one_or_none()
                full_name = emp.full_name if emp else username
                uid = result.user.user_id
                existing_email = emp.email if emp and emp.email else ""
                existing_phone = emp.phone if emp and emp.phone else ""
                self.activate_page.on_passcode_valid(uid, full_name, existing_email, existing_phone)
                return
        self.activate_page.show_error1(result.error or "Invalid passcode.")

    def _handle_activate(self, user_id: int, email: str, phone: str):
        import core.auth_service as auth
        db = get_db()
        with db.session() as s:
            result = auth.activate_employee_account(s, user_id, email, phone)
        if not result.success:
            self.activate_page.show_error2(result.error or "Activation failed.")
            return
        self.activate_page.on_activated(
            result.extra["username"], result.extra["default_password"],
            result.extra["email_sent"], result.extra["sms_sent"],
        )

    def _handle_find_user(self, username: str, passcode: str, contact: str):
        import core.auth_service as auth
        db = get_db()
        with db.session() as s:
            result = auth.find_user_for_reset(s, username, passcode, contact)
            if not result.success:
                self.forgot_page.show_error1(result.error or "Verification failed.")
                return
            user_id = result.extra["user_id"]
            channel = result.extra["channel"]
            otp_result = auth.issue_otp(s, user_id, channel)
        if not otp_result.success:
            self.forgot_page.show_error1(otp_result.error or "Could not send OTP.")
            return
        self.forgot_page.on_otp_sent(user_id, otp_result.extra.get("email_sent", False),
                                      otp_result.extra.get("sms_sent", False))

    def _handle_resend_otp(self, user_id: int):
        import core.auth_service as auth
        db = get_db()
        with db.session() as s:
            result = auth.issue_otp(s, user_id, "both")
        if result.success:
            self.forgot_page.on_otp_sent(user_id, result.extra.get("email_sent", False),
                                          result.extra.get("sms_sent", False))
        else:
            self.forgot_page.show_error2(result.error or "Could not resend OTP.")

    def _handle_verify_otp(self, user_id: int, otp: str):
        import core.auth_service as auth
        db = get_db()
        with db.session() as s:
            result = auth.verify_otp(s, user_id, otp)
        if result.success:
            self.forgot_page.on_otp_verified()
        else:
            self.forgot_page.show_error2(result.error or "Invalid OTP.")

    def _handle_reset(self, user_id: int, new_password: str):
        import core.auth_service as auth
        db = get_db()
        with db.session() as s:
            result = auth.reset_password_final(s, user_id, new_password)
        if result.success:
            self.forgot_page.on_reset_done()
        else:
            self.forgot_page.show_error3(result.error or "Could not reset password.")