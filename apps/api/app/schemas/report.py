from pydantic import BaseModel
from typing import Any
from datetime import datetime


class ReportStats(BaseModel):
    total: int
    pass_: int
    fail: int
    warn: int

    class Config:
        populate_by_name = True


class ReportResponse(BaseModel):
    session_id: str
    stats: ReportStats
    summary: str
    results: list[Any]
    generated_at: datetime
