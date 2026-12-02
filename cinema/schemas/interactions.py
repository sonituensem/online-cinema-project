from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


class ReactionInput(BaseModel):
    reaction: Literal["like", "dislike"]


class RatingInput(BaseModel):
    score: int = Field(ge=1, le=10)


class Engagement(BaseModel):
    likes: int
    dislikes: int
    rating_count: int
    average_rating: float | None


class CommentInput(BaseModel):
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    parent_id: int | None = Field(None, ge=1, le=9223372036854775807)


class CommentDetails(CommentInput):
    model_config = ConfigDict(from_attributes=True)
    id: int
    user_id: int
    movie_id: int
    created_at: datetime
    likes: int = 0


class NotificationDetails(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    actor_id: int
    comment_id: int
    movie_id: int
    kind: str
    created_at: datetime
    read_at: datetime | None
