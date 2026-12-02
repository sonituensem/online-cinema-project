from datetime import datetime
from decimal import Decimal
from typing import Annotated

from fastapi import Query
from pydantic import BaseModel, Field

from cinema.models.commerce import OrderStatus
from cinema.schemas.moderation import ResourceID


class CartInput(BaseModel):
    movie_id: ResourceID


class CartMovie(BaseModel):
    movie_id: int
    name: str
    price: Decimal
    year: int
    genres: list[str]
    available: bool


class CartDetails(BaseModel):
    items: list[CartMovie]
    total: Decimal


class OrderLine(BaseModel):
    movie_id: int | None
    name: str
    price: Decimal


class OrderDetails(BaseModel):
    id: int
    user_id: int
    created_at: datetime
    status: OrderStatus
    total: Decimal
    items: list[OrderLine]
    excluded_movies: list[int] = Field(default_factory=list)


class AdminFilters(BaseModel):
    user_id: ResourceID | None = None
    created_from: datetime | None = None
    created_to: datetime | None = None
    limit: int = Field(20, ge=1, le=100)
    offset: int = Field(0, ge=0, le=1_000_000)


class AdminOrderFilters(AdminFilters):
    status: OrderStatus | None = None


OrderFilters = Annotated[AdminOrderFilters, Query()]
