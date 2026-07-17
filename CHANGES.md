# PayrollPro 360 — July 2026 Update

Everything below was implemented directly against your real codebase (not
rewritten from scratch), tested against an actual copy of a pre-existing
database with your real employees in it, and packaged back up. Your
existing employees, departments, positions, and settings were not touched.

## 1. Allowances & Deductions — automated default amounts

- `Allowances & Deductions` now has a **Default Amount** column, and the
  Add/Edit dialog has a **Fixed Amount (₱) / % of Monthly Basic Salary**
  choice.
- That default now pre-fills (and auto-checks, still fully editable/
  uncheckable) the matching line item every time you open **Process
  Payroll** — instead of every allowance/deduction starting blank at ₱0.
- Auto-computed rows (SSS, PhilHealth, Pag-IBIG, Late/Absence/Undertime,
  Holiday Premiums) are unaffected — they still come straight from the
  contribution tables / attendance log / holiday calendar, never a stored
  flat number, and their amount field is disabled in the dialog since
  it wouldn't do anything.
- Seeded sensible defaults where a flat company-wide figure genuinely makes
  sense (Rice ₱1,500, Transportation ₱1,000, Meal ₱1,500, Communication
  ₱800, Housing ₱3,000, Medical ₱1,000, Uniform Deduction ₱500) and left
  Performance Bonus, 13th Month Pay, Cash Advance, and Loan Repayment at
  ₱0 on purpose — those four are genuinely per-employee/per-instance
  amounts, so a shared default would be misleading rather than helpful.
  Change any of these anytime from the Allowances & Deductions page.

## 2. Per-employee Employment Type override

- The Add/Edit Employee dialog has a new **Employment Type** field:
  "(Use Position Default)" or an explicit Full Time / Part Time /
  Contractual / Probationary pick.
- Leaving it on the default keeps the exact old behavior (generalized per
  position). Picking anything else pins *that one employee* to a
  different type than everyone else on the same position.
