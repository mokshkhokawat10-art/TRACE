"""Traversal limits. Every traversal is bounded, so cycles or a huge graph cannot run away."""

from __future__ import annotations

from app.core.exceptions import InvalidQueryError

DEFAULT_PATH_DEPTH = 10
DEFAULT_IMPACT_DEPTH = 5
MAX_DEPTH = 50

DEFAULT_MAX_NODES = 10_000
MAX_NODES = 200_000

DEFAULT_MAX_RESULTS = 100
MAX_RESULTS = 10_000


def check_limit(name: str, value: int, maximum: int, minimum: int = 1) -> int:
    """Validate one limit, for callers that bypass the API's own validation."""
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        raise InvalidQueryError(f"{name} must be an integer between {minimum} and {maximum}, got {value!r}.")
    return value
