from fastapi import Header, HTTPException
from httpx import RequestError
from supabase_auth.errors import AuthApiError, AuthError

from supabase_client import supabase


def get_current_user_id(authorization: str | None = Header(default=None)) -> str:
    unauthorized = HTTPException(
        status_code=401, detail="Invalid or missing bearer token",
        headers={"WWW-Authenticate": "Bearer"},
    )
    parts = (authorization or "").split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise unauthorized

    try:
        response = supabase.auth.get_user(parts[1])
    except AuthApiError as exc:
        if exc.status in (400, 401, 403) or exc.code in ("user_not_found", "session_not_found"):
            raise unauthorized from None
        raise HTTPException(503, "Authentication service unavailable") from None
    except (AuthError, RequestError):
        raise HTTPException(503, "Authentication service unavailable") from None

    user_id = response.user.id if response and response.user else None
    if not isinstance(user_id, str) or not user_id.strip():
        raise unauthorized
    return user_id
