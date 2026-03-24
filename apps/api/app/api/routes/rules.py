from fastapi import APIRouter, Depends, HTTPException
from ...api.dependencies import get_rules_repo
from ...db.repositories.rules import AuditRulesRepository
from ...schemas.rules import RuleResponse, RuleUpdateRequest

router = APIRouter(prefix="/api/rules", tags=["Rules"])


@router.get("/{company_id}", response_model=list[RuleResponse])
def get_rules_for_company(
    company_id: int,
    rules_repo: AuditRulesRepository = Depends(get_rules_repo),
):
    """Return all active audit rules for a company."""
    rules = rules_repo.get_active_for_company(company_id)
    return [
        RuleResponse(
            id=r.id, rule_key=r.rule_key, rule_name=r.rule_name,
            description=r.description, rule_config=r.rule_config, is_active=r.is_active,
        )
        for r in rules
    ]


@router.patch("/{rule_id}", response_model=RuleResponse)
def update_rule(
    rule_id: int,
    body: RuleUpdateRequest,
    rules_repo: AuditRulesRepository = Depends(get_rules_repo),
):
    """Update a rule — toggle active/inactive or edit name/config."""
    update_data = body.model_dump(exclude_none=True)
    if not update_data:
        raise HTTPException(status_code=400, detail="No update data provided")

    updated = rules_repo.update(rule_id, update_data)
    if not updated:
        raise HTTPException(status_code=404, detail=f"Rule {rule_id} not found")

    return RuleResponse(
        id=updated.id, rule_key=updated.rule_key, rule_name=updated.rule_name,
        description=updated.description, rule_config=updated.rule_config, is_active=updated.is_active,
    )
