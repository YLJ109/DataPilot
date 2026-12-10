from hashlib import sha256
from re import fullmatch
from secrets import token_urlsafe

from pwdlib import PasswordHash

password_hasher = PasswordHash.recommended()

# 用户不存在时，也执行一次密码验证
DUMMY_PASSWORD_HASH = password_hasher.hash(token_urlsafe(32))


def new_session_token() -> str:
    return token_urlsafe(32)


def hash_session_token(token: str) -> str:
    return sha256(token.encode()).hexdigest()


def is_session_token(token: str) -> bool:
    return fullmatch(r"[A-Za-z0-9_-]{43}", token) is not None
