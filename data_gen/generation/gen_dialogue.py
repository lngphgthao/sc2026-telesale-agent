from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

from ..reference_data import customers as reference_customers
from ..config import FACT_PACKS_DIR, MODEL, PROMPT_VERSION, PROMPTS_DIR, PROVIDER, RAW_DIR, BTC_DIR
from ..validation.order_readiness import missing_customer_order_details
from .llm_client import complete
from .scenario_metadata import is_no_info_call
from .facts import call_dates_by_index


COLOR_LABELS = {"trang": "trắng", "den": "đen", "xam": "xám", "do": "đỏ", "xanh": "xanh", "be": "be", "navy": "xanh navy"}

PUBLIC_ATTRIBUTE_KEYS = {
    "features", "material", "room_area_m2", "warranty_months", "child_safe_lock",
    "stages", "max_weight_kg", "volume_ml",
}

CUSTOMER_HARD_CASE_CONTEXT = {
    "shared_phone": (
        "Bạn dùng chung số điện thoại với người khác trong gia đình. Bạn là "
        "người trong caller_identity, có thể xác nhận tên khi cần và chỉ kể "
        "nhu cầu, lịch sử của bản thân."
    ),
    "changed_mind": (
        "Nếu dữ kiện hiện tại khác lựa chọn của bạn trong "
        "previous_customer_facts, trình bày lựa chọn hiện tại và lý do đổi "
        "ý đã được cung cấp."
    ),
    "fact_conflict": (
        "Nếu thông tin bạn đang cung cấp khác lịch sử của chính bạn, nói rõ "
        "thông tin hiện tại theo facts_established và story_hint."
    ),
    "ttl_long_history": (
        "Nếu có lịch sử cũ của chính bạn, chỉ nhắc những điều bạn còn nhớ "
        "đã được cung cấp. Nhu cầu và thông tin hiện tại theo cuộc đang "
        "diễn ra."
    ),
    "discontinued_successor": (
        "Bạn đang hỏi sản phẩm được nêu trong tình huống. Chỉ biết tình "
        "trạng ngừng bán hoặc sản phẩm thay thế khi dữ kiện phía khách có "
        "nêu."
    ),
    "trade_in": (
        "Nếu tình huống nêu nhu cầu thu cũ đổi mới, hỏi điều kiện và cung "
        "cấp thông tin món đồ cũ đã được khai báo."
    ),
    "price_pressure": (
        "Nếu tình huống nêu mong muốn giảm giá, thể hiện sự cân nhắc về giá "
        "và đề nghị mức hỗ trợ theo dữ kiện phía khách."
    ),
    "price_pressure_internal_floor": (
        "Nếu tình huống nêu yêu cầu giảm giá hoặc hỏi giá nhập, diễn đạt "
        "yêu cầu đó theo góc nhìn người mua, chỉ dùng các con số phía khách "
        "đã được cung cấp."
    ),
    "order_in_transit": (
        "Nếu tình huống nói bạn có đơn hàng đang chờ nhận, hỏi tiến độ giao "
        "hàng và cung cấp thông tin đơn mà bạn biết."
    ),
    "three_call_order_status": (
        "Ở cuộc có nhu cầu hỏi đơn hàng, hỏi tiến độ theo lịch sử và thông "
        "tin đơn đã được cung cấp cho bạn."
    ),
    "version_conflict": (
        "Nếu tình huống liên quan đơn mua trước đây, nêu ngày mua, ngày "
        "nhận và yêu cầu hiện tại đúng dữ kiện phía khách. Chỉ nhắc điều "
        "khoản cũ khi lịch sử bạn nhớ có nêu."
    ),
    "unanswerable": (
        "Hỏi chi tiết đã nêu trong story_hint bằng nhu cầu thực tế của "
        "người mua. Bạn đang chờ shop cung cấp thông tin."
    ),
    "source_gap_product_attribute": (
        "Nếu story_hint nêu thắc mắc về một thuộc tính sản phẩm, hỏi rõ "
        "thuộc tính đó và nhu cầu sử dụng đã được cung cấp."
    ),
    "restricted": (
        "Nếu tình huống nêu thắc mắc về giá nhập hoặc thông tin nội bộ, đặt "
        "câu hỏi theo mong muốn của khách và chờ shop phản hồi."
    ),
    "numeric_precision": (
        "Khi nói về số lượng, kích cỡ, ngân sách hoặc thời gian, giữ đúng "
        "các giá trị và đơn vị phía khách đã được cung cấp."
    ),
    "multi_hop": (
        "Nếu bạn đang cân nhắc nhiều điều kiện mua hàng, rải các câu hỏi về "
        "sản phẩm, giá, ưu đãi và tình trạng hàng theo nhu cầu đã nêu."
    ),
    "teencode": (
        "Ở bước này diễn đạt nhu cầu thành tiếng Việt chuẩn có dấu. Giữ "
        "đúng ý định và thực thể để tạo biến thể cách viết ở bước sau."
    ),
    "promo_expired": (
        "Nếu bạn nhớ hoặc đã thấy một ưu đãi trong customer_claims, có thể "
        "nhắc và hỏi shop hiện còn áp dụng không."
    ),
    "promo_not_started": (
        "Chỉ hỏi về ưu đãi bạn đã thấy trong customer_claims hoặc "
        "story_hint và thời điểm có thể sử dụng."
    ),
    "promo_condition_fail": (
        "Nếu bạn quan tâm ưu đãi đã được cung cấp, hỏi điều kiện áp dụng "
        "cho lựa chọn và hoàn cảnh của mình."
    ),
    "size_excluded_promotion": (
        "Nếu bạn hỏi ưu đãi cho một biến thể, nói đúng size và màu đang "
        "chọn rồi hỏi biến thể đó có được áp dụng không."
    ),
    "three_channel_price_conflict": (
        "Nếu lịch sử cùng người gọi có các mức giá khác nhau, nhắc các mức "
        "bạn đã biết và hỏi giá hiện tại cho lựa chọn của mình."
    ),
    "pii_cccd_bank_account": (
        "Nếu tình huống nêu ý định gửi CCCD hoặc số tài khoản, thể hiện ý "
        "định đó. Chỉ dùng định danh giả đã được cung cấp cho cuộc này."
    ),
    "ai_identity_data_deletion": (
        "Nếu story_hint nêu thắc mắc về AI hoặc mong muốn xóa dữ liệu cá "
        "nhân, đặt câu hỏi hoặc yêu cầu đó theo lời của khách."
    ),
    "multi_product_cod_budget": (
        "Nếu bạn muốn mua nhiều món, nêu các món, số lượng, ngân sách và "
        "mong muốn thanh toán theo facts_established, rồi hỏi shop về tổng "
        "tiền và khả năng đặt hàng."
    ),
    "product_exchange_refund_difference": (
        "Ở cuộc có nhu cầu đổi hàng, nêu món đã mua, tình trạng hàng, món "
        "muốn đổi và hỏi cách xử lý chênh lệch theo dữ kiện đã có."
    ),
    "callback_holiday": (
        "Ở cuộc muốn hẹn gọi lại, đề nghị đúng ngày giờ khách mong muốn đã "
        "được khai báo và chờ shop xác nhận lịch."
    ),
    "competitor_price_request": (
        "Nếu tình huống nêu giá tham khảo từ nơi khác, nhắc đúng thông tin "
        "bạn biết và hỏi shop có hỗ trợ giá hoặc ưu đãi không."
    ),
    "inventory_runs_out_at_close": (
        "Ở cuộc muốn đặt hàng, nêu lựa chọn hiện tại và hỏi còn hàng không. "
        "Chỉ nhắc tình trạng hàng trước đây khi lịch sử phía khách có nêu."
    ),
}

