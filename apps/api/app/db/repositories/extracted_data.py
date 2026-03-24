from sqlalchemy.orm import Session
from .base import BaseRepository
from ..models import PFChallan, SalarySheet, PaymentReceipt


class PFChallanRepository(BaseRepository[PFChallan]):
    def __init__(self, db: Session):
        super().__init__(PFChallan, db)

    def get_by_upload(self, upload_id: int) -> list[PFChallan]:
        return (
            self.db.query(PFChallan)
            .filter(PFChallan.upload_id == upload_id)
            .all()
        )


class SalarySheetRepository(BaseRepository[SalarySheet]):
    def __init__(self, db: Session):
        super().__init__(SalarySheet, db)

    def get_by_upload(self, upload_id: int) -> list[SalarySheet]:
        return (
            self.db.query(SalarySheet)
            .filter(SalarySheet.upload_id == upload_id)
            .all()
        )


class PaymentReceiptRepository(BaseRepository[PaymentReceipt]):
    def __init__(self, db: Session):
        super().__init__(PaymentReceipt, db)

    def get_by_upload(self, upload_id: int) -> list[PaymentReceipt]:
        return (
            self.db.query(PaymentReceipt)
            .filter(PaymentReceipt.upload_id == upload_id)
            .all()
        )
