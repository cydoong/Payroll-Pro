"""
core.qr_service
===================
Everything about the per-employee attendance QR code: generating the
opaque token that gets encoded in it, rendering the actual QR image,
and looking an employee up again from a scanned/typed value.

The token — NOT the employee's employee_code — is what's encoded in
the QR. employee_code ("EMP-014") is sequential and effectively public
(it's shown all over the admin UI), so encoding that directly would
let anyone clock a coworker in just by knowing their number. The token
is a random opaque string instead, meaningless without the matching
database row, and stable for as long as the employee's badge is valid.
"""
from __future__ import annotations

from datetime import date
import io
import secrets
import string
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from database.models import Employee

_TOKEN_ALPHABET = string.ascii_uppercase + string.digits
_TOKEN_LENGTH = 12
# Prefixing the raw token keeps a scanned/typed value obviously
# recognizable as "this is a PayrollPro attendance code" rather than a
# bare string that could be confused with a passcode or anything else
# copy-pasted into the kiosk's input box by mistake.
TOKEN_PREFIX = "PPRO-"


def _random_token() -> str:
    return TOKEN_PREFIX + "".join(secrets.choice(_TOKEN_ALPHABET) for _ in range(_TOKEN_LENGTH))


def generate_unique_token(existing: set[str]) -> str:
    """Pure, DB-free token generator — takes the set of tokens already
    known to be taken so callers (like a bulk seed script) can generate
    hundreds of tokens without a round-trip per row. 12 random
    uppercase-alphanumeric characters is ~62 bits of entropy, so a
    collision inside any realistic employee headcount is not a
    practical concern; the existence check is just cheap insurance."""
    for _ in range(50):
        token = _random_token()
        if token not in existing:
            return token
    # Statistically this should never trigger — 36^12 possibilities —
    # but never loop forever regardless.
    return _random_token() + secrets.token_hex(2)


def ensure_qr_token(session: Session, employee: Employee) -> str:
    """Returns this employee's existing token, generating (and saving)
    one on the spot if they don't have one yet — e.g. an employee added
    before the QR kiosk feature existed, or right after add_employee()
    creates the row."""
    if employee.qr_token:
        return employee.qr_token
    existing = {t for (t,) in session.execute(select(Employee.qr_token).where(Employee.qr_token.isnot(None))).all()}
    token = generate_unique_token(existing)
    employee.qr_token = token
    session.flush()
    return token


def find_employee_by_code(session: Session, raw_code: str) -> Optional[Employee]:
    """Looks up an employee from whatever the kiosk received — a
    decoded QR payload, or a code typed/scanned into the manual input
    box. Accepts the code with or without the TOKEN_PREFIX and is
    forgiving about surrounding whitespace, since keyboard-wedge
    scanners occasionally add a trailing newline/tab.

    Tries a direct permanent-token match first (the common case), then
    falls back to the daily-rotating format (DAILY_PREFIX-<employee_id>-
    <signature>) for employees who have that opted in — see
    daily_code() below for how the signature is derived."""
    code = (raw_code or "").strip().upper()
    if not code:
        return None

    if code.startswith(DAILY_PREFIX):
        return _find_by_daily_code(session, code)

    lookup = code if code.startswith(TOKEN_PREFIX) else TOKEN_PREFIX + code
    return session.execute(select(Employee).where(Employee.qr_token == lookup)).scalar_one_or_none()


# ─────────────────────────────────────────────────────────────────────────
#  Daily-rotating codes — opt-in per employee/department
# ─────────────────────────────────────────────────────────────────────────
# Same idea as a TOTP app (Google Authenticator etc.), just at one-day
# granularity instead of 30 seconds: nothing is pre-generated or stored
# per day, and there's no nightly job to run or clean up. Each
# employee's permanent qr_token doubles as a private signing secret —
# for rotation-opted-in employees it's simply never displayed directly
# anymore, only used to derive that day's code on demand, both when
# showing it to the employee and when validating a scan.
DAILY_PREFIX = "PPRO-D-"