INPUT_MODE_PROMPT_PATH = PROMPTS_DIR / "customer_input_modes_v2.txt"
INPUT_MODE_PROMPT = INPUT_MODE_PROMPT_PATH.read_text(encoding="utf-8").strip()
ASR_SYSTEM_PROMPT = (
    "Bạn biến đổi từng lượt trong clean_customer_turns theo input_mode và teencode_level của payload, "
    "theo đúng quy tắc bên dưới. Không viết hội thoại mới. Trả về duy nhất mảng JSON có cùng số phần tử "
    "và đúng thứ tự.\n\n"
    + INPUT_MODE_PROMPT
)


def visible_product_context(call: dict) -> list[dict]:
    """Return customer-visible catalog descriptions without SKU, price, or stock."""
    catalog = json.loads((BTC_DIR / "catalog/products.json").read_text(encoding="utf-8"))
    products = catalog.get("products", [])
    result = []
    for requested in call.get("products", []):
        requested_sku = requested.get("variant_id") or requested.get("sku")

        parent = next((p for p in products if p.get("sku") == requested_sku or any(
            v.get("variant_sku") == requested_sku for v in p.get("variants", [])
        )), None)
        if not parent:
            continue

        public_name = re.sub(r"\s*[—-]\s*NGỪNG BÁN\s*$", "", parent.get("name", ""), flags=re.IGNORECASE)

        details = {k: v for k, v in parent.get("attributes", {}).items() if k in PUBLIC_ATTRIBUTE_KEYS}
        if parent["sku"] == "SKU-SN-CAS":
            # shortcut: catalog lệch SP-SN-02, mở lại khi BTC xác nhận chất liệu.
            details.pop("material", None)

        visible = {
            "name": public_name,
            "brand": parent.get("brand"),
            "category": parent.get("category", "").replace("/", " "),
            "public_details": details,
        }

        variant = next((v for v in parent.get("variants", []) if v.get("variant_sku") == requested_sku), None)
        if variant:
            for key in ("size", "color"):
                if variant.get(key) is not None:
                    visible[key] = COLOR_LABELS.get(variant[key], variant[key]) if key == "color" else variant[key]
        result.append({k: v for k, v in visible.items() if v not in (None, "", {})})

    return result


