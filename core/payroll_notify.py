"""
core.payroll_notify
=======================
Port of the "PAYROLL NOTIFICATIONS" section of includes/notify.php:
get_employee_contact(), notify_payroll_generated(), notify_payroll_status().

Kept in its own module (separate from core.payroll_engine) purely to
avoid a circular import between the engine and the notifications
module.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from sqlalchemy.orm import Session

from core.notifications import (
    notify_send_email, payroll_generated_email_html, payroll_status_email_html, SendResult,
)
from database.models import Employee, PayPeriod, Payroll, User


@dataclass
class EmployeeContact:
    employee_id: int
    user_id: Optional[int]
    full_name: str
    email: Optional[str]
    phone: Optional[str]


def get_employee_contact(session: Session, employee_id: int) -> Optional[EmployeeContact]:
    emp = session.get(Employee, employee_id)
    if not emp:
        return None
    user = session.get(User, emp.user_id) if emp.user_id else None
    email = (user.auth_email if user and user.auth_email else None) or emp.email or None
    phone = (user.auth_phone if user and user.auth_phone else None) or emp.phone or None
    return EmployeeContact(
        employee_id=emp.employee_id,
        user_id=user.user_id if user else None,
        full_name=emp.full_name,
        email=email,
        phone=phone,
    )


def _build_payslip_pdf_bytes(session: Session, payroll_id: int) -> Optional[tuple[bytes, str]]:
    """Returns (pdf_bytes, filename) or None if the payroll record
    doesn't exist. Shared by notify_payroll_generated (auto-attach on
    every payroll run) and send_payslip_email (manual/bulk re-send)."""
    import tempfile, os
    from core.payslip_service import build_payslip_data, gather_payslip_context
    from core.payslip_pdf import generate_payslip_pdf

    ctx = gather_payslip_context(session, payroll_id)
    if ctx is None:
        return None
    payroll, employee, *_rest = ctx
    payslip_data = build_payslip_data(*ctx)
    fd, tmp_path = tempfile.mkstemp(suffix=".pdf")
    os.close(fd)
    try:
        generate_payslip_pdf(payslip_data, tmp_path)
        with open(tmp_path, "rb") as f:
            pdf_bytes = f.read()
    finally:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
    filename = f"Payslip_{employee.employee_code}_{payroll.payroll_id}.pdf"
    return pdf_bytes, filename


def notify_payroll_generated(session: Session, payroll_id: int) -> SendResult:
    payroll = session.get(Payroll, payroll_id)
    if not payroll:
        return SendResult(False, "Payroll record not found.")
    period = session.get(PayPeriod, payroll.period_id)

    contact = get_employee_contact(session, payroll.employee_id)
    if not contact:
        return SendResult(False, "Employee record not found.")
    if not contact.email:
        return SendResult(False, "No email on file for this employee.", skipped=True)

    html = payroll_generated_email_html(
        contact.full_name, period.period_name if period else "", period.pay_date if period else None,
        payroll.net_pay, payroll.payroll_status,
    )
    built = _build_payslip_pdf_bytes(session, payroll_id)
    attachments = [(built[1], built[0], "pdf")] if built else None
    return notify_send_email(
        session, contact.email, contact.full_name,
        f"Payslip Generated \u2014 {period.period_name if period else ''}", html, "",
        payroll.employee_id, "payroll_generated", contact.user_id, attachments=attachments,
    )


def send_payslip_email(session: Session, payroll_id: int) -> SendResult:
    """Manual/bulk 'Email Payslip' action (as opposed to
    notify_payroll_generated, which fires automatically right after
    Process Payroll). Same PDF, same recipient-resolution rules —
    exists as its own entry point so re-sending an older payslip, or
    bulk-emailing a whole period at once, doesn't need to re-run
    payroll processing first."""
    payroll = session.get(Payroll, payroll_id)
    if not payroll:
        return SendResult(False, "Payroll record not found.")
    period = session.get(PayPeriod, payroll.period_id)

    contact = get_employee_contact(session, payroll.employee_id)
    if not contact:
        return SendResult(False, "Employee record not found.")
    if not contact.email:
        return SendResult(False, "No email on file for this employee.", skipped=True)

    built = _build_payslip_pdf_bytes(session, payroll_id)
    if not built:
        return SendResult(False, "Could not generate the payslip PDF.")
    pdf_bytes, filename = built

    html = payroll_generated_email_html(
        contact.full_name, period.period_name if period else "", period.pay_date if period else None,
        payroll.net_pay, payroll.payroll_status,
    )
    return notify_send_email(
        session, contact.email, contact.full_name,
        f"Your Payslip \u2014 {period.period_name if period else ''}", html, "",
        payroll.employee_id, "payslip_email", contact.user_id,
        attachments=[(filename, pdf_bytes, "pdf")],
    )


def notify_payroll_status(session: Session, payroll_id: int, new_status: str) -> SendResult:
    if new_status == "draft":
        return SendResult(True, skipped=True)

    payroll = session.get(Payroll, payroll_id)
    if not payroll:
        return SendResult(False, "Payroll record not found.")
    period = session.get(PayPeriod, payroll.period_id)

    contact = get_employee_contact(session, payroll.employee_id)
    if not contact:
        return SendResult(False, "Employee record not found.")
    if not contact.email:
        return SendResult(False, "No email on file for this employee.", skipped=True)

    html = payroll_status_email_html(
        contact.full_name, period.period_name if period else "", period.pay_date if period else None,
        payroll.net_pay, new_status, payroll.remarks or "",
    )
    if html is None:
        return SendResult(True, skipped=True)

    return notify_send_email(
        session, contact.email, contact.full_name,
        f"{new_status.title()} \u2014 {period.period_name if period else ''}", html, "",
        payroll.employee_id, f"payroll_{new_status}", contact.user_id,
    )
