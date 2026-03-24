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
            "rule_key": "pf_12_percent",
            "rule_name": "Employee PF must equal 12% of basic salary",
            "description": "As per EPF Act — employee contribution = 12% of basic + DA",
            "rule_config": {
                "type": "percentage_check",
                "numerator_field": "employee_pf",
                "denominator_field": "basic_salary",
                "expected_pct": 12.0,
                "tolerance_pct": 0.5,
            },
        },
        {
            "company_id": company.id,
            "rule_key": "emp_in_pf_challan",
            "rule_name": "All salary-sheet employees must appear in PF challan",
            "description": "Cross-doc: every emp_id in salary sheet must exist in PF challan",
            "rule_config": {
                "type": "cross_doc_presence",
                "source": "salary_sheet",
                "target": "pf_challan",
                "match_field": "emp_id",
            },
        },
        {
            "company_id": company.id,
            "rule_key": "payment_within_15_days",
            "rule_name": "Challan payment within 15 days of month end",
            "description": "EPFO rule: payment must be made by 15th of the following month",
            "rule_config": {
                "type": "date_check",
                "payment_date_field": "payment_date",
                "salary_month_field": "month_year",
                "max_days_after_month_end": 15,
            },
        },
        {
            "company_id": company.id,
            "rule_key": "gross_vs_net_check",
            "rule_name": "Net salary must be at least 50% of gross",
            "description": "Sanity check — excessive deductions flag for review",
            "rule_config": {
                "type": "ratio_check",
                "numerator_field": "net_salary",
                "denominator_field": "gross_salary",
                "min_ratio": 0.5,
            },
        },
        {
            "company_id": company.id,
            "rule_key": "pf_total_match",
            "rule_name": "PF challan total matches salary sheet PF deductions sum",
            "description": "Cross-doc: sum of employee_pf in challan == sum of deductions in salary sheet",
            "rule_config": {
                "type": "cross_doc_sum_match",
                "source_doc": "pf_challan",
                "source_field": "employee_pf",
                "target_doc": "salary_sheet",
                "target_field": "deductions",
                "tolerance_pct": 1.0,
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