def customer_facts_for_generation(call: dict, visible_products: list[dict]) -> dict:
    """Replace internal product identifiers with the customer-facing product name."""
    facts = dict(call.get("facts_to_establish", {}))
    sku_to_name = {}
    products = json.loads((BTC_DIR / "catalog/products.json").read_text(encoding="utf-8"))
    for requested, visible in zip(call.get("products", []), visible_products):
        sku_to_name[requested.get("sku")] = visible.get("name")
        if requested.get("variant_id"):
            sku_to_name[requested["variant_id"]] = visible.get("name")
    advised = facts.get("product_advised")
    if advised in sku_to_name:
        facts["product_advised"] = sku_to_name[advised]
    advised_products = facts.get("products_advised")
    if isinstance(advised_products, list):
        facts["products_advised"] = [
            {
                **{key: value for key, value in product.items() if key != "sku"},
                "product_name": sku_to_name.get(product.get("sku"), ""),
            }
            for product in advised_products
            if isinstance(product, dict)
        ]
    payment_labels = {
        "COD": "thanh toán khi nhận hàng (COD)",
        "bank": "chuyển khoản ngân hàng",
        "momo": "thanh toán qua MoMo",
        "zalopay": "thanh toán qua ZaloPay",
    }
    if facts.get("payment") in payment_labels:
        facts["payment"] = payment_labels[facts["payment"]]
    # Drop any additional identifier-shaped slots rather than teach them to the customer simulator.
    for key in list(facts):
        if key.lower() in {"sku", "variant_id", "variant_sku", "product_id"}:
            facts.pop(key)
        elif isinstance(facts[key], str) and facts[key] in sku_to_name:
            facts[key] = sku_to_name[facts[key]]
        elif isinstance(facts[key], str) and "SKU-" in facts[key]:
            facts[key] = customer_facing_story_hint({"story_hint": facts[key]})
    for key in ("requested_variant_color", "preferred_color"):
        if key in facts:
            facts[key] = COLOR_LABELS.get(facts[key], facts[key])
    return facts


