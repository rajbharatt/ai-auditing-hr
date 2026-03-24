from pydantic import BaseModel
from typing import Any, Optional


class RuleResponse(BaseModel):
    id: int
    rule_key: str
    rule_name: str
    description: Optional[str]
    rule_config: Any
    is_active: bool

    class Config:
        from_attributes = True


class RuleUpdateRequest(BaseModel):
    is_active: Optional[bool] = None
    rule_name: Optional[str] = None
    description: Optional[str] = None
    rule_config: Optional[Any] = None
