"""Small environment-managed authentication layer for the academic deployment.

Users are provisioned out of band and passwords are stored as PBKDF2 hashes. For
production, use an organization identity provider and managed secrets instead.
"""
import argparse
import base64
import getpass
import hashlib
import hmac
import json
import secrets
import threading
import time
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field

from app.core.config import settings

auth_router = APIRouter()
LOGIN_WINDOW_SECONDS = 60
LOGIN_MAX_ATTEMPTS = 5
_login_attempts = defaultdict(deque)
_login_lock = threading.Lock()


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode('ascii')


def _unb64(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + '=' * (-len(data) % 4))


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    iterations = 310_000
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), salt, iterations)
    return f'pbkdf2_sha256${iterations}${_b64(salt)}${_b64(digest)}'


def verify_password(password: str, encoded: str) -> bool:
    try:
        scheme, raw_iterations, raw_salt, raw_digest = encoded.split('$', 3)
        if scheme != 'pbkdf2_sha256':
            return False
        iterations = int(raw_iterations)
        if not 100_000 <= iterations <= 2_000_000:
            return False
        digest = hashlib.pbkdf2_hmac('sha256', password.encode(), _unb64(raw_salt), iterations)
        return hmac.compare_digest(digest, _unb64(raw_digest))
    except (ValueError, TypeError):
        return False


def _users() -> dict:
    try:
        value = json.loads(settings.auth_users_json or '{}')
    except json.JSONDecodeError as exc:
        raise RuntimeError('AUTH_USERS_JSON must contain valid JSON.') from exc
    if not isinstance(value, dict):
        raise RuntimeError('AUTH_USERS_JSON must be a JSON object keyed by username.')
    return value


def validate_auth_configuration() -> None:
    if settings.environment.lower() in {'prod', 'production'} and not settings.auth_enabled:
        raise RuntimeError('Production requires AUTH_ENABLED=true and provisioned reviewer accounts.')
    if settings.auth_enabled:
        if len(settings.auth_token_secret) < 32:
            raise RuntimeError('AUTH_TOKEN_SECRET must contain at least 32 characters when authentication is enabled.')
        users = _users()
        if not users:
            raise RuntimeError('AUTH_USERS_JSON must contain at least one provisioned account.')
        for name, record in users.items():
            encoded = record.get('password_hash', '') if isinstance(record, dict) else ''
            parts = encoded.split('$') if isinstance(encoded, str) else []
            if len(parts) != 4 or parts[0] != 'pbkdf2_sha256':
                raise RuntimeError(f'Account {name!r} has an invalid password_hash.')
            if record.get('role') not in {'operator', 'reviewer', 'admin'}:
                raise RuntimeError(f'Account {name!r} must have role operator, reviewer, or admin.')


def issue_token(username: str, role: str, lifetime_seconds: int = 3600) -> str:
    header = _b64(json.dumps({'alg': 'HS256', 'typ': 'JWT'}, separators=(',', ':')).encode())
    payload = _b64(json.dumps({'sub': username, 'role': role, 'exp': int(time.time()) + lifetime_seconds}, separators=(',', ':')).encode())
    signing_input = f'{header}.{payload}'.encode()
    signature = hmac.new(settings.auth_token_secret.encode(), signing_input, hashlib.sha256).digest()
    return f'{header}.{payload}.{_b64(signature)}'


def decode_token(token: str) -> dict:
    try:
        header_part, payload_part, signature_part = token.split('.', 2)
        signing_input = f'{header_part}.{payload_part}'.encode()
        expected = hmac.new(settings.auth_token_secret.encode(), signing_input, hashlib.sha256).digest()
        if not hmac.compare_digest(expected, _unb64(signature_part)):
            raise ValueError('invalid signature')
        header = json.loads(_unb64(header_part))
        payload = json.loads(_unb64(payload_part))
        if header.get('alg') != 'HS256' or payload.get('exp', 0) <= int(time.time()):
            raise ValueError('invalid or expired token')
        if payload.get('role') not in {'operator', 'reviewer', 'admin'} or not payload.get('sub'):
            raise ValueError('invalid identity')
        return payload
    except Exception as exc:
        raise HTTPException(status_code=401, detail='Invalid or expired access token', headers={'WWW-Authenticate': 'Bearer'}) from exc


def current_user(request: Request, authorization: str | None = Header(default=None), x_actor: str | None = Header(default=None)) -> dict:
    if settings.auth_enabled:
        if not authorization or not authorization.lower().startswith('bearer '):
            raise HTTPException(status_code=401, detail='Bearer authentication is required', headers={'WWW-Authenticate': 'Bearer'})
        return decode_token(authorization.split(' ', 1)[1].strip())
    # Local development only. This identity is caller-controlled and has no security value.
    actor = (x_actor or '').strip()
    return {'sub': actor or 'local-operator', 'role': 'reviewer' if actor and actor != 'claims-operator' else 'operator', 'development_identity': True}


def require_reviewer(user: dict = Depends(current_user)) -> dict:
    if user['role'] not in {'reviewer', 'admin'}:
        raise HTTPException(status_code=403, detail='Reviewer role required for this action.')
    return user


def require_admin(user: dict = Depends(current_user)) -> dict:
    if user['role'] != 'admin':
        raise HTTPException(status_code=403, detail='Admin role required for this action.')
    return user


def _check_login_limit(client_ip: str) -> None:
    now = time.monotonic()
    with _login_lock:
        if len(_login_attempts) > 10_000:
            for ip, attempts in list(_login_attempts.items()):
                while attempts and now - attempts[0] > LOGIN_WINDOW_SECONDS:
                    attempts.popleft()
                if not attempts:
                    _login_attempts.pop(ip, None)
        attempts = _login_attempts[client_ip]
        while attempts and now - attempts[0] > LOGIN_WINDOW_SECONDS:
            attempts.popleft()
        if len(attempts) >= LOGIN_MAX_ATTEMPTS:
            raise HTTPException(status_code=429, detail='Too many login attempts. Wait one minute and try again.')
        attempts.append(now)


class LoginBody(BaseModel):
    username: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=1, max_length=1024)


@auth_router.post('/auth/login')
def login(body: LoginBody, request: Request):
    if not settings.auth_enabled:
        raise HTTPException(status_code=404, detail='Authentication is disabled in local development.')
    client_ip = request.client.host if request.client else 'unknown'
    _check_login_limit(client_ip)
    account = _users().get(body.username)
    if not account or not verify_password(body.password, account.get('password_hash', '')):
        raise HTTPException(status_code=401, detail='Invalid username or password')
    with _login_lock:
        _login_attempts.pop(client_ip, None)
    return {'access_token': issue_token(body.username, account['role']), 'token_type': 'bearer', 'expires_in': 3600, 'role': account['role']}


def _main():
    parser = argparse.ArgumentParser(description='Create a PBKDF2 password hash for AUTH_USERS_JSON.')
    parser.add_argument('username')
    parser.add_argument('--role', choices=['operator', 'reviewer', 'admin'], default='operator')
    args = parser.parse_args()
    password = getpass.getpass('Password (minimum 12 characters): ')
    if len(password) < 12:
        raise SystemExit('Password must be at least 12 characters.')
    print(json.dumps({args.username: {'password_hash': hash_password(password), 'role': args.role}}))


if __name__ == '__main__':
    _main()