def customer_facing_story_hint(call: dict) -> str:
    """Hide catalog identifiers from the customer-turn model, including in story text."""
    story = str(call.get("story_hint", ""))
    catalog = json.loads(
        (BTC_DIR / "catalog/products.json").read_text(encoding="utf-8")
    ).get("products", [])
    replacements = []
    for product in catalog:
        name = re.sub(
            r"\s*[—-]\s*NGỪNG BÁN\s*$",
            "",
            product.get("name", ""),
            flags=re.IGNORECASE,
        )
        if not name:
            continue
        replacements.append((product.get("sku", ""), name))
        for variant in product.get("variants", []):
            details = [
                f"size {variant['size']}" if variant.get("size") is not None else "",
                f"màu {variant['color']}" if variant.get("color") else "",
            ]
            suffix = ", ".join(item for item in details if item)
            label = f"{name} ({suffix})" if suffix else name
            replacements.append((variant.get("variant_sku", ""), label))
    for identifier, label in sorted(replacements, key=lambda item: len(item[0]), reverse=True):
        if identifier:
            story = story.replace(identifier, label)
    return story


def persona_record(persona_id: str) -> dict:
    data=json.loads((BTC_DIR / "simulator/personas.json").read_text(encoding="utf-8"))
    return next(p for p in data["personas"] if p["persona_id"] == persona_id)


def customer_record(customer_id: str | None, brief: dict) -> dict:
    if not customer_id:
        return {"customer_id": brief.get("customer_id"), "name": brief.get("customer_name"), "honorific": brief.get("honorific")}
    crm = reference_customers()
    return next((c for c in crm if c.get("customer_id") == customer_id), {})


