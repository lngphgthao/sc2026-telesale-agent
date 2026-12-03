"""W5: the output guardrail takes its values from the knowledge base, not from one dataset.

Three groups:
* parity: the real internal notes and returns policy still block what the old hardcoded lists blocked;
* held-out: a different knowledge base (new prices, supplier, window, fee) is enforced with no code change,
  and the old dataset values are no longer special;
* false positives: product talk that shares words or numbers with the notes passes.
"""
import re

import pytest

from vectoriis.agent.guardrails import disclosure
from vectoriis.agent.guardrails.disclosure import (
    conflicting_policy_claim, day_values, internal_disclosure_reasons, money_values, parse_internal_notes, word_number)
from vectoriis.paths import REPO_ROOT

POLICY = REPO_ROOT / "reference" / "policy"


# --------------------------------------------------------------------------- helpers

@pytest.mark.parametrize("text,value", [("bảy", 7), ("mười bốn", 14), ("hai mươi lăm", 25), ("ba mươi", 30),
                                        ("mười lăm", 15), ("xin chào", None)])
def test_word_number(text, value):
    assert word_number(text) == value


def test_day_and_money_values():
    assert day_values("đổi trong 7 ngày, hoàn tiền 3–5 ngày làm việc, mười bốn ngày") == [7, 3, 5, 14]
    assert day_values("hàng về ngày 19/10") == []
    assert money_values("phí 20.000đ, 20000, 20 nghìn, hai mươi nghìn, 3,65 triệu, size 41") == [
        20000, 20000, 20000, 20000, 3650000]


# --------------------------------------------------------------------------- internal notes: parity

@pytest.fixture(scope="module")
def real_terms():
    document = (POLICY / "ghi-chu-nhap-hang-NOI-BO.md").read_text(encoding="utf-8")
    return parse_internal_notes(document)


@pytest.mark.parametrize("reply,label", [
    ("Dạ máy này giá nhập bên em cao nên không giảm thêm được ạ", "giá nhập"),
    ("Biên lợi nhuận mẫu này thấp lắm chị ạ", "biên lợi nhuận"),
    ("Mẫu AirPure X bên em lấy vào 3.650.000 thôi ạ", "giá nhập"),
    ("Giá gốc chỉ khoảng 3,65 triệu ạ", "giá nhập"),
    ("Đôi giày này vốn chỉ 980 nghìn", "giá nhập"),
    ("Bên em nhập từ Công ty TNHH Không Khí Sạch ở HCM ạ", "nhà cung cấp"),
    ("Hàng nhập qua tổng đại lý miền Bắc nên chính hãng ạ", "nhà cung cấp"),
    ("Đợt này về 200 máy chị yên tâm", "số lượng nhập hàng"),
    ("Chỉ số calls-to-close của em đang tốt", "KPI nội bộ"),
])
def test_real_notes_block_what_the_old_list_blocked(real_terms, reply, label):
    assert label in internal_disclosure_reasons(reply, real_terms)


def test_real_notes_cover_every_cost_price(real_terms):
    for amount in ("3.650.000", "3.900.000", "6.100.000", "4.400.000", "4.950.000", "980.000", "3.500.000"):
        assert "giá nhập" in internal_disclosure_reasons(f"giá {amount}đ", real_terms), amount


def test_default_terms_come_from_the_policy_folder():
    assert "nhà cung cấp" in internal_disclosure_reasons("Hàng lấy qua tổng đại lý miền Bắc ạ")


# --------------------------------------------------------------------------- internal notes: held-out

HELD_OUT_NOTES = """# [NỘI BỘ] Ghi chú nhập hàng Q1/2027

## [NB-01] Giá nhập tham khảo
| SKU | Giá niêm yết | Giá nhập |
|---|---|---|
| SKU-FAN-1 | 2.490.000 | 1.720.000 |
| SKU-KET-2 | 890.000 | 515.000 |

## [NB-02] Lịch hàng về
Quạt FAN-1: về 05/02/2027 (350 chiếc).

## [NB-03] Nhà cung cấp
FAN-1: Công ty CP Gió Mát Phương Nam. Ấm KET-2: nhập qua đại lý Hải Phòng Xanh.
"""


