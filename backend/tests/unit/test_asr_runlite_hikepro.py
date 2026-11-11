import pytest

from src.asr.build_turns import apply_domain_postprocessing, build_dialogue_turns
from src.asr.entity_extraction import extract_turn_entities


PRODUCTS = (
    {"sku": "SKU-SN-RUN1", "name": "Giày chạy bộ RunLite 1"},
    {"sku": "SKU-SN-RUN2", "name": "Giày chạy bộ RunLite 2 Pro"},
    {"sku": "SKU-SN-TRK", "name": "Giày trekking HikePro"},
)


@pytest.mark.parametrize("heard", [
    "giày chạy bộ run lai hai pro",
    "giày chạy bộ run lai hay pro",
    "giày chạy bộ rôn lai hy pro",
    "giày chạy bộ run lai hypro",
    "giày chạy bộ runlite 2 pro",
])
def test_runlite_2_pro_survives_both_correction_passes(heard):
    dialogue = build_dialogue_turns([{"text": heard, "start": 0, "end": 1}], "runlite-2-pro")
    corrected = "giày chạy bộ runlite 2 pro"

    assert dialogue["turns"][0]["raw_text"] == heard
    assert dialogue["turns"][0]["text"] == corrected
    assert apply_domain_postprocessing(corrected) == corrected
    entities, _ = extract_turn_entities(corrected, heard, products=PRODUCTS)
    assert entities["sku"] == "SKU-SN-RUN2"


@pytest.mark.parametrize("heard, expected_sku, corrected", [
    ("giày trekking hai pro", "SKU-SN-TRK", "giày trekking hikepro"),
    ("giày trekking hikepro", "SKU-SN-TRK", "giày trekking hikepro"),
    ("giày chạy bộ runlite 1", "SKU-SN-RUN1", "giày chạy bộ runlite 1"),
])
def test_other_shoes_keep_their_own_product(heard, expected_sku, corrected):
    dialogue = build_dialogue_turns([{"text": heard, "start": 0, "end": 1}], "other-shoe")
    assert dialogue["turns"][0]["text"] == corrected
    entities, _ = extract_turn_entities(corrected, heard, products=PRODUCTS)
    assert entities["sku"] == expected_sku
