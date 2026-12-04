"""Bearer authentication and single-use owner bootstrap."""

from prettynb_web.native_requests import ResponseMetadata
from expose_api import HTTPException
from prettynb_web.native_requests import ApplicationRequest as Request

import secrets
from datetime import UTC, datetime, timedelta
from os import getenv

import jwt
from passlib.hash import bcrypt
from dataclasses import dataclass
from typing import Annotated

from enforce_type import Length
from backpack_store import ConstraintError
from .database import current_database


JWT_SECRET = getenv("JWT_SECRET", "")
JWT_ALGO = getenv("JWT_ALGO", "HS256")
TOKEN_LIFETIME = timedelta(days=30)
BOOTSTRAP_HEADER = "X-PRETTYNB-Bootstrap-Token"
MIN_SECRET_BYTES = 32
MIN_PASSWORD_CHARACTERS = 12
MAX_PASSWORD_BYTES = 72


def validate_jwt_settings(secret: str, algorithm: str) -> None:
    """Reject weak or unexpectedly configured signing settings at startup."""
    if algorithm != "HS256":
        raise RuntimeError("JWT_ALGO must be HS256")
    if len(secret.encode("utf-8")) < MIN_SECRET_BYTES:
        raise RuntimeError("JWT_SECRET must contain at least 32 bytes")


validate_jwt_settings(JWT_SECRET, JWT_ALGO)


@dataclass(frozen=True, slots=True)
class User:
    id: int
    username: str
    password_hash: str
    tok_uuid: str

    def verify_password(self, password: str) -> bool:
        return bcrypt.verify(password, self.password_hash)


async def find_user(user_id: int) -> User | None:
    rows = await current_database().fetch_all(
        'SELECT id, username, password_hash, tok_uuid FROM "user" WHERE id=?', [user_id],
    )
    return User(**rows[0]) if rows else None


@dataclass(frozen=True, slots=True)
class PasswordInput:
    password_hash: Annotated[str, Length(min=MIN_PASSWORD_CHARACTERS, max=128)]

    def __post_init__(self):
        if not _password_supported(self.password_hash):
            raise ValueError("Password may contain at most 72 UTF-8 bytes")


@dataclass(frozen=True, slots=True)
class UserInput(PasswordInput):
    username: Annotated[str, Length(min=1, max=50)]

    def __post_init__(self):
        PasswordInput.__post_init__(self)
        username = self.username.strip()
        if not username:
            raise ValueError("Username cannot be blank")
        object.__setattr__(self, "username", username)


def public_user(user):
    return {"id": user.id, "username": user.username}


async def get_optional_user(
    token: str | None = None,
):
    """Authenticate a supplied token while allowing a genuinely absent token."""
    if token is None:
        return None
    return await get_current_user(token)


async def _has_ever_created_user() -> bool:
    """Keep anonymous bootstrap closed after the first user is deleted."""
    rows = await current_database().fetch_all(
        "SELECT EXISTS(SELECT 1 FROM user) OR "
        "EXISTS(SELECT 1 FROM sqlite_sequence WHERE name='user') AS claimed",
    )
    return bool(rows[0]["claimed"])


def _require_bootstrap_token(request: Request) -> None:
    expected = getenv("PRETTYNB_BOOTSTRAP_TOKEN", "")
    supplied = request.headers.get(BOOTSTRAP_HEADER, "")
    configured_safely = len(expected.encode("utf-8")) >= MIN_SECRET_BYTES
    if (
        not configured_safely
        or not supplied
        or not secrets.compare_digest(supplied, expected)
    ):
        raise HTTPException(
            status=403,
            detail="A valid bootstrap token is required.",
        )


