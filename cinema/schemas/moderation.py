from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

ResourceID = Annotated[int, Field(ge=1, le=9223372036854775807)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class NamedInput(BaseModel):
    name: Name


class NamedDetails(NamedInput):
    model_config = ConfigDict(from_attributes=True)
    id: int


class MovieInput(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=250)]
    year: int = Field(ge=1, le=9999)
    time: int = Field(gt=0, le=1440)
    imdb: float = Field(ge=0, le=10)
    votes: int = Field(0, ge=0, le=2147483647)
    meta_score: float | None = Field(None, ge=0, le=100)
    gross: float | None = Field(None, ge=0, allow_inf_nan=False)
    description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20000)]
    available: bool = True
    price: Decimal = Field(ge=0, max_digits=10, decimal_places=2)
    certification_id: ResourceID
    genre_ids: list[ResourceID] = Field(default_factory=list, max_length=100)
    star_ids: list[ResourceID] = Field(default_factory=list, max_length=100)
    director_ids: list[ResourceID] = Field(default_factory=list, max_length=100)
