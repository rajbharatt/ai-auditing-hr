"""
Run: cd backend && python -m app.db.seed
"""
from .database import SessionLocal, engine
from .models import Base, Company, AuditRule


def seed():
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()

    # Check if already seeded
    if db.query(Company).filter(Company.code == "DEMO").first():
        print("Already seeded — skipping")
        db.close()
        return

    company = Company(name="Demo Company Pvt Ltd", code="DEMO")
    db.add(company)
    db.commit()
    db.refresh(company)

    rules = [
        {
            "company_id": company.id,
            "rule_key": "attendance_match",
            "rule_name": "Attendance Matched with Attendance Register & Salary Sheet",
            "description": (
                "For each employee — check that total days, actual days and incentive days "
                "match between the salary sheet and the attendance register."
            ),
            "rule_config": {
                "type": "attendance_match",
                "salary_fields": {
                    "total_days": "total",
                    "actual_days": "actual_day_s",
                    "incentive_days": "incentive",
                },
                "attendance_fields": {
                    "total_days": "total_days",
                    "actual_days": "actual_paid_days",
                    "incentive_days": "incentive_days",
                },
                "match_key": "code",
                "tolerance": 0,
            },
        },
        {
            "company_id": company.id,
            "rule_key": "ot_match",
            "rule_name": "OT Hours & Amount Matched with OT Register & Salary Sheet",
            "description": (
                "For each employee — check that OT hours and OT amount match "
                "between the OT register and the salary sheet."
            ),
            "rule_config": {
                "type": "ot_match",
                "salary_fields": {
                    "ot_hours": "total_ot_hours",
                    "ot_amount": "ot_earn",
                },
                "ot_fields": {
                    "ot_hours": "total_ot_hours",
                    "ot_amount": "ot_amount",
                },
                "match_key": "code",
                "tolerance_pct": 1.0,
            },
        },
        {
            "company_id": company.id,
            "rule_key": "epfo_12_percent",
            "rule_name": "12% EPFO Verify with EPFO Wages in Salary Sheet",
            "description": (
                "For each employee — check that the EPFO column amount equals exactly "
                "12% of EPFO wages in the salary sheet."
            ),
            "rule_config": {
                "type": "epfo_12_percent",
                "wages_field": "epfo_wages",
                "epfo_field": "epfo",
                "expected_pct": 12.0,
                "tolerance_pct": 0.5,
            },
        },
    ]

    for rule_data in rules:
        db.add(AuditRule(**rule_data))
    db.commit()

    print(f"Seeded: company.id={company.id}, {len(rules)} rules created")
    db.close()


if __name__ == "__main__":
    seed()
