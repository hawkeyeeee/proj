import os
from dataclasses import dataclass
from typing import List
import jwt
from jwt import PyJWKClient
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

KEYCLOAK_JWKS_URL = os.getenv("KEYCLOAK_JWKS_URL")
KEYCLOAK_AUDIENCE = os.getenv("KEYCLOAK_AUDIENCE", "account")

security = HTTPBearer()
jwks_client = PyJWKClient(KEYCLOAK_JWKS_URL) if KEYCLOAK_JWKS_URL else None


@dataclass
class CurrentUser:
    user_id: str
    email: str
    platform_roles: List[str]


def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)) -> CurrentUser:
    token = credentials.credentials
    try:
        signing_key = jwks_client.get_signing_key_from_jwt(token)
        payload = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            options={"verify_aud": False}
        )
        realm_roles = payload.get("realm_access", {}).get("roles", [])
        return CurrentUser(
            user_id=payload.get("sub") or payload.get("preferred_username") or "dev-admin",
            email=payload.get("email", ""),
            platform_roles=realm_roles,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Ошибка токена: {type(exc).__name__}: {exc}",
        )