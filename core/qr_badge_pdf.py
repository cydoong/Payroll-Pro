"""
core.qr_badge_pdf
=====================
Prints a sheet of employee attendance badges (QR + name + code), 8 per
A4 page, cut-line style — so an admin can hand out (or post at the
kiosk terminal for self-service pickup) a batch of scannable badges
without generating and printing one file per employee.

Deliberately built with reportlab (already a project dependency for
payslips) instead of pulling in a second PDF library.
"""
from __future__ import annotations

import io
from dataclasses import dataclass

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from core.qr_service import generate_qr_png_bytes

INK = colors.HexColor("#1f2430")
MUTED = colors.HexColor("#6b7280")
ACCENT = colors.HexColor("#1e3a5f")
LINE = colors.HexColor("#c9d0d9")

PAGE_W, PAGE_H = A4
MARGIN = 10 * mm
COLS, ROWS = 2, 4
GAP = 6 * mm

CARD_W = (PAGE_W - 2 * MARGIN - (COLS - 1) * GAP) / COLS
CARD_H = (PAGE_H - 2 * MARGIN - (ROWS - 1) * GAP) / ROWS


@dataclass
class BadgeEntry:
    full_name: str
    employee_code: str
    position_title: str
    department_name: str
    qr_token: str


def _draw_badge(c: canvas.Canvas, x: float, y: float, entry: BadgeEntry, company_name: str) -> None:
    """(x, y) is the bottom-left corner of this badge's cell."""
    c.setStrokeColor(LINE)
    c.setDash(2, 2)
    c.rect(x, y, CARD_W, CARD_H, stroke=1, fill=0)
    c.setDash()

    pad = 5 * mm
    inner_w = CARD_W - 2 * pad
    top = y + CARD_H - pad

    c.setFillColor(ACCENT)
    c.setFont("Helvetica-Bold", 9)
    c.drawString(x + pad, top - 9, company_name.upper())
    c.setStrokeColor(ACCENT)
    c.setLineWidth(1.1)
    c.line(x + pad, top - 13, x + pad + inner_w, top - 13)

    qr_size = min(CARD_H - 34 * mm, inner_w * 0.55)
    qr_bytes = generate_qr_png_bytes(entry.qr_token, box_size=8, border=2)
    qr_img = ImageReader(io.BytesIO(qr_bytes))
    qr_x = x + pad
    qr_y = y + pad + 2 * mm
    c.drawImage(qr_img, qr_x, qr_y, width=qr_size, height=qr_size, preserveAspectRatio=True, mask="auto")

    text_x = qr_x + qr_size + 5 * mm
    text_w = (x + CARD_W - pad) - text_x
    text_y = qr_y + qr_size - 11

    c.setFillColor(INK)
    c.setFont("Helvetica-Bold", 11)
    _wrap_text(c, entry.full_name, text_x, text_y, text_w, "Helvetica-Bold", 11)

    c.setFillColor(MUTED)
    c.setFont("Helvetica", 8.5)
    c.drawString(text_x, qr_y + 2, entry.employee_code)
    c.setFont("Helvetica", 8)
    _wrap_text(c, entry.position_title or "", text_x, qr_y + qr_size - 26, text_w, "Helvetica", 8, color=MUTED)
    _wrap_text(c, entry.department_name or "", text_x, qr_y + qr_size - 36, text_w, "Helvetica", 7.5, color=MUTED)

    c.setFillColor(MUTED)
    c.setFont("Helvetica", 6.5)
    c.drawCentredString(x + CARD_W / 2, y + 3, "Scan at the Attendance Kiosk to time in / out")


def _wrap_text(c, text, x, y, max_w, font, size, color=INK, line_h=10, max_lines=3):
    c.setFont(font, size)
    c.setFillColor(color)
    words = (text or "").split()
    lines, current = [], ""
    for w in words:
        trial = f"{current} {w}".strip()
        if c.stringWidth(trial, font, size) <= max_w:
            current = trial
        else:
            if current:
                lines.append(current)
            current = w
        if len(lines) >= max_lines:
            break
    if current and len(lines) < max_lines:
        lines.append(current)
    for i, line in enumerate(lines):
        c.drawString(x, y - i * line_h, line)


def generate_badge_sheet_pdf(entries: list[BadgeEntry], output_path: str, company_name: str = "PayrollPro") -> str:
    """Lays out `entries` 8-per-page and writes the finished PDF to
    output_path. Safe to call with an empty list (produces a one-page
    PDF saying so) rather than raising, since this is often triggered
    from a bulk 'Print Badges' button where the filtered list could be
    empty by mistake."""
    c = canvas.Canvas(output_path, pagesize=A4)
    if not entries:
        c.setFont("Helvetica", 12)
        c.drawCentredString(PAGE_W / 2, PAGE_H / 2, "No employees matched — nothing to print.")
        c.save()
        return output_path

    per_page = COLS * ROWS
    for i, entry in enumerate(entries):
        pos_in_page = i % per_page
        if pos_in_page == 0 and i > 0:
            c.showPage()
        row = pos_in_page // COLS
        col = pos_in_page % COLS
        x = MARGIN + col * (CARD_W + GAP)
        y = PAGE_H - MARGIN - (row + 1) * CARD_H - row * GAP
        _draw_badge(c, x, y, entry, company_name)
    c.save()
    return output_path