async def _save_user(user: UserInput, *, role='reader'):
    password_hash = bcrypt.hash(user.password_hash)
    token_id = secrets.token_urlsafe(32)
    async with current_database().transaction() as connection:
        try:
            rows = await connection.fetch_all(
                'INSERT INTO "user" (username, password_hash, tok_uuid) VALUES (?, ?, ?) RETURNING id',
                [user.username, password_hash, token_id],
            )
        except ConstraintError as error:
            if str(error) == "SQLITE_CONSTRAINT_UNIQUE":
                raise ConstraintError("UNIQUE constraint failed: user.username") from None
            raise
        user_id = rows[0]["id"]
        await connection.execute('INSERT INTO prettynb_roles VALUES (?,?)', [user_id, role])
        if role == 'owner':
            await connection.execute("UPDATE prettynb_notebooks SET owner_id=? WHERE slot='default' AND owner_id IS NULL", [user_id])
    return {"id": user_id, "username": user.username}


async def create_user(
    user: UserInput,
    request: Request,
    curr_user,
):
    """Allow one secret-authorized owner claim, then owner-created accounts."""
    if curr_user is None:
        async with request.app.state.bootstrap_lock:
            if await _has_ever_created_user():
                raise HTTPException(
                    status=401,
                    detail="Cannot access.",
                )
            _require_bootstrap_token(request)
            return await _save_user(user, role='owner')

    if curr_user.role != 'owner' or 'admin' not in curr_user.scopes:
        raise HTTPException(
            status=401,
            detail="Not allowed.",
        )

    return await _save_user(user)


def _password_supported(password: str) -> bool:
    byte_length = len(password.encode("utf-8"))
    return (
        MIN_PASSWORD_CHARACTERS <= len(password) and byte_length <= MAX_PASSWORD_BYTES
    )


async def authenticate_user(username: str, password: str):
    if not _password_supported(password):
        return False
    rows = await current_database().fetch_all(
        'SELECT id, username, password_hash, tok_uuid FROM "user" WHERE username=?', [username.strip()],
    )
    if not rows:
        return False
    user = User(**rows[0])
    if not user.verify_password(password=password):
        return False
    return user


async def _generate_token(user: User) -> str:
    now = datetime.now(UTC)
    token_id = secrets.token_urlsafe(32)
    await current_database().execute('UPDATE "user" SET tok_uuid=? WHERE id=?', [token_id, user.id])

    payload = {
        "sub": str(user.id),
        "username": user.username,
        "tok_uuid": token_id,
        "iat": now,
        "exp": now + TOKEN_LIFETIME,
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGO)


async def generate_token(
    response: ResponseMetadata,
    form_data,
):
    user = await authenticate_user(
        username=form_data.username,
        password=form_data.password,
    )
    if not user:
        raise HTTPException(
            status=401,
            detail="Invalid username or password",
        )

    token = await _generate_token(user)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    return {"access_token": token, "token_type": "bearer"}


def unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status=401,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_current_user(token: str):
    from .permissions import authenticate_credential, principal_for
    if token.startswith('prettynb_'):
        return await authenticate_credential(token)
    try:
        payload = jwt.decode(
            token,
            JWT_SECRET,
            algorithms=[JWT_ALGO],
            options={"require": ["sub", "tok_uuid", "iat", "exp"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise unauthorized("Token expired") from exc
    except jwt.InvalidTokenError as exc:
        raise unauthorized("Could not validate credentials") from exc

    try:
        user_id = int(payload["sub"])
        token_id = payload["tok_uuid"]
    except (KeyError, TypeError, ValueError) as exc:
        raise unauthorized("Could not validate credentials") from exc

    user = await find_user(user_id)
    if user is None or not isinstance(token_id, str):
        raise unauthorized("Could not validate credentials")
    if not secrets.compare_digest(token_id, user.tok_uuid):
        raise unauthorized("Token revoked or superseded")

    return await principal_for(user)


async def get_user(user):
    return {"id": user.id, "username": user.username}


async def reset_password(
    password: PasswordInput,
    user,
):
    from .permissions import authorize
    account = await find_user(user.id)
    if account is None:
        raise unauthorized("Could not validate credentials")
    await authorize(user, 'account')

    await current_database().execute(
        'UPDATE "user" SET password_hash=?, tok_uuid=? WHERE id=?',
        [bcrypt.hash(password.password_hash), secrets.token_urlsafe(32), account.id],
    )
    return public_user(account)


async def api_index(user):
    return {"authenticated": True, "username": user.username}
