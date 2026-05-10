from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class FAQBase(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    answer: str = Field(min_length=1)


class FAQCreate(FAQBase):
    pass


class FAQUpdate(FAQBase):
    pass


class FAQOut(FAQBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    moss_doc_id: str | None
    created_at: datetime
    updated_at: datetime
