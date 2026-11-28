"""Label PII in incoming text and keep it out of the HTTP access log."""
from __future__ import annotations

import logging
from urllib.parse import unquote_plus

from vectoriis.agent.guardrails.privacy import _ADDRESS, _ADDRESS_STREET, _BANK, _EMAIL, _ID, _PHONE, PrivacyVault

_DETECTORS = (("phone", _PHONE), ("email", _EMAIL), ("id_number", _ID), ("bank_account", _BANK),
              ("address", _ADDRESS), ("address", _ADDRESS_STREET))


def pii_labels(text: str) -> list[str]:
    """Kinds of PII present, never the values. The payload itself is not changed."""
    return sorted({label for label, pattern in _DETECTORS if pattern.search(text or "")})


class AccessLogPrivacyFilter(logging.Filter):
    """uvicorn's access formatter needs the argument tuple, so mask each string argument in place."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(self._mask(item) if isinstance(item, str) else item for item in record.args)
        return True

    @staticmethod
    def _mask(value: str) -> str:
        decoded = unquote_plus(value)
        masked = PrivacyVault().text(decoded)
        return value if masked == decoded else masked


def install_access_log_filter() -> None:
    access = logging.getLogger("uvicorn.access")
    if not any(isinstance(item, AccessLogPrivacyFilter) for item in access.filters):
        access.addFilter(AccessLogPrivacyFilter())
