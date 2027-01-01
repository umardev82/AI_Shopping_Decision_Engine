"""Typed errors shared by every endpoint (spec section 8)."""
from typing import Literal

ErrorCode = Literal[
    "provider_timeout", "extraction_failed", "insufficient_candidates",
    "invalid_input", "quota_exceeded", "not_found", "forbidden", "rate_limited", "internal_error",
]


class AppError(Exception):
    def __init__(self, code: ErrorCode, message: str, status: int = 400):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


class ProviderError(Exception):
    """A provider or retailer failed. The search continues with partial results."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code
