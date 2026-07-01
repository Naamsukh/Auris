from pydantic import BaseModel


class HealthOut(BaseModel):
    status: str
    app_env: str
    db_ok: bool
    retrieval_ok: bool
