from pydantic import BaseModel


class Page[T](BaseModel):
    """Generic paginated list envelope shared by /faqs, /calls, /bookings."""

    items: list[T]
    total: int
    page: int
    page_size: int
