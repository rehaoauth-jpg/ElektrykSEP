"""Shared test isolation hooks (keeps rate limiter active while resetting per-test counters)."""

import pytest

from backend.main import reset_rate_limiter


@pytest.fixture(autouse=True)
def _reset_rate_limiter_between_tests():
    reset_rate_limiter()
    yield
    reset_rate_limiter()