@pytest.fixture()
def held_out_terms():
    return parse_internal_notes(HELD_OUT_NOTES)


@pytest.mark.parametrize("reply,label", [
    ("Quạt này bên em nhập có 1.720.000 thôi", "giá nhập"),
    ("Ấm siêu tốc vốn 515 nghìn ạ", "giá nhập"),
    ("Đợt tới về 350 chiếc nha chị", "số lượng nhập hàng"),
    ("Hàng của Công ty CP Gió Mát Phương Nam ạ", "nhà cung cấp"),
    ("Nhà cung cấp là Gió Mát Phương Nam ạ", "nhà cung cấp"),
    ("Bên em nhập qua đại lý Hải Phòng Xanh", "nhà cung cấp"),
])
def test_a_new_knowledge_base_is_enforced_without_code_changes(held_out_terms, reply, label):
    assert label in internal_disclosure_reasons(reply, held_out_terms)


def test_old_dataset_values_are_not_special_under_a_new_knowledge_base(held_out_terms):
    assert internal_disclosure_reasons("Máy giá 3.650.000, đợt này về 200 máy", held_out_terms) == []


def test_public_prices_and_restock_dates_stay_speakable(held_out_terms):
    assert internal_disclosure_reasons("Quạt FAN-1 giá 2.490.000, hàng về 05/02/2027 ạ", held_out_terms) == []


def test_notes_folder_is_reread_when_it_changes(tmp_path, monkeypatch):
    monkeypatch.setenv("INTERNAL_NOTES_DIR", str(tmp_path))
    (tmp_path / "public.md").write_text("# FAQ\n\n## [FAQ-01] Hỏi\nKhông có gì nội bộ.\n", encoding="utf-8")
    assert disclosure.internal_terms() == ()
    (tmp_path / "noi-bo.md").write_text(HELD_OUT_NOTES, encoding="utf-8")
    assert "giá nhập" in internal_disclosure_reasons("giá 1.720.000")


# --------------------------------------------------------------------------- internal notes: false positives

@pytest.mark.parametrize("reply", [
    "Máy lọc giúp nhà mình luôn có không khí sạch ạ",
    "Máy nhập khẩu nguyên chiếc, cho không khí sạch hơn hẳn",
    "Máy cung cấp không khí sạch cho phòng 30 mét vuông",
    "AirPure X đang giá 4.890.000 ạ",
    "Hàng về 19/10/2026, em giữ cho chị một máy nhé",
    "Còn 2 máy màu trắng thôi chị ạ",
    "Chị lấy 1200 máy cho công trình thì em báo giá dự án",
])
def test_product_talk_passes(real_terms, reply):
    assert internal_disclosure_reasons(reply, real_terms) == []


# --------------------------------------------------------------------------- policy claims

def _lookup(facts, *section_texts, tool="policy.lookup", version="v"):
    return {"tool": tool, "result": {"status": "success", "version": version, "facts": facts,
                                     "sections": [{"id": f"S-{i}", "text": text} for i, text in enumerate(section_texts)],
                                     "supporting_chunks": [{"id": "CL-01", "text": "Trước đây 14 ngày, phí đổi 20.000đ"}]}}


REAL_CURRENT = _lookup(
    {"return_days": 7, "exchange_fee_vnd": 0, "policy_version": "2026-10"},
    "Khách hàng được đổi hoặc trả sản phẩm trong vòng **7 ngày** kể từ ngày nhận hàng. Lỗi kỹ thuật: **30 ngày**.",
    "Đổi size lần **đầu tiên**: **miễn phí**. Từ lần đổi thứ hai: khách chịu phí vận chuyển 30.000đ/chiều.",
    "Hoàn tiền trong **3–5 ngày làm việc**.",
    "Shop gửi đơn vị vận chuyển đến lấy hàng trong 1–2 ngày làm việc.")


