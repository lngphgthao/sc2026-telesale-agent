from vectoriis.agent.guardrails.privacy import PrivacyVault

TEXT = "Anh Đức 0993186032 ở 20 Trần Hưng Đạo quận 5, cccd 012345678901, stk 1234567890, mail a@b.com"


def _vault():
    vault = PrivacyVault()
    vault.learn({"customer_id": "C010", "name": "Đức", "phone": "0993186032", "honorific": "anh",
                 "address": "20 Trần Hưng Đạo quận 5"})
    return vault


def test_model_view_hides_only_phone_id_and_bank():
    masked = _vault().llm_view().text(TEXT)
    for hidden in ("0993186032", "012345678901", "1234567890"):
        assert hidden not in masked
    for visible in ("Đức", "20 Trần Hưng Đạo quận 5", "a@b.com"):
        assert visible in masked


def test_log_view_still_hides_everything():
    masked = _vault().text(TEXT)
    for hidden in ("Đức", "0993186032", "20 Trần Hưng Đạo", "012345678901", "1234567890", "a@b.com"):
        assert hidden not in masked


def test_tokens_from_the_model_view_decode_through_the_shared_vault():
    vault = _vault()
    assert vault.decode(vault.llm_view().text(TEXT)) == TEXT
