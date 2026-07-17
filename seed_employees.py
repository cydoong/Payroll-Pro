"""
scripts/seed_employees.py
=============================
Populates the database with a batch of realistic-looking demo
employees so the system isn't empty for testing/demoing — WITHOUT
touching any employee you've already added by hand (Jewel Anne, Cyd,
Loelgie, Prince, Goku, etc. all stay exactly as they are).

Usage (run from the project root, same folder as main.py):

    python scripts/seed_employees.py                 # adds 800 employees
    python scripts/seed_employees.py --count 500      # adds 500 instead
    python scripts/seed_employees.py --count 1000

What gets filled in for every seeded employee:
  * A realistic Filipino full name (first + optional middle initial + last)
  * Department + Position — spread across whatever Departments/Positions
    already exist in your database, weighted so rank-and-file positions
    (the lower-salary ones) get proportionally more headcount than
    management roles, the way a real org chart looks.
  * Hire date, gender, birthdate, address (placeholder PH city/province)
  * SSS / PhilHealth / Pag-IBIG / TIN numbers — plausible FORMAT, but
    fake values; this is seed/demo data, not real government records.
  * Bank name + a fake account number, payment method = Bank Transfer
  * A linked user account, status = Pending (NOT activated) — exactly
    like a real newly-added employee who hasn't logged in yet
  * An attendance QR token, so the QR Kiosk has something to scan
    against even for this bulk batch

What's deliberately left blank, per your instructions:
  * Email — left NULL. Accounts stay Pending either way, and this
    avoids needing hundreds of real/valid-looking addresses.
  * Phone number — left NULL for the same reason (harmless either way,
    per your call, but simplest to leave blank).

This is additive only — running it twice will add a SECOND batch on
top of the first, not replace it. If that happens by accident, the
easiest fix is to filter/sort the Employees list by Hire Date or by
the employee_code range this run printed at the end, and archive the
extras from there.
"""
from __future__ import annotations

import argparse
import random
import sys
import time
from datetime import date, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from database.models import Position

# Allow running this script directly (python scripts/seed_employees.py)
# from the project root without needing to `pip install -e .` first.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

FIRST_NAMES_M = [
    "Juan", "Jose", "Antonio", "Miguel", "Carlos", "Ramon", "Eduardo", "Ricardo", "Fernando", "Roberto",
    "Manuel", "Francisco", "Pedro", "Alfredo", "Danilo", "Marlon", "Reynaldo", "Rodrigo", "Bienvenido", "Rolando",
    "Angelo", "Christian", "Joshua", "Mark", "John", "Paul", "Michael", "Daniel", "Vincent", "Nathaniel",
    "Jerome", "Jayson", "Kevin", "Bryan", "Ronnie", "Arnel", "Ariel", "Dennis", "Edgar", "Ferdinand",
    "Gerald", "Herminio", "Isagani", "Julius", "Kristoffer", "Leonardo", "Marvin", "Noel", "Orlando", "Patrick",
]
FIRST_NAMES_F = [
    "Maria", "Ana", "Rosario", "Teresita", "Corazon", "Josefina", "Remedios", "Estrella", "Luzviminda", "Perla",
    "Carmela", "Angelica", "Bianca", "Camille", "Denise", "Erica", "Faith", "Grace", "Hannah", "Irish",
    "Jasmine", "Kristine", "Lorraine", "Michelle", "Nicole", "Olivia", "Patricia", "Queenie", "Rhea", "Sheryl",
    "Trisha", "Vanessa", "Wendy", "Ysabel", "Zaira", "Alyssa", "Beverly", "Charlene", "Dianne", "Elaine",
    "Fatima", "Gemma", "Honeylet", "Imelda", "Jocelyn", "Katrina", "Liezel", "Marites", "Norhaya", "Precious",
]
LAST_NAMES = [
    "Santos", "Reyes", "Cruz", "Bautista", "Garcia", "Mendoza", "Torres", "Flores", "Ramos", "Gonzales",
    "Aquino", "Villanueva", "Castillo", "Del Rosario", "Fernandez", "Rivera", "Diaz", "Morales", "Castro", "Ortiz",
    "Marquez", "Salazar", "Domingo", "Pascual", "Navarro", "Aguilar", "Valdez", "Ocampo", "De Leon", "Alvarez",
    "Tolentino", "Manalo", "Bernardo", "Gutierrez", "Pineda", "Rosales", "Soriano", "Velasco", "Ignacio", "Lopez",
    "Dela Cruz", "Santiago", "Mercado", "Roque", "Abad", "Cabrera", "Dizon", "Esguerra", "Francisco", "Gatchalian",
]
PH_LOCATIONS = [
    "Batangas City, Batangas", "Calamba, Laguna", "Lipa City, Batangas", "Santo Tomas, Batangas",
    "San Pablo City, Laguna", "Los Banos, Laguna", "Quezon City, Metro Manila", "Makati City, Metro Manila",
    "Pasig City, Metro Manila", "Taguig City, Metro Manila", "Antipolo City, Rizal", "Dasmarinas, Cavite",
    "Bacoor, Cavite", "Lucena City, Quezon", "Tanauan City, Batangas", "Malvar, Batangas",
]
BANKS = ["BDO", "BPI", "Metrobank", "Landbank", "PNB", "Security Bank", "UnionBank", "RCBC", "EastWest Bank", "Chinabank"]


