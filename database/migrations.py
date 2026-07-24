"""
database.migrations
=======================
`Base.metadata.create_all()` only creates *missing tables* — it never
adds a column to a table that already exists. Since this app has been
through several feature rounds against the same SQLite/MySQL database,
a fresh column added to an existing model (e.g. Employee.payment_method)
would otherwise crash the very first query that touches it.

This module is a tiny, dependency-free "migration" pass: for each
(table, column) this version of the app expects, check whether it's
already there and ALTER TABLE ADD COLUMN it if not. It's intentionally
additive-only (never drops/renames a column), safe to run on every
startup, and works against both SQLite and MySQL.
"""
from __future__ import annotations

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine


# (table, column, sqlite_ddl_type, mysql_ddl_type, default_sql)
_NEW_COLUMNS = [
    ("employees", "payment_method", "VARCHAR(20)", "VARCHAR(20)", "'bank_transfer'"),
    ("employees", "gcash_number", "VARCHAR(20)", "VARCHAR(20)", "NULL"),
    ("employees", "maya_number", "VARCHAR(20)", "VARCHAR(20)", "NULL"),
    ("deduction_types", "auto_type", "VARCHAR(20)", "VARCHAR(20)", "NULL"),
    ("allowance_types", "auto_type", "VARCHAR(30)", "VARCHAR(30)", "NULL"),
    ("payroll", "days_absent", "NUMERIC(5,2)", "DECIMAL(5,2)", "0"),
    ("payroll", "days_late", "NUMERIC(5,2)", "DECIMAL(5,2)", "0"),
    ("payroll", "overtime_hours", "NUMERIC(6,2)", "DECIMAL(6,2)", "0"),
    ("payroll", "payment_method_used", "VARCHAR(20)", "VARCHAR(20)", "NULL"),
    ("payroll", "payment_detail_used", "VARCHAR(150)", "VARCHAR(150)", "NULL"),
    ("payroll", "standard_days", "NUMERIC(5,2)", "DECIMAL(5,2)", "0"),
    ("payroll", "late_minutes", "NUMERIC(7,2)", "DECIMAL(7,2)", "0"),
    ("payroll", "undertime_minutes", "NUMERIC(7,2)", "DECIMAL(7,2)", "0"),
    ("daily_attendance", "late_minutes", "NUMERIC(6,2)", "DECIMAL(6,2)", "0"),
    ("daily_attendance", "undertime_minutes", "NUMERIC(6,2)", "DECIMAL(6,2)", "0"),
    # --- Flexible schedule overrides (Employee -> Position -> Department -> global) ---
    ("departments", "shift_start", "VARCHAR(5)", "VARCHAR(5)", "NULL"),
    ("departments", "shift_end", "VARCHAR(5)", "VARCHAR(5)", "NULL"),
    ("departments", "work_days", "VARCHAR(40)", "VARCHAR(40)", "NULL"),
    ("positions", "shift_start", "VARCHAR(5)", "VARCHAR(5)", "NULL"),
    ("positions", "shift_end", "VARCHAR(5)", "VARCHAR(5)", "NULL"),
    ("positions", "work_days", "VARCHAR(40)", "VARCHAR(40)", "NULL"),
    ("employees", "shift_start", "VARCHAR(5)", "VARCHAR(5)", "NULL"),
    ("employees", "shift_end", "VARCHAR(5)", "VARCHAR(5)", "NULL"),
    ("employees", "work_days", "VARCHAR(40)", "VARCHAR(40)", "NULL"),
    # --- Per-employee employment type override ---
    ("employees", "employment_type_override", "VARCHAR(20)", "VARCHAR(20)", "NULL"),
    # --- QR attendance kiosk ---
    ("employees", "qr_token", "VARCHAR(40)", "VARCHAR(40)", "NULL"),
    # --- Automated allowance/deduction default amounts ---
    ("allowance_types", "calc_type", "VARCHAR(20)", "VARCHAR(20)", "'fixed'"),
    ("allowance_types", "amount", "NUMERIC(12,2)", "DECIMAL(12,2)", "0"),
    ("deduction_types", "calc_type", "VARCHAR(20)", "VARCHAR(20)", "'fixed'"),
    ("deduction_types", "amount", "NUMERIC(12,2)", "DECIMAL(12,2)", "0"),
    # --- Work mode (onsite/remote/hybrid) and daily-rotating QR opt-in ---
    ("departments", "work_mode_default", "VARCHAR(10)", "VARCHAR(10)", "'onsite'"),
    ("departments", "qr_rotation_default", "BOOLEAN", "TINYINT(1)", "1"),
    ("employees", "work_mode", "VARCHAR(10)", "VARCHAR(10)", "NULL"),
    ("employees", "qr_rotation", "BOOLEAN", "TINYINT(1)", "NULL"),
    # --- Self-service remote check-in snapshots (audit evidence only) ---
    ("daily_attendance", "time_in_photo", "VARCHAR(255)", "VARCHAR(255)", "NULL"),
    ("daily_attendance", "time_out_photo", "VARCHAR(255)", "VARCHAR(255)", "NULL"),
]


