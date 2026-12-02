from datetime import UTC, date, datetime
from typing import Annotated

from pydantic import BaseModel, StringConstraints, field_validator

from cinema.models.profiles import Gender

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Bio = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]


class ProfileInput(BaseModel):
    first_name: Name | None = None
    last_name: Name | None = None
    gender: Gender | None = None
    date_of_birth: date | None = None
    info: Bio | None = None

    @field_validator("date_of_birth")
    @classmethod
    def validate_birth_date(cls, value: date | None) -> date | None:
        if value and value > datetime.now(UTC).date():
            raise ValueError("Date of birth cannot be in the future")
        return value


class ProfileDetails(ProfileInput):
    avatar_url: str | None = None
