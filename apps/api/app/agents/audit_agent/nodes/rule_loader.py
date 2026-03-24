from ....agents.state import HRAuditState
from ....db.database import SessionLocal
from ....db.repositories.rules import AuditRulesRepository


def load_rules_node(state: HRAuditState) -> dict:
    """
    Load all active audit rules for this company from DB.
    Converts ORM objects to plain dicts for JSON serialisation in LLM prompts.
    """
    db = SessionLocal()
    try:
        repo = AuditRulesRepository(db)
        rules = repo.get_active_for_company(state["company_id"])

        rule_dicts = [
            {
                "rule_key":    r.rule_key,
                "rule_name":   r.rule_name,
                "description": r.description,
                "rule_config": r.rule_config,
            }
            for r in rules
        ]

        return {
            "audit_rules":   rule_dicts,
            "current_node":  "load_rules",
        }
    finally:
        db.close()