def run_light_migrations(engine: Engine) -> None:
    try:
        insp = inspect(engine)
        existing_tables = set(insp.get_table_names())
        with engine.begin() as conn:
            for table, column, sqlite_type, mysql_type, default_sql in _NEW_COLUMNS:
                if table not in existing_tables:
                    continue  # brand-new DB — create_all() already made it right
                cols = {c["name"] for c in insp.get_columns(table)}
                if column in cols:
                    continue
                ddl_type = sqlite_type if engine.dialect.name == "sqlite" else mysql_type
                try:
                    conn.execute(text(
                        f"ALTER TABLE {table} ADD COLUMN {column} {ddl_type} DEFAULT {default_sql}"
                    ))
                except Exception:
                    # Best-effort: if a particular ALTER fails (e.g. odd
                    # older MySQL version), skip it rather than crash the
                    # whole app on startup.
                    pass

            # employees.qr_token needs to be unique for the attendance
            # kiosk to reliably map a scanned code back to exactly one
            # person. Added as a separate index (not inline on the ALTER
            # above) since a table that already has employees will have a
            # column full of NULLs immediately after the ADD COLUMN —
            # SQLite/MySQL both allow multiple NULLs in a unique index, so
            # this is safe to create before the backfill step below runs.
            if "employees" in existing_tables:
                try:
                    conn.execute(text(
                        "CREATE UNIQUE INDEX IF NOT EXISTS ux_employees_qr_token "
                        "ON employees (qr_token)"
                    ))
                except Exception:
                    pass  # MySQL: index may already exist under a different guard, or syntax differs slightly; non-fatal.
    except Exception:
        # Migrations are a convenience, not a hard requirement — a fresh
        # database that just went through create_all() has nothing to
        # migrate, and inspect() can be picky about not-yet-committed
        # engines in some test setups.
        pass


def backfill_qr_tokens(session) -> int:
    """Every employee needs a qr_token for the Attendance Kiosk to work.
    Brand-new employees get one the moment they're added (see
    core.employee_service.add_employee); this catches everyone who
    existed before the QR kiosk feature shipped. Safe to call on every
    startup — a no-op once everyone already has a token."""
    from database.models import Employee
    from core.qr_service import generate_unique_token

    missing = session.query(Employee).filter(
        (Employee.qr_token.is_(None)) | (Employee.qr_token == "")
    ).all()
    if not missing:
        return 0
    existing = {
        t for (t,) in session.query(Employee.qr_token).filter(Employee.qr_token.isnot(None)).all()
    }
    for emp in missing:
        token = generate_unique_token(existing)
        existing.add(token)
        emp.qr_token = token
    session.commit()
    return len(missing)


