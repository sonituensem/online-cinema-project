from pydantic import BaseModel, EmailStr, SecretStr

from cinema.models.accounts import Role


class EmailRequest(BaseModel):
    email: EmailStr


class Credentials(EmailRequest):
    password: SecretStr


class TokenRequest(BaseModel):
    token: SecretStr


class ResetPassword(TokenRequest):
    new_password: SecretStr


class ChangePassword(BaseModel):
    old_password: SecretStr
    new_password: SecretStr


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class AccessToken(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserDetails(BaseModel):
    id: int
    email: EmailStr
    active: bool
    role: Role


class ChangeRole(BaseModel):
    role: Role
