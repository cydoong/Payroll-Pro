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
    scanners occasionally add a trailing newline/tab."""
    code = (raw_code or "").strip().upper()
    if not code:
        return None
    if not code.startswith(TOKEN_PREFIX):
        code = TOKEN_PREFIX + code
    return session.execute(select(Employee).where(Employee.qr_token == code)).scalar_one_or_none()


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
