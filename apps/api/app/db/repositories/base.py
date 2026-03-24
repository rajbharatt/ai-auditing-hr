from typing import TypeVar, Generic, Type, Optional
from sqlalchemy.orm import Session
from ..models import Base

ModelType = TypeVar("ModelType", bound=Base)


class BaseRepository(Generic[ModelType]):
    """
    Generic CRUD operations.
    Extend this per entity — never write raw queries in agent nodes.
    """

    def __init__(self, model: Type[ModelType], db: Session):
        self.model = model
        self.db = db

    def get(self, id: int) -> Optional[ModelType]:
        return self.db.query(self.model).filter(self.model.id == id).first()

    def get_all(self) -> list[ModelType]:
        return self.db.query(self.model).all()

    def create(self, obj_data: dict) -> ModelType:
        obj = self.model(**obj_data)
        self.db.add(obj)
        self.db.commit()
        self.db.refresh(obj)
        return obj

    def bulk_create(self, items: list[dict]) -> None:
        """Efficient batch insert — use this for employee rows."""
        self.db.bulk_insert_mappings(self.model, items)
        self.db.commit()

    def update(self, id: int, data: dict) -> Optional[ModelType]:
        obj = self.get(id)
        if obj:
            for key, val in data.items():
                setattr(obj, key, val)
            self.db.commit()
            self.db.refresh(obj)
        return obj

    def delete(self, id: int) -> bool:
        obj = self.get(id)
        if obj:
            self.db.delete(obj)
            self.db.commit()
            return True
        return False
