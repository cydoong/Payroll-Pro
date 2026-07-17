"""
core.payslip_service
========================
Gathers everything a payslip needs from the database and builds the
two representations the app uses: PayslipData (feeds the reportlab PDF
in core.payslip_pdf) and an HTML snippet (feeds the in-app preview
dialog). Previously this lived directly inside ui.admin.payroll_page —
moved into core so core.payroll_notify can attach a *real* payslip PDF
to the "payroll generated" email without core reaching back into ui
(which ui.admin.payroll_page and ui.employee.payslips_page both import
from, unchanged in behaviour).
"""
from __future__ import annotations

from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from config.settings import get_settings
from core.payslip_pdf import PayslipData, PayslipLine
from core.utils import format_currency, format_date
from database.models import (
    Department, Employee, PayPeriod, Payroll, PayrollAllowance, PayrollDeduction, Position,
)

PAYMENT_METHOD_LABELS = {
    "bank_transfer": "Bank Transfer", "gcash": "GCash", "maya": "Maya", "cash": "Cash", "check": "Check",
}


def gather_payslip_context(session: Session, payroll_id: int):
    """Returns (payroll, employee, department, position, period,
    allowances, deductions) or None if the payroll record doesn't
    exist. allowance_type/deduction_type relationships are pre-touched
    while the session is open so callers can read .type_name safely
    even after detaching."""
    payroll = session.get(Payroll, payroll_id)
    if not payroll:
        return None
    employee = session.get(Employee, payroll.employee_id)
    department = session.get(Department, employee.department_id) if employee else None
    position = session.get(Position, employee.position_id) if employee else None
    period = session.get(PayPeriod, payroll.period_id)
    allowances = session.execute(
        select(PayrollAllowance).where(PayrollAllowance.payroll_id == payroll_id)
    ).scalars().all()
    for a in allowances:
        _ = a.allowance_type.type_name
    deductions = session.execute(
        select(PayrollDeduction).where(PayrollDeduction.payroll_id == payroll_id)
    ).scalars().all()
    for d in deductions:
        _ = d.deduction_type.type_name
    return payroll, employee, department, position, period, allowances, deductions


def build_payslip_data(payroll, employee, department, position, period, allowances, deductions) -> PayslipData:
    payment_label = PAYMENT_METHOD_LABELS.get(payroll.payment_method_used or "", "\u2014")
    return PayslipData(
        company_name=get_settings().mail.company_name,
        employee_name=employee.full_name, employee_code=employee.employee_code,
        department_name=department.department_name if department else "",
        position_title=position.position_title if position else "",
        period_name=period.period_name, pay_date=format_date(period.pay_date),
        payroll_status=payroll.payroll_status,
        days_worked=Decimal(payroll.days_worked), days_absent=Decimal(payroll.days_absent),
        days_late=Decimal(payroll.days_late), overtime_hours=Decimal(payroll.overtime_hours),
        daily_rate=Decimal(payroll.daily_rate), basic_pay=Decimal(payroll.basic_pay),
        overtime_pay=Decimal(payroll.overtime_pay), gross_pay=Decimal(payroll.gross_pay),
        earnings=[PayslipLine(a.allowance_type.type_name, Decimal(a.amount)) for a in allowances],
        deductions=[PayslipLine(d.deduction_type.type_name, Decimal(d.amount)) for d in deductions],
        tax_withheld=Decimal(payroll.tax_withheld), total_allowances=Decimal(payroll.total_allowances),
        total_deductions=Decimal(payroll.total_deductions), net_pay=Decimal(payroll.net_pay),
        payment_method_label=payment_label, payment_detail=payroll.payment_detail_used or "",
    )


def build_payslip_html(payroll, employee, department, position, period, allowances, deductions) -> str:
    allow_rows = "".join(
        f"<tr><td>{a.allowance_type.type_name}</td><td align='right'>{format_currency(a.amount)}</td></tr>"
        for a in allowances
    ) or "<tr><td colspan='2' style='color:#888'>No allowances</td></tr>"
    deduct_rows = "".join(
        f"<tr><td>{d.deduction_type.type_name}</td><td align='right'>{format_currency(d.amount)}</td></tr>"
        for d in deductions
    )
    if payroll.tax_withheld and Decimal(payroll.tax_withheld) > 0:
        deduct_rows += f"<tr><td>Withholding Tax</td><td align='right'>{format_currency(payroll.tax_withheld)}</td></tr>"
    deduct_rows = deduct_rows or "<tr><td colspan='2' style='color:#888'>No deductions</td></tr>"

    payment_label = PAYMENT_METHOD_LABELS.get(payroll.payment_method_used or "", "\u2014")
    gross_total = Decimal(payroll.gross_pay) + Decimal(payroll.total_allowances)
    total_ded_with_tax = Decimal(payroll.total_deductions) + Decimal(payroll.tax_withheld)

    return f"""
    <div style="font-family: Segoe UI, Arial; color: #222; background: #ffffff; padding: 4px 2px;">
    <h2 style="color:#a020c0; margin-bottom:0;">PayrollPro Payslip</h2>
    <p style="color:#888; margin-top:2px;">{period.period_name} &middot; Pay Date: {format_date(period.pay_date)}</p>
    <hr>
    <table width="100%" cellspacing="4">
      <tr><td><b>Employee</b></td><td align="right">{employee.full_name} ({employee.employee_code})</td></tr>
      <tr><td><b>Department</b></td><td align="right">{department.department_name if department else ''}</td></tr>
      <tr><td><b>Position</b></td><td align="right">{position.position_title if position else ''}</td></tr>
      <tr><td><b>Payment Method</b></td><td align="right">{payment_label} &ndash; {payroll.payment_detail_used or ''}</td></tr>
      <tr><td><b>Status</b></td><td align="right">{payroll.payroll_status.title()}</td></tr>
    </table>
    <hr>
    <table width="100%" cellspacing="4">
      <tr><td><b>Days Worked</b></td><td align="right">{payroll.days_worked}</td></tr>
      <tr><td><b>Days Absent</b></td><td align="right">{payroll.days_absent}</td></tr>
      <tr><td><b>Days Late</b></td><td align="right">{payroll.days_late}</td></tr>
      <tr><td><b>Overtime Hours</b></td><td align="right">{payroll.overtime_hours}</td></tr>
      <tr><td><b>Daily Rate</b></td><td align="right">{format_currency(payroll.daily_rate)}</td></tr>
      <tr><td><b>Basic Pay</b></td><td align="right">{format_currency(payroll.basic_pay)}</td></tr>
      <tr><td><b>Overtime Pay</b></td><td align="right">{format_currency(payroll.overtime_pay)}</td></tr>
      <tr><td><b>Gross Pay</b></td><td align="right"><b>{format_currency(gross_total)}</b></td></tr>
    </table>
    <hr>
    <p><b>Allowances</b></p>
    <table width="100%" cellspacing="4">{allow_rows}
      <tr><td><b>Total Allowances</b></td><td align="right"><b>{format_currency(payroll.total_allowances)}</b></td></tr>
    </table>
    <p><b>Deductions</b></p>
    <table width="100%" cellspacing="4">{deduct_rows}
      <tr><td><b>Total Deductions</b></td><td align="right"><b>{format_currency(total_ded_with_tax)}</b></td></tr>
    </table>
    <hr>
    <table width="100%" cellspacing="4">
      <tr><td style="font-size:16px;"><b>NET PAY</b></td>
          <td align="right" style="font-size:18px; color:#0a0;"><b>{format_currency(payroll.net_pay)}</b></td></tr>
    </table>
    </div>
    """
