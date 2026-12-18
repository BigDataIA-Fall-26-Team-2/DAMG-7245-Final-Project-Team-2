"""Verify Clerk sessions for the hosted evidence API."""
import os
from functools import lru_cache
from urllib.parse import urlsplit

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

bearer = HTTPBearer(auto_error=False)


@lru_cache
def signing_keys(issuer):
    return jwt.PyJWKClient(f"{issuer}/.well-known/jwks.json", timeout=5)


def require_session(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    issuer = os.getenv("CLERK_ISSUER", "").strip().rstrip("/")
    origins = {origin.strip() for origin in os.getenv("CLERK_AUTHORIZED_PARTIES", "").split(",") if origin.strip()}
    mode = os.getenv("RTL_AUTH_MODE", "clerk")
    if mode == "local" and not issuer and not origins:
        return None
    parsed = urlsplit(issuer)
    if mode not in {"local", "clerk"} or parsed.scheme != "https" or not parsed.netloc or parsed.path or parsed.query or parsed.fragment or parsed.username or not origins:
        raise HTTPException(503, "Clerk authentication is not configured")
    if credentials is None:
        raise HTTPException(401, "Sign in required", headers={"WWW-Authenticate": "Bearer"})
    token = credentials.credentials
    try:
        key = signing_keys(issuer).get_signing_key_from_jwt(token)
        claims = jwt.decode(token, key.key, algorithms=["RS256"], issuer=issuer,
                            options={"require": ["exp", "iat", "nbf", "iss", "sub", "sid", "azp"],
                                     "verify_aud": False}, leeway=5)
    except jwt.exceptions.PyJWKClientConnectionError as exc:
        raise HTTPException(503, "Unable to verify the Clerk session") from exc
    except jwt.PyJWTError as exc:
        raise HTTPException(401, "Invalid Clerk session", headers={"WWW-Authenticate": "Bearer"}) from exc
    if claims["azp"] not in origins or claims.get("sts") not in (None, "active"):
        raise HTTPException(401, "Invalid Clerk session", headers={"WWW-Authenticate": "Bearer"})
    role = claims.get("rtl_role")
    if role is None or role == "":
        role = "viewer"
    if role not in ("analyst", "reviewer", "viewer"):
        raise HTTPException(403, "This account has not been granted workspace access")
    return {"role": role, "user_id": claims["sub"]}
