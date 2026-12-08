"""HTTP schemas for the auth routes. Request and response models are deliberately separate."""

from typing import Final

from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr

MAX_PASSWORD_LENGTH: Final = 1024


class LoginRequest(BaseModel):
    """Login body. The password is a ``SecretStr`` so it never appears in reprs or logs."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: SecretStr = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH)


class AuthState(BaseModel):
    """The signed-in user and the CSRF token to send as ``X-CSRF-Token`` on unsafe requests."""

    email: str
    csrf_token: str


class CsrfTokenResponse(BaseModel):
    csrf_token: str