def build_name_pool(target_count: int):
    """Yields unique (first, middle_initial, last, gender) tuples,
    regenerating on collision. With ~50x50 first/last combinations per
    gender that's thousands of unique pairings before repeats become
    likely, comfortably covering the 500-1000 range this script targets."""
    seen = set()
    attempts = 0
    max_attempts = target_count * 50
    while len(seen) < target_count and attempts < max_attempts:
        attempts += 1
        gender = random.choices(["male", "female", "other"], weights=[47, 47, 6])[0]
        first_pool = FIRST_NAMES_M if gender == "male" else FIRST_NAMES_F if gender == "female" else FIRST_NAMES_M + FIRST_NAMES_F
        first = random.choice(first_pool)
        last = random.choice(LAST_NAMES)
        middle_initial = random.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
        key = (first, last)
        if key in seen:
            continue
        seen.add(key)
        yield first, middle_initial, last, gender


def fake_sss(n: int) -> str:
    return f"{(n * 7 + 11) % 90 + 10:02d}-{(n * 131 + 4021) % 9000000 + 1000000:07d}-{n % 10}"


def fake_philhealth(n: int) -> str:
    return f"{(n * 3 + 21) % 90 + 10:02d}-{(n * 977 + 55501) % 900000000 + 100000000:09d}-{n % 10}"


def fake_pagibig(n: int) -> str:
    return f"{(n * 19 + 1200) % 9000 + 1000:04d}-{(n * 53 + 3300) % 9000 + 1000:04d}-{(n * 91 + 4400) % 9000 + 1000:04d}"


def fake_tin(n: int) -> str:
    return f"{(n * 41 + 100) % 900 + 100:03d}-{(n * 67 + 200) % 900 + 100:03d}-{(n * 89 + 300) % 900 + 100:03d}"


def fake_bank_account(n: int) -> str:
    return f"{(n * 104729 + 8675309) % 900000000000 + 100000000000:012d}"


def weighted_position_choice(positions: list) -> "Position":
    """Positions are sorted ascending by base_salary before this is
    called, so index 0 is the lowest-paid (most likely to be a
    rank-and-file role with many people on it) and the last index is
    the highest-paid (management, usually just a handful of people).
    Weight = position count minus its rank, so the cheapest position
    gets the most weight and it decreases in a straight line toward
    the top — a simple, believable org-pyramid shape without needing
    to hand-curate a real headcount plan."""
    n = len(positions)
    weights = [n - i for i in range(n)]
    return random.choices(positions, weights=weights, k=1)[0]