def _daily_signature(secret: str, for_date: "date") -> str:
    import hashlib
    import hmac as hmac_mod
    digest = hmac_mod.new(secret.encode(), for_date.isoformat().encode(), hashlib.sha256).hexdigest()
    return digest[:10].upper()


def daily_code(employee: Employee, for_date: Optional["date"] = None) -> str:
    """Today's rotating code for this employee — recomputed fresh every
    call, nothing stored. Embeds the employee_id in plain sight (that's
    not the secret; knowing it doesn't help forge a code) so a scan can
    be routed to the right employee in one lookup instead of checking
    every rotation-enabled employee's signature one by one."""
    from datetime import date as _date
    for_date = for_date or _date.today()
    sig = _daily_signature(employee.qr_token or "", for_date)
    return f"{DAILY_PREFIX}{employee.employee_id}-{sig}"


def _find_by_daily_code(session: Session, code: str) -> Optional[Employee]:
    from datetime import date as _date
    body = code[len(DAILY_PREFIX):]
    if "-" not in body:
        return None
    emp_id_str, sig = body.split("-", 1)
    if not emp_id_str.isdigit():
        return None
    employee = session.get(Employee, int(emp_id_str))
    if not employee or not employee.qr_token:
        return None
    # Only accept *today's* signature — this is what makes yesterday's
    # screenshot of the same code worthless the moment the date rolls
    # over, with zero cleanup/expiry job needed.
    if sig == _daily_signature(employee.qr_token, _date.today()):
        return employee
    return None


# ─────────────────────────────────────────────────────────────────────────
#  QR image rendering
# ─────────────────────────────────────────────────────────────────────────

def generate_qr_png_bytes(token: str, box_size: int = 10, border: int = 3) -> bytes:
    """Renders the token as a QR code and returns PNG bytes — used both
    for the on-screen 'View QR Badge' preview and for embedding into
    printed badge sheets."""
    import qrcode
    from qrcode.constants import ERROR_CORRECT_M

    qr = qrcode.QRCode(error_correction=ERROR_CORRECT_M, box_size=box_size, border=border)
    qr.add_data(token)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def qr_available() -> bool:
    """Whether the qrcode package is actually importable — the kiosk's
    manual/keyboard-wedge input still works without it, but badge
    generation needs it. Checked lazily so a missing optional dependency
    never breaks app startup, only the one feature that needs it."""
    try:
        import qrcode  # noqa: F401
        return True
    except Exception:
        return False


def camera_available() -> bool:
    """Whether OpenCV is importable — used to gate the optional webcam
    snapshot on self-service remote check-ins the same way the Kiosk
    gates its camera panel: check first, degrade quietly if not."""
    try:
        import cv2  # noqa: F401
        return True
    except Exception:
        return False


def capture_snapshot(save_dir: str, employee_code: str, tag: str) -> Optional[str]:
    """Grabs exactly one frame from the default webcam and saves it as
    a JPEG, returning the saved path (or None if no camera is
    available/openable — callers should treat that as 'proceed without
    a photo', never as a reason to block the check-in itself). This is
    deliberately a single still capture, not the Kiosk's continuous
    scanning loop — self-check-in only ever needs one frame, at the
    moment of the click.

    `tag` is typically 'in' or 'out'; the saved filename is
    <employee_code>_<tag>_<timestamp>.jpg so nothing ever overwrites a
    previous day's evidence."""
    if not camera_available():
        return None
    try:
        import cv2
        import os
        from datetime import datetime as _dt

        cap = cv2.VideoCapture(0)
        if not cap.isOpened():
            cap.release()
            return None
        ok, frame = cap.read()
        cap.release()
        if not ok:
            return None

        os.makedirs(save_dir, exist_ok=True)
        stamp = _dt.now().strftime("%Y%m%d_%H%M%S")
        filename = f"{employee_code}_{tag}_{stamp}.jpg"
        path = os.path.join(save_dir, filename)
        cv2.imwrite(path, frame)
        return path
    except Exception:
        return None  # best-effort only — a failed snapshot never blocks the actual check-in