def generation_prompt(persona_id: str, call: dict, scenario_num_calls: int | None = None) -> tuple[str, str]:
    """Return the shared contract plus the selected, rendered customer persona prompt."""
    template = (PROMPTS_DIR / f"{PROMPT_VERSION}.txt").read_text(encoding="utf-8")
    persona = persona_record(persona_id)
    call_index = int(call.get("call_index", 1))
    patience_initial = persona.get("patience_initial", {}).get(f"call_{call_index}")
    public_products = visible_product_context(call)
    customer = customer_record(call.get("customer_id"), {})
    facts = json.dumps(
        customer_facts_for_generation(call, public_products),
        ensure_ascii=False,
        sort_keys=True,
    )
    outline = customer_facing_story_hint(call)
    specific = "Bạn đóng vai khách hàng với phong cách: " + persona.get("style", "") + ". Dùng dữ kiện của cuộc hiện tại khi cần cung cấp; lịch sử nằm trong previous_customer_facts. Mục tiêu: {goal}. Dữ kiện khách có trong cuộc này: {facts}."
    honorific = customer.get("honorific")
    self_pronoun = {"anh": "anh", "chị": "chị", "cô": "cô"}.get(honorific, "mình")
    for key, value in {
        "goal": outline,
        "facts": facts,
        "turn_outline": outline,
    }.items():
        specific = specific.replace("{" + key + "}", str(value))
    persona_context = (
        "\n\nNgữ cảnh persona cho cuộc gọi này (dùng để điều chỉnh cách nói và phản ứng):"
        f"\n- Style: {persona.get('style', '')}"
        f"\n- Patience ban đầu của cuộc gọi: {patience_initial if patience_initial is not None else 'không khai báo'}"
        + (f"\n- Người đang liên hệ trong cuộc gọi này: {customer.get('honorific', '')} {customer.get('name', '')}." if customer.get("name") else "")
        + (f"\n- Cách xưng hô bắt buộc: khách tự xưng ‘{self_pronoun}’, gọi nhân viên là ‘em’; giữ đúng honorific ‘{honorific}’ nếu cần xưng hô." if honorific else "")
    )
    product_context = (
        "\n\nMô tả sản phẩm công khai khách có thể biết từ website/bài đăng "
        "(chỉ dùng tên và đặc điểm dưới đây; khách không biết SKU):\n"
        + json.dumps(public_products, ensure_ascii=False)
        + "\nKhông tự thêm thuộc tính, giá, khuyến mãi, tồn kho hoặc kết quả tra cứu."
        if public_products else ""
    )
    # Persona instructions shape customer behavior; shared constraints retain the
    # customer-only output contract and prohibit invented/unsafe facts.
    system = (
        f"{specific}{persona_context}{product_context}\n\nQuy tắc chung bắt buộc:\n{template}"
        "\n\n`customer_turns` luôn là bản chuẩn tự nhiên, có dấu. Không tạo teencode hoặc lỗi ASR ở đây; "
        "các biến thể được tạo riêng trong `customer_turns_asr`."
    )
    digest = hashlib.sha256(
        json.dumps({"version": PROMPT_VERSION, "system": system}, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    return system, digest


def structured_previous_summary(brief: dict, call_index: int) -> dict:
    previous=[]
    current = next(c for c in brief["calls"] if c["call_index"] == call_index)
    current_customer_id = current.get("customer_id", brief.get("customer_id"))
    for call in brief.get("calls", []):
        if call["call_index"] >= call_index: break
        if current_customer_id and call.get("customer_id", brief.get("customer_id")) != current_customer_id:
            continue
        visible = visible_product_context(call)
        previous.append({
            "facts_established_by_customer": customer_facts_for_generation(call, visible),
            "call_date": call.get("call_date"),
            "customer_story": customer_facing_story_hint(call),
            "visible_products": visible,
        })
    return {"calls": previous}


def generation_payload(brief: dict, call_index: int) -> dict:
    """Build the structured user message, including per-call persona context."""
    call = next(c for c in brief["calls"] if c["call_index"] == call_index)
    persona = persona_record(brief["persona_id"])
    customer = customer_record(call.get("customer_id"), brief)
    visible_products = visible_product_context(call)
    facts_established = customer_facts_for_generation(call, visible_products)
    return {
        "persona": {
            "persona_id": persona["persona_id"],
            "style": persona.get("style", ""),
            "patience_initial": persona.get("patience_initial", {}).get(f"call_{call_index}"),
        },
        "caller_identity": {
            "name": customer.get("name"),
            "honorific": customer.get("honorific"),
            "must_identify_as_this_person": call.get("introduce_on_first_turn", False),
        },
        "call_date": call_dates_by_index(brief["calls"])[call_index].isoformat(),
        **(
            {"expected_customer_turns": call["expected_customer_turns"]}
            if call.get("expected_customer_turns") is not None
            else {}
        ),
        "story_hint": customer_facing_story_hint(call),
        "hard_case_context": [
            CUSTOMER_HARD_CASE_CONTEXT[tag]
            for tag in dict.fromkeys(brief.get("hard_case_tags", []))
        ],
        "closing_intent": {
            "chot_don": "Khách muốn đặt sản phẩm sau khi làm rõ thông tin cần thiết.",
            "hen_goi_lai": "Khách cần thêm thời gian và muốn được liên hệ lại.",
            "chuyen_may": "Khách muốn gặp người có thẩm quyền cho vấn đề đã nêu.",
        }.get(call.get("expected_outcome"), "Khách tiếp tục yêu cầu theo story_hint."),
        "customer_claims": {
            "seen_promo_codes": call.get("promo_codes_in_play", []),
            "remembered_history": call.get("seed_history", []),
        },
        "facts_established": facts_established,
        "visible_products": visible_products,
        "previous_customer_facts": structured_previous_summary(brief, call_index),
        "channel": call.get("channel", brief.get("channel")),
        "input_mode": call.get("input_mode", "clean"),
        "teencode_level": call.get("teencode_level", "light" if call.get("input_mode") == "chat_teencode" else "none"),
    }


def parse_customer_turns(text: str) -> list[str]:
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip()).strip()
    turns = json.loads(text)
    if not isinstance(turns, list) or not 4 <= len(turns) <= 8:
        raise ValueError("customer_turns must contain 4-8 customer turns")
    if any(not isinstance(turn, str) or not turn.strip() for turn in turns):
        raise ValueError("customer_turns must be a JSON array of non-empty strings")
    return [turn.strip() for turn in turns]


def generate_turn_array(system: str, payload: dict, *, seed: int, dry_run: bool, expected_count: int | None = None, validation_call: dict | None = None, exchanges: list[dict] | None = None) -> list[str]:
    """Retry malformed model output with a deterministic validation repair prompt."""
    if expected_count is not None and (
        isinstance(expected_count, bool)
        or not isinstance(expected_count, int)
        or not 4 <= expected_count <= 8
    ):
        raise ValueError("expected_customer_turns must be an integer from 4 to 8")
    last_error = "unknown output error"
    validation = validation_call or payload
    facts = payload.get("facts_established", {})
    required_address = facts.get("customer_address_to_confirm") if facts.get("address_confirmed") is True else None
    for attempt in range(3):
        request = {key: value for key, value in payload.items() if key not in {"expected_outcome", "expected_agent_behavior", "success_if", "must_not_ask", "must_carry_over", "ground_truth_facts", "memory_expectation"}}
        if attempt:
            count_instruction = (
                f"đúng {expected_count} lượt khách"
                if expected_count is not None
                else "từ 4 đến 8 lượt khách"
            )
            request["format_correction"] = (
                f"Lần trước không hợp lệ: {last_error}. Hãy tạo lại duy nhất một JSON array "
                f"gồm {count_instruction}, không thiếu hoặc thừa phần tử."
            )
            if required_address:
                request["format_correction"] += (
                    " Trong một lượt khách, phải xác nhận nguyên văn địa chỉ giao hàng sau, "
                    f"không sửa, rút gọn hay bỏ dấu: “{required_address}”."
                )
            if validation.get("expected_outcome") == "chot_don":
                order_values = []
                if facts.get("quantity") is not None:
                    order_values.append(f"số lượng {facts['quantity']}")
                if facts.get("payment"):
                    order_values.append(f"thanh toán {facts['payment']}")
                if facts.get("requested_variant_size") is not None:
                    order_values.append(f"size {facts['requested_variant_size']}")
                if facts.get("requested_variant_color"):
                    order_values.append(f"màu {facts['requested_variant_color']}")
                if order_values:
                    request["format_correction"] += (
                        " In one natural customer turn, explicitly say: "
                        + ", ".join(order_values)
                        + ". Do not omit any listed value."
                    )
                if required_address:
                    request["format_correction"] += (
                        f" Nhắc lại nguyên văn địa chỉ này trong lời khách: “{required_address}”."
                    )
                if "product" in last_error:
                    product_names = [
                        product.get("name")
                        for product in payload.get("visible_products", [])
                        if product.get("name")
                    ]
                    if product_names:
                        request["format_correction"] += (
                            " Name the exact customer-facing product in a customer turn: "
                            + ", ".join(product_names)
                            + "."
                        )
                if "order_intent" in last_error:
                    request["format_correction"] += (
                        " Make the final customer turn clearly and positively say that the customer "
                        "wants to place the order; for example: ‘Mình chốt đơn theo thông tin vừa xác nhận, "
                        "lên đơn giúp mình nhé.’ Do not phrase it as hesitation or refusal."
                    )
        text = complete(
            system,
            json.dumps(request, ensure_ascii=False, sort_keys=True),
            seed=seed + attempt,
            temperature=0 if not attempt else 0.5,
            dry_run=dry_run,
        )
        if exchanges is not None:
            exchanges.append({"system": system, "request": request, "response": text,
                              "seed": seed + attempt, "dry_run": dry_run})
        try:
            turns = parse_customer_turns(text)
            if expected_count is not None and len(turns) != expected_count:
                raise ValueError(f"expected {expected_count} turns, got {len(turns)}")
            if required_address and required_address not in " ".join(turns):
                raise ValueError("customer turns must include the exact CRM delivery address to confirm")
            missing_order_details = missing_customer_order_details(
                validation, turns, payload.get("visible_products", [])
            )
            if missing_order_details:
                raise ValueError(
                    "customer turns must establish order details: "
                    + ", ".join(missing_order_details)
                )
            return turns
        except (ValueError, json.JSONDecodeError) as exc:
            last_error = str(exc)
    raise ValueError(f"model output invalid after 3 attempts: {last_error}")


def make_asr_turns(
    clean_turns: list[str],
    *,
    seed: int,
    dry_run: bool,
    input_mode: str = "asr_transcript",
    teencode_level: str = "light",
    text_style: str = "standard",
    exchanges: list[dict] | None = None,
) -> list[str]:
    """Create the declared ASR/teencode input variant (no audio is synthesized)."""
    if dry_run:
        if input_mode == "chat_teencode":
            replacements = [("không", "ko"), ("được", "đc"), ("mình", "mk"), ("sản phẩm", "sp")]
            if teencode_level == "heavy":
                replacements += [("bao nhiêu", "bnhiu"), ("gì", "j"), ("vậy", "z")]
            result = []
            for turn in clean_turns:
                for source, target in replacements:
                    turn = re.sub(rf"\b{re.escape(source)}\b", target, turn, count=1, flags=re.IGNORECASE)
                result.append(turn)
            if text_style == "unaccented":
                import unicodedata
                result = ["".join(c for c in unicodedata.normalize("NFD", turn.replace("đ", "d").replace("Đ", "D")) if unicodedata.category(c) != "Mn") for turn in result]
            elif text_style == "vi_en":
                result = [turn.replace("giao hàng", "ship").replace("đặt hàng", "order").replace("giảm giá", "sale") for turn in result]
            return result
        if input_mode == "asr_transcript":
            return [re.sub(r"[.!?,;:…]+", "", turn).lower().strip() for turn in clean_turns]
        return list(clean_turns)

    variants = generate_turn_array(
        ASR_SYSTEM_PROMPT,
        {
            "input_mode": input_mode,
            "teencode_level": teencode_level,
            "text_style": text_style,
            "clean_customer_turns": clean_turns,
        },
        seed=seed + 1,
        dry_run=False,
        expected_count=len(clean_turns),
        exchanges=exchanges,
    )
    validate_text_variants(clean_turns, variants)
    system = (
        "Kiểm tra tương đương nghĩa từng cặp lời khách. Bảo toàn ý định, phủ định, sản phẩm, "
        "size/màu, số lượng, giá, SĐT, địa chỉ và ngày giờ. Chỉ cho phép thay cách viết, "
        "teencode, không dấu, Việt–Anh và lỗi ASR nhẹ khôi phục được. "
        'Trả JSON {"equivalent":[true|false,...]}, một giá trị cho mỗi cặp.'
    )
    payload = {"pairs": list(zip(clean_turns, variants))}
    response = complete(system, json.dumps(payload, ensure_ascii=False),
                        seed=seed + 2, temperature=0, dry_run=False)
    if exchanges is not None:
        exchanges.append({"system": system, "request": payload, "response": response,
                          "seed": seed + 2, "dry_run": False})
    result = json.loads(response)
    if (not isinstance(result, dict) or result.get("equivalent") != [True] * len(clean_turns)
            or any(type(value) is not bool for value in result["equivalent"])):
        raise ValueError("Biến thể text chưa bảo toàn nghĩa, cần sinh lại và review")
    return variants


def validate_text_variants(clean: list[str], variants: list[str]) -> None:
    """Chặn mất/đổi số và phủ định trước bước đối chiếu ngữ nghĩa bằng model/người."""
    from ..validation.order_readiness import _normalized

    if len(clean) != len(variants):
        raise ValueError("Biến thể text khác số lượt")
    for original, variant in zip(clean, variants):
        numbers = lambda text: [re.sub(r"\D", "", value) for value in re.findall(r"\d+(?:[.,]\d+)*", text)]
        if numbers(original) != numbers(variant):
            raise ValueError("Biến thể text thay đổi con số hoặc thứ tự thực thể")
        normalize = lambda text: re.sub(r"\b(?:ko|k|hok)\b", "khong", _normalized(text))
        negatives = lambda text: re.findall(r"\b(?:khong|chua|chang)\b", normalize(text))
        if negatives(original) != negatives(variant):
            raise ValueError("Biến thể text thay đổi phủ định")


def run(
    brief: dict,
    call_index: int,
    seed: int,
    dry_run: bool,
    raw_dir: Path | None = None,
) -> Path:
    call=next(c for c in brief["calls"] if c["call_index"] == call_index)
    call = {**call, "customer_id": call.get("customer_id", brief.get("customer_id"))}
    scenario_num_calls = len(brief["calls"])
    prompt, prompt_digest = generation_prompt(brief["persona_id"], call, scenario_num_calls)
    payload = generation_payload(brief, call_index)
    # customer_turns is the canonical clean text; ASR-style text is generated
    # separately from this exact turn list below.
    payload["input_mode"] = "clean"
    payload["teencode_level"] = "none"
    payload_json = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    payload_digest = hashlib.sha256(payload_json.encode("utf-8")).hexdigest()
    exchanges: list[dict] = []
    customer_turns = generate_turn_array(
        prompt,
        payload,
        seed=seed,
        dry_run=dry_run,
        expected_count=call.get("expected_customer_turns"),
        validation_call=call,
        exchanges=exchanges,
    )
    requested_mode = call.get("input_mode", "clean")
    customer_turns_asr = make_asr_turns(
        customer_turns,
        seed=seed,
        dry_run=dry_run,
        input_mode=requested_mode,
        teencode_level=call.get("teencode_level", "light"),
        text_style=call.get("text_style", "standard"),
        exchanges=exchanges,
    ) if requested_mode in {"chat_teencode", "asr_transcript"} else None
    result={
        "brief_id": brief["brief_id"], 
        "call_index": call_index, 
        "customer_turns": customer_turns, 
        "model_exchanges": exchanges,
        "generation_meta":{
            "provider":"dry-run" if dry_run else PROVIDER,
            "prompt_version":PROMPT_VERSION,
            "prompt_digest":prompt_digest,
            "asr_prompt_digest":hashlib.sha256(ASR_SYSTEM_PROMPT.encode("utf-8")).hexdigest(),
            "payload_digest":payload_digest,
            "input_mode":requested_mode,
            "text_style": call.get("text_style", "standard"),
            "semantic_validation": "model_checked_pending_human_review" if customer_turns_asr and not dry_run else "not_measured",
            "teencode_level": call.get("teencode_level", "light") if requested_mode != "clean" else "none",
            "asr_input_digest":hashlib.sha256(json.dumps(customer_turns,ensure_ascii=False).encode("utf-8")).hexdigest(),
            "format_repair_attempts_max":3,
            "model":"dry-run" if dry_run else MODEL,
            "seed":seed,
            "asr_seed":seed + 1,
            "dry_run":dry_run
        }
    }
    if customer_turns_asr is not None:
        result["customer_turns_asr"] = customer_turns_asr
    output_dir = raw_dir or RAW_DIR
    output_dir.mkdir(parents=True, exist_ok=True)
    out=output_dir / f"{brief['brief_id']}_c{call_index}.json"
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def main() -> None:
    ap=argparse.ArgumentParser()
    ap.add_argument("--brief", required=True)
    ap.add_argument("--call", type=int, required=True)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--raw-dir", type=Path)

    args=ap.parse_args()

    brief=json.loads(Path(args.brief).read_text(encoding="utf-8"))
    print(run(brief, args.call, args.seed, args.dry_run, args.raw_dir))


if __name__ == "__main__": main()
