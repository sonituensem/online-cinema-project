from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field


class CatalogQuery(BaseModel):
    page: int = Field(1, ge=1, le=1_000_000, description="Page number, starting at 1")
    page_size: int = Field(20, ge=1, le=100, description="Number of movies per page")
    year: int | None = Field(None, ge=1, le=9999, description="Exact release year")
    imdb_min: float | None = Field(None, ge=0, le=10, description="Minimum IMDb rating, inclusive")
    q: str | None = Field(
        None, min_length=1, max_length=100, pattern=r"\S",
        description="Part of a title, description, actor name, or director name",
    )
    sort: Literal["id", "price", "year", "imdb", "popularity"] = Field(
        "id", description="Sort field. Popularity uses the IMDb vote count.",
    )
    order: Literal["asc", "desc"] = Field("asc", description="Sort direction")


class MovieSummary(BaseModel):
    id: int
    uuid: str
    name: str
    year: int
    imdb: float
    price: Decimal = Field(description="Price with two decimal places")


class MovieDetail(MovieSummary):
    available: bool
    time: int
    votes: int
    meta_score: float | None
    gross: float | None
    description: str
    certification: str
    genres: list[str]
    stars: list[str]
    directors: list[str]


class MoviePage(BaseModel):
    items: list[MovieSummary]
    total: int
    page: int
    page_size: int


class GenreSummary(BaseModel):
    id: int
    name: str
    movie_count: int


class ErrorResponse(BaseModel):
    detail: str
