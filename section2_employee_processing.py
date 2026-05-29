"""
Section 2 - Employee Data Processing
======================================
process_employee_data(records) - validates records, splits them,
generates stats, produces detailed error info.
"""

import re
import logging
import statistics
from dataclasses import dataclass, field
from typing import Any

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
)
logger = logging.getLogger("employee.processing")


# ---------------------------------------------------------------------------
# VALIDATION HELPERS
# ---------------------------------------------------------------------------

# Basic email regex - covers most real formats without being ridiculous
EMAIL_REGEX = re.compile(
    r"^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$"
)


def validate_employee_id(value: Any) -> list[str]:
    errors = []
    if value is None or str(value).strip() == "":
        errors.append("employee_id is missing or empty")
    elif not isinstance(value, (int, str)):
        errors.append(f"employee_id must be int or string, got {type(value).__name__}")
    elif isinstance(value, str) and not value.strip().isalnum():
        errors.append(f"employee_id '{value}' contains invalid characters")
    return errors


def validate_email(value: Any) -> list[str]:
    errors = []
    if value is None or str(value).strip() == "":
        errors.append("email is missing or empty")
    elif not isinstance(value, str):
        errors.append(f"email must be a string, got {type(value).__name__}")
    elif not EMAIL_REGEX.match(value.strip()):
        errors.append(f"email '{value}' has invalid format")
    return errors


def validate_salary(value: Any) -> list[str]:
    errors = []
    if value is None:
        errors.append("salary is missing (None)")
        return errors

    # Important: bool check has to come before the int check.
    # isinstance(True, int) returns True in Python, which is a fun footgun -
    # without this guard, salary=True would silently pass as salary=1.
    if isinstance(value, bool):
        errors.append("salary must be numeric, got bool")
        return errors

    if not isinstance(value, (int, float)):
        try:
            float(value)  # lenient - accept "50000" as a string
        except (ValueError, TypeError):
            errors.append(f"salary '{value}' is not numeric")
            return errors

    numeric = float(value)
    if numeric <= 0:
        errors.append(f"salary {numeric} must be greater than 0")
    return errors


# ---------------------------------------------------------------------------
# DATA STRUCTURES
# ---------------------------------------------------------------------------

@dataclass
class ValidationResult:
    employee_id: Any
    raw_record: dict
    errors: list[str] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        return len(self.errors) == 0


@dataclass
class ProcessingReport:
    valid_records: list[dict] = field(default_factory=list)
    invalid_records: list[dict] = field(default_factory=list)
    validation_errors: list[dict] = field(default_factory=list)
    summary_stats: dict = field(default_factory=dict)


# ---------------------------------------------------------------------------
# MAIN FUNCTION
# ---------------------------------------------------------------------------

def process_employee_data(records: list[dict]) -> ProcessingReport:
    """
    Validate employee records, split into valid/invalid, compute stats.

    Validates: employee_id (alphanumeric), email format, salary (numeric > 0).
    # TODO: add department validation once we have the canonical dept list
    """
    if not isinstance(records, list):
        raise TypeError(f"records must be a list, got {type(records).__name__}")

    report = ProcessingReport()
    valid_salaries: list[float] = []
    departments: dict[str, int] = {}

    for idx, record in enumerate(records):
        if not isinstance(record, dict):
            logger.warning("Record at index %d is not a dict - skipping.", idx)
            report.invalid_records.append({"_index": idx, "_raw": record})
            report.validation_errors.append({
                "index": idx,
                "employee_id": None,
                "errors": ["Record is not a dictionary"],
            })
            continue

        emp_id = record.get("employee_id") or record.get("id")

        errors: list[str] = []
        errors.extend(validate_employee_id(emp_id))
        errors.extend(validate_email(record.get("email")))
        errors.extend(validate_salary(record.get("salary")))

        result = ValidationResult(
            employee_id=emp_id,
            raw_record=record,
            errors=errors,
        )

        if result.is_valid:
            logger.info("Valid record: employee_id=%s", emp_id)
            report.valid_records.append(record)
            valid_salaries.append(float(record["salary"]))

            dept = record.get("department", "Unknown")
            departments[dept] = departments.get(dept, 0) + 1
        else:
            logger.warning(
                "Invalid record employee_id=%s - %d error(s): %s",
                emp_id, len(errors), "; ".join(errors),
            )
            report.invalid_records.append(record)
            report.validation_errors.append({
                "employee_id": emp_id,
                "errors": errors,
                "raw_record": record,
            })

    total = len(records)
    valid_count = len(report.valid_records)
    invalid_count = len(report.invalid_records)

    report.summary_stats = {
        "total_records": total,
        "valid_count": valid_count,
        "invalid_count": invalid_count,
        "validation_pass_rate": f"{(valid_count / total * 100):.1f}%" if total else "N/A",
        "salary_stats": _salary_stats(valid_salaries),
        "departments": departments,
    }

    logger.info("Processing complete - total=%d, valid=%d, invalid=%d",
                total, valid_count, invalid_count)
    return report


def _salary_stats(salaries: list[float]) -> dict:
    if not salaries:
        return {"count": 0, "note": "No valid salary records"}
    return {
        "count": len(salaries),
        "min": min(salaries),
        "max": max(salaries),
        "mean": round(statistics.mean(salaries), 2),
        "median": round(statistics.median(salaries), 2),
        "stdev": round(statistics.stdev(salaries), 2) if len(salaries) > 1 else 0.0,
        "total_payroll": round(sum(salaries), 2),
    }


# ---------------------------------------------------------------------------
# TEST DATA & DEMO
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    test_records = [
        # valid
        {"employee_id": "E001", "email": "alice@company.com", "salary": 60000, "department": "Engineering"},
        {"employee_id": "E002", "email": "bob@company.com",   "salary": 75000, "department": "Engineering"},
        {"employee_id": "E003", "email": "carol@hr.org",      "salary": 55000, "department": "HR"},

        # missing employee_id
        {"employee_id": None,   "email": "ghost@company.com", "salary": 50000},

        # invalid email
        {"employee_id": "E004", "email": "not-an-email",      "salary": 45000},

        # salary is None
        {"employee_id": "E005", "email": "dave@company.com",  "salary": None},

        # negative salary
        {"employee_id": "E006", "email": "eve@company.com",   "salary": -1000},

        # zero salary
        {"employee_id": "E007", "email": "frank@company.com", "salary": 0},

        # multiple errors at once
        {"employee_id": "",     "email": "bad@@email",        "salary": "abc"},

        # bool salary - Python footgun (True is subclass of int, would normally pass)
        {"employee_id": "E008", "email": "grace@company.com", "salary": True},

        # numeric string salary - accepted leniently
        {"employee_id": "E009", "email": "heidi@company.com", "salary": "90000"},

        # not a dict at all
        "totally wrong",
    ]

    report = process_employee_data(test_records)

    print("\n=== PROCESSING REPORT ===\n")
    print("SUMMARY STATISTICS:")
    for k, v in report.summary_stats.items():
        print(f"  {k}: {v}")

    print(f"\nVALID RECORDS ({len(report.valid_records)}):")
    for r in report.valid_records:
        print(f"  {r}")

    print(f"\nINVALID RECORDS ({len(report.invalid_records)}):")
    for err in report.validation_errors:
        print(f"  ID={err.get('employee_id')} -> {err.get('errors')}")
