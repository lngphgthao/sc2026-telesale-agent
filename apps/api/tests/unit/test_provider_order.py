import pytest

from vectoriis import bootstrap as config


@pytest.mark.parametrize("value, expected", [
    ("deepseek", ("deepseek",)), ("openai", ("openai",)),
    ("deepseek,openai", ("deepseek", "openai")),
    (" OpenAI , DeepSeek ", ("openai", "deepseek")),
])
def test_explicit_provider_subset_is_allowed(value, expected):
    assert config.parse_provider_order(value) == expected


@pytest.mark.parametrize("value", ["", "deepseek,", "deepseek,deepseek", "other", "deepseek,other"])
def test_invalid_provider_lists_are_rejected(value):
    with pytest.raises(ValueError):
        config.parse_provider_order(value)


def test_deepseek_only_never_attaches_openai_fallback(monkeypatch):
    primary = object()
    monkeypatch.setattr(config, "PROVIDER_ORDER", ("deepseek",))
    assert config.with_provider_fallbacks(primary, object()) is primary
    assert config.with_provider_fallbacks(None, object()) is None
