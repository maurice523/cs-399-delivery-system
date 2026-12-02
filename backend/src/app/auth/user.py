from dataclasses import dataclass
from typing import Literal

Role = Literal["manager", "dispatcher", "customer_service", "driver"]


@dataclass(frozen=True)
class User:
    """Who is making the request. Roles and ids always come from our database."""

    role: Role
    id: int
    name: str
    email: str