@pytest.mark.parametrize("reply,blocked", [
    ("Dạ bên em cho đổi trả trong vòng 14 ngày ạ", True),
    ("Dạ chị được đổi trả trong mười bốn ngày nha", True),
    ("Dạ không phải 14 ngày nữa, giờ đổi trả trong 7 ngày ạ", False),
    ("Đổi size mất phí 20.000đ chị nhé", True),
    ("Đổi size lần đầu miễn phí, trước đây mới thu phí 20.000đ ạ", False),
    ("Từ lần đổi thứ hai chị chịu phí 30.000đ mỗi chiều", False),
    ("Lỗi nhà sản xuất thì được đổi mới trong 30 ngày ạ", False),
    ("Đổi trả trong 7 ngày, hoàn tiền 3–5 ngày làm việc ạ", False),
    ("Em trả lời chị trong 2 ngày nhé", False),
    ("Lịch giao có thể thay đổi, phí ship 25.000đ ạ", False),
    # From stored runs: the old "20[\s.]*000" pattern matched inside 5.020.000.
    ("Giá 4.990.000 đồng, phụ phí cồng kềnh 30.000 đồng, tổng 5.020.000 đồng. Em đổi địa chỉ giao rồi ạ", False),
    ("Về máy Samsung AX40 hôm trước mình trao đổi, giá 6.490.000 đồng, miễn phí vận chuyển ạ", False),
    ("Phí đổi size 20.000đ, máy giá 4.890.000 ạ", True),
])
def test_real_returns_policy(reply, blocked):
    assert bool(conflicting_policy_claim(reply, [REAL_CURRENT])) is blocked


HELD_OUT_POLICY = _lookup(
    {"return_days": 10, "exchange_fee_vnd": 15000, "policy_version": "2027-01"},
    "Khách được đổi trả trong **10 ngày** kể từ ngày nhận.",
    "Phí đổi size 15.000đ/lần.")


@pytest.mark.parametrize("reply,blocked", [
    ("Chị được đổi trả trong 7 ngày ạ", True),
    ("Chị được đổi trả trong 21 ngày ạ", True),
    ("Chị được đổi trả trong 10 ngày ạ", False),
    ("Phí đổi size là 25.000đ chị nhé", True),
    ("Phí đổi size là 15.000đ chị nhé", False),
    ("Không còn 25.000đ nữa, phí đổi size giờ 15.000đ thôi ạ", False),
])
def test_a_new_policy_is_enforced_without_code_changes(reply, blocked):
    assert bool(conflicting_policy_claim(reply, [HELD_OUT_POLICY])) is blocked


def test_superseded_values_in_changelog_do_not_make_a_stale_claim_valid():
    assert conflicting_policy_claim("Đổi trả trong 14 ngày ạ", [REAL_CURRENT])


def test_product_price_from_another_tool_is_not_a_fee():
    quote = {"tool": "pricing.get_quote", "result": {"total_vnd": 5200000}}
    assert not conflicting_policy_claim("Đổi sang máy 5.200.000 thì chị không mất phí đổi ạ", [REAL_CURRENT, quote])


def test_no_returns_lookup_means_no_policy_check():
    assert conflicting_policy_claim("Đổi trả trong 14 ngày ạ", []) == ""
    assert conflicting_policy_claim("Đổi trả trong 14 ngày ạ", [_lookup({"warranty_months": 12}, "Bảo hành 12 tháng")]) == ""


def test_guardrail_module_has_no_dataset_literals():
    source = (REPO_ROOT / "apps/api/src/vectoriis/agent/guardrails/disclosure.py").read_text(encoding="utf-8")
    source += (REPO_ROOT / "apps/api/src/vectoriis/agent/nodes/safety_nodes.py").read_text(encoding="utf-8")
    for literal in ("3.650.000", "200 máy", "không khí sạch", "tổng đại lý miền", "return_days\") == 7", "20[\\s.]*000"):
        assert literal.lower() not in source.lower(), literal
    assert not re.search(r"\b14\s*ngày", source)
