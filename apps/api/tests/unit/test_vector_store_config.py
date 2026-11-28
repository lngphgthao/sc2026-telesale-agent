from types import SimpleNamespace

import pytest

from vectoriis.integrations.qdrant import vector_store


@pytest.mark.parametrize("key,expected", [("", None), ("   ", None), ("test-key", "test-key")])
def test_empty_qdrant_key_is_omitted_but_configured_key_is_preserved(monkeypatch, key, expected):
    monkeypatch.setenv("QDRANT_API_KEY", key)
    calls = []

    def client(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace()

    monkeypatch.setattr(vector_store, "QdrantClient", client)
    vector_store.QdrantVectorStore(url="http://qdrant:6333")
    assert calls[0]["api_key"] == expected
