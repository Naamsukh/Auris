from pydantic import BaseModel


class PersonalityOut(BaseModel):
    key: str
    name: str
    provider: str
    voice_id: str


class AdminStatsOut(BaseModel):
    total_calls: int
    total_bookings: int
    total_faqs: int
    total_personalities: int
    orchestrator_online: bool
