"""Source pause role inference, without the unsupported single-turn C rule."""
import re
from typing import Any

AGENT_CUE = re.compile(
    r"\b(?:shop.{0,30}xin nghe|tổng đài.{0,30}xin nghe|"
    r"(?:em|cháu|con) chào (?:anh|chị|cô|chú|bác)|"
    r"(?:em|cháu|con) (?:xin lỗi|xin phép|ghi nhận|có thể giúp|có thể hỗ trợ|"
    r"sẽ (?:kiểm tra|gửi|gọi lại|liên hệ|hỗ trợ))|"
    r"(?:để|cho phép) (?:em|cháu|con) (?:kiểm tra|ghi nhận|tư vấn|hỗ trợ|xác nhận|liên hệ|gửi|báo)|"
    r"bên (?:em|cháu|con) (?:đang|vẫn|sẽ|xin|ghi nhận|kiểm tra|gửi|xử lý|liên hệ)|"
    r"shop (?:chịu phí|miễn phí))\b", re.I,
)

CUSTOMER_CUE = re.compile(
    r"(?:^\s*(?:(?:alo|ừ|vâng|dạ)[,!\s]+|chào (?:shop|em)[,!\s]+)?"
    r"(?:anh|chị|cô|chú|bác|tôi|mình) (?:là|đang|muốn (?:hỏi|mua|tìm|xem|đặt)|"
    r"cần (?:hỏi|mua|tìm|xem|đặt)|tính|thấy|định|nhớ|"
    r"mới|vừa|quay lại|gọi|cân nhắc|thắc mắc|đã (?:mua|nhận|đặt))\b|"
    r"\b(?:cho|để) (?:anh|chị|cô|chú|bác|tôi|mình) (?:hỏi|xem|biết|xin|đổi|đặt|cân nhắc)\b|"
    r"\b(?:hôm trước|hôm nay|hôm qua) (?:anh|chị|cô|chú|bác|tôi|mình) "
    r"(?:có )?(?:gọi|mua|đặt|nhận|hỏi)\b|"
    r"\b(?:em|shop) (?:tư vấn|kiểm tra|xem|báo|gửi|đổi) (?:giúp|cho) (?:anh|chị|cô|chú|bác|tôi|mình)\b|"
    r"\b(?:bà xã|vợ|chồng|con) (?:anh|chị|cô|chú|bác|tôi)\b|"
    r"\b(?:em|cháu|con) sẽ kiểm tra (?:à|hả|sao)\b|"
    r"\b(?:alo )?(?:em|shop) ơi\b|\b(?:chào (?:shop|em)|alo (?:em|shop))\b|"
    r"\b(?:giá bao nhiêu|còn hàng không|có hàng không|bảo hành bao lâu|phí ship bao nhiêu)\b)", re.I,
)

def _assign_pause_roles(segments: list[dict[str, Any]]) -> None:
    """Label clear conversational roles without assuming every pause changes speaker."""
    if not segments:
        return
    # shortcut: nearby pause spans may belong to one utterance; upgrade when speaker embeddings are available.
    groups: list[list[dict[str, Any]]] = []
    for segment in segments:
        if groups and "start" in segment and "end" in groups[-1][-1] and segment["start"] - groups[-1][-1]["end"] <= 0.34:
            groups[-1].append(segment)
        else:
            groups.append([segment])
    for group in groups:
        text = " ".join(" ".join(segment["text"].lower().split()) for segment in group)
        agent = bool(AGENT_CUE.search(text))
        customer = bool(CUSTOMER_CUE.search(text))
        speaker = "A" if agent and not customer else "C" if customer and not agent else None
        for segment in group:
            segment.update(speaker=speaker, role_source="semantic_inference" if speaker else "unknown")

    anchors = [(idx, group[0]["speaker"]) for idx, group in enumerate(groups) if group[0]["speaker"]]
    if len(anchors) < 4 or {speaker for _, speaker in anchors} != {"A", "C"}:
        return
    first_role = anchors[0][1] if anchors[0][0] % 2 == 0 else ("C" if anchors[0][1] == "A" else "A")
    consistent = all(speaker == (first_role if idx % 2 == 0 else ("C" if first_role == "A" else "A"))
                     for idx, speaker in anchors)
    # shortcut: parity is used only with a majority of agreeing cues; upgrade when speaker embeddings are available.
    if consistent and len(anchors) > len(groups) / 2:
        for idx, group in enumerate(groups):
            if group[0]["speaker"] is None and anchors[0][0] < idx < anchors[-1][0]:
                for segment in group:
                    segment.update(speaker=first_role if idx % 2 == 0 else ("C" if first_role == "A" else "A"),
                                   role_source="silence_alternation")
