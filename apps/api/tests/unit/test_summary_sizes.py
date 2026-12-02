"""A session summary must not record a size the customer never chose."""
from vectoriis.agent.nodes.persistence_nodes import SUMMARY_PROMPT, _drop_unchosen_sizes

TRANSCRIPT = (
    "Lượt 1\nKhách: Mình cần giày chạy bộ\nTư vấn: Giày chạy bộ RunLite 1 giá 1.161.000 đồng. Riêng size 43 cộng thêm 50.000 đồng ạ.\n"
    "Lượt 2\nKhách: Có size 42 không?\nTư vấn: Size 42 còn màu đen ạ."
)


def test_size_only_the_assistant_mentioned_is_dropped():
    summary = "Khách xem Giày chạy bộ RunLite 1, size 43, giá 1.161.000 đồng, hỏi size 42."
    assert _drop_unchosen_sizes(summary, TRANSCRIPT) == "Khách xem Giày chạy bộ RunLite 1, giá 1.161.000 đồng, hỏi size 42."


def test_size_the_customer_said_is_kept():
    assert _drop_unchosen_sizes("Khách hỏi size 42 còn màu đen.", TRANSCRIPT) == "Khách hỏi size 42 còn màu đen."


def test_letter_sizes_follow_the_same_rule():
    transcript = "Lượt 1\nKhách: Áo này có size L không?\nTư vấn: Có size L và size XL ạ."
    assert _drop_unchosen_sizes("Khách hỏi size L và size XL.", transcript) == "Khách hỏi size L và."


def test_prompt_tells_the_model_assistant_sizes_are_not_choices():
    assert "do tư vấn nêu ra" in SUMMARY_PROMPT
