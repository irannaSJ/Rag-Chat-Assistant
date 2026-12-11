from datetime import datetime, timedelta, timezone
import os
import uuid

import bcrypt
from dotenv import load_dotenv
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import jwt
import psycopg
from psycopg.errors import UniqueViolation

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", "dev-insecure-secret-change-in-prod-32chars")
JWT_ALGORITHM = "HS256"
JWT_EXPIRE_HOURS = 24 * 7  # 7 days

bearer_scheme = HTTPBearer(auto_error=False)


def _get_db_conn():
    if not DATABASE_URL:
        raise RuntimeError(
            "DATABASE_URL is not set. Add your Neon Postgres connection string to .env / Render."
        )
    return psycopg.connect(DATABASE_URL)


def init_user_db() -> None:
    """Create the users table in Neon Postgres if it does not exist yet."""
    with _get_db_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id TEXT PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """
        )
        conn.commit()


def hash_password(password: str) -> str:
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))


def create_access_token(user_id: str, username: str) -> str:
    expire = datetime.now(timezone.utc) + timedelta(hours=JWT_EXPIRE_HOURS)
    payload = {
        "sub": user_id,
        "username": username,
        "exp": expire,
    }
    return jwt.encode(payload, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)


def register_user(username: str, password: str) -> dict:
    clean_username = username.strip().lower()
    if len(clean_username) < 3:
        raise HTTPException(status_code=400, detail="Username must be at least 3 characters.")
    if len(password) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters.")

    user_id = f"usr_{uuid.uuid4().hex[:12]}"
    pw_hash = hash_password(password)
    created_at = datetime.now(timezone.utc)

    try:
        with _get_db_conn() as conn:
            conn.execute(
                """
                INSERT INTO users (user_id, username, password_hash, created_at)
                VALUES (%s, %s, %s, %s)
                """,
                (user_id, clean_username, pw_hash, created_at),
            )
            conn.commit()
    except UniqueViolation:
        raise HTTPException(status_code=409, detail="Username is already taken.")

    token = create_access_token(user_id, clean_username)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {"user_id": user_id, "username": clean_username},
    }


def authenticate_user(username: str, password: str) -> dict:
    clean_username = username.strip().lower()
    with _get_db_conn() as conn:
        row = conn.execute(
            "SELECT user_id, username, password_hash FROM users WHERE username = %s",
            (clean_username,),
        ).fetchone()

    if not row or not verify_password(password, row[2]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password.",
        )

    user_id, db_username, _ = row
    token = create_access_token(user_id, db_username)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {"user_id": user_id, "username": db_username},
    }


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> dict:
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Please log in.",
        )

    try:
        payload = jwt.decode(
            credentials.credentials,
            JWT_SECRET_KEY,
            algorithms=[JWT_ALGORITHM],
        )
        user_id = payload.get("sub")
        username = payload.get("username")
        if not user_id:
            raise HTTPException(status_code=401, detail="Invalid authentication token.")
        return {"user_id": user_id, "username": username}
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Session expired. Please log in again.")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid authentication token.")