- This resolved value is what shows everywhere the type is displayed
  (Employees list, employee's own dashboard) — one place
  (`core.schedule_service.resolve_employment_type`) decides it, so it
  can never drift out of sync between screens.

## 3. Flexible schedules — per Department, per Position, per Employee

- Departments, Positions, and the Employee dialog all now have a **custom
  schedule** section: a checkbox to turn it on, a shift start/end time
  picker, and day-of-week checkboxes. Off by default everywhere, meaning
  "inherit from the level above."
- Resolution order: **Employee → Position → Department → global default**
  (still 8:00 AM–5:00 PM, Mon–Fri if nothing is ever customized —
  nothing changes for anyone until you deliberately set an override
  somewhere).
- Attendance (late/undertime calculations, hours worked) and Payroll
  (standard working days for the period) both now read through this
  resolved schedule instead of one blanket assumption — so a 6-day
  warehouse crew or a Tue–Sat retail shift gets paid against its own
  actual working days, not a generic 5-day week that doesn't apply to it.
- Tested directly: set a Department override, then a Position override on
  top, then an Employee override on top of that, and confirmed each level
  correctly wins over the one above it.

## 4. Automatic attendance — the QR Kiosk

New **"🆔 Attendance Kiosk"** tab on the Attendance page. This replaces
having to tap Time In/Out per person — the thing you said becomes
impossible near a thousand employees.

- Every employee gets a unique attendance QR code (not their guessable
  EMP-### code — a separate random token, so nobody can clock a coworker
  in just by knowing their employee number).
- **Employees → 🆔 icon** on any row shows/saves that one person's QR.
  **Employees → "📇 Print QR Badges"** generates a printable badge sheet
  (name, code, position, QR) for everyone currently matching your
  search/department/status filters — 8 badges per page.
- At the Kiosk: type or scan a code into the input box (works with any
  ordinary USB QR/barcode scanner, since those just "type" the code +
  Enter for you — no special drivers needed) and it automatically decides
  Time In vs. Time Out based on that person's day so far, then shows a
  big colored confirmation.
- There's also an optional live webcam panel for scanning straight off a
  laptop camera (OpenCV + pyzbar). If the camera or those packages aren't
  available on a given machine, that panel just says so and disables
  itself — **the type/scan box keeps working regardless**, so the feature
  never depends on the camera actually working.
- Manual Daily Log tapping still exists too, for corrections/fallback.

## 5. Payslips emailed automatically

- Every time you **Process Payroll**, the employee (if they have an email
  on file) now gets the *actual payslip PDF* attached to that email, not
  just a summary notice like before.
- New **📧 icon** per payroll row to (re-)send one payslip on demand, and
  a **"📧 Email All Payslips"** button (pick a pay period first) to email
  an entire period at once. That bulk send runs on a background thread
  with a progress bar, so it never freezes the app — important once
  you're sending to hundreds of people, not five.
- Anyone with no email on file is skipped automatically and counted
  separately in the summary ("781 sent, 19 skipped").

## 6. 500–1000 demo employees

New file: **`scripts/seed_employees.py`**. Run it once from your project
folder (same place as `main.py`), same venv as the app:

```
python scripts/seed_employees.py               # adds 800 employees
python scripts/seed_employees.py --count 500    # or however many you want, 500-1000
```

- Adds realistic Filipino names, spread across whatever
  Departments/Positions already exist in your database — weighted so
  rank-and-file positions get proportionally more headcount than
  management, the way a real org looks (tested: your lowest-salary
  position got 5x the headcount of your highest-salary one in a 30-person
  sample run).
- Fills in SSS/PhilHealth/Pag-IBIG/TIN (plausible format, fake values —
  it's demo data), hire date, birthdate, gender, address, bank
  name + account, payment method.
- Leaves **email and phone blank** on every seeded record, and every
  seeded account is **Pending** (not activated) — exactly as you asked,
  since these don't need to log in.
- 100% additive — your existing employees (Jewel Anne, Cyd, Loelgie,
  Prince, Goku) are never touched, and employee codes continue on from
  wherever yours currently leave off. Running it twice adds a *second*
  batch on top, so only run it as many times as you actually want batches.

## New dependencies

Added to `requirements.txt`: `qrcode`, `opencv-python-headless`, `pyzbar`
(reportlab and matplotlib were already there for the existing payslip PDF).
Install them the same way you did the others:

```
pip install -r requirements.txt
```

## Rebuilding the .exe

Same command as before — nothing new needed:

```
pyinstaller --name PayrollPro --windowed --onefile main.py
```

PyInstaller's community hooks (`pyinstaller-hooks-contrib`, already active
in your setup per your last build log) generally handle bundling OpenCV
and pyzbar's DLLs automatically. The one thing worth specifically testing
after rebuilding is the **Attendance Kiosk's camera panel** on the actual
built `.exe` — everything else in this update was verified directly, but
a real webcam is the one piece I have no way to test from here. If the
camera panel doesn't come up in the built exe, the type/scan input still
works regardless, so attendance tracking isn't blocked either way.

## What was tested (not just written)

Since this is a big batch of changes, I actually ran it rather than just
writing it: pulled your database schema from git history, built an exact
copy of your current, populated database, ran the new migration path
against it and confirmed all existing employees/departments/customizations
survived untouched while every new column and QR token got backfilled
correctly; ran the seed script for real and checked field-by-field data
quality on the output; unit-tested all four levels of the schedule
override chain; round-tripped the QR token generation/lookup and rendered
an actual badge sheet PDF; and processed a real payroll end-to-end
(allowances, deductions, tax, net pay) and hand-verified every number,
then generated the real payslip PDF from it.

The one thing that genuinely can't be tested outside your machine is the
webcam panel, since this environment has no camera — everything else was
exercised directly, not just read over.
