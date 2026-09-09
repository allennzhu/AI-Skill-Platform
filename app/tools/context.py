from __future__ import annotations

import json
from contextvars import ContextVar, Token
from typing import Any

_operator_user_id: ContextVar[int | None] = ContextVar("operator_user_id", default=None)


def set_operator_user_id(user_id: int | None) -> Token:
    return _operator_user_id.set(user_id)


def reset_operator_user_id(token: Token) -> None:
    _operator_user_id.reset(token)


def get_operator_user_id() -> int | None:
    return _operator_user_id.get()
