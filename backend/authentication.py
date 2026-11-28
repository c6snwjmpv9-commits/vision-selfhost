import os, secrets
from functools import lru_cache
from urllib.parse import urlsplit
import jwt


@lru_cache(maxsize=2)
def keys(uri):
    if urlsplit(uri).scheme != "https":
        raise ValueError("HTTPS für OIDC erforderlich")
    return jwt.PyJWKClient(uri, timeout=5)


def is_owner(token):
    mode = os.getenv("APP_AUTH_MODE", "bearer")
    if mode == "password":
        from .passwords import valid_session

        return valid_session(token)
    if mode == "bearer":
        expected = os.getenv("APP_AUTH_TOKEN", "")
        return len(expected) >= 32 and secrets.compare_digest(
            expected.encode(), token.encode()
        )
    if mode != "oidc":
        return False
    try:
        subject = os.environ["AUTH_SUBJECT"]
        issuer = os.environ["AUTH_ISSUER"]
        audience = os.environ["AUTH_AUDIENCE"]
        if not subject or not audience or not issuer.startswith("https://"):
            return False
        public_key = (
            keys(os.environ["AUTH_JWKS_URL"]).get_signing_key_from_jwt(token).key
        )
        claims = jwt.decode(
            token,
            public_key,
            algorithms=["RS256"],
            audience=audience,
            issuer=issuer,
            options={"require": ["exp", "sub", "iss", "aud"]},
        )
        return claims["sub"] == subject
    except (jwt.PyJWTError, KeyError, ValueError):
        return False
