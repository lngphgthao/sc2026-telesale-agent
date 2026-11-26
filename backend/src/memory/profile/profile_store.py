"""Customer profile facts stored in PostgreSQL."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Iterable, Optional

from src.memory.pii import mask_identifiers
from src.memory.working.postgres_store import (
    PostgresMemoryStore,
    get_postgres_memory_store,
)


class ProfileStore:
    """Structured customer facts in PostgreSQL. Reads and writes do not touch Qdrant."""

    def __init__(
        self,
        postgres_store: Optional[PostgresMemoryStore] = None,
        connections: Any = None,
    ):
        self._postgres_store = postgres_store
        # Accepted so older callers can pass a vector store. This class does not use it.
        self._connections = connections

    def _get_postgres_store(self) -> PostgresMemoryStore:
        return self._postgres_store or get_postgres_memory_store()

    def get_profile_facts(self, customer_id: str) -> Dict[str, Any]:
        """Return the structured, authoritative profile values from PostgreSQL."""
        return self._get_postgres_store().get_profile_facts(customer_id)

    def get_profile_facts_with_provenance(
        self, customer_id: str
    ) -> Dict[str, Dict[str, Any]]:
        """Return committed profile facts and their source metadata."""
        return self._get_postgres_store().get_profile_facts_with_provenance(
            customer_id
        )

    def add_profile_facts(
        self,
        customer_id: str,
        facts: Iterable[Dict[str, Any]],
        session_id: str,
    ) -> None:
        facts_by_key = {}
        for fact in facts:
            if not isinstance(fact, dict):
                raise ValueError("Each profile fact must be an object.")
            key = fact.get("key")
            if not isinstance(key, str) or not key.strip():
                raise ValueError("Each profile fact must have a non-empty string key.")
            if "value" not in fact:
                raise ValueError("Each profile fact must include a value.")
            # CCCD and account numbers are never stored; phone and delivery address are allowed.
            clean = {"key": key.strip(), "value": mask_identifiers(fact["value"], key.strip())}
            # Preserve provenance extras when callers supply them.
            for extra in ("source_kind", "confidence", "source_event_id", "op", "valid_until"):
                if fact.get(extra) is not None:
                    clean[extra] = fact[extra]
            facts_by_key[key.strip()] = clean
        fact_list = list(facts_by_key.values())
        if not fact_list:
            return []

        # Profile facts are committed only in PostgreSQL.
        updated_at = datetime.now(timezone.utc).isoformat()
        return self._get_postgres_store().save_profile_facts(
            customer_id=customer_id,
            facts=fact_list,
            session_id=session_id,
            updated_at=updated_at,
        )


def get_profile_store() -> ProfileStore:
    return ProfileStore()