def main():
    parser = argparse.ArgumentParser(description="Seed the PayrollPro database with demo employees.")
    parser.add_argument("--count", type=int, default=800, help="How many employees to add (500-1000 recommended). Default: 800.")
    args = parser.parse_args()
    count = max(1, args.count)

    print(f"PayrollPro demo employee seeder \u2014 adding {count} employee(s)\u2026")
    print("Connecting to the database (same one your app uses)\u2026")

    from main import bootstrap_database
    bootstrap_database()

    from database.db_manager import get_db
    from database.models import Department, Employee, Position, User
    from core.employee_service import _generate_employee_code
    from core.security import hash_password
    from core.qr_service import generate_unique_token
    from config.settings import get_settings

    db = get_db()
    reset_password_hash = hash_password(get_settings().reset_default_password)

    with db.session() as s:
        positions = list(s.query(Position).filter(Position.is_active == True).all())  # noqa: E712
        if not positions:
            print("No active Positions found — add at least one Department and Position first, "
                  "then re-run this script.")
            return
        positions.sort(key=lambda p: float(p.base_salary))
        dept_names = {d.department_id: d.department_name for d in s.query(Department).all()}

        last_code = s.query(Employee.employee_code).order_by(Employee.employee_id.desc()).limit(1).scalar()
        next_num = int(last_code[4:]) + 1 if last_code else 1

        existing_usernames = {u for (u,) in s.query(User.username).all()}
        existing_tokens = {t for (t,) in s.query(Employee.qr_token).filter(Employee.qr_token.isnot(None)).all()}
        existing_passcodes = {p for (p,) in s.query(User.passcode).filter(User.passcode.isnot(None)).all()}

    name_pool = list(build_name_pool(count))
    today = date.today()
    start_time = time.time()
    added = 0
    CHUNK = 200

    with db.session() as s:
        for i, (first, middle_initial, last, gender) in enumerate(name_pool):
            position = weighted_position_choice(positions)
            emp_code = f"EMP-{next_num:03d}"
            next_num += 1

            hire_date = today - timedelta(days=random.randint(30, 6 * 365))
            birth_years_ago = random.randint(21, 58)
            birthdate = date(today.year - birth_years_ago, random.randint(1, 12), random.randint(1, 28))

            employment_status = random.choices(
                ["active", "on_leave", "inactive"], weights=[92, 4, 4]
            )[0]
            # ~10% of seeded employees get an explicit individual override
            # that differs from their position's default, so the new
            # per-employee Employment Type feature has real examples to
            # look at right away instead of an empty/theoretical field.
            employment_type_override = None
            if random.random() < 0.10:
                choices = [t for t in ("full_time", "part_time", "contractual", "probationary")
                           if t != position.employment_type]
                employment_type_override = random.choice(choices)

            username_base = f"{first}.{last}".lower()
            username_base = "".join(c for c in username_base if c.isalnum() or c == ".")
            username = username_base
            suffix = 1
            while username in existing_usernames:
                suffix += 1
                username = f"{username_base}{suffix}"
            existing_usernames.add(username)

            token = generate_unique_token(existing_tokens)
            existing_tokens.add(token)

            passcode = "".join(random.choices("ABCDEFGHJKLMNPQRSTUVWXYZ23456789", k=8))
            while passcode in existing_passcodes:
                passcode = "".join(random.choices("ABCDEFGHJKLMNPQRSTUVWXYZ23456789", k=8))
            existing_passcodes.add(passcode)

            user = User(
                username=username, password=reset_password_hash, role="employee",
                passcode=passcode, account_activated=False, is_active=True,
            )
            s.add(user)
            s.flush()

            emp = Employee(
                user_id=user.user_id, employee_code=emp_code,
                first_name=first, middle_name=middle_initial, last_name=last,
                email=None, phone=None,
                address=f"Brgy. {random.randint(1, 40)}, {random.choice(PH_LOCATIONS)}",
                gender=gender, birthdate=birthdate, hire_date=hire_date,
                department_id=position.department_id, position_id=position.position_id,
                employment_status=employment_status,
                employment_type_override=employment_type_override,
                sss_number=fake_sss(next_num), philhealth_number=fake_philhealth(next_num),
                pagibig_number=fake_pagibig(next_num), tin_number=fake_tin(next_num),
                bank_name=random.choice(BANKS), bank_account=fake_bank_account(next_num),
                payment_method="bank_transfer",
                qr_token=token,
            )
            s.add(emp)
            added += 1

            if added % CHUNK == 0:
                s.commit()
                elapsed = time.time() - start_time
                print(f"  \u2026 {added}/{count} added ({elapsed:.1f}s elapsed)")

        s.commit()

    elapsed = time.time() - start_time
    print(f"\nDone. Added {added} employee(s) in {elapsed:.1f} seconds.")
    print(f"Employee codes: EMP-{next_num - added:03d} through EMP-{next_num - 1:03d}")
    print("Every seeded account: Account status = Pending (not activated), no email, no phone number.")
    print("Your existing employees (Jewel Anne, Cyd, Loelgie, Prince, Goku, etc.) were not touched.")
    print("\nRe-running this script adds ANOTHER batch on top — it does not replace this one.")


if __name__ == "__main__":
    main()