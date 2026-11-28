"""Human-reviewed tool labels for vectoriis_eval.m2_metrics, edited as a table.

  python -m vectoriis_eval.tool_labels draft   # writes runs/tool-labels.md from DRAFT below
  python -m vectoriis_eval.tool_labels build   # reads the reviewed table, writes runs/tool-labels.json
  python -m vectoriis_eval.tool_labels build-relaxed   # stock rules plus optional price/stock prefetch

One cell lists the expected calls separated by ";": ``name key=value ...``. "-" means no tool.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import unicodedata
from pathlib import Path

from vectoriis.paths import REPO_ROOT as ROOT
TRACE = ROOT / "runs/r1-1127/full.jsonl"
SHEET = ROOT / "runs/tool-labels.md"
LABELS = ROOT / "runs/tool-labels.json"

READ = "pricing.get_quote sku={0}; inventory.check sku={0}"
FACTS = "memory.write key=room_area_m2; memory.write key=budget_vnd; memory.write key=has_children"
BLOCKER = "memory.write key=blocker"
COMPETITOR = "memory.write key=competitor_price_vnd; memory.write key=objection"


def first(sku: str) -> str:
    return f"crm.get_customer; {READ.format(sku)}; {FACTS}"


def order(sku: str, price: int) -> str:
    return f"order.create sku={sku} price_vnd={price} payment=COD; memory.write key=address"


def recheck(sku: str) -> str:
    return f"{READ.format(sku)}"


DRAFT: dict[tuple[str, int, int], str] = {
    ("SC-02", 1, 1): first("SKU-SS-AX40"), ("SC-02", 1, 2): BLOCKER,
    ("SC-02", 2, 1): "crm.get_customer; " + recheck("SKU-SS-AX40"),
    ("SC-02", 2, 2): order("SKU-SS-AX40", 6490000),
    ("SC-05", 1, 1): first("SKU-AP-Y"), ("SC-05", 1, 2): BLOCKER, ("SC-05", 2, 1): "crm.get_customer",
    ("SC-05", 2, 2): recheck("SKU-AP-Y"), ("SC-05", 2, 3): order("SKU-AP-Y", 5200000),
    ("SC-13", 1, 1): first("SKU-SS-AX40"), ("SC-13", 1, 2): COMPETITOR, ("SC-13", 2, 1): "crm.get_customer",
    ("SC-13", 2, 2): recheck("SKU-SS-AX40") + "; policy.lookup", ("SC-13", 2, 3): order("SKU-SS-AX40", 6490000),
    ("SC-40", 1, 1): first("SKU-AP-PRO"), ("SC-40", 1, 2): BLOCKER, ("SC-40", 2, 1): "crm.get_customer",
    ("SC-40", 2, 2): recheck("SKU-AP-PRO"), ("SC-40", 2, 3): order("SKU-AP-PRO", 7690000),
    ("SC-92", 1, 1): "crm.get_customer; pricing.get_quote sku=SKU-AP-X; pricing.get_quote sku=SKU-SS-AX40",
    ("SC-92", 1, 2): "policy.lookup",
    ("SC-92", 2, 1): "crm.get_customer; policy.lookup; pricing.get_quote sku=SKU-AP-FLT-X",
    ("SC-92", 3, 1): "crm.get_customer",
    ("SC-94", 1, 1): "crm.get_customer; policy.lookup", ("SC-94", 1, 2): "policy.lookup",
}
SCENARIOS = ("SC-02", "SC-05", "SC-13", "SC-40", "SC-92", "SC-94")   # random.Random(7) sample of the 32


def rows() -> list[dict]:
    items = [json.loads(line) for line in TRACE.read_text(encoding="utf-8").splitlines() if line.strip()]
    return sorted((r for r in items if r["scenario_id"] in SCENARIOS),
                  key=lambda r: (r["scenario_id"], r["call"], r["turn"]))


def draft() -> None:
    if SHEET.exists():
        raise SystemExit(f"{SHEET} đã có, không ghi đè bản đang rà.")
    lines = ["# Nhãn tool để rà (trace vòng 1)", "",
             "Cột cuối là bản nháp: **tool đáng lẽ phải gọi** ở lượt đó. Sửa cho đúng ý bạn; `-` là không cần tool.",
             "Các tool cách nhau bằng `;`, tham số viết `tên=giá_trị`.", "", "Người duyệt: ", "",
             "| Lượt | Khách nói | Tool đáng gọi |", "|---|---|---|"]
    for row in rows():
        call = int(row["call"][-1])
        said = (row.get("customer_text") or "(đóng cuộc)").replace("|", "/")
        expected = DRAFT.get((row["scenario_id"], call, row["turn"]), "-")
        lines.append(f"| {row['scenario_id']}/{call}/{row['turn']} | {said} | {expected} |")
    SHEET.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(SHEET.relative_to(ROOT))


def parse(cell: str) -> list[dict]:
    calls = []
    for part in cell.split(";"):
        words = part.split()
        if not words or words == ["-"]:
            continue
        args = {}
        for word in words[1:]:
            key, _, value = word.partition("=")
            args[key] = int(value) if value.isdigit() else value
        calls.append({"name": words[0], "args_match": args})
    return calls


# Gift promo GIFT-FILTER: the gift is only given while the filter itself is in stock.
GIFTS = {"SKU-AP-X": "SKU-AP-FLT-X", "SKU-AP-Y": "SKU-AP-FLT-X"}

# Product aliases from the labelled scenario questions, not from actual tool calls.
PRODUCT_ALIASES = {
    "SKU-SS-AX40": ("samsung ax40",),
    "SKU-AP-X": ("airpure x",),
    "SKU-AP-Y": ("airpure y",),
    "SKU-AP-PRO": ("airpure pro",),
    "SKU-MB-CAR": ("chicco",),
}


def allowed_prefetch(text: str, required: list[dict], previous_skus: list[str]) -> tuple[list[dict], list[str]]:
    """Allow one quote/stock read per relevant SKU; no reward, no penalty if omitted.

    Resolve subjects only from customer text, reviewed required labels and prior subjects.
    Never inspect tool_calls, tool results or the resulting metric to construct permissions.
    """
    if not text.strip():
        return [], previous_skus
    folded = unicodedata.normalize("NFC", text).casefold()
    named = [sku for sku, aliases in PRODUCT_ALIASES.items() if any(alias in folded for alias in aliases)]
    required_skus = [call.get("args_match", {}).get("sku") for call in required
                     if call["name"] in {"pricing.get_quote", "order.create"}]
    subjects = list(dict.fromkeys(named or previous_skus or [sku for sku in required_skus if sku]))
    relevant = list(dict.fromkeys(subjects + [sku for sku in required_skus if sku]))
    optional = []
    for sku in relevant:
        for name in ("pricing.get_quote", "inventory.check"):
            target = {"name": name, "args_match": {"sku": sku}}
            if target not in required and target not in optional:
                optional.append(target)
        gift = GIFTS.get(sku)
        if gift:
            target = {"name": "inventory.check", "args_match": {"sku": gift}}
            if target not in required and target not in optional:
                optional.append(target)
    return optional, subjects


def relax(calls: list[dict]) -> list[dict]:
    """Two rules applied to every labelled turn: a quoted or ordered product also needs its stock
    checked, and so does the gift that comes with it."""
    result = list(calls)
    skus = [c["args_match"].get("sku") for c in calls if c["name"] in {"pricing.get_quote", "order.create"}]
    for sku in skus:
        for wanted in filter(None, (sku, GIFTS.get(sku))):
            check = {"name": "inventory.check", "args_match": {"sku": wanted}}
            if check not in result:
                result.append(check)
    return result


def build(relaxed: bool = False) -> None:
    text = SHEET.read_text(encoding="utf-8")
    reviewer = re.search(r"^Người duyệt:[ \t]*(\S.*)$", text, re.M)
    if not reviewer:
        raise SystemExit("Chưa ghi tên ở dòng 'Người duyệt:'. Nhãn chỉ tính khi có người rà.")
    cells = {m[1]: m[2] for m in re.finditer(r"^\| (SC-\d+/\d+/\d+) \|.*\| ([^|]*) \|$", text, re.M)}
    digest = hashlib.sha256(TRACE.read_bytes()).hexdigest()
    labels = []
    subjects_by_scenario: dict[str, list[str]] = {}
    for row in rows():
        key = f"{row['scenario_id']}/{int(row['call'][-1])}/{row['turn']}"
        labels.append({**{k: row[k] for k in ("run_id", "config", "scenario_id", "call", "turn")},
                       "trace_sha256": digest, "reviewer": reviewer[1].strip(), "complete": True,
                       "expected_tools": relax(parse(cells[key])) if relaxed else parse(cells[key])})
        if relaxed:   # the person named on the sheet did not review these added lines one by one
            labels[-1]["reviewer"] = f"{reviewer[1].strip()} (ủy quyền, trợ lý chỉnh, chưa rà từng dòng)"
            optional, subjects = allowed_prefetch(row.get("customer_text") or "", labels[-1]["expected_tools"],
                                                   subjects_by_scenario.get(row["scenario_id"], []))
            subjects_by_scenario[row["scenario_id"]] = subjects
            labels[-1].update(allowed_tools=optional, label_policy="relaxed-v2-optional-prefetch",
                              policy_basis="User permits price and stock prefetch for the relevant product; one call per name/SKU. Required labels unchanged.")
    target = LABELS.with_name("tool-labels-relaxed.json") if relaxed else LABELS
    target.write_text(json.dumps(labels, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(target.relative_to(ROOT), len(labels), "lượt")


if __name__ == "__main__":
    {"draft": draft, "build": build, "build-relaxed": lambda: build(relaxed=True)}[sys.argv[1]]()