def seed_new_reference_data(session) -> None:
    """Backfill TaxBracket / ContributionRateConfig / new DeductionType /
    AllowanceType rows into a database that already existed before this
    feature round (so `seed_if_empty` — which only runs on a totally
    empty DB — never got a chance to add them)."""
    from database.models import AllowanceType, ContributionRateConfig, DeductionType, Department, Employee, TaxBracket
    from database.seed_data import ALLOWANCE_TYPES, CONTRIBUTION_RATES, DEDUCTION_TYPES, TAX_BRACKETS_BY_PERIOD

    if session.query(Department).count() == 0:
        # Brand-new database — seed_if_empty() will populate everything
        # (including these tables) in one consistent pass. Nothing to
        # backfill here.
        return

    # Existing employees (added before the QR kiosk feature existed)
    # still need a token so they can actually use it.
    if session.query(Employee).count() > 0:
        try:
            backfill_qr_tokens(session)
        except Exception:
            pass  # best-effort, same philosophy as the rest of this module

    if session.query(TaxBracket).count() == 0:
        for period_type, brackets in TAX_BRACKETS_BY_PERIOD.items():
            for order, mn, mx, base, rate in brackets:
                session.add(TaxBracket(
                    period_type=period_type, bracket_order=order, min_amount=mn, max_amount=mx,
                    base_tax=base, rate_percent=rate, is_active=True,
                ))

    if session.query(ContributionRateConfig).count() == 0:
        for scheme, ee_rate, er_rate, floor, ceiling, low_ceil, low_ee_rate in CONTRIBUTION_RATES:
            session.add(ContributionRateConfig(
                scheme=scheme, employee_rate=ee_rate, employer_rate=er_rate,
                salary_floor=floor, salary_ceiling=ceiling,
                low_tier_ceiling=low_ceil, low_tier_employee_rate=low_ee_rate,
            ))

    # Drop the old standalone "Withholding Tax" manual line and the old
    # flat-guess "Late/Absent Deduction" if a previous session already
    # created either — tax is computed straight onto Payroll.tax_withheld,
    # and late/absence/undertime are now each their own auto-computed
    # line driven by the employee's actual rate, not a typed-in amount.
    stale = session.query(DeductionType).filter(
        DeductionType.type_name.in_(["Withholding Tax", "PhilHealth", "Pag-IBIG", "Late/Absent Deduction"])
    ).all()
    for row in stale:
        if row.type_name in ("Withholding Tax", "Late/Absent Deduction"):
            row.is_active = False
        elif row.type_name == "PhilHealth":
            row.type_name = "PhilHealth Contribution"
            row.auto_type = "philhealth"
        elif row.type_name == "Pag-IBIG":
            row.type_name = "Pag-IBIG Contribution"
            row.auto_type = "pagibig"

    existing_names = {d.type_name for d in session.query(DeductionType).all()}
    for name, desc, mandatory, auto_type, calc_type, amount in DEDUCTION_TYPES:
        if name not in existing_names:
            session.add(DeductionType(type_name=name, description=desc, is_mandatory=mandatory,
                                       is_active=True, auto_type=auto_type,
                                       calc_type=calc_type, amount=amount))
        else:
            row = session.query(DeductionType).filter_by(type_name=name).one_or_none()
            if row and auto_type and not row.auto_type:
                row.auto_type = auto_type
            # Only fill in a suggested default amount if this row still has
            # the untouched ALTER TABLE default (fixed / 0) — never
            # overwrite a number the admin already set on their own.
            if row and not row.auto_type and row.calc_type == "fixed" and float(row.amount or 0) == 0 and amount:
                row.calc_type = calc_type
                row.amount = amount

    existing_allow_names = {a.type_name for a in session.query(AllowanceType).all()}
    for name, desc, taxable, auto_type, calc_type, amount in ALLOWANCE_TYPES:
        if name not in existing_allow_names:
            session.add(AllowanceType(type_name=name, description=desc, is_taxable=taxable,
                                       is_active=True, auto_type=auto_type,
                                       calc_type=calc_type, amount=amount))
        else:
            row = session.query(AllowanceType).filter_by(type_name=name).one_or_none()
            if row and auto_type and not row.auto_type:
                row.auto_type = auto_type
            if row and not row.auto_type and row.calc_type == "fixed" and float(row.amount or 0) == 0 and amount:
                row.calc_type = calc_type
                row.amount = amount

    session.commit()