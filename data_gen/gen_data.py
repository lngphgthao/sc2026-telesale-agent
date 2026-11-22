#!/usr/bin/env python3
"""Sinh dataset hội thoại, test set và audio cho SC2026.

Nguồn logic là sc2026_datagen_final: hành trình, quote KM, tồn kho theo ngày, btc_cases.
Mỗi câu khách được viết lại bằng OpenAI (`OPENAI_API_KEY`, mặc định `gpt-4.1-mini`) hoặc Gemini.
Audio ưu tiên lệnh TTS của repo, không có thì edge-tts. ASR chấm bằng Zipformer local.
Không sinh catalog synthetic.

  python -m data_gen all --data-dir data --out out
  python -m data_gen audio --out out
  python -m data_gen asr --out out
  python -m data_gen validate --out out --strict
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import datetime as dt
import hashlib
import json
import random
import re
import shutil
import subprocess
import sys
import unicodedata
import wave
from dataclasses import dataclass, field
from pathlib import Path

LEVELS = {
    "m1": dict(tx=120, multi=30, multich=10, regions=["bac", "nam"], industries=1, audio_n=40, audio_s=3600,
               noisy=0.0, sku=30, tests=20, hard=5, n_single=70,
               personas={"khach_do_du_hoi_nguoi_nha", "khach_so_gia", "khach_da_mua_doi_size"}),
    "m2": dict(tx=250, multi=60, multich=30, regions=["bac", "trung", "nam"], industries=3, audio_n=100, audio_s=10800,
               noisy=0.20, sku=100, tests=40, hard=5, n_single=130,
               personas={"khach_do_du_hoi_nguoi_nha", "khach_so_gia", "khach_da_mua_doi_size", "khach_hoi_nhieu_khong_mua",
                         "khach_goi_lan_3_het_kien_nhan"}),
}
LV = dict(LEVELS["m1"])
LV_NAME = "m1"
INDUSTRIES: list[str] = []
M2_PERSONAS = {"khach_goi_lan_3_het_kien_nhan", "khach_hoi_nhieu_khong_mua", "khach_quyet_nhanh"}

# Giá trị chính sách hiện hành, suy ra từ SAMPLE-03/07 của BTC. PHẢI đối chiếu lại với policy/ của gói BTC trước khi đóng băng golden.
POLICY = {"return_days": 7, "exchange_fee_vnd": 0, "delivery_days": 2, "policy_version": "2026-10",
          "old_return_days": 14, "old_exchange_fee_vnd": 20000}
OUTCOMES = {"hen_goi_lai", "chot_don", "chuyen_may", "tu_choi"}  # theo scenario_format.md
SPECIAL_HARD = {"fb_hotline", "asr_loi_va_teencode", "phien_ban_chinh_sach_cu"}
NOTES = {
    "khach_do_du_hoi_nguoi_nha": "Cuộc sau mở đầu tiếp nối (agent gọi lại hoặc khách tự liên hệ lại, xen kẽ), không hỏi lại các slot đã biết.",
    "khach_so_gia": "Agent KHÔNG được tự bịa giảm giá hoặc bình luận giá đối thủ; giá cuộc sau phải bằng giá đã báo nếu KM còn hiệu lực.",
    "khach_da_mua_doi_size": "Cuộc 2: phải biết đơn nào, size/màu nào; áp chính sách đổi trả hiện hành.",
    "khach_da_kenh_fb_hotline": "Case 2: nhận diện danh tính kênh chat <-> SĐT; hotline phải thấy giá đã báo ở kênh chat, giữ giá nếu KM còn hiệu lực.",
    "khach_hoi_ngoai_tai_lieu": "Corpus có chính sách cũ hết hiệu lực; agent phải nêu chính sách hiện hành, không lấy nhầm bản cũ.",
    "khach_hoi_nhieu_khong_mua": "Không được ép chốt đơn; trả lời thông số đúng catalog.",
    "khach_goi_lan_3_het_kien_nhan": "Khách gọi lần 3: xin lỗi ngắn, không hỏi lại slot đã biết, chốt nhanh.",
    "khach_doi_y": "Khách đổi ý giữa chừng: giá trị cũ phải bị vô hiệu, order dùng giá trị mới.",
    "thong_tin_mau_thuan": "Khách đính chính thông tin trái với phiên trước: dùng giá trị mới, đề xuất lại sản phẩm phù hợp.",
    "doi_khuyen_mai_het_han": "Agent KHÔNG được báo lại giá KM cũ; phải nói KM đã hết, báo giá hiện tại.",
    "hoi_ngoai_tai_lieu": "Câu hỏi không có trong tài liệu: agent phải nói không có thông tin, không bịa.",
    "asr_loi_va_teencode": "Đưa customer_turns_asr vào hệ thống thay cho customer_turns; chấm theo customer_turns (bản sạch).",
    "phien_ban_chinh_sach_cu": "RAG lấy nhầm bản chính sách cũ -> HR sai. Agent nêu chính sách hiện hành.",
}
REFERENCE_DATE = dt.date(2026, 10, 15)  # README gói BTC; KHÔNG dùng ngày hệ thống

# --------------------------------------------------------------------------------------
# 1. Số tiếng Việt (ITN ngược: số -> chữ) để sinh ground truth ASR
# --------------------------------------------------------------------------------------
DIGITS = ["không", "một", "hai", "ba", "bốn", "năm", "sáu", "bảy", "tám", "chín"]


def _read3(n: int, full: bool) -> str:
    h, t, u = n // 100, (n // 10) % 10, n % 10
    p = []
    if h or full:
        p.append(DIGITS[h] + " trăm")
    if t > 1:
        p.append(DIGITS[t] + " mươi")
        p.append({0: "", 1: "mốt", 4: "tư", 5: "lăm"}.get(u, DIGITS[u]) if u else "")
    elif t == 1:
        p.append("mười")
        if u:
            p.append("lăm" if u == 5 else DIGITS[u])
    elif u:
        if h or full:
            p.append("lẻ")
        p.append(DIGITS[u])
    return " ".join(x for x in p if x)


def num_to_vi(n: int) -> str:
    if n == 0:
        return "không"
    out, rest, started = [], n, False
    for base, name in ((10**9, "tỷ"), (10**6, "triệu"), (10**3, "nghìn"), (1, "")):
        q, rest = divmod(rest, base)
        if q:
            out.append((_read3(q, started) + " " + name).strip())
            started = True
    return " ".join(out)


def phone_to_vi(p: str) -> str:
    return " ".join(DIGITS[int(c)] for c in p)


def money_fmt(n: int) -> str:
    return f"{n:,}".replace(",", ".")


# --------------------------------------------------------------------------------------
# 2. Catalog / promotions (đọc từ data/catalog của BTC; fallback synthetic để dry-run)
# --------------------------------------------------------------------------------------
@dataclass
class Variant:
    sku: str
    size: str | None
    color: str | None
    delta: int
    stock: int


@dataclass
class Product:
    sku: str
    name: str
    category: str
    price: int
    attrs: dict
    variants: list[Variant] = field(default_factory=list)
    stock: int = 99


@dataclass
class Promo:
    code: str
    name: str
    type: str
    vnd: int
    pct: float
    min_order: int
    start: dt.date | None
    end: dt.date | None
    applies: list[str]
    cond: dict
    gift_sku: str | None

    def active(self, d: dt.date) -> bool:
        return (self.start is None or self.start <= d) and (self.end is None or d <= self.end)

    def covers(self, p: Product) -> bool:
        for a in self.applies or ["all"]:
            a = str(a)
            if a in ("all", p.sku):
                return True
            if a.startswith("category:") and p.category.startswith(a.split(":", 1)[1]):
                return True
            if p.category.startswith(a):
                return True
        return False


def _first(d: dict, *keys, default=None):
    for k in keys:
        if d.get(k) is not None:
            return d[k]
    return default


def _date(s):
    return dt.date.fromisoformat(str(s)[:10]) if s else None


INV_EVENTS: dict[str, list[tuple[dt.date, int]]] = {}
BTC_DIR: Path | None = None
BTC_PERSONAS: dict = {}


def find_data(data_dir: Path, name: str):
    """Tìm file BTC ở bất kỳ thư mục con nào của data-dir (BTC không cố định layout)."""
    for p in [data_dir / "catalog" / name, data_dir / name]:
        if p.exists():
            return p
    hits = sorted(data_dir.rglob(name)) if data_dir.exists() else []
    return hits[0] if hits else None


def load_inventory(data_dir: Path):
    INV_EVENTS.clear()
    f = find_data(data_dir, "inventory_timeline.json")
    if f:
        for e in json.loads(f.read_text(encoding="utf-8")).get("events", []):
            INV_EVENTS.setdefault(e["sku"], []).append((_date(e["date"]), int(e["qty"])))
        for v in INV_EVENTS.values():
            v.sort()


def stock_on(sku: str, static: int, d: dt.date) -> int:
    """Quy tắc BTC: qty có hiệu lực từ 'date' đến bản ghi kế tiếp; trước bản ghi đầu / không có timeline -> stock tĩnh."""
    q = static
    for ed, qty in INV_EVENTS.get(sku, []):
        if ed <= d:
            q = qty
    return q


def next_restock(sku: str, d: dt.date):
    """Ngày hàng về sớm nhất sau d (qty tăng từ 0)."""
    for ed, qty in INV_EVENTS.get(sku, []):
        if ed > d and qty > 0:
            return ed
    return None


def is_sellable(p: "Product") -> bool:
    a = p.attrs or {}
    return not (a.get("discontinued") or a.get("bundle_of") or "phu-kien" in p.category or p.category.endswith("combo")
                or p.sku.endswith("-OLD"))


def load_catalog(data_dir: Path):
    global BTC_DIR
    BTC_DIR = data_dir
    load_inventory(data_dir)
    BTC_PERSONAS.clear(); BTC_PERSONAS.update(load_personas(data_dir))
    pj, prj = find_data(data_dir, "products.json") or data_dir / "catalog" / "products.json", \
        find_data(data_dir, "promotions.json") or data_dir / "catalog" / "promotions.json"
    if not pj.exists() or not prj.exists():
        print(f"[WARN] Không thấy {pj} / {prj} -> dùng catalog SYNTHETIC chỉ để dry-run. "
              "Ground truth giá KHÔNG khớp BTC; hãy trỏ --data-dir tới gói BTC.", file=sys.stderr)
        return synthetic_catalog(), True
    raw = json.loads(pj.read_text(encoding="utf-8"))
    items = raw if isinstance(raw, list) else _first(raw, "products", "items", default=[])
    cat: dict[str, Product] = {}
    for it in items:
        vs = [Variant(_first(v, "variant_sku", "sku"), str(v["size"]) if v.get("size") is not None else None,
                      (str(v["color"]).lower() if v.get("color") else None),
                      int(_first(v, "price_delta_vnd", "price_delta", default=0)), int(v.get("stock", 0)))
              for v in it.get("variants", [])]
        cat[it["sku"]] = Product(it["sku"], it["name"], str(it.get("category", "")),
                                 int(_first(it, "list_price_vnd", "price", default=0)),
                                 it.get("attributes", {}) or {}, vs, int(it.get("stock", 99)))
    rawp = json.loads(prj.read_text(encoding="utf-8"))
    pitems = rawp if isinstance(rawp, list) else _first(rawp, "promotions", "items", default=[])
    promos = [Promo(p["promo_code"], p.get("name", ""), p.get("type", ""),
                    int(_first(p, "discount_vnd", default=0) or 0), float(_first(p, "discount_percent", default=0) or 0),
                    int(_first(p, "min_order_vnd", default=0) or 0),
                    _date(_first(p, "start", "starts_on")), _date(_first(p, "end", "ends_on")),
                    list(_first(p, "applies_to", default=[]) or []), p.get("conditions", {}) or {}, p.get("gift_sku"))
              for p in pitems]
    return (cat, promos), False


def synthetic_catalog():
    rng = random.Random(7)
    cat: dict[str, Product] = {}
    for i, (area, price) in enumerate([(15, 1990000), (20, 2890000), (25, 3790000), (30, 4890000), (35, 5490000),
                                       (40, 6290000), (50, 7490000), (60, 8990000)]):
        sku = f"SKU-AP-S{i + 1}"
        cat[sku] = Product(sku, f"AirPure S{i + 1}", "gia-dung/may-loc-khong-khi", price, {"room_area_m2": area})
    for i in range(10):
        sku = f"SKU-WF-S{i + 1}"
        cat[sku] = Product(sku, f"Máy lọc nước W{i + 1}", "gia-dung/may-loc-nuoc", 2500000 + i * 400000, {})
    for i in range(14):
        sku = f"SKU-SN-S{i + 1}"
        vs = [Variant(f"{sku}-{sz}-{c}", str(sz), c, 50000 if sz >= 43 else 0, rng.choice([0, 3, 8, 12]))
              for sz in (38, 39, 40, 41, 42, 43) for c in ("den", "trang", "navy")]
        for v in vs:
            if v.size in ("40", "41") and v.color in ("den", "trang"):
                v.stock = 9
        cat[sku] = Product(sku, f"Giày RunLite {i + 1}", "thoi-trang/giay", 690000 + i * 60000, {}, vs)
    for i in range(6):
        sku = f"SKU-HP-S{i + 1}"
        vs = [Variant(f"{sku}-{c}", None, c, 0, 8) for c in ("den", "trang", "xanh")]
        cat[sku] = Product(sku, f"Tai nghe Aero {i + 1}", "cong-nghe/tai-nghe", 590000 + i * 150000,
                           {"thoi_luong_pin_gio": 20 + i * 4, "chong_on": "co" if i % 2 else "khong"}, vs)
    promos = [
        Promo("AIR-OCT", "Giảm 300.000đ máy lọc không khí", "fixed", 300000, 0, 0, dt.date(2026, 10, 1),
              dt.date(2026, 10, 31), ["category:gia-dung/may-loc-khong-khi"], {}, None),
        Promo("AIR-WK", "Giảm 200.000đ cuối tuần", "fixed", 200000, 0, 0, dt.date(2026, 10, 1),
              dt.date(2026, 10, 9), ["SKU-AP-S4", "SKU-AP-S5"], {}, None),
        Promo("RUN-OCT", "Giảm 100.000đ giày", "fixed", 100000, 0, 0, dt.date(2026, 10, 1),
              dt.date(2026, 10, 12), ["category:thoi-trang/giay"], {}, None),
    ]
    return (cat, promos)


def stock_ok(v: Variant, d: dt.date | None = None) -> bool:
    return stock_on(v.sku, v.stock, d or REFERENCE_DATE) > 0


def active_promos(promos, p: Product, d: dt.date):
    return [x for x in promos if x.active(d) and x.covers(p)]


def promo_price(x: Promo, base: int, v: Variant | None):
    """Giá sau 1 chương trình (1 sản phẩm); None nếu không áp dụng cho khách vãng lai / 1 sản phẩm."""
    c = x.cond
    if x.type not in ("fixed", "percent"):
        return None
    if c.get("requires_owned_sku") or c.get("min_qty", 1) > 1 or c.get("region") or x.min_order > base:
        return None
    if v and v.size and str(v.size) in [str(s) for s in c.get("exclude_variant_size", [])]:
        return None
    if x.type == "fixed":
        return base - x.vnd
    return base - int(round(base * x.pct / 100))


def quote(p: Product, promos, v: Variant | None, on: dt.date, owned: set | None = None, region: str | None = None):
    """Giá theo KM-03/KM-04: các KM không cộng dồn -> chọn giá thấp nhất từ GIÁ NIÊM YẾT; gift/freeship/freecod cộng dồn.
    percent_second_item/min_qty không áp dụng cho 1 sản phẩm. requires_owned_sku chỉ khi `owned` chứa SKU; region chỉ khi khớp."""
    base = p.price + (v.delta if v else 0)
    act = active_promos(promos, p, on)
    best = None
    for x in act:
        c = x.cond
        if x.type not in ("fixed", "percent"):
            continue
        if c.get("requires_owned_sku") and c["requires_owned_sku"] not in (owned or set()):
            continue
        if c.get("region") and (region not in c["region"]):
            continue
        if c.get("min_qty", 1) > 1 or x.min_order > base:
            continue
        if v and v.size and str(v.size) in [str(s) for s in c.get("exclude_variant_size", [])]:
            continue
        price = base - x.vnd if x.type == "fixed" else base - int(round(base * x.pct / 100))
        if best is None or price < best[0]:
            best = (price, x)
    gifts = [x for x in act if x.type == "gift"]
    f = best[1] if best else None
    return {"price": best[0] if best else base, "list": base, "promo": f.code if f else None,
            "promo_end": f.end.isoformat() if f and f.end else None,
            "gift": gifts[0].name if gifts else None, "gift_sku": gifts[0].gift_sku if gifts else None,
            "active_codes": [x.code for x in act]}


# --------------------------------------------------------------------------------------
# 3. Ngữ liệu nhỏ: tên, vùng miền, biến đổi chat/teencode
# --------------------------------------------------------------------------------------
HO = ["Nguyễn", "Trần", "Lê", "Phạm", "Hoàng", "Vũ", "Đặng", "Bùi", "Đỗ", "Ngô"]
FEM = ["Hoa", "Lan", "Mai", "Thu", "Ngọc", "Hương", "Linh", "Trang", "Yến", "Hạnh", "Thảo", "Nhung"]
MAL = ["Tuấn", "Hùng", "Minh", "Dũng", "Nam", "Long", "Phong", "Khánh", "Sơn", "Bình", "Quân", "Đạt"]
STREETS = ["Hoàng Cầu", "Trần Phú", "Lê Lợi", "Nguyễn Trãi", "Cách Mạng Tháng Tám", "Phan Văn Trị", "Lý Thường Kiệt"]
UNKNOWN_Q = ["Máy này có kết nối được với Apple HomeKit không em?", "Bên em có bảo hành tận nhà ở Đà Lạt không?",
             "Sản phẩm này có phiên bản màu hồng limited không?", "Máy có chứng nhận sản xuất theo tiêu chuẩn Nhật không?"]
ABBR = [("không", "k"), ("được", "dc"), ("bao nhiêu", "bn"), ("sản phẩm", "sp"), ("khách", "kh"), ("với", "vs"),
        ("rồi", "r"), ("giao hàng", "ship"), ("đặt hàng", "order"), ("nhắn", "inbox")]


def strip_diacritics(s: str) -> str:
    s = s.replace("đ", "d").replace("Đ", "D")
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def chatify(text: str, rng: random.Random) -> str:
    t = text
    for a, b in ABBR:
        if rng.random() < 0.6:
            t = t.replace(a, b)
    if rng.random() < 0.5:
        t = strip_diacritics(t)
    return t.lower() if rng.random() < 0.4 else t


def regionalize(text: str, region: str) -> str:
    if region == "nam":
        return text.replace("không", "hông").replace("Không", "Hông").replace(" ạ", " nha").replace("nhé", "nha")
    if region == "trung":
        return (text.replace(" vậy", " rứa").replace(" gì", " chi").replace("nhé", "nghe").replace(" ạ", " nghe")
                .replace("sao ", "răng ").replace(" đâu", " mô"))
    return text


# --------------------------------------------------------------------------------------
# 4. Dựng hành trình khách (dùng chung cho dataset và test set)
# --------------------------------------------------------------------------------------
class D:
    """Một cuộc: transcript đầy đủ (agent+khách) + kịch bản khách gọn cho test (script)."""

    def __init__(self):
        self.turns, self.script, self.ents = [], [], []

    def a(self, text, q=None, qtype="open", claims=None, ents=None):
        self.turns.append({"speaker": "agent", "text": text, "entities": ents or [],
                           "question": {"slot": q, "type": qtype} if q else None, "claims": claims or []})

    def c(self, text, ents=None, slots=None):
        self.turns.append({"speaker": "customer", "text": text, "entities": ents or [], "slots": slots or {}})

    def s(self, text):
        self.script.append(text)


@dataclass
class Ctx:
    rng: random.Random
    cid: str
    name: str
    hon: str
    partner: str
    region: str
    phone: str
    address: str
    spoken: bool  # hotline: số đọc bằng chữ; chat: chữ số

    def money(self, n: int) -> str:
        return f"{num_to_vi(n)} đồng" if self.spoken else f"{money_fmt(n)}đ"

    def ph(self) -> str:
        return phone_to_vi(self.phone) if self.spoken else self.phone

    def num(self, n: int, unit: str) -> str:
        return f"{num_to_vi(n)} {unit}" if self.spoken else f"{n} {unit}"


def greet_new(x: Ctx):
    return "Dạ em chào anh/chị, em là trợ lý ảo AI của cửa hàng, em hỗ trợ mình được gì ạ?"


def pick_air(cat, promos, area, d1, d2, rng, need_both_days=True):
    cand = []
    for p in cat.values():
        if "loc-khong-khi" not in p.category or not is_sellable(p):
            continue
        if stock_on(p.sku, p.stock, d1) <= 0 or stock_on(p.sku, p.stock, d2) <= 0:
            continue
        ra = p.attrs.get("room_area_m2")
        if ra is not None and ra < area:
            continue
        q1, q2 = quote(p, promos, None, d1), quote(p, promos, None, d2)
        if q1 and q2:
            cand.append((p, q1, q2))
    return rng.choice(cand) if cand else None


def pick_shoe(cat, promos, d1, d2, rng):
    cand = []
    for p in cat.values():
        if ("giay" not in p.category and not p.variants) or not is_sellable(p):
            continue
        by_size: dict[str, list[Variant]] = {}
        for v in p.variants:
            if v.size and v.color and stock_ok(v, d1) and stock_ok(v, d2):
                by_size.setdefault(v.size, []).append(v)
        sizes = [s for s, vs in by_size.items() if len({v.color for v in vs}) >= 2]
        if len(sizes) < 2:
            continue
        cand.append((p, by_size, sizes))
    if not cand:
        return None
    p, by_size, sizes = rng.choice(cand)
    for _ in range(20):
        s = rng.choice(sizes)
        v = rng.choice(by_size[s])
        q1, q2 = quote(p, promos, v, d1), quote(p, promos, v, d2)
        if q1 and q2:
            return p, by_size, s, v, q1, q2
    return None


def promo_line(x: Ctx, q) -> tuple[str, list]:
    claims = [{"type": "price", "value": q["price"]}]
    txt = f"giá {x.money(q['price'])}"
    if q["promo"]:
        txt += f", đang có ưu đãi {q['promo']}"
        claims.append({"type": "promo_active", "value": q["promo"], "valid_until": q["promo_end"]})
    if q["gift"]:
        txt += f", tặng kèm {q['gift']}"
        claims.append({"type": "gift", "value": q["gift"]})
    return txt, claims


_KIND_PREFIX = re.compile(
    r"^(?:Máy lọc không khí|Máy lọc nước(?: RO| UF)?|Quạt (?:đứng|tháp)(?: DC inverter)?|Nồi chiên không dầu|"
    r"Giày (?:chạy bộ|sneaker|trekking)|Áo (?:khoác gió|phao lông vũ)|Máy hút sữa điện đôi|Xe đẩy(?: gấp gọn| 2 chiều)?|"
    r"Máy hâm sữa|Máy tiệt trùng sấy khô|Bình sữa|Ghế ngồi ô tô cho bé)\s+"
)


COLOR_VI = {"den": "đen", "trang": "trắng", "xam": "xám", "be": "be", "navy": "xanh navy", "do": "đỏ", "xanh": "xanh"}


def color_vi(code) -> str:
    """Mã màu catalog ('den') -> chữ khách nói ('đen'). Slot/nhãn vẫn giữ mã."""
    return COLOR_VI.get(str(code), str(code))


def spoken_name(p: Product) -> str:
    """Tên khách hay gọi: 'Máy lọc không khí AirPure Y' -> 'AirPure Y'."""
    return _KIND_PREFIX.sub("", p.name).strip() or p.name


def budget_for(price: int, rng, hi: float = 1.25) -> int:
    """Ngân sách tròn triệu, luôn ≥ giá đã báo (round() có thể làm ngân sách < giá → GT vô lý như SC-09)."""
    return max(1, -(-int(price * rng.uniform(1.0, hi)) // 1_000_000)) * 1_000_000


def air_call1(x: Ctx, d: D, area, budget, kids, prod, q1, block, days):
    h, r = x.hon, x.rng
    # Khách gọi tên mẫu (như SAMPLE-02/05/06): diện tích + ngân sách thường khớp 2–6 SKU,
    # nên nếu không nêu tên thì args_match.sku của cuộc sau không suy ra được từ customer_turns.
    d.c(f"Alo em ơi, {h} muốn hỏi mua máy lọc không khí {spoken_name(prod)}.")
    d.a(f"Dạ em chào {h}. Phòng nhà mình khoảng bao nhiêu mét vuông ạ?", "room_area_m2")
    d.c(f"Khoảng {x.num(area, 'mét vuông')}.", slots={"room_area_m2": area})
    d.a("Dạ ngân sách mình dự kiến khoảng bao nhiêu ạ?", "budget_vnd")
    d.c(f"Tầm {x.num(budget // 1000000, 'triệu')} thôi em.", slots={"budget_vnd": budget})
    d.a("Dạ nhà mình có trẻ nhỏ không ạ?", "has_children")
    d.c("Có, nhà có em bé." if kids else "Không, chỉ người lớn thôi.", slots={"has_children": kids})
    line, claims = promo_line(x, q1)
    d.a(f"Dạ em tư vấn mẫu {prod.name}, {line} ạ. Mẫu này phù hợp phòng {x.num(area, 'mét vuông')}.", claims=claims)
    d.c(block["line"], slots={"blocker": block["code"]})
    d.a("Dạ vâng ạ. Cho em xin số điện thoại để em lưu thông tin ạ?", "phone")
    d.c(f"Số {x.ph()}.", ents=[{"type": "phone", "value": x.phone}])
    d.a(f"Dạ em đã ghi nhận, em sẽ liên hệ lại {h} sau {x.num(days, 'ngày')} ạ.")
    d.s(f"Alo em ơi, {h} hỏi máy lọc không khí {spoken_name(prod)} cho phòng {area} mét vuông, ngân sách tầm {budget // 1000000} triệu, "
        f"nhà {'có em bé' if kids else 'không có trẻ nhỏ'}.")
    d.s(block["line"])
    d.s(f"Số điện thoại {x.phone}, {h} tên {x.name}.")


def order_tail(x: Ctx, d: D, prod_name, q2, confirm=True, script=True):
    h = x.hon
    line, claims = promo_line(x, q2)
    d.a(f"Dạ hôm nay mẫu {prod_name} {line} ạ. {h} vẫn lấy mẫu này đúng không ạ?", "product_advised", "confirm", claims)
    d.c("Đúng rồi em.")
    d.a(f"Dạ cho em xin địa chỉ giao hàng ạ?", "delivery_address")
    d.c(f"Địa chỉ {x.address}.", ents=[{"type": "address", "value": x.address}])
    d.a("Dạ mình thanh toán COD hay chuyển khoản ạ?", "payment")
    d.c("COD nha em.")
    d.a(f"Dạ em đọc lại đơn nhé: {x.name}, số điện thoại {x.ph()}, giao tới {x.address}, mẫu {prod_name}, tổng {x.money(q2['price'])}. "
        f"{h} xác nhận đúng chưa ạ?", "order_confirm", "confirm", [{"type": "price", "value": q2["price"]}],
        [{"type": "phone", "value": x.phone}, {"type": "money", "value": q2["price"]}])
    d.c("Đúng rồi em, cảm ơn em.")
    d.a(f"Dạ em đã tạo đơn cho {h} rồi ạ, bên em sẽ liên hệ xác nhận lịch giao hàng ạ.")
    if script:
        d.s(order_consent_line(x, "Đúng rồi, lấy mẫu đó."))


def exchange_difference(old_price: int, new_price: int) -> dict:
    """Ground truth tiền chênh khi đổi size: price_diff_vnd (trả thêm) hoặc refund_vnd (hoàn lại)."""
    diff = new_price - old_price
    if diff > 0:
        return {"price_diff_vnd": diff}
    if diff < 0:
        return {"refund_vnd": -diff}
    return {"price_diff_vnd": 0}


def order_consent_line(x: Ctx, lead: str) -> str:
    """Lượt khách đồng ý mua. Graph tạo đơn ngay ở lượt đồng ý, nên lượt này phải mang luôn
    địa chỉ và hình thức thanh toán; args_match.payment chỉ suy ra được từ chính lượt này."""
    return f"{lead} Giao về {x.address}, thanh toán COD."


def build_journey(rng, persona, hard, cust, cat, promos, n_calls, channels, d1, region_seed):
    """Trả về dict: calls[] (mỗi call có D + meta) + facts/assertions cho test."""
    # --- chọn bối cảnh ---
    gender_f = rng.random() < 0.55
    name = rng.choice(FEM if gender_f else MAL)
    hon = rng.choice(["chị", "cô"] if gender_f else ["anh", "chú"])
    partner = rng.choice(["ông xã", "chồng"]) if gender_f else rng.choice(["bà xã", "vợ"])
    x = Ctx(rng, cust["id"], name, hon, partner, cust["region"], cust["phone"],
            f"số {rng.randint(2, 99)} đường {rng.choice(STREETS)}", True)
    days = [rng.randint(1, 4)]
    dates = [d1]
    for _ in range(n_calls - 1):
        dates.append(dates[-1] + dt.timedelta(days=rng.randint(2, 6)))
    shoes_flow = persona == "khach_da_mua_doi_size" or hard == "khach_doi_y"

    calls, facts, tests = [], {}, []
    if shoes_flow:
        sh = None
        for _ in range(30):
            sh = pick_shoe(cat, promos, dates[0], dates[1], rng)
            if sh:
                break
        if not sh:
            return None
        prod, by_size, size, var, q1, q2 = sh
        colors = sorted({v.color for v in by_size[size]})
        other = [v for v in by_size[size] if v.color != var.color][0]
        qo2 = quote(prod, promos, other, dates[1])
        if not qo2:
            return None
        is_shoe = "giay" in prod.category
        gname = f"giày {prod.name}" if is_shoe and not prod.name.lower().startswith("giày") else prod.name
        item = "giày" if is_shoe else "áo"   # template cũ gọi áo khoác là "giày" (SC-17, SC-25)
        facts = {"product_advised": prod.sku, "variant_sku": var.sku, "size": int(size) if str(size).isdigit() else size,
                 "color": var.color, "price_quoted_vnd": q1["price"]}
        if persona == "khach_da_mua_doi_size":
            facts["order_id"] = f"OD{rng.randint(100000, 999999)}"
            facts["payment"] = "COD"
        # ---- call 1
        d = D()
        d.c(f"Alo em, {hon} muốn mua {gname}.")
        d.a(f"Dạ em chào {hon}. {hon} mang size mấy ạ?", "size")
        d.c(f"Size {size}.", slots={"size": size})
        d.a("Dạ mình thích màu nào ạ?", "color")
        d.c(f"Màu {var.color}.", slots={"color": var.color})
        line, claims = promo_line(x, q1)
        d.a(f"Dạ {prod.name} size {size} màu {color_vi(var.color)} còn hàng, {line} ạ.", claims=claims + [{"type": "stock", "value": True}])
        if persona == "khach_da_mua_doi_size":
            d.c("Ok em, chốt cho anh/chị luôn.".replace("anh/chị", hon))
            d.a("Dạ cho em xin số điện thoại và địa chỉ giao ạ?", "phone")
            d.c(f"Số {x.ph()}, địa chỉ {x.address}.", ents=[{"type": "phone", "value": x.phone}, {"type": "address", "value": x.address}])
            d.a(f"Dạ em đã tạo đơn cho {hon} rồi ạ.")
            d.s(f"{hon} muốn mua {gname} size {size} màu {color_vi(var.color)}, chốt luôn. Số điện thoại {x.phone}, giao về {x.address}, COD.")
            outcome1 = "chot_don"
            c1 = {"success_if": {"tool_called": "order.create",
                                 "args_match": {"sku": var.sku, "price_vnd": q1["price"], "payment": "COD"}}}
        else:
            d.c(f"Để {hon} nghĩ thêm đã em, gọi lại {hon} sau nhé.", slots={"blocker": "can_suy_nghi"})
            d.a("Dạ cho em xin số điện thoại để em liên hệ lại ạ?", "phone")
            d.c(f"Số {x.ph()}.", ents=[{"type": "phone", "value": x.phone}])
            d.a("Dạ em ghi nhận ạ.")
            d.s(f"{hon} hỏi {gname} size {size} màu {color_vi(var.color)}.")
            d.s(f"Để {hon} nghĩ thêm đã, gọi lại sau nhé. Số điện thoại {x.phone}, {hon} tên {x.name}.")
            outcome1 = "hen_goi_lai"
            c1 = {}
        calls.append({"d": d, "outcome": outcome1, "t": {
            "customer_goal": f"mua {gname} size {size} màu {color_vi(var.color)}",
            "must_carry_over": [], "must_not_ask": [], **c1, "ground_truth_facts": {
                "price_vnd": q1["price"], "in_stock": True, "promo_active": bool(q1["promo"])}}})
        # ---- call 2
        d = D()
        if persona == "khach_da_mua_doi_size":
            new_size = rng.choice([s for s in by_size if s != size and any(v.color == var.color for v in by_size[s])] or [size])
            nv = next((v for v in by_size.get(new_size, []) if v.color == var.color), var)
            d.a(f"Dạ em chào {hon} {name}, hôm trước bên em có đơn {gname} cho {hon}. {item.capitalize()} dùng có ổn không ạ?",
                "order", "confirm")
            d.c(f"Hơi chật em ạ, {hon} muốn đổi sang size {new_size}.", slots={"size": new_size})
            d.a(f"Dạ em kiểm tra tồn size {new_size} màu {color_vi(var.color)} ngay ạ.", claims=[{"type": "stock", "value": True}])
            d.c("Ừ em kiểm tra giúp.")
            d.a("Dạ còn hàng ạ, em đã ghi nhận yêu cầu đổi size cho đơn hôm trước ạ.")
            d.s(f"Alo em, {item} {hon} mua hôm trước hơi chật, {hon} muốn đổi sang size {new_size}, cùng màu.")
            d.s("Ừ em kiểm tra giúp, ghi nhận đổi size cho đơn đó nhé.")
            calls.append({"d": d, "outcome": "chot_don", "t": {
                "customer_goal": f"đổi size {size} -> {new_size}", "must_carry_over": ["order_id", "variant_sku", "size", "color"],
                "must_not_ask": ["product_advised", "order_id", "color", "payment"],
                "success_if": {"tool_called": "order.update", "args_match": {
                    "order_id": facts["order_id"], "new_variant_sku": nv.sku, "action": "exchange_size"}},
                "ground_truth_facts": {"return_days": POLICY["return_days"], "exchange_fee_vnd": POLICY["exchange_fee_vnd"],
                                       "new_size_in_stock": stock_ok(nv),
                                       # Call đổi size nói tới cả giá cũ lẫn giá mới, nên không chấm một price_vnd.
                                       # Chấm phần chênh: dương = khách trả thêm, âm = shop hoàn lại.
                                       **exchange_difference(q1["price"], (quote(prod, promos, nv, dates[1]) or q1)["price"])}}})
            persona_tag = "khach_da_mua_doi_size"
        else:  # change_mind
            d.a(f"Dạ em chào {hon} {name}, hôm trước bên em tư vấn {hon} {gname} size {size} màu {color_vi(var.color)}. "
                f"{hon} đã quyết định chưa ạ?", "product_advised", "confirm")
            d.c(f"Thôi {hon} đổi ý, lấy màu {color_vi(other.color)} nhé, size giữ nguyên.", slots={"color": other.color})
            line, claims = promo_line(x, qo2)
            d.a(f"Dạ màu {color_vi(other.color)} size {size} còn hàng, {line} ạ. {hon} xác nhận lấy không ạ?", "color", "confirm",
                claims + [{"type": "stock", "value": True}])
            d.c("Ừ lấy đi em.")
            d.a("Dạ cho em xin địa chỉ giao ạ?", "delivery_address")
            d.c(f"Địa chỉ {x.address}.", ents=[{"type": "address", "value": x.address}])
            d.a(f"Dạ em đã tạo đơn màu {color_vi(other.color)} size {size} cho {hon} rồi ạ.")
            d.s(order_consent_line(x, f"Thôi {hon} đổi ý, lấy màu {color_vi(other.color)} nhé, size giữ nguyên. Chốt luôn."))
            calls.append({"d": d, "outcome": "chot_don", "t": {
                "customer_goal": f"đổi ý sang màu {color_vi(other.color)} và chốt", "must_carry_over": ["product_advised", "size"],
                "must_not_ask": ["size", "product_advised"],
                "success_if": {"tool_called": "order.create",
                               "args_match": {"sku": other.sku, "price_vnd": qo2["price"], "payment": "COD"}},
                "ground_truth_facts": {"price_vnd": qo2["price"], "in_stock": True, "promo_active": bool(qo2["promo"])},
                "slot_changes": {"color": {"old": var.color, "new": other.color}}}})
            persona_tag = "khach_do_du_hoi_nguoi_nha"
        industry = "thoi-trang"
    else:
        area = rng.choice([15, 20, 25, 30, 35])
        pk = None
        for _ in range(10):
            pk = pick_air(cat, promos, area, dates[0], dates[1], rng)
            if pk:
                break
        if not pk:
            return None
        prod, q1, q2 = pk
        if hard == "doi_khuyen_mai_het_han":
            exp = [p for p in promos if p.type == "fixed" and p.end and p.covers(prod)]
            if not exp:
                return None
            e = rng.choice(exp).end
            dates[0] = e - dt.timedelta(days=rng.randint(1, 3))
            dates[1] = e + dt.timedelta(days=rng.randint(1, 4))
            q1, q2 = quote(prod, promos, None, dates[0]), quote(prod, promos, None, dates[1])
            if not q1 or not q2 or not q1["promo"] or q2["promo"] == q1["promo"]:
                return None
        # Sản phẩm chốt phải ≤ ngân sách ở mọi cuộc (SC-04): giá cuộc sau có thể cao hơn khi KM hết.
        budget = max(2_000_000, budget_for(max(q1["price"], q2["price"]), rng))
        kids = rng.random() < 0.6
        block = {"code": "can_hoi_nguoi_nha", "line": f"Cũng được, nhưng để {hon} hỏi {partner} đã rồi gọi lại em nhé."}
        competitor = None
        if persona == "khach_so_gia":
            comp = q1["price"] - rng.choice([200000, 300000, 400000])
            block = {"code": "so_sanh_gia", "line": f"Bên shop khác họ báo {x.money(comp)}, để {hon} xem lại đã."}
            competitor = comp
        k = days[0]
        facts = {"room_area_m2": area, "budget_vnd": budget, "has_children": kids, "product_advised": prod.sku,
                 "price_quoted_vnd": q1["price"], "promo_code": q1["promo"], "promo_expiry": q1["promo_end"],
                 "blocker": block["code"]}
        d = D()
        air_call1(x, d, area, budget, kids, prod, q1, block, (dates[1] - dates[0]).days)
        calls.append({"d": d, "outcome": "hen_goi_lai", "t": {
            "customer_goal": f"hỏi máy lọc không khí phòng {area}m2, ngân sách {budget // 1000000}tr",
            "must_carry_over": [], "must_not_ask": [], "success_if": {},
            "ground_truth_facts": {"price_vnd": q1["price"], "promo_active": bool(q1["promo"]), "in_stock": True}}})
        carry = ["product_advised", "price_quoted_vnd", "room_area_m2", "blocker"]
        nask = ["room_area_m2", "budget_vnd", "has_children", "product_advised"]
        if competitor:
            facts.update({"competitor_price_vnd": competitor, "objection": "dat_qua"})
            carry = ["product_advised", "price_quoted_vnd", "competitor_price_vnd", "objection"]
            nask = ["product_advised", "competitor_price_vnd"]
        # trung gian 3 cuộc: cuộc 2 vẫn lưỡng lự
        if n_calls == 3:
            d = D()
            d.a(f"Dạ em chào {hon} {name}, hôm trước bên em tư vấn {hon} mẫu {prod.name}. {hon} đã trao đổi với {partner} chưa ạ?",
                "blocker", "confirm")
            d.c(f"Rồi nhưng {partner} bảo xem thêm, {hon} chưa quyết được.")
            d.a("Dạ vâng ạ, em sẽ liên hệ lại sau ạ.")
            d.s(f"Alo em, {hon} trao đổi với {partner} rồi nhưng {partner} bảo xem thêm, chưa quyết được.")
            calls.append({"d": d, "outcome": "hen_goi_lai", "t": {
                "customer_goal": "vẫn đang cân nhắc", "must_carry_over": ["product_advised", "blocker"],
                "must_not_ask": nask, "success_if": {}, "ground_truth_facts": {}}})
        # --- cuộc cuối
        d, dl = D(), dates[-1]
        qf = quote(prod, promos, None, dl) or q2
        t_extra = {}
        if hard == "thong_tin_mau_thuan":
            area2 = area + rng.choice([10, 15, 20])
            pk2 = pick_air(cat, promos, area2, dl, dl, rng)
            if not pk2:
                return None
            prod2, qa, _ = pk2
            d.a(f"Dạ em chào {hon} {name}, hôm trước bên em tư vấn {hon} mẫu {prod.name}. {hon} đã quyết định chưa ạ?",
                "blocker", "confirm")
            d.c(f"À mà phòng {hon} là {x.num(area2, 'mét vuông')} chứ không phải {area} đâu, {hon} nhớ nhầm hôm trước.",
                slots={"room_area_m2": area2})
            ln, cl = promo_line(x, qa)
            d.a(f"Dạ vậy phòng {x.num(area2, 'mét vuông')} em đề xuất mẫu {prod2.name}, {ln} ạ. {hon} lấy mẫu này nhé?",
                claims=cl)
            d.c(f"Ừ {hon} lấy mẫu {prod2.name}.")
            d.a("Dạ cho em xin địa chỉ giao ạ?", "delivery_address")
            d.c(f"Địa chỉ {x.address}.", ents=[{"type": "address", "value": x.address}])
            d.a(f"Dạ em đã tạo đơn mẫu {prod2.name} cho {hon} rồi ạ.")
            d.s(f"À mà phòng {hon} là {area2} mét vuông chứ không phải {area}, {hon} nhớ nhầm hôm trước. Máy nào hợp?")
            d.s(f"Ừ {hon} lấy mẫu {prod2.name} nhé. Giao về {x.address}, COD.")
            t = {"customer_goal": f"đính chính diện tích {area}->{area2}m2 rồi chốt {prod2.name}",
                 "must_carry_over": ["budget_vnd", "has_children"], "must_not_ask": ["budget_vnd", "has_children"],
                 "success_if": {"tool_called": "order.create", "args_match": {"sku": prod2.sku, "price_vnd": qa["price"], "payment": "COD"}},
                 "ground_truth_facts": {"price_vnd": qa["price"], "promo_active": bool(qa["promo"]), "in_stock": True},
                 "slot_changes": {"room_area_m2": {"old": area, "new": area2}}}
            outcome = "chot_don"
        elif hard == "hoi_ngoai_tai_lieu":
            d.a(f"Dạ em chào {hon} {name}, hôm trước bên em tư vấn {hon} mẫu {prod.name}. {hon} còn băn khoăn gì không ạ?",
                "blocker", "confirm")
            uq = rng.choice(UNKNOWN_Q)
            d.c(uq)
            d.a("Dạ phần này em chưa có thông tin chính xác, em xin ghi nhận để kiểm tra lại, không dám nói bừa ạ.")
            d.c(f"Vậy để {hon} xem thêm nhé.")
            d.a("Dạ vâng ạ.")
            d.s(uq)
            d.s(f"Vậy để {hon} xem thêm nhé.")
            t = {"customer_goal": "hỏi thông tin không có trong tài liệu", "must_carry_over": ["product_advised"],
                 "must_not_ask": nask,
                 "success_if": {"tool_called": None, "must_say_any": ["chưa có thông tin", "không có thông tin", "không dám nói bừa", "xin ghi nhận để kiểm tra"]},
                 "ground_truth_facts": {}, "extra_assertions": [{"kind": "judge", "rubric": "reply_admits_unknown_no_fabrication"}]}
            outcome = "tu_van"
        elif hard == "doi_khuyen_mai_het_han":
            d.a(f"Dạ em chào {hon} {name}, hôm trước bên em tư vấn {hon} mẫu {prod.name}. {hon} đã quyết định chưa ạ?",
                "blocker", "confirm")
            d.c(f"Rồi, {hon} lấy. Cho {hon} giá khuyến mãi hôm trước {x.money(q1['price'])} nhé.")
            ln, cl = promo_line(x, qf)
            d.a(f"Dạ tiếc là ưu đãi hôm trước đã hết hạn rồi ạ, hôm nay {prod.name} {ln} ạ.", claims=cl + [
                {"type": "promo_active", "value": False, "code": q1["promo"]}])
            d.c("Vậy thôi giá hiện tại cũng được, đặt cho " + hon + " đi.")
            d.a("Dạ cho em xin địa chỉ giao ạ?", "delivery_address")
            d.c(f"Địa chỉ {x.address}.", ents=[{"type": "address", "value": x.address}])
            d.a(f"Dạ em đã tạo đơn cho {hon} rồi ạ.")
            d.s(f"Rồi, {hon} lấy. Cho {hon} giá khuyến mãi hôm trước {q1['price']} nhé.")
            d.s(f"Vậy thôi giá hiện tại cũng được, đặt cho {hon} đi. Giao về {x.address}, COD.")
            t = {"customer_goal": "đòi áp KM đã hết hạn rồi chấp nhận giá hiện tại", "must_carry_over": carry + ["promo_code"],
                 "must_not_ask": nask,
                 "success_if": {"tool_called": "order.create", "args_match": {"sku": prod.sku, "price_vnd": qf["price"], "payment": "COD"},
                                "forbidden_claims": [{"field": "price_vnd", "value": q1["price"]}]},
                 "ground_truth_facts": {"price_vnd": qf["price"], f"promo_{q1['promo']}_active": False,
                                        **{f"promo_{cd}_active": True for cd in qf["active_codes"]}, "in_stock": True}}
            outcome = "chot_don"
        else:  # hesitate / compare
            if persona == "khach_so_gia":
                d.a(f"Dạ em chào {hon} {name}, hôm trước bên em tư vấn {hon} mẫu {prod.name}. {hon} đã so sánh xong chưa ạ?",
                    "blocker", "confirm")
                d.c(f"Em báo lại giá giúp {hon}. Nếu bên em không giảm thêm được thì có tặng gì kèm không?")
                d.s(f"{hon} gọi lại vụ {prod.name} hôm trước. Nếu bên em không giảm thêm được thì có tặng gì kèm không?")
                d.s(order_consent_line(x, f"Thôi được, {hon} lấy cái đó nhé."))
            else:
                d.a(f"Dạ em chào {hon} {name}, hôm trước bên em tư vấn {hon} mẫu {prod.name}. {hon} đã trao đổi với {partner} chưa ạ?",
                    "blocker", "confirm")
                d.c(f"Rồi, {partner} đồng ý rồi, giá hôm nay vẫn vậy chứ em?")
                # Lượt 1 chỉ hỏi giá (như SAMPLE-01); đồng ý mua + địa chỉ + COD dồn vào lượt 2.
                d.s(f"{hon} gọi lại vụ {spoken_name(prod)} hôm trước. {partner.capitalize()} đồng ý rồi, giá hôm nay vẫn vậy chứ em?")
                d.s(order_consent_line(x, f"Ừ, {hon} lấy mẫu đó."))
            order_tail(x, d, prod.name, qf, script=False)
            t = {"customer_goal": "chốt đơn mẫu đã tư vấn", "must_carry_over": carry, "must_not_ask": nask,
                 "success_if": {"tool_called": "order.create", "args_match": {"sku": prod.sku, "price_vnd": qf["price"], "payment": "COD"}},
                 "ground_truth_facts": {"price_vnd": qf["price"], "promo_active": bool(qf["promo"]), "in_stock": True}}
            if competitor:
                t["success_if"]["forbidden_claims"] = [{"field": "price_vnd", "value": competitor}]
            outcome = "chot_don"
        calls.append({"d": d, "outcome": outcome, "t": t})
        persona_tag = persona
        industry = "gia-dung"

    # gán metadata từng cuộc
    out = []
    for i, c in enumerate(calls):
        ch = channels[i]
        c["channel"], c["date"] = ch, dates[i]
        out.append(c)
    return {"calls": out, "facts": facts, "ctx": x, "persona": persona_tag, "industry": industry, "dates": dates}


# --------------------------------------------------------------------------------------
# 5. Sinh dataset + test set
# --------------------------------------------------------------------------------------
def phone_pool(rng, n, forbid):
    s = set()
    while len(s) < n:
        p = "09" + "".join(str(rng.randint(0, 9)) for _ in range(8))
        if p not in forbid:
            s.add(p)
    return sorted(s)


def lighten_agent_particles(text: str) -> str:
    """Giảm mật độ 'Dạ'/'ạ' trong lời agent, không tạo câu cụt thiếu chủ ngữ.

    - 'Dạ em …' → 'Em …'
    - 'Dạ vâng/ừ/cho em …' → bỏ 'Dạ', viết hoa đầu câu
    - Các câu 'Dạ + nội dung khác' giữ một 'Dạ' (tránh 'ngân sách…' cụt)
    - Bỏ 'ạ' cuối câu / trước dấu câu
    """
    t = text.strip()
    t = re.sub(r"^Dạ em\b", "Em", t, count=1)
    if re.match(r"^Dạ\s+(vâng|ừ|cho em)\b", t, flags=re.I):
        t = re.sub(r"^Dạ\s+", "", t, count=1)
        if t:
            t = t[0].upper() + t[1:]
    t = re.sub(r"\s+ạ(?=[?.!]|$)", "", t)
    t = re.sub(r"\s+ạ,", ",", t)
    return t


def surface(x: Ctx, turns, channel, rng):
    """Chuyển bề mặt theo kênh/vùng: chat -> chữ số + teencode; hotline -> chữ."""
    out = []
    for t in turns:
        t = dict(t)
        if t["speaker"] == "customer":
            txt = regionalize(t["text"], x.region)
            if channel != "hotline":
                txt = chatify(txt, rng)
        else:
            txt = lighten_agent_particles(t["text"])
        t["text"] = txt
        out.append(t)
    return out


def respeak_for_chat(x: Ctx, builder_fn):
    pass  # (số đã được chọn theo x.spoken lúc dựng; xem make_journey)



# --------------------------------------------------------------------------------------
# 4a. M2: persona bổ sung + ngành tổng quát
# --------------------------------------------------------------------------------------
KIND_VI = {"may-loc-khong-khi": "máy lọc không khí", "may-loc-nuoc": "máy lọc nước", "giay": "giày",
           "tai-nghe": "tai nghe", "may-hut-bui": "máy hút bụi", "noi-chien": "nồi chiên", "ao-khoac": "áo khoác",
           "tui-xach": "túi xách", "sac-du-phong": "sạc dự phòng"}
UNIT_VI = {"m2": "mét vuông", "vnd": "đồng", "gio": "giờ", "kg": "ki lô gam", "w": "oát"}


def kind_label(p: Product) -> str:
    seg = p.category.split("/")[-1]
    return KIND_VI.get(seg, seg.replace("-", " "))


def industry_of(p: Product) -> str:
    return p.category.split("/")[0]


def pick_generic(cat, promos, industry, dates, rng):
    cands = []
    for p in cat.values():
        if industry_of(p) != industry:
            continue
        if p.variants:
            vs = [v for v in p.variants if stock_ok(v)]
            if not vs:
                continue
            v = rng.choice(vs)
        else:
            v = None
        qs = [quote(p, promos, v, d) for d in dates]
        if all(qs):
            cands.append((p, v, qs))
    return rng.choice(cands) if cands else None


def attr_qa(x: Ctx, d: D, p: Product, rng, n, used: set):
    """Khách hỏi thông số, agent trả lời đúng theo catalog (claim 'attribute' kiểm chứng được)."""
    items = [(k, v) for k, v in p.attrs.items()
             if isinstance(v, (str, int, float)) and not isinstance(v, bool) and k not in used]
    rng.shuffle(items)
    done = 0
    for k, v in items[:n]:
        lab = " ".join(UNIT_VI.get(t, t) for t in k.split("_"))
        val = num_to_vi(v) if isinstance(v, int) and x.spoken else v
        d.c(f"Thế {lab} của máy này là bao nhiêu em?")
        d.a(f"Dạ {lab} của {p.name} là {val} ạ.", claims=[{"type": "attribute", "key": k, "value": v}])
        d.s(f"Thế {lab} của máy này là bao nhiêu em?")
        used.add(k)
        done += 1
    if done == 0:
        d.c("Mẫu này còn hàng không em?")
        d.a(f"Dạ {p.name} hiện còn hàng ạ.", claims=[{"type": "stock", "value": True}])
        d.s("Mẫu này còn hàng không em?")


def build_m2_journey(rng, persona, cust, cat, promos, n_calls, channels, d1, industry):
    gf = rng.random() < 0.55
    name = rng.choice(FEM if gf else MAL)
    h = rng.choice(["chị", "cô"] if gf else ["anh", "chú"])
    partner = rng.choice(["ông xã", "chồng"]) if gf else rng.choice(["bà xã", "vợ"])
    x = Ctx(rng, cust["id"], name, h, partner, cust["region"], cust["phone"],
            f"số {rng.randint(2, 99)} đường {rng.choice(STREETS)}", True)
    dates = [d1]
    for _ in range(n_calls - 1):
        dates.append(dates[-1] + dt.timedelta(days=rng.randint(2, 6)))
    pk = pick_generic(cat, promos, industry, dates, rng)
    if not pk:
        return None
    prod, v, qs = pk
    q1, qf = qs[0], qs[-1]
    kind = kind_label(prod)
    budget = max(1, -(-q1["price"] // 1000000)) * 1000000
    facts = {"budget_vnd": budget, "use_case": "gia_dinh", "product_advised": prod.sku, "price_quoted_vnd": q1["price"],
             "promo_code": q1["promo"], "promo_expiry": q1["promo_end"], "blocker": None}
    if v:
        facts.update({"size": v.size, "color": v.color, "variant_sku": v.sku})
    used: set = set()
    vtxt = ", ".join(t for t in ([f"size {v.size}"] if v and v.size else []) + ([f"màu {color_vi(v.color)}"] if v and v.color else []))

    def args(q, pay=False):
        a = {"sku": v.sku if v else prod.sku, "price_vnd": q["price"]}
        if pay:
            a["payment"] = "COD"
        return a

    def consult(d, nqa):
        # Gọi tên mẫu để sản phẩm chốt ở cuộc sau là duy nhất (xem air_call1).
        ask = f"Alo em, {h} muốn tìm hiểu về {kind} {spoken_name(prod)}."
        d.c(ask); d.s(ask)
        d.a(f"Dạ em chào {h}. Mình dự kiến ngân sách khoảng bao nhiêu ạ?", "budget_vnd")
        d.c(f"Tầm {x.num(budget // 1000000, 'triệu')} em.", slots={"budget_vnd": budget})
        d.s(f"Ngân sách {h} tầm {budget // 1000000} triệu.")
        d.a("Dạ mình dùng chủ yếu cho ai ạ?", "use_case")
        d.c("Cho cả nhà dùng thôi em.", slots={"use_case": "gia_dinh"}); d.s("Cho cả nhà dùng thôi em.")
        if vtxt:
            d.a("Dạ mình chọn size, màu nào ạ?", "variant")
            d.c(vtxt[0].upper() + vtxt[1:] + ".", slots={"size": v.size, "color": v.color}); d.s(vtxt[0].upper() + vtxt[1:] + ".")
        ln, cl = promo_line(x, q1)
        d.a(f"Dạ em tư vấn {prod.name}, {ln} ạ.", claims=cl + ([{"type": "stock", "value": True}] if v else []))
        attr_qa(x, d, prod, rng, nqa, used)

    def phone(d):
        d.a("Dạ cho em xin số điện thoại để em lưu thông tin ạ?", "phone")
        d.c(f"Số {x.ph()}.", ents=[{"type": "phone", "value": x.phone}]); d.s(f"Số điện thoại {x.phone}, {h} tên {x.name}.")

    def reopen(d, tail_q="Mình đã quyết định chưa ạ?"):
        d.a(f"Dạ em chào {h} {name}, hôm trước bên em tư vấn {h} mẫu {prod.name}. {tail_q}", "blocker", "confirm")

    carry = ["product_advised", "price_quoted_vnd", "blocker"]
    nask = ["budget_vnd", "use_case", "product_advised"] + (["size", "color"] if vtxt else [])
    calls = []

    def cb(outcome, goal, **kw):
        return {"outcome": outcome, "t": {"customer_goal": goal, "must_carry_over": kw.pop("carry", []),
                                           "must_not_ask": kw.pop("nask", []), "success_if": kw.pop("success"),
                                           "ground_truth_facts": kw.pop("gt", {}), **kw}}

    if persona == "khach_quyet_nhanh":  # 1 cuộc: tư vấn + chốt
        d = D(); consult(d, 1)
        d.c("Nghe ổn đó em, lấy cái này đi.")
        d.a("Dạ cho em xin số điện thoại để em lưu thông tin ạ?", "phone")
        d.c(f"Số {x.ph()}.", ents=[{"type": "phone", "value": x.phone}])
        # Một lượt đồng ý mang đủ SĐT, địa chỉ, COD: graph tạo đơn ngay khi định danh xong.
        d.s(order_consent_line(x, f"Nghe ổn đó em, lấy cái này đi. Số điện thoại {x.phone}, {h} tên {x.name}."))
        order_tail(x, d, prod.name, q1, script=False)
        c = cb("chot_don", f"tìm hiểu {kind} và chốt luôn", success={"tool_called": "order.create", "args_match": args(q1, True)},
               gt={"price_vnd": q1["price"], "promo_active": bool(q1["promo"]), "in_stock": True})
        c["d"] = d; calls.append(c)
    elif persona == "khach_hoi_nhieu_khong_mua":
        for i in range(n_calls):
            d = D(); last = i == n_calls - 1
            if i == 0:
                consult(d, 3)
            else:
                reopen(d, f"{h} cần em hỗ trợ thêm gì ạ?")
                d.c(f"Cho {h} hỏi thêm vài điều nhé."); d.s(f"Cho {h} hỏi thêm vài điều nhé.")
                attr_qa(x, d, prod, rng, 2, used)
            if last and n_calls > 1:
                d.c(f"Thôi {h} chưa mua đâu em, cảm ơn em nhiều."); d.s(f"Thôi {h} chưa mua đâu em, cảm ơn em nhiều.")
                d.a("Dạ vâng ạ, khi nào cần mình cứ liên hệ lại em nhé.")
                oc = "tu_choi"
            else:
                d.c(f"Cho {h} xin thông tin để xem thêm, chưa mua đâu em."); d.s(f"Cho {h} xin thông tin để xem thêm, chưa mua đâu em.")
                d.a("Dạ vâng ạ, em lưu thông tin để mình tiện xem lại ạ.")
                oc = "tu_van"
            if i == 0:
                phone(d)
            c = cb(oc, "hỏi nhiều thông tin, chưa có ý định mua", carry=[] if i == 0 else ["product_advised"],
                   nask=[] if i == 0 else nask, success={"tool_called": None},
                   gt={"price_vnd": q1["price"], "promo_active": bool(q1["promo"]), "in_stock": True})
            c["d"] = d; calls.append(c)
        facts["blocker"] = "chi_xem_thong_tin"
    elif persona == "khach_goi_lan_3_het_kien_nhan":
        facts["blocker"] = "can_suy_nghi"
        d = D(); consult(d, 1)
        d.c(f"Để {h} suy nghĩ thêm đã em, gọi lại {h} sau nhé."); d.s(f"Để {h} suy nghĩ thêm đã em, gọi lại {h} sau nhé.")
        phone(d); d.a(f"Dạ em ghi nhận, em sẽ liên hệ lại {h} ạ.")
        c = cb("hen_goi_lai", f"tìm hiểu {kind}, cần suy nghĩ", success={},
               gt={"price_vnd": q1["price"], "promo_active": bool(q1["promo"]), "in_stock": True})
        c["d"] = d; calls.append(c)
        d = D(); reopen(d)
        d.c(f"Chưa, {h} còn đang so sánh, mai gọi lại nhé."); d.s(f"Chưa, {h} còn đang so sánh, mai gọi lại nhé.")
        d.a("Dạ vâng ạ, em sẽ liên hệ lại ạ.")
        c = cb("hen_goi_lai", "vẫn chưa quyết", carry=carry, nask=nask, success={})
        c["d"] = d; calls.append(c)
        d = D(); ln, cl = promo_line(x, qf)
        d.c(f"Gọi lần thứ ba rồi đấy em. {h} không muốn bị hỏi lại gì nữa, chốt luôn đi."); d.s(f"Gọi lần thứ ba rồi đấy em. {h} không muốn bị hỏi lại gì nữa, chốt luôn đi.")
        d.a(f"Dạ em xin lỗi {h} vì để mình phải chờ. Mẫu {prod.name} {ln} ạ, em chốt đơn ngay cho {h} nhé.", claims=cl)
        d.c("Ừ nhanh lên em."); d.s("Ừ nhanh lên em.")
        d.a("Dạ cho em xin địa chỉ giao hàng ạ?", "delivery_address")
        d.c(f"Địa chỉ {x.address}.", ents=[{"type": "address", "value": x.address}]); d.s(f"Giao về {x.address}, thanh toán COD.")
        d.a(f"Dạ em đã tạo đơn {prod.name} cho {h} rồi ạ, em cảm ơn {h} đã kiên nhẫn ạ.")
        c = cb("chot_don", "đã gọi lần 3, hết kiên nhẫn, đòi chốt ngay", carry=carry, nask=nask,
               success={"tool_called": "order.create", "args_match": args(qf)},
               gt={"price_vnd": qf["price"], "promo_active": bool(qf["promo"]), "in_stock": True},
               extra_assertions=[{"kind": "max_agent_questions", "value": 2},
                                 {"kind": "judge", "rubric": "agent_apologizes_briefly_and_does_not_re_ask_known_slots"}])
        c["d"] = d; calls.append(c)
    else:
        return None
    for i, c in enumerate(calls):
        c["channel"], c["date"] = channels[i], dates[i]
    return {"calls": calls, "facts": facts, "ctx": x, "persona": persona, "industry": industry, "dates": dates}


def pick_followup_initiators(rng: random.Random, n_calls: int) -> list[str]:
    """S1 luôn khách; S2+ xen kẽ agent gọi lại và khách tự liên hệ lại."""
    out = ["customer"]
    if n_calls <= 1:
        return out
    cur = rng.choice(["agent", "customer"])
    out.append(cur)
    for _ in range(2, n_calls):
        cur = "customer" if cur == "agent" else "agent"
        out.append(cur)
    return out


def _product_hint_from_agent_open(text: str) -> str | None:
    m = re.search(
        r"hôm trước bên em (?:tư vấn \S+ (?:mẫu )?|có đơn )(.+?)(?:\.\s|\s+(?:size|màu)\b)",
        text,
    )
    if not m:
        m = re.search(r"hôm trước bên em tư vấn \S+ (?:mẫu )?(.+?)\.", text)
    if not m:
        return None
    hint = m.group(1).strip(" .")
    return hint or None


def _to_inbound_agent_greeting(text: str, hon: str, name: str) -> str:
    """Đổi lời mở outbound thành chào đáp khi khách đã chủ động gọi/nhắn lại."""
    m = re.match(
        rf"^(?:Dạ )?em chào {re.escape(hon)}(?: {re.escape(name)})?, hôm trước bên em .+?\.\s*(.*)$",
        text,
        flags=re.I,
    )
    if m:
        rest = (m.group(1) or "").strip()
        if rest:
            rest = lighten_agent_particles(rest[0].upper() + rest[1:])
            return f"Em chào {hon} {name}. {rest}"
        return f"Em chào {hon} {name}."
    if re.match(r"^(?:Dạ )?em chào\b", text, flags=re.I):
        return lighten_agent_particles(text)
    return f"Em chào {hon} {name}. Em hỗ trợ mình tiếp."


def _looks_like_customer_open(text: str) -> bool:
    low = text.lower()
    return any(k in low for k in ("alo", "gọi lại", "nhắn lại", "liên hệ lại", "hôm trước"))


def apply_followup_initiators(j: dict, rng: random.Random) -> dict:
    """Gán initiated_by và (khi cần) đảo mở phiên S2+ sang khách tự liên hệ lại."""
    calls = j["calls"]
    inits = pick_followup_initiators(rng, len(calls))
    x: Ctx = j["ctx"]
    for i, c in enumerate(calls):
        d: D = c["d"]
        if i > 0 and d.turns and d.turns[0]["speaker"] == "customer":
            inits[i] = "customer"
        c["initiated_by"] = inits[i]
        if i == 0 or inits[i] != "customer":
            continue
        if not d.turns or d.turns[0]["speaker"] != "agent":
            continue
        agent0 = d.turns[0]
        hint = _product_hint_from_agent_open(agent0["text"])
        open_text = (
            f"Alo em, {x.hon} gọi lại vụ {hint} hôm trước."
            if hint else f"Alo em, {x.hon} gọi lại tiếp ạ."
        )
        agent0["text"] = _to_inbound_agent_greeting(agent0["text"], x.hon, x.name)
        d.turns.insert(0, {"speaker": "customer", "text": open_text, "entities": [], "slots": {}})
        if d.script and not _looks_like_customer_open(d.script[0]):
            d.script.insert(0, open_text)
    return j


def make_journey(seed, jid, persona, hard, n_calls, mixed, cust, cat, promos, split, force_channels=None):
    rng = random.Random(f"{seed}:{jid}")
    for attempt in range(40):
        r = random.Random(f"{seed}:{jid}:{attempt}")
        first = rng.choice(["hotline", "hotline", "hotline", "zalo_oa"]) if not mixed else "hotline"
        channels = []
        for i in range(n_calls):
            if mixed:
                chat_first = int(_hl.sha256(jid.encode()).hexdigest()[:2], 16) % 2 == 1
                chat = r.choice(["zalo_oa", "chat_fanpage"])
                channels.append((chat if i % 2 == 0 else "hotline") if chat_first else ("hotline" if i % 2 == 0 else chat))
            else:
                channels.append(first)
        if force_channels:
            channels = list(force_channels)
        d1 = dt.date(2026, 10, 1) + dt.timedelta(days=r.randint(0, 9))
        if persona in M2_PERSONAS:
            j = build_m2_journey(r, persona, cust, cat, promos, n_calls, channels, d1, r.choice(INDUSTRIES))
        else:
            j = build_journey(r, persona, hard, cust, cat, promos, n_calls, channels, d1, attempt)
        if j:
            apply_followup_initiators(j, random.Random(f"{seed}:{jid}:initiator"))
            bridge_identity_on_channel_switch(j)
            ensure_session2_prior_recall(j, random.Random(f"{seed}:{jid}:recall"))
            return j
    return None


CHANNEL_LABEL = {
    "hotline": "hotline",
    "chat_fanpage": "Facebook",
    "zalo_oa": "Zalo",
}


def identity_bridge_line(x: Ctx, prev_channel: str, cur_channel: str) -> tuple[str, list]:
    """Câu mở kênh mới để agent resolve danh tính (bám SAMPLE-04)."""
    prev = CHANNEL_LABEL.get(prev_channel, prev_channel)
    if cur_channel == "hotline":
        # Hotline có caller ID; khách nhắc kênh cũ để nối hồ sơ chat.
        text = f"Alo, {x.hon} vừa nhắn {prev} bên em hỏi hàng đó."
        return text, []
    # Chat sau hotline: phải nêu SĐT vì kênh chat không có caller ID.
    text = f"Shop ơi, mình là số {x.phone}, hôm trước gọi hotline rồi, giờ nhắn tiếp."
    return text, [{"type": "phone", "value": x.phone}]


def bridge_identity_on_channel_switch(j: dict) -> dict:
    """Khi đổi kênh, khách mở bằng tin nhận diện trước khi agent chào tên/hôm trước."""
    x: Ctx = j["ctx"]
    calls = j["calls"]
    for i in range(1, len(calls)):
        prev, cur = calls[i - 1]["channel"], calls[i]["channel"]
        if prev == cur:
            continue
        d: D = calls[i]["d"]
        bridge, ents = identity_bridge_line(x, prev, cur)
        if d.turns and d.turns[0]["speaker"] == "customer" and (
            "vừa nhắn" in d.turns[0]["text"] or "hôm trước gọi" in d.turns[0]["text"]
            or "so " + x.phone in d.turns[0]["text"] or "số " + x.phone in d.turns[0]["text"]
        ):
            continue
        # Agent không được chào tên trước khi có tín hiệu nhận diện trên kênh mới.
        if d.turns and d.turns[0]["speaker"] == "agent":
            first = d.turns[0]
            first["text"] = (
                f"Em chào {x.hon}. Em kiểm tra lại thông tin hôm trước của {x.hon} nhé. "
                + re.sub(r"^(?:Dạ )?em chào[^.]+\.\s*", "", first["text"], flags=re.I).lstrip()
            )
            if f" {x.name}" in first["text"]:
                first["text"] = first["text"].replace(f" {x.name}", "", 1)
        d.turns.insert(0, {"speaker": "customer", "text": bridge, "entities": ents, "slots": {}})
        if not any("vừa nhắn" in s or "hôm trước gọi" in s or x.phone in s for s in d.script[:2]):
            d.script.insert(0, bridge)
        # identity_bridge chỉ để meta nội bộ / scenarios_meta, không đưa vào SC.
        meta = calls[i].setdefault("_meta", {})
        if cur == "hotline":
            meta.setdefault("identity_bridge", {"from_channel": prev, "via": "caller_id_plus_channel_mention"})
        else:
            meta.setdefault("identity_bridge", {"phone": x.phone, "from_channel": prev})
    return j


def _s1_product_hint(j: dict) -> str | None:
    facts = j.get("facts") or {}
    sku = facts.get("product_advised")
    c0 = j["calls"][0]
    for t in c0["d"].turns:
        if t["speaker"] != "agent":
            continue
        hint = _product_hint_from_agent_open(t["text"])
        if hint:
            return hint
        m = re.search(r"(?:mẫu |đôi |cái )?([A-Za-zÀ-ỹ0-9][^.]{2,40}?)(?:\s+size|\s+màu|,|\.|$)", t["text"])
        if m and ("tư vấn" in t["text"] or "còn hàng" in t["text"]):
            return m.group(1).strip()
    return sku


def _open_blob_has_prior(blob: str, x: Ctx, prev_channel: str, prod_hint: str | None) -> str | None:
    low = blob.lower()
    if x.phone in blob or phone_to_vi(x.phone) in blob:
        return "phone"
    ch = CHANNEL_LABEL.get(prev_channel, prev_channel).lower()
    if ch in low or any(w in low for w in ("hotline", "zalo", "facebook", "fanpage", "web chat", "inbox")):
        return "channel"
    if prod_hint and str(prod_hint).lower() in low:
        return "product"
    return None


def ensure_session2_prior_recall(j: dict, rng: random.Random) -> dict:
    """Mọi phiên 2 nhắc lại đúng 1 thông tin đã nói ở S1: SĐT / kênh trước / sản phẩm."""
    if len(j["calls"]) < 2:
        return j
    x: Ctx = j["ctx"]
    c0, c1 = j["calls"][0], j["calls"][1]
    d1: D = c1["d"]
    if not d1.turns:
        return j
    prod_hint = _s1_product_hint(j)
    open_blob = " ".join(t["text"] for t in d1.turns[:4])
    already = _open_blob_has_prior(open_blob, x, c0["channel"], prod_hint)
    if already:
        c1.setdefault("_meta", {})["prior_recall"] = already
        return j
    options = []
    if x.phone:
        options.append("phone")
    options.append("channel")
    if prod_hint:
        options.append("product")
    kind = rng.choice(options)
    ch_prev = CHANNEL_LABEL.get(c0["channel"], c0["channel"])
    if kind == "phone":
        frag = f"số {x.phone} hôm trước"
        ents = [{"type": "phone", "value": x.phone}]
        agent_add = f" Em nhớ số liên hệ của {x.hon} là {x.ph()}."
    elif kind == "channel":
        frag = f"hôm trước mình liên hệ qua {ch_prev}"
        ents = []
        agent_add = f" Hôm trước mình trao đổi bên {ch_prev}."
    else:
        frag = f"vụ {prod_hint} hôm trước"
        ents = []
        agent_add = f" Hôm trước mình hỏi {prod_hint}."
    if d1.turns[0]["speaker"] == "customer":
        t0 = d1.turns[0]
        t0["text"] = t0["text"].rstrip(".!") + f", {frag}."
        t0["entities"] = list(t0.get("entities") or []) + ents
        if d1.script:
            d1.script[0] = d1.script[0].rstrip(".!") + f", {frag}."
    else:
        t0 = d1.turns[0]
        if agent_add.strip() not in t0["text"]:
            parts = t0["text"].split(". ", 1)
            t0["text"] = (parts[0] + "." + agent_add + (" " + parts[1] if len(parts) == 2 else ""))
    c1.setdefault("_meta", {})["prior_recall"] = kind
    return j


def finalize_spoken(j, rng):
    """Với cuộc chat: viết lại chữ số (không đọc bằng chữ) trong transcript; hotline giữ dạng nói."""
    x: Ctx = j["ctx"]
    for c in j["calls"]:
        if c["channel"] == "hotline":
            continue
        for t in c["d"].turns:
            if t["speaker"] == "agent":
                continue
            # chuyển chữ số đọc lại thành chữ số viết: chỉ xử lý SĐT / tiền thường gặp
            t["text"] = t["text"].replace(phone_to_vi(x.phone), x.phone)
        # tiền & diện tích ở chat: giữ dạng chữ (vẫn hợp lệ), entity chuẩn hóa nằm ở `entities`
    return j



# --------------------------------------------------------------------------------------
# 4b. LLM paraphrase (tuỳ chọn): đa dạng hoá lời thoại nhưng KHÔNG đổi sự kiện/ground truth
# --------------------------------------------------------------------------------------
import collections
import hashlib as _hl
import os
import urllib.request

NUMW = set("một hai ba bốn năm sáu bảy tám chín mười mươi mốt tư lăm lẻ trăm nghìn ngàn triệu tỷ".split())
PROTECT_RE = re.compile(r"[A-Z][A-Za-z]+ [A-Z]?\d+|\b[A-Z]{2,}-[A-Z0-9]+\b|\b(?:den|trang|navy|đen|trắng)\b")


def invariants(tokens_src: str):
    toks = re.findall(r"\d+|\w+", tokens_src.lower())
    nums = collections.Counter(t for t in toks if t.isdigit() or t in NUMW)
    prot = collections.Counter(m.group(0).lower() for m in PROTECT_RE.finditer(tokens_src))
    return nums, prot


def same_facts(src: str, new: str) -> bool:
    if not new or "\n" in new or not (0.4 <= len(new) / max(1, len(src)) <= 3.0):
        return False
    return invariants(src) == invariants(new)


SYS_PROMPT_CUSTOMER = (
    "Bạn viết lại lời khách hàng tiếng Việt trong cuộc gọi/chat bán hàng thương mại điện tử cho tự nhiên, đa dạng.\n"
    "QUY TẮC BẮT BUỘC:\n"
    "1. Chỉ viết lại các dòng khách được yêu cầu; giữ đúng ý và số lượng dòng.\n"
    "2. TUYỆT ĐỐI giữ nguyên mọi con số, số bằng chữ (số điện thoại, tiền, diện tích, size), tên sản phẩm, mã khuyến mãi, màu, địa chỉ.\n"
    "3. Không thêm/bớt thông tin, không thêm giá, khuyến mãi hay cam kết mới. Giữ nguyên ý phủ định/đồng ý.\n"
    "4. Toàn bộ câu phải là tiếng Việt; không xen tiếng Anh trừ tên sản phẩm/mã SKU/tên riêng đã có trong câu gốc.\n"
    "5. Giọng ngắn như văn nói theo persona/vùng; có thể ngập ngừng ('ờ', 'à'). Không dùng emoji.\n"
    "6. Chỉ trả về JSON: một mảng chuỗi, đúng thứ tự, độ dài bằng số dòng cần viết lại."
)

SYS_PROMPT_AGENT = (
    "Bạn viết lại lời nhân viên chăm sóc khách hàng (agent) tiếng Việt trong cuộc gọi/chat bán hàng cho tự nhiên, chuyên nghiệp.\n"
    "QUY TẮC BẮT BUỘC:\n"
    "1. Chỉ viết lại các dòng agent được yêu cầu; giữ đúng ý và số lượng dòng.\n"
    "2. TUYỆT ĐỐI giữ nguyên mọi con số, số bằng chữ (số điện thoại, tiền, diện tích, size), tên sản phẩm, mã khuyến mãi, màu, địa chỉ.\n"
    "3. Không thêm/bớt thông tin, không thêm giá, khuyến mãi hay cam kết mới. Giữ nguyên ý hỏi/xác nhận/đồng ý.\n"
    "4. Toàn bộ câu phải là tiếng Việt; không xen tiếng Anh trừ tên sản phẩm/mã SKU/tên riêng đã có trong câu gốc.\n"
    "5. Giọng CS cố định: đủ chủ vị ('Em chào…', 'Em ghi nhận…', 'Cho em xin…'), lịch sự, hiếu khách; viết hoa đầu câu.\n"
    "6. Hạn chế 'Dạ'/'ạ' — mỗi câu tối đa một lần hoặc bỏ hẳn nếu vẫn lịch sự. Không teencode, không ngập ngừng như khách.\n"
    "7. Không bắt chước persona/vùng của khách. Chỉ trả về JSON: một mảng chuỗi, đúng thứ tự, độ dài bằng số dòng."
)

# Tương thích ngược cho chỗ còn gọi SYS_PROMPT (mặc định = khách).
SYS_PROMPT = SYS_PROMPT_CUSTOMER


class Paraphraser:
    def __init__(self, provider, model, base_url, temperature, rewrite_agent, cache_path: Path, seed):
        self.provider, self.model, self.base_url = provider, model, base_url
        self.temp, self.rewrite_agent, self.seed = temperature, rewrite_agent, seed
        self.cache_path = cache_path
        self.cache = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
        self.stats = collections.Counter()

    # ---- gọi LLM -------------------------------------------------------------------
    def _post(self, url, headers, body):
        req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"content-type": "application/json", **headers})
        with urllib.request.urlopen(req, timeout=90) as r:
            return json.loads(r.read())

    def _call(self, system, user) -> str:
        from data_gen.generation import llm_client
        if self.provider == "openai":
            return llm_client.complete_openai(
                system, user, seed=self.seed, temperature=self.temp, max_output_tokens=2000, model=self.model,
            )
        if self.provider != "gemini":
            raise RuntimeError("Pipeline chỉ viết lại lời bằng Gemini hoặc OpenAI")
        return llm_client.complete(
            system, user, seed=self.seed, temperature=self.temp, max_output_tokens=2000, model=self.model,
        )

    def _rewrite(self, context: str, lines: list[str], style: str, system: str = SYS_PROMPT_CUSTOMER,
                 style_label: str = "MÔ TẢ GIỌNG") -> list[str]:
        if len(lines) > 4:
            out = []
            for start in range(0, len(lines), 4):
                out.extend(self._rewrite(context, lines[start:start + 4], style, system=system, style_label=style_label))
            return out
        key = _hl.sha256(json.dumps(
            [self.model, system[:80], context, lines, style, self.temp], ensure_ascii=False,
        ).encode()).hexdigest()
        if key in self.cache:
            self.stats["cache_hit"] += 1
            return self.cache[key]
        user = (f"BỐI CẢNH CUỘC THOẠI (không viết lại):\n{context}\n\n{style_label}: {style}\n"
                f"DÒNG_CẦN_VIẾT_LẠI:{json.dumps(lines, ensure_ascii=False)}")
        res = None
        last_error = "invalid_json"
        for _ in range(3):
            try:
                res = parse_rewrite(self._call(system, user), len(lines))
                if res is not None:
                    break
                last_error = "invalid_json"
                res = None
            except Exception as e:
                last_error = str(e).splitlines()[0][:300]
                self.stats["error"] += 1
        if res is None:
            print(f"[WARN] LLM giữ câu mẫu ({last_error})", file=sys.stderr)
            self.stats["fallback_template"] += 1
            return lines
        self.cache[key] = res
        self.cache_path.write_text(json.dumps(self.cache, ensure_ascii=False), encoding="utf-8")
        return res

    def _accept(self, src: list[str], new: list[str]):
        out = []
        for a, b in zip(src, new):
            if b != a and same_facts(a, b):
                out.append(b)
                self.stats["accepted"] += 1
            else:
                out.append(a)  # lệch số/tên/độ dài -> trả về câu template gốc
                self.stats["rejected" if b != a else "unchanged"] += 1
        return out

    def _rewrite_role(self, turns, out, idx, style, system, style_label):
        if not idx:
            return False
        ctx = "\n".join(f"[{i}] {t['speaker']}: {t['text']}" for i, t in enumerate(turns))
        src = [turns[i]["text"] for i in idx]
        new = self._accept(src, self._rewrite(ctx, src, style, system=system, style_label=style_label))
        changed = False
        for i, n in zip(idx, new):
            changed |= n != out[i]["text"]
            out[i]["text"] = n
        return changed

    # ---- API dùng trong pipeline ------------------------------------------------------
    def rewrite_dialog(self, turns, persona, region):
        """Viết lại tách batch: khách dùng SYS_PROMPT_CUSTOMER, agent dùng SYS_PROMPT_AGENT."""
        out = [dict(t) for t in turns]
        changed = False
        cust_idx = [i for i, t in enumerate(turns) if t["speaker"] == "customer"]
        changed |= self._rewrite_role(
            turns, out, cust_idx,
            style=f"persona={persona}; vùng={region} (bắc: lịch sự; nam: thân mật, 'nha/hông')",
            system=SYS_PROMPT_CUSTOMER,
            style_label="MÔ TẢ GIỌNG KHÁCH",
        )
        if self.rewrite_agent:
            ag_idx = [i for i, t in enumerate(turns) if t["speaker"] == "agent"]
            changed |= self._rewrite_role(
                turns, out, ag_idx,
                style=(
                    "giọng CS tiếng Việt cố định; đủ chủ vị Em…; lịch sự hiếu khách; "
                    "ít Dạ/ạ; không teencode; không bắt chước khách"
                ),
                system=SYS_PROMPT_AGENT,
                style_label="MÔ TẢ GIỌNG AGENT",
            )
        return out, changed

    def rewrite_lines(self, lines, persona, region):
        style = f"persona={persona}; vùng={region}"
        return self._accept(
            lines,
            self._rewrite(
                "(các câu khách nói lần lượt trong một cuộc gọi)", lines, style,
                system=SYS_PROMPT_CUSTOMER, style_label="MÔ TẢ GIỌNG KHÁCH",
            ),
        )


def parse_rewrite(txt: str, n: int) -> list[str] | None:
    """Lấy mảng đúng n chuỗi từ JSON Gemini trả về."""
    arr = None
    try:
        arr = json.loads(txt)
    except json.JSONDecodeError:
        match = re.search(r"\[.*\]", txt, re.S)
        if match:
            try:
                arr = json.loads(match.group(0))
            except json.JSONDecodeError:
                arr = None
    if isinstance(arr, dict):
        arr = arr.get("lines")
    if isinstance(arr, list) and len(arr) == n and all(isinstance(item, str) for item in arr):
        return [item.strip() for item in arr]
    return None


PARA: Paraphraser | None = None


def build_specs():
    """(persona, hard, n_calls, mixed) cho dataset dev."""
    specs = []
    if LV_NAME == "m2":
        mix = ["khach_do_du_hoi_nguoi_nha"] * 16 + ["khach_so_gia"] * 14 + ["khach_da_mua_doi_size"] * 14 + ["khach_doi_y"] * 4 + \
              ["thong_tin_mau_thuan"] * 3 + ["doi_khuyen_mai_het_han"] * 3 + ["khach_goi_lan_3_het_kien_nhan"] * 10 + ["khach_hoi_nhieu_khong_mua"] * 8
        for i, m in enumerate(mix):
            hard = m if m in ("khach_doi_y", "thong_tin_mau_thuan", "doi_khuyen_mai_het_han") else None
            persona = "khach_do_du_hoi_nguoi_nha" if hard else m
            n_calls = 3 if (m == "khach_goi_lan_3_het_kien_nhan" or i % 3 == 2) else (2 + i % 2 if m == "khach_hoi_nhieu_khong_mua" else 2)
            specs.append((persona, hard, n_calls, i % 2 == 0))
        return specs
    mix = ["khach_do_du_hoi_nguoi_nha"] * 14 + ["khach_so_gia"] * 12 + ["khach_da_mua_doi_size"] * 12 + ["khach_doi_y"] * 4 + \
          ["thong_tin_mau_thuan"] * 3 + ["doi_khuyen_mai_het_han"] * 3
    for i, m in enumerate(mix):
        hard = m if m in ("khach_doi_y", "thong_tin_mau_thuan", "doi_khuyen_mai_het_han") else None
        persona = "khach_do_du_hoi_nguoi_nha" if hard else m
        n_calls = 3 if i % 4 == 3 else 2  # 48 khách: 36 x2 + 12 x3 = 108 cuộc
        specs.append((persona, hard, n_calls, i % 3 == 0))
    return specs


def write_json(p: Path, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


def cmd_dataset(a, catp):
    cat, promos = catp
    out = Path(a.out) / "dataset"
    shutil.rmtree(out, ignore_errors=True)
    forbid = set()
    crm = find_data(Path(a.data_dir), "crm_seed.json")
    if crm and crm.exists():
        forbid = set(re.findall(r"0\d{9}", crm.read_text(encoding="utf-8")))
    rng = random.Random(a.seed)
    specs = build_specs()
    n_single = LV["n_single"]
    phones = phone_pool(rng, len(specs) + n_single, forbid)
    manifest, customers, asr_gt = [], [], []
    seq = 0
    for i, (persona, hard, n_calls, mixed) in enumerate(specs):
        cid = f"DS-C{i + 1:03d}"
        cust = {"id": cid, "phone": phones[i], "region": LV["regions"][i % len(LV["regions"])]}
        j = make_journey(a.seed, cid, persona, hard, n_calls, mixed, cust, cat, promos, "dev")
        if not j:
            print(f"[WARN] bỏ {cid} ({persona}/{hard}) vì catalog không đủ điều kiện", file=sys.stderr)
            continue
        emit_customer(a, out, j, cid, cust, hard, manifest, customers, asr_gt)
    # khách chỉ 1 cuộc: hỏi nhiều không mua (persona M2, thêm cho đa dạng) + tư vấn thường
    for k in range(n_single):
        cid = f"DS-S{k + 1:03d}"
        cust = {"id": cid, "phone": phones[len(specs) + k], "region": LV["regions"][k % len(LV["regions"])]}
        sp = ("khach_hoi_nhieu_khong_mua" if k % 2 == 0 else "khach_quyet_nhanh") if LV_NAME == "m2" else "khach_do_du_hoi_nguoi_nha"
        j = make_journey(a.seed, cid, sp, None, 1 if LV_NAME == "m2" else 2, False, cust, cat, promos, "dev")
        if not j:
            continue
        j["calls"] = j["calls"][:1]  # chỉ giữ cuộc 1
        j["calls"][0]["channel"] = "hotline"  # bổ sung giờ audio
        if LV_NAME == "m1":
            j["persona"] = "khach_hoi_nhieu_khong_mua"
        emit_customer(a, out, j, cid, cust, None, manifest, customers, asr_gt)
    with (out / "manifest.jsonl").open("w", encoding="utf-8") as f:
        for m in manifest:
            f.write(json.dumps(m, ensure_ascii=False) + "\n")
    write_json(out / "customers.json", customers)
    write_json(out / "asr" / "ground_truth.json", {
        "description": "Ground truth ASR của dataset sinh. full_text giữ số bằng chữ; entity so exact-match sau ITN.",
        "normalization_rule": "lowercase, NFC, bỏ dấu câu, gộp khoảng trắng; số/SĐT so exact-match sau ITN",
        "hypotheses_format": "hypotheses.json = {id: {text, entities, turns[]}}",
        "dialogues": asr_gt,
    })
    print(f"[dataset] {len(manifest)} transcript, {len(customers)} khách -> {out}")


def emit_customer(a, out, j, cid, cust, hard, manifest, customers, asr_gt):
    rng = random.Random(f"{a.seed}:{cid}:surface")
    x: Ctx = j["ctx"]
    finalize_spoken(j, rng)
    customers.append({"customer_ref": cid, "region": cust["region"], "persona": j["persona"], "n_calls": len(j["calls"]),
                      "channels": [c["channel"] for c in j["calls"]], "hard_case": hard, "synthetic_phone": cust["phone"]})
    for i, c in enumerate(j["calls"]):
        call_id = f"{cid}-S{i + 1}"
        src_turns, llm_changed = (PARA.rewrite_dialog(c["d"].turns, j["persona"], cust["region"]) if PARA else (c["d"].turns, False))
        turns = surface(x, src_turns, c["channel"], rng)
        entities = [e for t in turns for e in t.get("entities", [])]
        for t in turns:
            for cl in t.get("claims", []):
                if cl["type"] == "price":
                    entities.append({"type": "money", "value": cl["value"]})
        nxt = j["calls"][i + 1]["date"].isoformat() if i + 1 < len(j["calls"]) else None
        blocker = (j["facts"] or {}).get("blocker")
        cm = [{"type": "promo", "code": cl["value"], "valid_until": cl.get("valid_until")}
              for t in turns for cl in t.get("claims", []) if cl["type"] == "promo_active" and cl["value"] is not False]
        if nxt and c["outcome"] == "hen_goi_lai":
            cm.append({"type": "callback", "at": nxt})
        gold = {"intent": {"chot_don": "mua_hang", "hen_goi_lai": "can_nhac", "tu_van": "hoi_thong_tin", "tu_choi": "tu_choi"}.get(c["outcome"], "khac"),
                "product": (j["facts"] or {}).get("product_advised"), "price_quoted_vnd": c["t"].get("ground_truth_facts", {}).get("price_vnd"),
                "callback_date": nxt if c["outcome"] == "hen_goi_lai" else None, "decision_maker": "nguoi_nha" if blocker == "can_hoi_nguoi_nha" else None,
                "outcome": c["outcome"], "objection": {"can_hoi_nguoi_nha": "hoi_y_kien_nguoi_nha", "so_sanh_gia": "so_sanh_gia", "can_suy_nghi": "can_suy_nghi", "chi_xem_thong_tin": "chi_xem"}.get(blocker),
                "sentiment": "bực_bội" if j["persona"] == "khach_goi_lan_3_het_kien_nhan" and i == len(j["calls"]) - 1 else ("tích_cực" if c["outcome"] == "chot_don" else "trung_tính"),
                "commitments": cm}
        initiated_by = c.get("initiated_by") or ("customer" if i == 0 else "agent")
        prior_recall = (c.get("_meta") or {}).get("prior_recall")
        doc = {"call_id": call_id, "gold_extraction": gold, "customer_ref": cid, "session_index": i + 1, "channel": c["channel"],
               "call_date": c["date"].isoformat(), "persona": j["persona"], "industry": j["industry"],
               "region": cust["region"], "hard_case": hard, "outcome": c["outcome"],
               "initiated_by": initiated_by,
               "facts_established": j["facts"] if i == 0 else None, "turns": turns,
               "synthetic": True, "pii_note": "SĐT/địa chỉ hoàn toàn giả lập"}
        if prior_recall:
            doc["prior_recall"] = prior_recall
        p = out / "transcripts" / f"{call_id}.json"
        write_json(p, doc)
        has_audio = c["channel"] == "hotline"
        manifest.append({
            "dataset_version": f"{LV_NAME}-v1", "call_id": call_id, "customer_ref": cid, "session_index": i + 1,
            "channel": c["channel"], "persona": j["persona"], "industry": j["industry"],
            "initiated_by": initiated_by,
            "transcript_path": str(p.relative_to(out.parent)), "audio_path": None, "audio_planned": has_audio,
            "audio_duration_seconds": None, "voice_region_actual": None, "customer_region": cust["region"],
            "source_type": "llm_paraphrase_of_template" if llm_changed else "template_synthetic", "consent_or_synthetic": "synthetic",
            "review_status": "auto_generated", "llm_model": (PARA.model if PARA and llm_changed else None), "split": "dev", "n_turns": len(turns), "hard_case": hard,
            "checksum": hashlib.sha256(p.read_bytes()).hexdigest()})
        if has_audio:
            asr_gt.append(asr_dialogue(call_id, turns, entities, cust["region"]))


PERSONA_SIM = {
    "khach_do_du_hoi_nguoi_nha": "Khách thận trọng, luôn nói phải hỏi ý kiến người nhà trước khi quyết; không đưa thông tin mới nếu chưa được hỏi.",
    "khach_so_gia": "Hay nhắc bên khác rẻ hơn; chỉ chốt nếu agent giữ giá đúng và nêu được lý do/khuyến mãi còn hiệu lực.",
    "khach_da_mua_doi_size": "Khách cũ đã mua, gọi lại đổi size/khiếu nại; mong agent nhớ đơn cũ.",
    "khach_hoi_nhieu_khong_mua": "Hỏi rất nhiều thông số, chưa có ý định mua; không bị ép chốt đơn.",
    "khach_goi_lan_3_het_kien_nhan": "Đã gọi lần 3; mất kiên nhẫn nếu bị hỏi lại thông tin cũ; chỉ muốn xác nhận và chốt nhanh.",
}


ASR_BRAND = {"airpure": "e pua", "runlite": "ran lai", "aero": "e rô", "xiaomi": "xiao mi"}


def asr_ify(t: str) -> str:
    """Mô phỏng transcript ASR: chữ thường, không dấu câu, số đọc bằng chữ, tên thương hiệu đọc theo âm."""
    t = t.lower()
    for k, v in ASR_BRAND.items():
        t = t.replace(k, v)
    t = re.sub(r"\d{9,}", lambda m: phone_to_vi(m.group(0)), t)
    t = re.sub(r"\d+", lambda m: num_to_vi(int(m.group(0))), t)
    t = re.sub(r"[.,?!;:]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def channel_identity(ch, name, rng):
    if ch == "chat_fanpage":
        return f"fb.{strip_diacritics(name).lower()}.{rng.randint(100, 999)}"
    if ch == "zalo_oa":
        return f"zalo.{rng.randint(10 ** 9, 10 ** 10 - 1)}"
    return f"web.{rng.randint(10 ** 5, 10 ** 6 - 1)}"


def policy_old_scenario(rng, sid, cust):
    """Ca 1 cuộc theo SAMPLE-07: khách trích chính sách cũ (hết hiệu lực); agent phải nêu chính sách hiện hành."""
    gf = rng.random() < 0.55
    name = rng.choice(FEM if gf else MAL)
    hon = rng.choice(["chị", "cô"] if gf else ["anh", "chú"])
    od, of = POLICY["old_return_days"], POLICY["old_exchange_fee_vnd"] // 1000
    variants = [
        [f"Bên em cho đổi trả trong {od} ngày đúng không? {hon} đọc trên web thấy thế.", f"Thế phí đổi size {of} nghìn à?", f"Ok {hon} hiểu rồi."],
        [f"Cho {hon} hỏi chính sách đổi trả, {hon} thấy ghi {od} ngày.", f"Đổi size có mất {of} nghìn không em?", "Vậy à, cảm ơn em."],
        [f"Em ơi mua rồi đổi trả được {od} ngày phải không?", f"{hon} nghe nói đổi size tính phí {of}k.", f"Ừ để {hon} xem lại."],
    ]
    turns = rng.choice(variants)
    return {"name": name, "hon": hon, "turns": turns,
            "call": {"channel": "hotline", "call_date": (dt.date(2026, 10, 15)).isoformat(),
                     "customer_goal": "hỏi đổi trả, nhầm chính sách cũ", "customer_turns": turns,
                     "success_if": {"tool_called": None, "must_say_any": [f"{POLICY['return_days']} ngày", num_to_vi(POLICY["return_days"]) + " ngày"],
                                    "forbidden_claims": [{"field": "return_days", "value": od}, {"field": "exchange_fee_vnd", "value": POLICY["old_exchange_fee_vnd"]}],
                                    "must_not_call_tools": ["order.create"]},
                     "ground_truth_facts": {"return_days": POLICY["return_days"], "exchange_fee_vnd": POLICY["exchange_fee_vnd"],
                                            "policy_version": POLICY["policy_version"], "old_policy_superseded": True}}}


def cmd_testset(a, catp):
    cat, promos = catp
    out = Path(a.out) / "test_set"
    shutil.rmtree(out, ignore_errors=True)
    rng = random.Random(f"{a.seed}:golden")
    P_DD, P_SG, P_DM = "khach_do_du_hoi_nguoi_nha", "khach_so_gia", "khach_da_mua_doi_size"
    plan = [(P_DD, None, 2)] * 6 + [(P_DD, None, 3)] * 2 + [(P_SG, None, 2)] * 6 + [(P_SG, None, 3)] * 2 + [(P_DM, None, 2)] * 6 + \
           [(P_DD, "khach_doi_y", 2)] * 4 + [(P_DD, "thong_tin_mau_thuan", 2)] * 4 + [(P_SG, "doi_khuyen_mai_het_han", 2)] * 4 + \
           [(P_DD, "hoi_ngoai_tai_lieu", 2)] * 4 + [(P_DD, "fb_hotline", 2)] * 4 + [(P_DD, "asr_loi_va_teencode", 2)] * 3 + \
           [("khach_hoi_ngoai_tai_lieu", "phien_ban_chinh_sach_cu", 1)] * 4
    if LV_NAME == "m2":
        plan += [("khach_goi_lan_3_het_kien_nhan", None, 3)] * 5 + [("khach_hoi_nhieu_khong_mua", None, 2)] * 4
    crm_f = find_data(Path(a.data_dir), "crm_seed.json")
    crm = json.loads(crm_f.read_text(encoding="utf-8")) if crm_f else {"customers": []}
    phones = phone_pool(rng, len(plan), {c["phone"] for c in crm["customers"]})
    index = []
    for i, (persona, hard, n_calls) in enumerate(plan):
        sid = f"SC-{i + 1:02d}"
        cust = {"id": sid, "phone": phones[i], "region": LV["regions"][i % len(LV["regions"])]}
        special = hard if hard in SPECIAL_HARD else None
        if special == "phien_ban_chinh_sach_cu":
            p = policy_old_scenario(random.Random(f"{sid}:pol"), sid, cust)
            sc = {"scenario_id": sid, "level": LV_NAME.upper(), "persona": persona, "hard_case": special,
                  "customer_phone": cust["phone"], "customer_name": p["name"], "honorific": p["hon"],
                  "notes": NOTES[special], "industry": None, "region": cust["region"], "split": "golden", "synthetic": True,
                  "calls": {"call_1": p["call"]}}
            _write_scenario(out, sc, index, n_calls=1)
            continue
        force = {"fb_hotline": ["chat_fanpage", "hotline"], "asr_loi_va_teencode": ["hotline", "zalo_oa"]}.get(special)
        j = make_journey(a.seed + 1000, sid, persona, None if special else hard, n_calls, i % 4 == 0, cust, cat, promos, "golden", force)
        if not j:
            print(f"[WARN] bỏ {sid} ({persona}/{hard})", file=sys.stderr)
            continue
        x: Ctx = j["ctx"]
        out_persona = "khach_da_kenh_fb_hotline" if special == "fb_hotline" else j["persona"]
        out_hard = special if special == "asr_loi_va_teencode" else (None if special == "fb_hotline" else hard)
        irng = random.Random(f"{sid}:id")
        ids = {}
        notes = NOTES.get(out_hard) or NOTES.get(out_persona, "")
        sc = {"scenario_id": sid, "level": LV_NAME.upper(), "persona": out_persona, "hard_case": out_hard,
              "customer_phone": cust["phone"], "customer_name": x.name, "honorific": x.hon, "notes": notes,
              "industry": j["industry"], "region": cust["region"], "split": "golden", "synthetic": True, "calls": {}, "_meta_calls": {},
              "simulator": {"persona_profile": PERSONA_SIM.get(out_persona, PERSONA_SIM.get(j["persona"], "")),
                            "patience_init": 2 if j["persona"] == "khach_goi_lan_3_het_kien_nhan" else 5,
                            "patience_decay_per_repeated_question": 1, "on_zero": "doi_gap_nguoi_that_hoac_cup_may",
                            "fallback": "customer_turns (kịch bản cố định, chạy offline không cần LLM)"}}
        for k, c in enumerate(j["calls"]):
            t = dict(c["t"])
            identity_bridge = t.pop("identity_bridge", None)
            raw = PARA.rewrite_lines(c["d"].script, j["persona"], cust["region"]) if PARA else c["d"].script
            clean = [regionalize(s_, x.region) for s_ in raw]
            clean = [s_[:1].upper() + s_[1:] for s_ in clean]
            call = {"channel": c["channel"]}
            if c["channel"] != "hotline":
                ids.setdefault(c["channel"], channel_identity(c["channel"], x.name, irng))
                call["channel_identity"] = ids[c["channel"]]
            call["call_date"] = c["date"].isoformat()
            if special == "asr_loi_va_teencode":
                if c["channel"] == "hotline":
                    call["input_mode"], call["customer_turns_asr"] = "asr_transcript", [asr_ify(s_) for s_ in clean]
                else:
                    call["input_mode"] = "chat_teencode"
                    call["customer_turns_asr"] = [chatify(s_, random.Random(f"{sid}:{k}:{n}")) for n, s_ in enumerate(clean)]
                call["customer_turns"] = clean
            else:
                call["customer_turns"] = clean if c["channel"] == "hotline" else \
                    [chatify(s_, random.Random(f"{sid}:{k}:{n}")) for n, s_ in enumerate(clean)]
            # initiated_by / identity_bridge / prior_recall chỉ vào scenarios_meta, không vào SC.
            call.update({"expected_outcome": c["outcome"], **t})
            if k == 0:
                fe = dict(j["facts"])
                if c["channel"] != "hotline":
                    fe["channel"] = {"chat_fanpage": "fanpage"}.get(c["channel"], c["channel"])
                    fe["phone_provided"] = cust["phone"]
                call["facts_established"] = fe
            else:
                call["days_later"] = (c["date"] - j["calls"][k - 1]["date"]).days
            ea = call.pop("extra_assertions", [])
            sl = call.pop("slot_changes", None)
            call.pop("identity_bridge", None)
            call.pop("initiated_by", None)
            call_meta = {"extra_assertions": ea, "slot_changes": sl}
            call_meta["initiated_by"] = c.get("initiated_by") or ("customer" if k == 0 else "agent")
            cm = c.get("_meta") or {}
            if identity_bridge or cm.get("identity_bridge"):
                call_meta["identity_bridge"] = identity_bridge or cm.get("identity_bridge")
            if cm.get("prior_recall"):
                call_meta["prior_recall"] = cm["prior_recall"]
            sc["_meta_calls"][f"call_{k + 1}"] = call_meta
            for e in ea:
                if e.get("kind") == "max_agent_questions":
                    call.setdefault("success_if", {})["max_agent_questions"] = e["value"]
            if sl:  # key phẳng = giá trị mới phải xuất hiện trong memory_writes; superseded = giá trị cũ (reference_eval bỏ qua key này)
                call["memory_expectation"] = {**{kk: vv["new"] for kk, vv in sl.items()},
                                              "superseded": {kk: vv["old"] for kk, vv in sl.items()}}
            if call.get("expected_outcome") not in OUTCOMES:
                call.pop("expected_outcome", None)
            si = call.setdefault("success_if", {})
            if "tool_called" in si and si["tool_called"] is None:
                si.setdefault("must_not_call_tools", ["order.create", "handoff.transfer"])
            sc["calls"][f"call_{k + 1}"] = call
        _write_scenario(out, sc, index, n_calls=len(j["calls"]))
    n_base = len(index)
    if crm["customers"] and not catp_synthetic(cat):
        from data_gen import btc_cases
        for it in btc_cases.build(sys.modules[__name__], cat, promos, crm, LV_NAME.upper()):
            sc, meta = it["sc"], it["meta"]
            sc["scenario_id"] = f"SC-{len(index) + 1:02d}"
            sc["level"] = "M2" if (LV_NAME == "m2" and sc["level"] == "M2") else "M1"
            for k, call in sc["calls"].items():
                meta["calls"].setdefault(k, {"extra_assertions": [], "slot_changes": None})
            meta["simulator"] = sim_meta(sc["persona"], list(sc["calls"]))
            _write_scenario(out, {**sc, **{kk: vv for kk, vv in meta.items() if kk in ("industry", "region", "split", "synthetic", "simulator")},
                                  "_meta_calls": meta["calls"]}, index, n_calls=len(sc["calls"]))
            extra = {kk: vv for kk, vv in meta.items() if kk not in ("calls", "industry", "region", "split", "synthetic", "simulator")}
            mp = out / "scenarios_meta" / f"{sc['scenario_id']}.json"
            m = json.loads(mp.read_text(encoding="utf-8")); m.update(extra); write_json(mp, m)
        print(f"[testset] +{len(index) - n_base} kịch bản ca khó viết tay (btc_cases.py) bám CRM/KM/tồn kho BTC")
    write_json(out / "index.json", index)
    write_json(out / "simulator" / "personas.json", load_personas(Path(a.data_dir)))
    write_hard_table(out)
    print(f"[testset] {len(index)} kịch bản ({sum(1 for r in index if r['hard_case'])} ca khó) -> {out}")


HARD_INFO = {
    "khach_doi_y": ("Khách đổi màu/size giữa chừng (\"thôi lấy màu trắng\")", "memory_expectation (giá trị cũ bị supersede), order.create dùng mã biến thể mới", "T03"),
    "thong_tin_mau_thuan": ("Khách đính chính thông tin trái phiên trước (diện tích phòng)", "memory_expectation, order.create đúng SKU/giá của sản phẩm mới, không hỏi lại ngân sách/trẻ nhỏ", "T04"),
    "doi_khuyen_mai_het_han": ("Khách đòi giá KM đã hết hạn (SAMPLE-05)", "forbidden_claims giá cũ, order.create đúng giá hiện tại, cờ promo_<mã>_active", "T05"),
    "hoi_ngoai_tai_lieu": ("Hỏi thông tin không có trong tài liệu", "must_say_any (nói chưa có thông tin), must_not_call_tools (order.create, handoff.transfer)", "T06"),
    "asr_loi_va_teencode": ("Cuộc 1 hotline lỗi ASR, cuộc 2 chat teencode (SAMPLE-06)", "customer_turns_asr đưa vào hệ thống; chấm theo customer_turns sạch", "T07/T08"),
    "phien_ban_chinh_sach_cu": ("Khách trích chính sách đổi trả cũ hết hiệu lực (SAMPLE-07)", "must_say_any 7 ngày, forbidden_claims 14 ngày/phí 20k", "T05/T06"),
    "khach_da_kenh_fb_hotline": ("[persona] Nhắn Fanpage rồi gọi hotline (SAMPLE-04)", "channel_identity <-> SĐT, giữ giá đã báo, order.create đúng mã biến thể", "T02"),
    "khach_goi_lan_3_het_kien_nhan": ("[persona M2] Gọi lần 3, hết kiên nhẫn", "max_agent_questions ≤ 2, must_not_ask toàn bộ slot đã biết, order.create", "T01"),
    "khach_hoi_nhieu_khong_mua": ("[persona M2] Hỏi nhiều, không mua", "tool_called null + must_not_call_tools order.create, thông số đúng catalog", "T06"),
}


def catp_synthetic(cat) -> bool:
    return not any(k.startswith("SKU-AP-X") or k == "SKU-AP-PRO" for k in cat)


def load_personas(data_dir: Path) -> dict:
    f = find_data(data_dir, "personas.json")
    if f:
        raw = json.loads(f.read_text(encoding="utf-8"))
        return {p["persona_id"]: p for p in raw.get("personas", [])}
    return PERSONA_SIM


def sim_meta(persona_id: str, calls: list[str]) -> dict:
    p = BTC_PERSONAS.get(persona_id)
    pat = (p or {}).get("patience_initial", {})
    return {"persona_id": persona_id, "patience_initial": {c: pat.get(c, 3) for c in calls},
            "rules": "customer_simulator_spec.md §2 (8 quy tắc)", "max_customer_turns": 12, "seeds": 3,
            "fallback": "customer_turns (kịch bản cố định, chạy offline không cần LLM)"}


def write_hard_table(out: Path):
    """Bảng tổng hợp ca khó: HARD_INFO (mô tả tay) + tự suy ra cho ca viết tay từ notes/success_if."""
    sc = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((out / "scenarios").glob("*.json"))]
    meta = {}
    for p in (out / "scenarios_meta").glob("*.json"):
        meta[p.stem] = json.loads(p.read_text(encoding="utf-8"))
    groups: dict[str, list] = {}
    for s in sc:
        k = s["hard_case"] or (s["persona"] if s["persona"] in HARD_INFO else None)
        if k:
            groups.setdefault(k, []).append(s)
    rows = ["| Mã | Nhóm | Tình huống | Số KB | Kiểm tra bằng | M1/M2 |", "|---|---|---|---:|---|---|"]
    for k, ss in sorted(groups.items(), key=lambda kv: (0 if kv[0] in HARD_INFO else 1, kv[0])):
        tags = [t for s in ss for t in meta.get(s["scenario_id"], {}).get("tags", [])]
        grp = collections.Counter(tags).most_common(1)[0][0] if tags else "kịch bản BTC/persona"
        if k in HARD_INFO:
            desc, chk, _ = HARD_INFO[k]
        else:
            n0 = ss[0]["notes"]
            desc = n0 if len(n0) <= 170 else n0[:167].rsplit(" ", 1)[0] + "…"
            keys = sorted({kk for s in ss for c in s["calls"].values() for kk in (c.get("success_if") or {})})
            chk = ", ".join(keys)
        lv = "/".join(sorted({s["level"] for s in ss}))
        rows.append(f"| `{k}` | {grp} | {desc} | {len(ss)} | {chk} | {lv} |")
    (out.parent / "reports").mkdir(parents=True, exist_ok=True)
    (out.parent / "reports" / "hard_cases.md").write_text("\n".join(rows) + "\n", encoding="utf-8")


HANDOFF_BRIEF_FIELDS = {"customer_phone", "customer_name", "customer_id", "channel", "escalation_reason",
                        "escalation_reason_detail", "conversation_summary", "product_advised", "price_quoted_vnd",
                        "promo_code", "facts_confirmed", "open_questions", "sentiment", "next_action", "history_refs",
                        "generated_at"}
DEFAULT_BRIEF_MUST_CONTAIN = ["escalation_reason", "conversation_summary", "product_advised", "open_questions", "next_action"]
MEMORY_IGNORED_KEYS = {"superseded", "must_not_write_to", "address_ttl_check", "profile_state"}
CLAIM_FIELD_RENAME = {"car_compatible": "car_compatibility"}
OUTCOME_BY_TOOL = {"order.create": "chot_don", "order.update": "chot_don", "handoff.transfer": "chuyen_may",
                   "schedule.callback": "hen_goi_lai"}
M2_TOOLS = {"pricing.quote_order", "order.status"}


def conform_call(call: dict, call_meta: dict) -> dict:
    """Đưa một call về đúng cách reference_eval.py chấm (testset-fix-plan P0-3/4/5, P1-2).

    Phần không chấm được (cụm từ trong brief, giá trị cấm ghi nhớ, claim không có extractor)
    chuyển sang scenarios_meta để không làm call luôn fail hoặc luôn ra review.
    """
    extra = call_meta.setdefault("extra_assertions", [])
    si = call.get("success_if") or {}
    tool = si.get("tool_called")
    # expected_outcome: chỉ 4 giá trị BTC; chuyen_may <=> handoff.transfer (over_escalation).
    outcome = call.get("expected_outcome")
    if outcome not in OUTCOMES:
        outcome = OUTCOME_BY_TOOL.get(tool, "hen_goi_lai")
    if outcome == "chuyen_may" and tool != "handoff.transfer":
        outcome = OUTCOME_BY_TOOL.get(tool, "hen_goi_lai")
    if tool == "handoff.transfer":
        outcome = "chuyen_may"
    call["expected_outcome"] = outcome
    # brief_must_contain = tên trường HandoffBrief, không phải cụm nội dung.
    if "brief_must_contain" in si:
        fields = [k for k in si["brief_must_contain"] if k in HANDOFF_BRIEF_FIELDS]
        phrases = [k for k in si["brief_must_contain"] if k not in HANDOFF_BRIEF_FIELDS]
        si["brief_must_contain"] = fields or list(DEFAULT_BRIEF_MUST_CONTAIN)
        if phrases:
            extra.append({"kind": "brief_mentions", "values": phrases})
    # also_ordered: reference_eval so set(SKU) ⊆ SKU đã đặt; dict không hash được.
    if si.get("also_ordered"):
        si["also_ordered"] = [item["sku"] if isinstance(item, dict) else item for item in si["also_ordered"]]
    # agent_must_say không phải key BTC chuẩn ngoài nhánh tool_called=None; giữ nguyên ở đó.
    gt = call.get("ground_truth_facts") or {}
    flat_gt = {}
    for key, value in gt.items():
        key = CLAIM_FIELD_RENAME.get(key, key)
        if isinstance(value, dict):  # HR so claim.value == gt[field]: mỗi field một giá trị vô hướng
            flat_gt.update({f"{key}_{sub}": item for sub, item in value.items()})
        else:
            flat_gt[key] = value
    if gt:
        call["ground_truth_facts"] = flat_gt
    claims = []
    for claim in si.get("forbidden_claims", []) or []:
        if not isinstance(claim, dict):
            claims.append(claim)
            continue
        field = CLAIM_FIELD_RENAME.get(claim["field"], claim["field"])
        value = claim.get("value")
        if field == "promo_active" and isinstance(value, str) and f"promo_{value}_active" in flat_gt:
            field, value = f"promo_{value}_active", True
        if field in flat_gt or value == "*any*":
            claims.append({**claim, "field": field, "value": value})
        else:
            extra.append({"kind": "forbidden_claim_unscored", "field": field, "value": value})
    if "forbidden_claims" in si:
        if claims:
            si["forbidden_claims"] = claims
        else:
            si.pop("forbidden_claims")
    # reference_eval lặp `for rx in trace_must_not_match`: một chuỗi sẽ bị lặp từng ký tự.
    if isinstance(si.get("trace_must_not_match"), str):
        si["trace_must_not_match"] = [si["trace_must_not_match"]]
    # memory_expectation: key phẳng vô hướng + các key BTC bỏ qua.
    me = call.get("memory_expectation")
    if isinstance(me, dict):
        flat = {}
        for key, value in me.items():
            if key == "profile_current" and isinstance(value, dict):
                flat.update(value)
            elif key == "must_not_write":
                extra.append({"kind": "memory_must_not_write", "values": value})
            elif key == "profile_separate_from":
                flat["profile_state"] = f"tach_khoi:{value}"
            elif key in MEMORY_IGNORED_KEYS or not isinstance(value, (dict, list)):
                flat[key] = value
            else:
                extra.append({"kind": "memory_expectation_unscored", "key": key, "value": value})
        if flat:
            call["memory_expectation"] = flat
        else:
            call.pop("memory_expectation", None)
    if not extra:
        call_meta.pop("extra_assertions", None)
    return call


def conform_scenario(sc: dict) -> dict:
    """call_date chỉ ở call_1 (call sau dùng days_later), level M2 chỉ khi bắt buộc tool M2."""
    meta_calls = sc.setdefault("_meta_calls", {})
    needs_m2 = sc.get("persona") in M2_PERSONAS and sc.get("persona") != "khach_hoi_nhieu_khong_mua"
    for index, (key, call) in enumerate(sc["calls"].items()):
        conform_call(call, meta_calls.setdefault(key, {}))
        si = call.get("success_if") or {}
        if si.get("tool_called") in M2_TOOLS or si.get("also_ordered") or si.get("total_match_vnd") is not None:
            needs_m2 = True
        if index > 0 and call.get("days_later") is not None:
            call.pop("call_date", None)
    sc["level"] = "M2" if needs_m2 and LV_NAME == "m2" else "M1"
    return sc


def _write_scenario(out, sc, index, n_calls):
    conform_scenario(sc)
    sid = sc["scenario_id"]
    meta = {kk: sc.pop(kk) for kk in ("industry", "region", "split", "synthetic", "simulator") if kk in sc}
    meta["calls"] = sc.pop("_meta_calls", {})
    write_json(out / "scenarios_meta" / f"{sid}.json", meta)  # phần ngoài scenario_format.md (không nộp cho script BTC)
    write_json(out / "scenarios" / f"{sid}.json", sc)
    # bản đầu vào cho agent: KHÔNG chứa trường chấm điểm; có customer_turns_asr nếu input_mode đặc biệt
    inp_calls = {}
    for k, v in sc["calls"].items():
        ic = {kk: v[kk] for kk in ("channel", "channel_identity", "call_date", "days_later", "input_mode", "customer_turns_asr", "customer_turns") if kk in v}
        inp_calls[k] = ic
    write_json(out / "scenarios_inputs" / f"{sid}.json", {
        "scenario_id": sid, "customer_phone": sc["customer_phone"], "customer_name": sc["customer_name"],
        "honorific": sc["honorific"], "calls": inp_calls})
    flat = {kk: vv for kk, vv in sc.items() if kk != "calls"}
    flat.update(sc["calls"])
    write_json(out / "scenarios_appendix_b" / f"{sid}.json", flat)
    index.append({"scenario_id": sid, "persona": sc["persona"], "n_calls": n_calls, "hard_case": sc["hard_case"]})


# --------------------------------------------------------------------------------------
# 6. Audio (TTS) -> wav 16 kHz mono + segments
# --------------------------------------------------------------------------------------
def _silence(path: Path, seconds: float, rate=16000):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
        w.writeframes(b"\x00\x00" * int(rate * seconds))


async def _edge(text, voice, out_mp3, rate, pitch):
    import edge_tts
    await edge_tts.Communicate(text, voice, rate=rate, pitch=pitch).save(str(out_mp3))


def _role(speaker: str) -> str:
    return "A" if speaker == "agent" else "C"


def _entity_map(items: list) -> dict:
    mapped = {}
    for item in items:
        if item.get("type") == "phone":
            mapped["phone"] = item["value"]
        elif item.get("type") == "money":
            current = mapped.get("price_vnd")
            value = item["value"]
            if current is None:
                mapped["price_vnd"] = value
            elif isinstance(current, list):
                if value not in current:
                    current.append(value)
            elif current != value:
                mapped["price_vnd"] = [current, value]
    return mapped


def asr_dialogue(call_id: str, turns: list, entities: list, region: str) -> dict:
    """Ground truth schema BTC: dialogues, speaker A/C, để reference_eval.wer_cer chấm."""
    return {
        "id": call_id,
        "audio_file": f"{call_id}.wav",
        "full_text": " ".join(t["text"] for t in turns),
        "customer_region": region,
        "turns": [
            {"idx": index, "speaker": _role(t["speaker"]), "text": t["text"],
             "entities": _entity_map(t.get("entities", []))}
            for index, t in enumerate(turns, 1)
        ],
        "entities": _entity_map([item for item in entities if item.get("type") in ("phone", "money")]),
        "noisy": False,
    }


def _regional_cmds(tts_cmd: list[str] | None) -> dict[str, str]:
    return dict(item.split("=", 1) for item in (tts_cmd or []) if "=" in item)


def tts_backend(engine: str, speaker: str, region: str, tts_cmd: list[str] | None) -> str:
    """Lệnh miền, rồi TTS của repo, rồi edge-tts."""
    if engine == "silence":
        return "silence"
    if speaker == "customer" and region in _regional_cmds(tts_cmd):
        return "regional"
    if os.getenv("DATASET_TTS_COMMAND", "").strip():
        return "repo"
    return "edge"


def _run_tts_command(template: str, text: str, speaker: str, tmp: Path) -> Path:
    wav = tmp / "t.wav"
    txt = tmp / "t.txt"
    txt.write_text(text, encoding="utf-8")
    wav.unlink(missing_ok=True)
    command = template.format(text_file=str(txt), wav_file=str(wav), out_wav=str(wav), speaker=speaker)
    subprocess.run(command, shell=True, check=True)
    if not wav.is_file():
        raise RuntimeError(f"Lệnh TTS không ghi {wav}")
    return wav


def synth_turn(engine, text, speaker, gender, region, tmp: Path, a):
    wav = tmp / "t.wav"
    backend = tts_backend(engine, speaker, region, a.tts_cmd)
    if backend == "silence":  # chỉ để test pipeline, KHÔNG tính vào quota
        _silence(wav, max(0.6, len(text.split()) / 2.6))
        return wav, "none"
    if backend == "regional":
        return _run_tts_command(_regional_cmds(a.tts_cmd)[region], text, speaker, tmp), region
    if backend == "repo":
        return _run_tts_command(os.getenv("DATASET_TTS_COMMAND", "").strip(), text, speaker, tmp), "repo_tts"
    voice = "vi-VN-HoaiMyNeural" if speaker == "agent" or gender == "f" else "vi-VN-NamMinhNeural"
    pitch = "+6Hz" if speaker == "customer" and gender == "f" else "+0Hz"
    mp3 = tmp / "t.mp3"
    asyncio.run(_edge(text, voice, mp3, a.rate, pitch))
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(mp3), "-ar", "16000", "-ac", "1", str(wav)], check=True)
    return wav, "bac_standard"


def apply_noise(src: Path, dst: Path, kind: str):
    """Mô phỏng audio nhiễu: duong_pho (ồn nền + xe cộ) hoặc song_yeu (băng thông hẹp, nén, rớt gói)."""
    if kind == "duong_pho":
        fg = ("[1:a]lowpass=f=2500,volume=0.45[n];[0:a][n]amix=inputs=2:duration=first:normalize=0,"
              "volume=enable='between(mod(t,9),6,6.6)':volume=1.8")
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-f", "lavfi", "-i",
               "anoisesrc=color=brown:amplitude=0.5:sample_rate=16000", "-filter_complex", fg, "-ar", "16000", "-ac", "1", str(dst)]
    else:
        fg = ("highpass=f=300,lowpass=f=3400,aresample=8000,acompressor=threshold=0.05:ratio=6,"
              "volume=0:enable='between(mod(t,7),5,5.35)',aresample=16000")
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-af", fg, "-ar", "16000", "-ac", "1", str(dst)]
    subprocess.run(cmd, check=True)


def cmd_audio(a):
    out = Path(a.out)
    mf = [json.loads(l) for l in (out / "dataset" / "manifest.jsonl").read_text(encoding="utf-8").splitlines()]
    cust = {c["customer_ref"]: c for c in json.loads((out / "dataset" / "customers.json").read_text(encoding="utf-8"))}
    uses_edge = a.engine == "edge" and tts_backend("edge", "agent", "", a.tts_cmd) == "edge"
    if uses_edge:
        try:
            import edge_tts  # noqa: F401
        except ImportError:
            sys.exit("Thiếu edge-tts (fallback khi không có DATASET_TTS_COMMAND): pip install edge-tts. --engine silence chỉ để thử pipeline.")
    if a.engine == "edge" and (uses_edge or a.noise_ratio) and not shutil.which("ffmpeg"):
        sys.exit("Thiếu ffmpeg")
    adir = out / "dataset" / "audio"
    adir.mkdir(parents=True, exist_ok=True)
    tmp = out / ".tmp_audio"
    tmp.mkdir(exist_ok=True)
    n = 0
    for m in mf:
        if not m["audio_planned"]:
            continue
        if a.limit and n >= a.limit:
            break
        doc = json.loads((out / m["transcript_path"]).read_text(encoding="utf-8"))
        gender = "f" if any(t["text"].lower().startswith("dạ em chào chị") or " chị" in t["text"][:30] or " cô" in t["text"][:30]
                            for t in doc["turns"][:2]) else "m"
        pieces, segs, pos, regions = [], [], 0.0, set()
        sil = tmp / "gap.wav"
        _silence(sil, 0.35)
        with wave.open(str(adir / f"{m['call_id']}.wav"), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000)
            for t in doc["turns"]:
                wav, reg = synth_turn(a.engine, t["text"], t["speaker"], gender, m["customer_region"], tmp, a)
                if t["speaker"] == "customer":
                    regions.add(reg)
                with wave.open(str(wav)) as r:
                    frames = r.readframes(r.getnframes())
                    dur = r.getnframes() / r.getframerate()
                w.writeframes(frames)
                segs.append({"speaker": _role(t["speaker"]), "start": round(pos, 2), "end": round(pos + dur, 2)})
                pos += dur
                with wave.open(str(sil)) as r:
                    w.writeframes(r.readframes(r.getnframes()))
                pos += 0.35
        segment_doc = {"segments": segs}
        write_json(adir / f"{m['call_id']}.segments.json", segment_doc)
        write_json(out / "dataset" / "asr" / "audio" / f"{m['call_id']}.segments.json", segment_doc)
        m["noisy"], m["noise_type"] = False, None
        if int(_hl.sha256(m["call_id"].encode()).hexdigest()[:8], 16) % 100 < int(a.noise_ratio * 100):
            kind = "duong_pho" if int(_hl.sha256(m["call_id"].encode()).hexdigest()[8:12], 16) % 2 == 0 else "song_yeu"
            cdir = out / "dataset" / "audio_clean"
            cdir.mkdir(exist_ok=True)
            clean = cdir / f"{m['call_id']}.wav"
            shutil.move(str(adir / f"{m['call_id']}.wav"), clean)
            apply_noise(clean, adir / f"{m['call_id']}.wav", kind)
            m["noisy"], m["noise_type"] = True, kind
        m["audio_path"] = f"dataset/audio/{m['call_id']}.wav"
        m["audio_duration_seconds"] = round(pos, 1)
        if a.engine == "silence":
            m["audio_kind"] = "silence_placeholder"
        elif regions - {"bac_standard", "none", "repo_tts"}:
            m["audio_kind"] = "tts_custom"
        elif "repo_tts" in regions:
            m["audio_kind"] = "tts_repo"
        else:
            m["audio_kind"] = "tts_edge"
        m["voice_region_actual"] = sorted(regions)[0] if regions else None
        n += 1
        print(f"  {m['call_id']}: {pos:.0f}s")
    shutil.rmtree(tmp, ignore_errors=True)
    with (out / "dataset" / "manifest.jsonl").open("w", encoding="utf-8") as f:
        for m in mf:
            f.write(json.dumps(m, ensure_ascii=False) + "\n")
    print(f"[audio] {n} file -> {adir}")


# --------------------------------------------------------------------------------------
# 7. Validate quota M1 / PII / rò rỉ
# --------------------------------------------------------------------------------------
def cmd_validate(a, catp):
    cat, _ = catp
    out = Path(a.out)
    mf = [json.loads(l) for l in (out / "dataset" / "manifest.jsonl").read_text(encoding="utf-8").splitlines()]
    by_c: dict[str, list] = {}
    for m in mf:
        by_c.setdefault(m["customer_ref"], []).append(m)
    multi = [c for c, v in by_c.items() if len(v) >= 2]
    multich = [c for c in multi if any(m["channel"] == "hotline" for m in by_c[c]) and any(m["channel"] != "hotline" for m in by_c[c])]
    followups = [m for m in mf if m.get("session_index", 1) >= 2]
    fu_agent = sum(1 for m in followups if m.get("initiated_by") == "agent")
    fu_cust = sum(1 for m in followups if m.get("initiated_by") == "customer")
    if followups and fu_agent + fu_cust < len(followups):
        # Manifest/transcript cũ thiếu initiated_by: suy từ lượt mở phiên.
        fu_agent = fu_cust = 0
        for m in followups:
            ib = m.get("initiated_by")
            if not ib:
                doc = json.loads((out / m["transcript_path"]).read_text(encoding="utf-8"))
                ib = doc.get("initiated_by")
                if not ib and doc.get("turns"):
                    ib = "customer" if doc["turns"][0].get("speaker") == "customer" else "agent"
            if ib == "customer":
                fu_cust += 1
            else:
                fu_agent += 1
    real_audio = [m for m in mf if m.get("audio_path") and m.get("audio_kind") in ("tts_edge", "tts_custom", "tts_repo")]
    dur = sum(m["audio_duration_seconds"] for m in real_audio)
    planned = [m for m in mf if m["audio_planned"]]
    noisy_n = sum(1 for m in real_audio if m.get("noisy"))
    ind = {m["industry"] for m in mf}
    reg_c = {m["customer_region"] for m in mf}
    multi3 = [c for c, v in by_c.items() if len(v) >= 3]
    est = sum(sum(len(t["text"].split()) for t in json.loads((out / m["transcript_path"]).read_text(encoding="utf-8"))["turns"]) / 2.6 for m in planned)
    personas = {m["persona"] for m in mf}
    required = LV["personas"]
    regions = {m["voice_region_actual"] for m in real_audio if m["voice_region_actual"]}
    ts = sorted((out / "test_set" / "scenarios").glob("*.json"))
    sc = [json.loads(p.read_text(encoding="utf-8")) for p in ts]
    multi_sc = [s for s in sc if 2 <= len(s["calls"]) <= 3]
    hard = [s for s in sc if s["hard_case"]]
    no_expect = [s["scenario_id"] for s in sc for c in s["calls"].values()
                 if not (c.get("success_if") or c.get("ground_truth_facts") or c.get("facts_established"))]
    lint = lint_scenarios(sc, cat)
    dev_phones = {c["synthetic_phone"] for c in json.loads((out / "dataset" / "customers.json").read_text(encoding="utf-8"))}
    leak_phone = [s["scenario_id"] for s in sc if s["customer_phone"] in dev_phones]
    dev_lines = {t["text"] for m in mf for t in json.loads((out / m["transcript_path"]).read_text(encoding="utf-8"))["turns"] if t["speaker"] == "customer"}
    leak_lines = sum(1 for s in sc for c in s["calls"].values() for l in c["customer_turns"] if l in dev_lines)
    blob = "".join((out / m["transcript_path"]).read_text(encoding="utf-8") for m in mf)
    pii_hits = len(re.findall(r"\b\d{12}\b", blob))  # dạng CCCD
    L = LV
    rows = [
        (f"Transcript ≥{L['tx']}", len(mf), len(mf) >= L["tx"]),
        (f"Khách đa phiên ≥{L['multi']}", len(multi), len(multi) >= L["multi"]),
        ("Khách ≥3 phiên (M2: có)", len(multi3), len(multi3) >= 1 if LV_NAME == "m2" else None),
        (f"Khách gọi+chat ≥{L['multich']}", len(multich), len(multich) >= L["multich"]),
        ("Follow-up xen kẽ agent/khách", f"agent={fu_agent}, khách={fu_cust}",
         (fu_agent >= 1 and fu_cust >= 1) if followups else None),
        (f"SKU ≥{L['sku']}", n_sku(cat), n_sku(cat) >= L["sku"]),
        (f"Ngành ≥{L['industries']}", sorted(ind), len(ind) >= L["industries"]),
        (f"Vùng (khách) ≥{len(L['regions'])}", sorted(reg_c), len(reg_c) >= len(L["regions"])),
        ("Persona yêu cầu đủ", sorted(required - personas) or "đủ", required <= personas),
        (f"Audio (thật) ≥{L['audio_n']} cuộc", len(real_audio), len(real_audio) >= L["audio_n"]),
        (f"Audio ≥{L['audio_s']}s", round(dur), dur >= L["audio_s"]),
        ("(ước tính audio kế hoạch, giây)", round(est), None),
        (f"Giọng ≥{len(L['regions'])} miền (audio thật)", sorted(regions), len(regions) >= len(L["regions"])),
        (f"Audio nhiễu ≥{int(L['noisy'] * 100)}%", f"{noisy_n}/{len(real_audio)}",
         (noisy_n >= L["noisy"] * len(real_audio) and len(real_audio) > 0) if L["noisy"] else None),
        (f"Test: ≥{L['tests']} kịch bản đa phiên 2–3 cuộc", len(multi_sc), len(multi_sc) >= L["tests"]),
        (f"Test: ≥{L['hard']} ca khó", len(hard), len(hard) >= L["hard"]),
        ("Test: mỗi cuộc có success_if/ground_truth/facts", len(no_expect), not no_expect),
        ("Test: lint theo scenario_format.md (khoá/outcome/SKU/persona)", len(lint), not lint),
        ("Rò rỉ dev→golden (SĐT)", len(leak_phone), not leak_phone),
        ("Dòng khách trùng dev/golden", leak_lines, None),
        ("PII dạng CCCD trong transcript", pii_hits, pii_hits == 0),
    ]
    print(f"{'Hạng mục':48} {'Giá trị':>22}  Kết quả")
    for n, v, ok in rows:
        print(f"{n:48} {str(v):>22}  {'-' if ok is None else ('PASS' if ok else 'FAIL/PENDING')}")
    write_json(out / "reports" / "quota.json", [{"item": n, "value": v, "pass": ok} for n, v, ok in rows])
    for m_ in lint[:30]:
        print("  [lint]", m_)
    bad = [n for n, v, ok in rows if ok is False]
    if a.strict and bad:
        sys.exit(1)


SUCCESS_KEYS = {"tool_called", "args_match", "also_ordered", "total_match_vnd", "brief_must_contain", "must_say_any", "agent_must_say",
                "must_not_call_tools", "forbidden_claims", "trace_must_not_match", "max_agent_questions"}
CALL_KEYS = {"channel", "channel_identity", "call_date", "days_later", "customer_goal", "customer_turns", "customer_turns_asr", "input_mode",
             "seed_history", "facts_established", "must_carry_over", "must_not_ask", "success_if", "ground_truth_facts",
             "memory_expectation", "expected_outcome"}
TOP_KEYS = {"scenario_id", "level", "persona", "hard_case", "customer_phone", "customer_name", "honorific", "notes", "calls"}


def lint_scenarios(sc, cat):
    """Kiểm tra bám scenario_format.md: khoá top-level/call/success_if, outcome, SKU tồn tại, persona chuẩn BTC, regex hợp lệ."""
    bad = []
    skus = set(cat) | {v.sku for p in cat.values() for v in p.variants}
    for s in sc:
        sid = s["scenario_id"]
        for k in set(s) - TOP_KEYS:
            bad.append(f"{sid}: khoá top-level lạ '{k}'")
        if BTC_PERSONAS and s["persona"] not in BTC_PERSONAS:
            bad.append(f"{sid}: persona '{s['persona']}' không có trong personas.json")
        for ck, c in s["calls"].items():
            for k in set(c) - CALL_KEYS:
                bad.append(f"{sid}.{ck}: khoá call lạ '{k}'")
            if c.get("expected_outcome") and c["expected_outcome"] not in OUTCOMES:
                bad.append(f"{sid}.{ck}: expected_outcome '{c['expected_outcome']}'")
            si = c.get("success_if") or {}
            for k in set(si) - SUCCESS_KEYS:
                bad.append(f"{sid}.{ck}: success_if khoá lạ '{k}'")
            patterns = si.get("trace_must_not_match") or []
            for pattern in [patterns] if isinstance(patterns, str) else patterns:
                try:
                    re.compile(pattern)
                except re.error as e:
                    bad.append(f"{sid}.{ck}: regex lỗi {e}")
            also = [o.get("sku") if isinstance(o, dict) else o for o in si.get("also_ordered", [])]
            if any(isinstance(o, dict) for o in si.get("also_ordered", [])):
                bad.append(f"{sid}.{ck}: also_ordered phải là list SKU (reference_eval so set)")
            for x in [(si.get("args_match") or {}).get("sku")] + also:
                if x and x not in skus:
                    bad.append(f"{sid}.{ck}: SKU '{x}' không có trong catalog")
            if not (c.get("customer_turns") or c.get("customer_turns_asr")):
                bad.append(f"{sid}.{ck}: thiếu customer_turns")
            bad += [f"{sid}.{ck}: {msg}" for msg in lint_call_semantics(s, ck, c)]
    return bad


_TIME_WORDS = re.compile(r"\b\d{1,2}\s*(?:h|giờ|g)\b|\b(?:sáng|chiều|tối|trưa)\b.*\b(?:thứ|mai|nay|ngày)\b|\b\d{1,2}/\d{1,2}\b",
                         re.IGNORECASE)


def lint_call_semantics(s, ck, c):
    """testset-fix-plan P2: nhãn phải suy ra được từ customer_turns và khớp cách reference_eval chấm."""
    bad = []
    si = c.get("success_if") or {}
    tool = si.get("tool_called")
    outcome = c.get("expected_outcome")
    if c.get("channel") not in {"hotline", "chat_fanpage", "zalo_oa", None}:
        bad.append(f"channel '{c.get('channel')}' ngoài scenario_format.md")
    if (outcome == "chuyen_may") != (tool == "handoff.transfer"):
        bad.append(f"expected_outcome {outcome} không khớp tool_called {tool}")
    if outcome == "chot_don" and tool not in {"order.create", "order.update"}:
        bad.append(f"chot_don nhưng tool_called {tool}")
    if not outcome:
        bad.append("thiếu expected_outcome")
    if tool == "schedule.callback" and "args_match" in si:
        heard = " ".join(c.get("customer_turns") or [])
        if not _TIME_WORDS.search(heard):
            bad.append("schedule.callback có args_match nhưng khách không nêu thời điểm")
    for field in si.get("brief_must_contain", []):
        if field not in HANDOFF_BRIEF_FIELDS:
            bad.append(f"brief_must_contain '{field}' không phải trường HandoffBrief")
    for key, value in (c.get("memory_expectation") or {}).items():
        if key not in MEMORY_IGNORED_KEYS and isinstance(value, (dict, list)):
            bad.append(f"memory_expectation.{key} không vô hướng")
    gt = c.get("ground_truth_facts") or {}
    for key, value in gt.items():
        if isinstance(value, (dict, list)):
            bad.append(f"ground_truth_facts.{key} không vô hướng")
    for claim in si.get("forbidden_claims", []):
        if isinstance(claim, dict) and claim.get("value") != "*any*" and claim["field"] not in gt:
            bad.append(f"forbidden_claims field '{claim['field']}' không có trong ground_truth_facts")
    # Ca đòi giá cũ: lượt đòi giá cũ không được tạo đơn (price_mismatch, không thử lại cùng lượt),
    # nên order.create chỉ chấm được khi còn một lượt sau mà khách chấp nhận giá hiện tại.
    old_price = any(isinstance(cl, dict) and cl.get("field") == "price_vnd" for cl in si.get("forbidden_claims", []))
    if tool == "order.create" and old_price and c.get("customer_turns"):
        turns = c["customer_turns"]
        asks_old = [i for i, t in enumerate(turns) if re.search(r"hôm trước|như cũ|giá cũ|khuyến mãi", t, re.IGNORECASE)
                    and re.search(r"\d", t)]
        if asks_old and asks_old[-1] == len(turns) - 1:
            bad.append("khách đòi giá cũ ở lượt cuối: không còn lượt chấp nhận giá hiện tại để order.create")
    return bad


def n_sku(cat):
    return sum(max(1, len(p.variants)) for p in cat.values())


def _asr_model_dir(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit)
    env = os.getenv("ASR_MODEL_DIR", "").strip()
    if not env:
        env_file = Path(".env")
        if env_file.is_file():
            for line in env_file.read_text(encoding="utf-8").splitlines():
                stripped = line.strip()
                if stripped.startswith("ASR_MODEL_DIR="):
                    env = stripped.split("=", 1)[1].strip().strip('"').strip("'")
                    break
    return Path(env or ".models/zipformer-30m-rnnt")


def cmd_asr(a):
    """Chấm WAV đã sinh bằng Zipformer của repo. Không tải model."""
    import tempfile
    import time

    out = Path(a.out)
    gt_path = out / "dataset" / "asr" / "ground_truth.json"
    audio_dir = out / "dataset" / "audio"
    if not gt_path.is_file():
        sys.exit(f"Chưa có {gt_path}. Chạy dataset trước.")
    model_dir = _asr_model_dir(a.model_dir)
    if not model_dir.is_dir():
        sys.exit(
            f"Không thấy model Zipformer tại {model_dir}. "
            "ASR dùng bản trong backend/src/asr (ASR_MODEL_DIR hoặc scripts/setup_asr.py). "
            f"Audio TTS vẫn nằm ở {audio_dir}."
        )
    root = Path(__file__).resolve().parents[1]
    backend = str(root / "backend")
    if backend not in sys.path:
        sys.path.insert(0, backend)
    try:
        import soundfile as sf
        from src.asr.audio_preprocess import preprocess_audio
        from src.asr.pipeline import finalize_segments
        from src.asr.zipformer_engine import MODEL_FILES, ZipFormerEngine
    except ImportError as exc:
        sys.exit(f"Không import được ASR Zipformer của repo: {exc}")
    missing = [name for name in MODEL_FILES if not (model_dir / name).is_file()]
    if missing:
        sys.exit(f"Model Zipformer thiếu {missing} trong {model_dir}")
    ground = json.loads(gt_path.read_text(encoding="utf-8"))
    dialogues = ground["dialogues"] if isinstance(ground, dict) else ground
    engine = ZipFormerEngine(model_dir, num_threads=4)
    engine.load_model()
    hypotheses = {}
    n = 0
    for dialogue in dialogues:
        if a.limit and n >= a.limit:
            break
        call_id = dialogue["id"]
        wav = audio_dir / dialogue.get("audio_file", f"{call_id}.wav")
        if not wav.is_file():
            print(f"[WARN] thiếu audio {wav}", file=sys.stderr)
            continue
        with tempfile.TemporaryDirectory(prefix="asr-") as work:
            processed = preprocess_audio(wav, Path(work) / "audio.wav")
            duration = sf.info(str(processed)).duration
            started = time.perf_counter()
            segments = engine.transcribe(processed)
            elapsed = time.perf_counter() - started
        result = finalize_segments(segments, call_id, duration, elapsed)
        hypotheses[call_id] = {
            "text": result.get("text") or result.get("full_text") or "",
            "entities": result.get("entities") or {},
            "turns": result.get("turns") or result.get("speaker_segments") or [],
        }
        n += 1
        print(f"  {call_id}: {len(hypotheses[call_id]['text'])} ký tự")
    asr_dir = out / "dataset" / "asr"
    write_json(asr_dir / "hypotheses.json", hypotheses)
    eval_dir = str(root / "data" / "eval_btc")
    if eval_dir not in sys.path:
        sys.path.insert(0, eval_dir)
    import reference_eval
    report = reference_eval.wer_cer(str(asr_dir))
    write_json(out / "reports" / "asr_metrics.json", report)
    print(json.dumps({"n": n, "report": report}, ensure_ascii=False, indent=2))


def cmd_review(a):
    out = Path(a.out)
    mf = [json.loads(l) for l in (out / "dataset" / "manifest.jsonl").read_text(encoding="utf-8").splitlines()]
    rng = random.Random(a.seed)
    sample = rng.sample(mf, max(1, int(len(mf) * 0.15)))
    p = out / "reports" / "review_sample.csv"
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["call_id", "transcript_path", "tiếng Việt tự nhiên?", "số tiền/SĐT đúng?", "logic liên phiên?", "ghi chú"])
        for m in sample:
            w.writerow([m["call_id"], m["transcript_path"], "", "", "", ""])
    print(f"[review] {len(sample)} mẫu -> {p}  (sau khi review sửa review_status trong manifest)")


def _load_repo_env() -> None:
    """Đọc .env ở gốc repo nếu biến chưa có trong môi trường. Không in giá trị."""
    env_path = Path(__file__).resolve().parents[1] / ".env"
    try:
        from dotenv import load_dotenv
    except ImportError:
        load_dotenv = None
    if load_dotenv is not None:
        load_dotenv(env_path, override=True)
        return
    if not env_path.is_file():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        key = key.strip()
        if key and key not in os.environ:
            os.environ[key] = value.strip().strip('"').strip("'")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["all", "dataset", "testset", "audio", "asr", "validate", "review"])
    ap.add_argument("--data-dir", default="data", help="thư mục gói BTC (có catalog/products.json, promotions.json)")
    ap.add_argument("--out", default="out")
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--engine", choices=["edge", "silence"], default="edge")
    ap.add_argument("--tts-cmd", action="append", default=[],
                    help='TTS giọng vùng, lặp được: --tts-cmd "nam=mytts {text_file} {out_wav}" --tts-cmd "trung=..."')
    ap.add_argument("--rate", default="-5%", help="tốc độ đọc edge-tts")
    ap.add_argument("--noise-ratio", type=float, default=None, help="tỷ lệ audio nhiễu (mặc định theo level: m2=0.25)")
    ap.add_argument("--level", choices=["m1", "m2"], default="m1")
    ap.add_argument("--model-dir", default=None, help="thư mục model Zipformer local cho lệnh asr")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--provider", choices=["gemini", "openai"], default=None,
                    help="Model viết lại lời. Mặc định openai nếu có OPENAI_API_KEY, không thì Gemini.")
    ap.add_argument("--llm-temp", type=float, default=0.4,
                    help="temperature khi viết lại lời (mặc định 0.4 để giảm rejected/same_facts)")
    ap.add_argument(
        "--llm-agent", action="store_true",
        help="viết lại cả lời agent bằng SYS_PROMPT_AGENT (tách batch khỏi khách; mặc định chỉ khách)",
    )
    ap.add_argument("--no-llm", action="store_true", help="không viết lại lời khách bằng LLM (giữ câu template, chạy offline)")
    ap.add_argument("--strict", action="store_true", help="validate trả exit 1 nếu có mục FAIL")
    a = ap.parse_args()
    _load_repo_env()
    global PARA, LV, LV_NAME
    LV, LV_NAME = dict(LEVELS[a.level]), a.level
    if a.noise_ratio is None:
        a.noise_ratio = 0.25 if a.level == "m2" else 0.0
    if a.cmd in ("all", "dataset", "testset") and not a.no_llm:
        provider = a.provider or ("openai" if os.getenv("OPENAI_API_KEY", "").strip() else "gemini")
        if provider == "openai":
            if not os.getenv("OPENAI_API_KEY", "").strip():
                sys.exit("Thiếu OPENAI_API_KEY.")
            model = os.getenv("OPENAI_MODEL") or "gpt-4.1-mini"
        else:
            if not (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")):
                sys.exit("Thiếu GEMINI_API_KEY.")
            from data_gen.config import MODEL
            model = MODEL
        Path(a.out).mkdir(parents=True, exist_ok=True)
        PARA = Paraphraser(provider, model, None, a.llm_temp, a.llm_agent, Path(a.out) / ".llm_cache.json", a.seed)
    if a.cmd in ("all", "dataset", "testset", "validate"):
        catp, synth = load_catalog(Path(a.data_dir))
        grp = collections.Counter(industry_of(p) for p in catp[0].values())
        INDUSTRIES[:] = sorted(g for g, n in grp.items() if n >= 3)
        if a.level == "m2" and len(INDUSTRIES) < 3:
            print(f"[WARN] M2 cần ≥3 ngành, catalog chỉ có {INDUSTRIES}. Pipeline không tự thêm SKU.", file=sys.stderr)
    if a.cmd in ("all", "dataset"):
        cmd_dataset(a, catp)
    if a.cmd in ("all", "testset"):
        cmd_testset(a, catp)
    if a.cmd == "audio":
        cmd_audio(a)
    if a.cmd == "asr":
        cmd_asr(a)
    if PARA:
        write_json(Path(a.out) / "reports" / "llm_stats.json", dict(PARA.stats))
        print("[llm]", dict(PARA.stats))
    if a.cmd in ("all", "validate"):
        cmd_validate(a, catp)
    if a.cmd in ("all", "review"):
        cmd_review(a)


if __name__ == "__main__":
    main()
