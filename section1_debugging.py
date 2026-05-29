"""
Section 1 - Production Incident Debugging
==========================================

Original code:

    def calculate_bonus(salary, percentage):
        return salary / percentage

    employees = [
        {"id":1001,"salary":50000,"bonus_pct":10},
        {"id":1002,"salary":None,"bonus_pct":5},
        {"id":1003,"salary":70000,"bonus_pct":0}
    ]

Went through this carefully. Found 6 issues - ranked below by how badly
each one would hurt in production.
"""

import logging
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
)
logger = logging.getLogger("payroll.bonus")


# =====================================================================
# BUG ANALYSIS
# =====================================================================

# BUG 1 - Wrong arithmetic [CRITICAL]
# ---
# salary / percentage divides instead of multiplying. With 10% this
# "feels" right because 50000/10 = 5000 which looks like a bonus -
# but that's a coincidence. 50000 / 15 = 3333, not 7500. Every single
# calculated bonus is wrong. This is the kind of bug that gets missed
# in code review because the numbers look plausible until someone
# checks against payslips.
# Fix: salary * (percentage / 100)


# BUG 2 - salary=None crashes the whole batch [CRITICAL]
# ---
# Employee 1002 has salary=None. Python raises TypeError the moment
# you try arithmetic on None, which kills the entire loop - not just
# employee 1002, everyone after them doesn't get processed either.
# Payroll runs and nothing goes out. Need to guard before any math.


# BUG 3 - ZeroDivisionError on bonus_pct=0 [HIGH]
# ---
# Employee 1003 has 0% bonus. With the original division formula,
# that's 70000 / 0 which explodes. 0% bonus is a totally valid
# business case ("no bonus this cycle") and should just return 0.00
# cleanly, not crash.


# BUG 4 - Float precision on money [MEDIUM]
# ---
# Financial values need Decimal, not float. Things like
# 70000 * 0.125 come out as 8750.000000000002 in floating point.
# That breaks reconciliation. Switched to decimal.Decimal with
# ROUND_HALF_UP specifically because float is not acceptable in
# payroll - I've seen this cause reconciliation headaches before.


# BUG 5 - No type validation [MEDIUM]
# ---
# Nothing checks that salary/percentage are actually numbers. A string
# salary raises the same TypeError as the None case, which makes logs
# useless because you can't tell whether it was None or "fifty_thousand"
# just from the exception type.


# BUG 6 - Zero logging [LOW]
# ---
# No audit trail at all. When this fails in production there's no
# record of which employee IDs ran, what values came in, or where it
# broke. Added structured logging throughout.


# =====================================================================
# CORRECTED CODE
# =====================================================================

def calculate_bonus(
    salary: Optional[float],
    percentage: Optional[float],
    employee_id: Optional[int] = None,
) -> Optional[Decimal]:
    """
    Calculate employee bonus amount.

    Args:
        salary      : Annual gross salary. Must be a positive number.
        percentage  : Bonus percentage (0-100). Zero is valid.
        employee_id : Used in log messages only, not in any calculation.

    Returns:
        Bonus rounded to 2 decimal places, or None if input is invalid.
        Does NOT raise - bad records are logged and skipped so one bad
        row never takes down the whole batch.
    """
    ctx = f"employee_id={employee_id}" if employee_id else "unknown employee"

    # salary guards
    if salary is None:
        logger.error("Missing salary for %s - skipping.", ctx)
        return None

    if not isinstance(salary, (int, float)):
        logger.error("Non-numeric salary '%s' (%s) for %s - skipping.",
                     salary, type(salary).__name__, ctx)
        return None

    if salary <= 0:
        logger.error("Non-positive salary %.2f for %s - skipping.", salary, ctx)
        return None

    # percentage guards
    if percentage is None:
        logger.error("Missing bonus_pct for %s - skipping.", ctx)
        return None

    if not isinstance(percentage, (int, float)):
        logger.error("Non-numeric percentage '%s' for %s - skipping.",
                     percentage, ctx)
        return None

    if percentage < 0 or percentage > 100:
        logger.error("Percentage %.2f out of range [0, 100] for %s - skipping.",
                     percentage, ctx)
        return None

    # 0% is a valid case - employee just gets no bonus this cycle
    if percentage == 0:
        logger.info("Zero bonus percentage for %s - returning 0.00.", ctx)
        return Decimal("0.00")

    # actual calculation - using Decimal to avoid float rounding on money
    bonus = Decimal(str(salary)) * (Decimal(str(percentage)) / Decimal("100"))
    bonus_rounded = bonus.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    logger.info("Bonus calculated for %s: salary=%.2f, pct=%.2f%%, bonus=%s",
                ctx, salary, percentage, bonus_rounded)
    return bonus_rounded


def process_payroll(employees: list[dict]) -> list[dict]:
    """
    Process a list of employee records and attach calculated bonus amounts.
    Each result dict has: id, salary, bonus_pct, bonus_amount, status
    """
    results = []
    for emp in employees:
        emp_id = emp.get("id")
        salary = emp.get("salary")
        pct = emp.get("bonus_pct")

        bonus = calculate_bonus(salary, pct, employee_id=emp_id)
        results.append({
            "id": emp_id,
            "salary": salary,
            "bonus_pct": pct,
            "bonus_amount": bonus,
            "status": "processed" if bonus is not None else "failed",
        })
    return results


# Preventing recurrence:
# - Add a Pydantic model at ingestion so bad records get rejected
#   before they reach calculate_bonus at all
# - Unit tests covering: None salary, zero pct, string inputs, negative values
#   (TODO: didn't have time to add these inline but would be first PR after this)
# - CI coverage gate on the payroll module specifically
# - Alert on any "failed" status before payroll is finalised, not after


if __name__ == "__main__":
    employees = [
        {"id": 1001, "salary": 50000, "bonus_pct": 10},   # valid
        {"id": 1002, "salary": None,  "bonus_pct": 5},    # null salary -> should skip
        {"id": 1003, "salary": 70000, "bonus_pct": 0},    # zero pct -> should return 0
    ]

    print("\n=== Payroll Bonus Processing ===\n")
    results = process_payroll(employees)
    for r in results:
        bonus_display = str(r["bonus_amount"]) if r["bonus_amount"] is not None else "N/A"
        print(f"  ID {r['id']:4d} | salary={r['salary']} "
              f"| pct={r['bonus_pct']}% | bonus={bonus_display} | [{r['status']}]")
