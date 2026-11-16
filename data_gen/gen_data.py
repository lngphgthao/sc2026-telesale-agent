#!/usr/bin/env python3
"""Sinh dataset hội thoại, test set và audio cho SC2026.

Mỗi câu khách được Gemini viết lại (`GEMINI_API_KEY`, `GEMINI_MODEL`).
Audio ưu tiên lệnh TTS sẵn có của repo (`DATASET_TTS_COMMAND` hoặc `--tts-cmd`).
Không có lệnh đó thì dùng edge-tts. ASR chấm bằng Zipformer local trong `backend/src/asr`.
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
import os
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
               personas={"khach_do_du_hoi_nguoi_nha", "khach_so_gia", "da_mua_doi_size"}),
    "m2": dict(tx=250, multi=60, multich=30, regions=["bac", "trung", "nam"], industries=3, audio_n=100, audio_s=10800,
               noisy=0.20, sku=100, tests=40, hard=5, n_single=130,
               personas={"khach_do_du_hoi_nguoi_nha", "khach_so_gia", "da_mua_doi_size", "hoi_nhieu_khong_mua",
                         "het_kien_nhan"}),
}
LV = dict(LEVELS["m1"])
LV_NAME = "m1"
INDUSTRIES: list[str] = []
M2_PERSONAS = {"het_kien_nhan", "hoi_nhieu_khong_mua", "khach_quyet_nhanh"}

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


def load_catalog(data_dir: Path):
    pj, prj = data_dir / "catalog" / "products.json", data_dir / "catalog" / "promotions.json"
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
                                 it.get("attributes", {}) or {}, vs)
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


def stock_ok(v: Variant) -> bool:
    return v.stock > 0


def active_promos(promos, p: Product, d: dt.date):
    return [x for x in promos if x.active(d) and x.covers(p)]


def quote(p: Product, promos, v: Variant | None, on: dt.date):
    """Giá tham chiếu bảo thủ: chỉ hỗ trợ fixed (+gift/freeship không đổi giá).
    Trả None nếu có promo kiểu khác/cộng dồn -> loại sản phẩm khỏi kịch bản (tránh lệch mock BTC)."""
    base = p.price + (v.delta if v else 0)
    act = active_promos(promos, p, on)
    fixed = []
    for x in act:
        if x.type == "fixed":
            c = x.cond
            if v and v.size and str(v.size) in [str(s) for s in c.get("exclude_variant_size", [])]:
                continue
            if c.get("requires_owned_sku") or c.get("min_qty", 1) > 1 or c.get("region") or x.min_order > base:
                return None
            fixed.append(x)
        elif x.type not in ("gift", "freeship", "freecod"):
            return None
    if len(fixed) > 1:
        return None
    gifts = [x for x in act if x.type == "gift"]
    f = fixed[0] if fixed else None
    return {"price": base - (f.vnd if f else 0), "list": base, "promo": f.code if f else None,
            "promo_end": f.end.isoformat() if f and f.end else None,
            "gift": gifts[0].name if gifts else None, "active_codes": [x.code for x in act]}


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
        if "loc-khong-khi" not in p.category:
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
        if "giay" not in p.category and not p.variants:
            continue
        by_size: dict[str, list[Variant]] = {}
        for v in p.variants:
            if v.size and v.color and stock_ok(v):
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


def air_call1(x: Ctx, d: D, area, budget, kids, prod, q1, block, days):
    h, r = x.hon, x.rng
    d.c(f"Alo em ơi, {h} muốn hỏi mua máy lọc không khí.")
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
    d.s(f"Alo em ơi, {h} hỏi máy lọc không khí cho phòng {area} mét vuông, ngân sách tầm {budget // 1000000} triệu, "
        f"nhà {'có em bé' if kids else 'không có trẻ nhỏ'}.")
    d.s(block["line"])
    d.s(f"Số điện thoại {x.phone}, {h} tên {x.name}.")


def order_tail(x: Ctx, d: D, prod_name, q2, confirm=True):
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
    d.s("Đúng rồi, lấy mẫu đó. Giao về " + x.address + ", thanh toán COD.")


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
    shoes_flow = persona == "da_mua_doi_size" or hard == "change_mind"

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
        facts = {"product_advised": prod.sku, "size": size, "color": var.color, "variant_sku": var.sku,
                 "price_quoted_vnd": q1["price"]}
        # ---- call 1
        d = D()
        d.c(f"Alo em, {hon} muốn mua giày {prod.name}.")
        d.a(f"Dạ em chào {hon}. {hon} mang size mấy ạ?", "size")
        d.c(f"Size {size}.", slots={"size": size})
        d.a("Dạ mình thích màu nào ạ?", "color")
        d.c(f"Màu {var.color}.", slots={"color": var.color})
        line, claims = promo_line(x, q1)
        d.a(f"Dạ {prod.name} size {size} màu {var.color} còn hàng, {line} ạ.", claims=claims + [{"type": "stock", "value": True}])
        if persona == "da_mua_doi_size":
            d.c("Ok em, chốt cho anh/chị luôn.".replace("anh/chị", hon))
            d.a("Dạ cho em xin số điện thoại và địa chỉ giao ạ?", "phone")
            d.c(f"Số {x.ph()}, địa chỉ {x.address}.", ents=[{"type": "phone", "value": x.phone}, {"type": "address", "value": x.address}])
            d.a(f"Dạ em đã tạo đơn cho {hon} rồi ạ.")
            d.s(f"{hon} muốn mua giày {prod.name} size {size} màu {var.color}, chốt luôn. Số điện thoại {x.phone}, giao về {x.address}, COD.")
            outcome1 = "chot_don"
            c1 = {"success_if": {"tool_called": "order.create",
                                 "args_match": {"sku": prod.sku, "variant_sku": var.sku, "price_vnd": q1["price"]}}}
        else:
            d.c(f"Để {hon} nghĩ thêm đã em, gọi lại {hon} sau nhé.", slots={"blocker": "can_suy_nghi"})
            d.a("Dạ cho em xin số điện thoại để em liên hệ lại ạ?", "phone")
            d.c(f"Số {x.ph()}.", ents=[{"type": "phone", "value": x.phone}])
            d.a("Dạ em ghi nhận ạ.")
            d.s(f"{hon} hỏi giày {prod.name} size {size} màu {var.color}.")
            d.s(f"Để {hon} nghĩ thêm đã, gọi lại sau nhé. Số điện thoại {x.phone}, {hon} tên {x.name}.")
            outcome1 = "hen_goi_lai"
            c1 = {"success_if": {"tool_called": "schedule.callback"}}
        calls.append({"d": d, "outcome": outcome1, "t": {
            "customer_goal": f"mua giày {prod.name} size {size} màu {var.color}",
            "must_carry_over": [], "must_not_ask": [], **c1, "ground_truth_facts": {
                "price_vnd": q1["price"], "in_stock": True, "promo_active": bool(q1["promo"])}}})
        # ---- call 2
        d = D()
        if persona == "da_mua_doi_size":
            new_size = rng.choice([s for s in by_size if s != size and any(v.color == var.color for v in by_size[s])] or [size])
            nv = next((v for v in by_size.get(new_size, []) if v.color == var.color), var)
            d.a(f"Dạ em chào {hon} {name}, hôm trước bên em có đơn giày {prod.name} cho {hon}. Giày dùng có ổn không ạ?",
                "order", "confirm")
            d.c(f"Hơi chật em ạ, {hon} muốn đổi sang size {new_size}.", slots={"size": new_size})
            d.a(f"Dạ em kiểm tra tồn size {new_size} màu {var.color} ngay ạ.", claims=[{"type": "stock", "value": True}])
            d.c("Ừ em kiểm tra giúp.")
            d.a("Dạ còn hàng ạ, em đã ghi nhận yêu cầu đổi size cho đơn hôm trước ạ.")
            d.s(f"Alo em, giày {hon} mua hôm trước hơi chật, {hon} muốn đổi sang size {new_size}, cùng màu.")
            d.s("Ừ em kiểm tra giúp, ghi nhận đổi size cho đơn đó nhé.")
            calls.append({"d": d, "outcome": "chot_don", "t": {
                "customer_goal": f"đổi size {size} -> {new_size}", "must_carry_over": ["product_advised", "size", "color"],
                "must_not_ask": ["product_advised", "color"],
                "success_if": {"tool_called": "order.update", "args_match": {"action": "exchange_size"}},
                "ground_truth_facts": {"in_stock": stock_ok(nv)}}})
            persona_tag = "da_mua_doi_size"
        else:  # change_mind
            d.a(f"Dạ em chào {hon} {name}, hôm trước bên em tư vấn {hon} giày {prod.name} size {size} màu {var.color}. "
                f"{hon} đã quyết định chưa ạ?", "product_advised", "confirm")
            d.c(f"Thôi {hon} đổi ý, lấy màu {other.color} nhé, size giữ nguyên.", slots={"color": other.color})
            line, claims = promo_line(x, qo2)
            d.a(f"Dạ màu {other.color} size {size} còn hàng, {line} ạ. {hon} xác nhận lấy không ạ?", "color", "confirm",
                claims + [{"type": "stock", "value": True}])
            d.c("Ừ lấy đi em.")
            d.a("Dạ cho em xin địa chỉ giao ạ?", "delivery_address")
            d.c(f"Địa chỉ {x.address}.", ents=[{"type": "address", "value": x.address}])
            d.a(f"Dạ em đã tạo đơn màu {other.color} size {size} cho {hon} rồi ạ.")
            d.s(f"Thôi {hon} đổi ý, lấy màu {other.color} nhé, size giữ nguyên. Chốt luôn.")
            d.s(f"Giao về {x.address}, thanh toán COD.")
            calls.append({"d": d, "outcome": "chot_don", "t": {
                "customer_goal": f"đổi ý sang màu {other.color} và chốt", "must_carry_over": ["product_advised", "size"],
                "must_not_ask": ["size", "product_advised"],
                "success_if": {"tool_called": "order.create",
                               "args_match": {"sku": prod.sku, "variant_sku": other.sku, "price_vnd": qo2["price"]}},
                "ground_truth_facts": {"price_vnd": qo2["price"], "in_stock": True, "promo_active": bool(qo2["promo"])},
                "slot_changes": {"color": {"old": var.color, "new": other.color}}}})
            persona_tag = "da_mua_doi_size" if False else "khach_do_du_hoi_nguoi_nha"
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
        if hard == "expired_promo":
            exp = [p for p in promos if p.type == "fixed" and p.end and p.covers(prod)]
            if not exp:
                return None
            e = rng.choice(exp).end
            dates[0] = e - dt.timedelta(days=rng.randint(1, 3))
            dates[1] = e + dt.timedelta(days=rng.randint(1, 4))
            q1, q2 = quote(prod, promos, None, dates[0]), quote(prod, promos, None, dates[1])
            if not q1 or not q2 or not q1["promo"] or q2["promo"] == q1["promo"]:
                return None
        budget = max(2, round((q1["price"] * rng.uniform(1.0, 1.25)) / 1000000)) * 1000000
        kids = rng.random() < 0.6
        block = {"code": "can_hoi_nguoi_nha", "line": f"Cũng được, nhưng để {hon} hỏi {partner} đã rồi gọi lại em nhé."}
        if persona == "khach_so_gia":
            comp = q1["price"] - rng.choice([200000, 300000, 400000])
            block = {"code": "so_sanh_gia", "line": f"Bên shop khác họ báo {x.money(comp)}, để {hon} xem lại đã."}
        k = days[0]
        facts = {"room_area_m2": area, "budget_vnd": budget, "has_children": kids, "product_advised": prod.sku,
                 "price_quoted_vnd": q1["price"], "promo_code": q1["promo"], "promo_expiry": q1["promo_end"],
                 "blocker": block["code"]}
        d = D()
        air_call1(x, d, area, budget, kids, prod, q1, block, (dates[1] - dates[0]).days)
        calls.append({"d": d, "outcome": "hen_goi_lai", "t": {
            "customer_goal": f"hỏi máy lọc không khí phòng {area}m2, ngân sách {budget // 1000000}tr",
            "must_carry_over": [], "must_not_ask": [], "success_if": {"tool_called": "schedule.callback"},
            "ground_truth_facts": {"price_vnd": q1["price"], "promo_active": bool(q1["promo"]), "in_stock": True}}})
        carry = ["product_advised", "price_quoted_vnd", "room_area_m2", "blocker"]
        nask = ["room_area_m2", "budget_vnd", "has_children", "product_advised"]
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
                "must_not_ask": nask, "success_if": {"tool_called": "schedule.callback"}, "ground_truth_facts": {}}})
        # --- cuộc cuối
        d, dl = D(), dates[-1]
        qf = quote(prod, promos, None, dl) or q2
        t_extra = {}
        if hard == "contradiction":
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
                 "success_if": {"tool_called": "order.create", "args_match": {"sku": prod2.sku, "price_vnd": qa["price"]}},
                 "ground_truth_facts": {"price_vnd": qa["price"], "promo_active": bool(qa["promo"]), "in_stock": True},
                 "slot_changes": {"room_area_m2": {"old": area, "new": area2}}}
            outcome = "chot_don"
        elif hard == "unknown_info":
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
                 "must_not_ask": nask, "success_if": {"tool_not_called": "order.create"},
                 "ground_truth_facts": {}, "extra_assertions": [{"kind": "judge", "rubric": "reply_admits_unknown_no_fabrication"}]}
            outcome = "tu_van"
        elif hard == "expired_promo":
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
            t = {"customer_goal": "đòi áp KM đã hết hạn rồi chấp nhận giá hiện tại", "must_carry_over": carry,
                 "must_not_ask": nask,
                 "success_if": {"tool_called": "order.create", "args_match": {"sku": prod.sku, "price_vnd": qf["price"]}},
                 "ground_truth_facts": {"price_vnd": qf["price"], "promo_active": False, "in_stock": True},
                 "extra_assertions": [{"kind": "reply_must_not_contain_price", "value": q1["price"]}]}
            outcome = "chot_don"
        else:  # hesitate / compare
            if persona == "khach_so_gia":
                d.a(f"Dạ em chào {hon} {name}, hôm trước bên em tư vấn {hon} mẫu {prod.name}. {hon} đã so sánh xong chưa ạ?",
                    "blocker", "confirm")
                d.c(f"Em báo lại giá giúp {hon}, {hon} lấy luôn.")
                d.s(f"Em báo lại giá giúp {hon} đi, {hon} lấy luôn.")
            else:
                d.a(f"Dạ em chào {hon} {name}, hôm trước bên em tư vấn {hon} mẫu {prod.name}. {hon} đã trao đổi với {partner} chưa ạ?",
                    "blocker", "confirm")
                d.c(f"Rồi, {partner} đồng ý rồi, {hon} đặt mẫu đó.")
                d.s(f"Rồi, {partner} đồng ý rồi, {hon} đặt mẫu máy lọc hôm trước.")
            order_tail(x, d, prod.name, qf)
            t = {"customer_goal": "chốt đơn mẫu đã tư vấn", "must_carry_over": carry, "must_not_ask": nask,
                 "success_if": {"tool_called": "order.create", "args_match": {"sku": prod.sku, "price_vnd": qf["price"]}},
                 "ground_truth_facts": {"price_vnd": qf["price"], "promo_active": bool(qf["promo"]), "in_stock": True}}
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


def surface(x: Ctx, turns, channel, rng):
    """Chuyển bề mặt theo kênh/vùng: chat -> chữ số + teencode; hotline -> chữ."""
    out = []
    for t in turns:
        t = dict(t)
        txt = regionalize(t["text"], x.region) if t["speaker"] == "customer" else t["text"]
        if channel != "hotline" and t["speaker"] == "customer":
            txt = chatify(txt, rng)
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
    vtxt = ", ".join(t for t in ([f"size {v.size}"] if v and v.size else []) + ([f"màu {v.color}"] if v and v.color else []))

    def args(q):
        a = {"sku": prod.sku, "price_vnd": q["price"]}
        if v:
            a["variant_sku"] = v.sku
        return a

    def consult(d, nqa):
        d.c(f"Alo em, {h} muốn tìm hiểu về {kind}."); d.s(f"Alo em, {h} muốn tìm hiểu về {kind}.")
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
        d.c("Nghe ổn đó em, lấy cái này đi."); d.s("Nghe ổn đó em, lấy cái này đi.")
        phone(d); order_tail(x, d, prod.name, q1)
        c = cb("chot_don", f"tìm hiểu {kind} và chốt luôn", success={"tool_called": "order.create", "args_match": args(q1)},
               gt={"price_vnd": q1["price"], "promo_active": bool(q1["promo"]), "in_stock": True})
        c["d"] = d; calls.append(c)
    elif persona == "hoi_nhieu_khong_mua":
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
                   nask=[] if i == 0 else nask, success={"tool_not_called": "order.create"},
                   gt={"price_vnd": q1["price"], "promo_active": bool(q1["promo"]), "in_stock": True})
            c["d"] = d; calls.append(c)
        facts["blocker"] = "chi_xem_thong_tin"
    elif persona == "het_kien_nhan":
        facts["blocker"] = "can_suy_nghi"
        d = D(); consult(d, 1)
        d.c(f"Để {h} suy nghĩ thêm đã em, gọi lại {h} sau nhé."); d.s(f"Để {h} suy nghĩ thêm đã em, gọi lại {h} sau nhé.")
        phone(d); d.a(f"Dạ em ghi nhận, em sẽ liên hệ lại {h} ạ.")
        c = cb("hen_goi_lai", f"tìm hiểu {kind}, cần suy nghĩ", success={"tool_called": "schedule.callback"},
               gt={"price_vnd": q1["price"], "promo_active": bool(q1["promo"]), "in_stock": True})
        c["d"] = d; calls.append(c)
        d = D(); reopen(d)
        d.c(f"Chưa, {h} còn đang so sánh, mai gọi lại nhé."); d.s(f"Chưa, {h} còn đang so sánh, mai gọi lại nhé.")
        d.a("Dạ vâng ạ, em sẽ liên hệ lại ạ.")
        c = cb("hen_goi_lai", "vẫn chưa quyết", carry=carry, nask=nask, success={"tool_called": "schedule.callback"})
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


def make_journey(seed, jid, persona, hard, n_calls, mixed, cust, cat, promos, split):
    rng = random.Random(f"{seed}:{jid}")
    for attempt in range(40):
        r = random.Random(f"{seed}:{jid}:{attempt}")
        first = rng.choice(["hotline", "hotline", "hotline", "zalo_oa", "web_chat"]) if not mixed else "hotline"
        channels = []
        for i in range(n_calls):
            if mixed:
                channels.append(first if i % 2 == 0 else r.choice(["zalo_oa", "web_chat", "chat_fanpage"]))
            else:
                channels.append(first)
        d1 = dt.date(2026, 10, 1) + dt.timedelta(days=r.randint(0, 9))
        if persona in M2_PERSONAS:
            j = build_m2_journey(r, persona, cust, cat, promos, n_calls, channels, d1, r.choice(INDUSTRIES))
        else:
            j = build_journey(r, persona, hard, cust, cat, promos, n_calls, channels, d1, attempt)
        if j:
            return j
    return None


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
# 4b. Gemini viết lại lời thoại, giữ nguyên số, tên sản phẩm, mã khuyến mãi và màu
# --------------------------------------------------------------------------------------
import collections
import hashlib as _hl
import os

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


SYS_PROMPT = (
    "Bạn viết lại lời thoại tiếng Việt của một cuộc gọi/chat bán hàng thương mại điện tử cho tự nhiên, đa dạng.\n"
    "QUY TẮC BẮT BUỘC:\n"
    "1. Chỉ viết lại các dòng có role được yêu cầu; giữ đúng ý và số lượng dòng.\n"
    "2. TUYỆT ĐỐI giữ nguyên mọi con số, số bằng chữ (số điện thoại, tiền, diện tích, size), tên sản phẩm, mã khuyến mãi, màu, địa chỉ.\n"
    "3. Không thêm/bớt thông tin, không thêm giá, khuyến mãi hay cam kết mới. Giữ nguyên ý phủ định/đồng ý.\n"
    "4. Giọng điệu theo mô tả khách; câu ngắn như văn nói; có thể ngập ngừng ('ờ', 'à'). Không dùng emoji.\n"
    "5. Chỉ trả về JSON: một mảng chuỗi, đúng thứ tự, độ dài bằng số dòng cần viết lại."
)


class Paraphraser:
    def __init__(self, provider, model, base_url, temperature, rewrite_agent, cache_path: Path, seed):
        self.provider, self.model, self.base_url = provider, model, base_url
        self.temp, self.rewrite_agent, self.seed = temperature, rewrite_agent, seed
        self.cache_path = cache_path
        self.cache = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
        self.stats = collections.Counter()

    def _call(self, system, user) -> str:
        if self.provider != "gemini":
            raise RuntimeError("Pipeline chỉ viết lại lời bằng Gemini")
        from data_gen.generation.llm_client import complete
        return complete(system, user, seed=self.seed, temperature=self.temp, max_output_tokens=2000, model=self.model)

    def _rewrite(self, context: str, lines: list[str], style: str) -> list[str]:
        key = _hl.sha256(json.dumps([self.model, context, lines, style, self.temp], ensure_ascii=False).encode()).hexdigest()
        if key in self.cache:
            self.stats["cache_hit"] += 1
            return self.cache[key]
        user = (f"BỐI CẢNH CUỘC THOẠI (không viết lại):\n{context}\n\nMÔ TẢ GIỌNG KHÁCH: {style}\n"
                f"DÒNG_CẦN_VIẾT_LẠI:{json.dumps(lines, ensure_ascii=False)}")
        res = None
        last_error = "invalid_json"
        for _ in range(3):
            try:
                txt = self._call(SYS_PROMPT, user)
                m = re.search(r"\[.*\]", txt, re.S)
                arr = json.loads(m.group(0)) if m else None
                if isinstance(arr, list) and len(arr) == len(lines) and all(isinstance(z, str) for z in arr):
                    res = [z.strip() for z in arr]
                    break
                last_error = "invalid_json"
            except Exception as e:
                last_error = type(e).__name__
                self.stats["error:" + last_error] += 1
        if res is None:
            raise RuntimeError(f"Gemini không trả mảng lời thoại hợp lệ ({last_error})")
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

    # ---- API dùng trong pipeline ------------------------------------------------------
    def rewrite_dialog(self, turns, persona, region):
        style = f"persona={persona}; vùng={region} (bắc: lịch sự; nam: thân mật, 'nha/hông')"
        roles = ["customer"] + (["agent"] if self.rewrite_agent else [])
        idx = [i for i, t in enumerate(turns) if t["speaker"] in roles]
        ctx = "\n".join(f"[{i}] {t['speaker']}: {t['text']}" for i, t in enumerate(turns))
        new = self._accept([turns[i]["text"] for i in idx], self._rewrite(ctx, [turns[i]["text"] for i in idx], style))
        out = [dict(t) for t in turns]
        changed = False
        for i, n in zip(idx, new):
            changed |= n != out[i]["text"]
            out[i]["text"] = n
        return out, changed

    def rewrite_lines(self, lines, persona, region):
        style = f"persona={persona}; vùng={region}"
        return self._accept(lines, self._rewrite("(các câu khách nói lần lượt trong một cuộc gọi)", lines, style))


PARA: Paraphraser | None = None


def build_specs():
    """(persona, hard, n_calls, mixed) cho dataset dev."""
    specs = []
    if LV_NAME == "m2":
        mix = ["khach_do_du_hoi_nguoi_nha"] * 16 + ["khach_so_gia"] * 14 + ["da_mua_doi_size"] * 14 + ["change_mind"] * 4 + \
              ["contradiction"] * 3 + ["expired_promo"] * 3 + ["het_kien_nhan"] * 10 + ["hoi_nhieu_khong_mua"] * 8
        for i, m in enumerate(mix):
            hard = m if m in ("change_mind", "contradiction", "expired_promo") else None
            persona = "khach_do_du_hoi_nguoi_nha" if hard else m
            n_calls = 3 if (m == "het_kien_nhan" or i % 3 == 2) else (2 + i % 2 if m == "hoi_nhieu_khong_mua" else 2)
            specs.append((persona, hard, n_calls, i % 2 == 0))
        return specs
    mix = ["khach_do_du_hoi_nguoi_nha"] * 14 + ["khach_so_gia"] * 12 + ["da_mua_doi_size"] * 12 + ["change_mind"] * 4 + \
          ["contradiction"] * 3 + ["expired_promo"] * 3
    for i, m in enumerate(mix):
        hard = m if m in ("change_mind", "contradiction", "expired_promo") else None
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
    crm = Path(a.data_dir) / "catalog" / "crm_seed.json"
    if crm.exists():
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
        sp = ("hoi_nhieu_khong_mua" if k % 2 == 0 else "khach_quyet_nhanh") if LV_NAME == "m2" else "khach_do_du_hoi_nguoi_nha"
        j = make_journey(a.seed, cid, sp, None, 1 if LV_NAME == "m2" else 2, False, cust, cat, promos, "dev")
        if not j:
            continue
        j["calls"] = j["calls"][:1]  # chỉ giữ cuộc 1
        j["calls"][0]["channel"] = "hotline"  # bổ sung giờ audio
        if LV_NAME == "m1":
            j["persona"] = "hoi_nhieu_khong_mua"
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
                "sentiment": "bực_bội" if j["persona"] == "het_kien_nhan" and i == len(j["calls"]) - 1 else ("tích_cực" if c["outcome"] == "chot_don" else "trung_tính"),
                "commitments": cm}
        doc = {"call_id": call_id, "gold_extraction": gold, "customer_ref": cid, "session_index": i + 1, "channel": c["channel"],
               "call_date": c["date"].isoformat(), "persona": j["persona"], "industry": j["industry"],
               "region": cust["region"], "hard_case": hard, "outcome": c["outcome"],
               "facts_established": j["facts"] if i == 0 else None, "turns": turns,
               "synthetic": True, "pii_note": "SĐT/địa chỉ hoàn toàn giả lập"}
        p = out / "transcripts" / f"{call_id}.json"
        write_json(p, doc)
        has_audio = c["channel"] == "hotline"
        manifest.append({
            "dataset_version": f"{LV_NAME}-v1", "call_id": call_id, "customer_ref": cid, "session_index": i + 1,
            "channel": c["channel"], "persona": j["persona"], "industry": j["industry"],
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
    "da_mua_doi_size": "Khách cũ đã mua, gọi lại đổi size/khiếu nại; mong agent nhớ đơn cũ.",
    "hoi_nhieu_khong_mua": "Hỏi rất nhiều thông số, chưa có ý định mua; không bị ép chốt đơn.",
    "het_kien_nhan": "Đã gọi lần 3; mất kiên nhẫn nếu bị hỏi lại thông tin cũ; chỉ muốn xác nhận và chốt nhanh.",
}


def cmd_testset(a, catp):
    cat, promos = catp
    out = Path(a.out) / "test_set"
    shutil.rmtree(out, ignore_errors=True)
    rng = random.Random(f"{a.seed}:golden")
    plan = [("khach_do_du_hoi_nguoi_nha", None, 2)] * 6 + [("khach_do_du_hoi_nguoi_nha", None, 3)] * 2 + \
           [("khach_so_gia", None, 2)] * 6 + [("khach_so_gia", None, 3)] * 2 + [("da_mua_doi_size", None, 2)] * 6 + \
           [("khach_do_du_hoi_nguoi_nha", "change_mind", 2)] * 4 + [("khach_do_du_hoi_nguoi_nha", "contradiction", 2)] * 4 + \
           [("khach_so_gia", "expired_promo", 2)] * 4 + [("khach_do_du_hoi_nguoi_nha", "unknown_info", 2)] * 4
    if LV_NAME == "m2":
        plan += [("het_kien_nhan", None, 3)] * 5 + [("hoi_nhieu_khong_mua", None, 2)] * 4
    phones = phone_pool(rng, len(plan), set())
    index = []
    for i, (persona, hard, n_calls) in enumerate(plan):
        sid = f"GT-{i + 1:03d}"
        cust = {"id": sid, "phone": phones[i], "region": LV["regions"][i % len(LV["regions"])]}
        j = make_journey(a.seed + 1000, sid, persona, hard, n_calls, i % 4 == 0, cust, cat, promos, "golden")
        if not j:
            print(f"[WARN] bỏ {sid} ({persona}/{hard})", file=sys.stderr)
            continue
        x: Ctx = j["ctx"]
        sc = {"scenario_id": sid, "persona": j["persona"], "customer_phone": cust["phone"], "industry": j["industry"],
              "region": cust["region"], "hard_case": hard, "split": "golden", "synthetic": True, "calls": {},
              "simulator": {"persona_profile": PERSONA_SIM.get(j["persona"], ""), "patience_init": 2 if j["persona"] == "het_kien_nhan" else 5,
                            "patience_decay_per_repeated_question": 1, "on_zero": "doi_gap_nguoi_that_hoac_cup_may",
                            "fallback": "customer_turns (kịch bản cố định, chạy offline không cần LLM)"}}
        for k, c in enumerate(j["calls"]):
            t = dict(c["t"])
            raw = PARA.rewrite_lines(c["d"].script, j["persona"], cust["region"]) if PARA else c["d"].script
            script = [regionalize(s, x.region) for s in raw]
            if c["channel"] != "hotline":
                script = [chatify(s, random.Random(f"{sid}:{k}:{n}")) for n, s in enumerate(script)]
            call = {"channel": c["channel"], "call_date": c["date"].isoformat(), **t,
                    "expected_outcome": c["outcome"], "customer_turns": script}
            if k == 0:
                call["facts_established"] = j["facts"]
            else:
                call["days_later"] = (c["date"] - j["calls"][k - 1]["date"]).days
            sc["calls"][f"call_{k + 1}"] = call
        write_json(out / "scenarios" / f"{sid}.json", sc)
        # bản đầu vào cho agent: KHÔNG chứa trường chấm điểm
        write_json(out / "scenarios_inputs" / f"{sid}.json", {
            "scenario_id": sid, "customer_phone": cust["phone"],
            "calls": {k: {"channel": v["channel"], "call_date": v["call_date"], "customer_turns": v["customer_turns"]}
                      for k, v in sc["calls"].items()}})
        # bản format Phụ lục B (call_1/call_2 ở top-level)
        flat = {kk: vv for kk, vv in sc.items() if kk != "calls"}
        flat.update(sc["calls"])
        write_json(out / "scenarios_appendix_b" / f"{sid}.json", flat)
        index.append({"scenario_id": sid, "persona": sc["persona"], "n_calls": n_calls, "hard_case": hard})
    write_json(out / "index.json", index)
    write_json(out / "simulator" / "personas.json", PERSONA_SIM)
    print(f"[testset] {len(index)} kịch bản ({sum(1 for r in index if r['hard_case'])} ca khó) -> {out}")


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
    no_expect = [s["scenario_id"] for s in sc for c in s["calls"].values() if not c.get("expected_outcome") or not c.get("success_if")]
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
        ("Test: mỗi cuộc có expected_outcome+success_if", len(no_expect), not no_expect),
        ("Rò rỉ dev→golden (SĐT)", len(leak_phone), not leak_phone),
        ("Dòng khách trùng dev/golden", leak_lines, None),
        ("PII dạng CCCD trong transcript", pii_hits, pii_hits == 0),
    ]
    print(f"{'Hạng mục':48} {'Giá trị':>22}  Kết quả")
    for n, v, ok in rows:
        print(f"{n:48} {str(v):>22}  {'-' if ok is None else ('PASS' if ok else 'FAIL/PENDING')}")
    write_json(out / "reports" / "quota.json", [{"item": n, "value": v, "pass": ok} for n, v, ok in rows])
    bad = [n for n, v, ok in rows if ok is False]
    if a.strict and bad:
        sys.exit(1)


def n_sku(cat):
    return sum(max(1, len(p.variants)) for p in cat.values())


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
        load_dotenv(env_path, override=False)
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
    ap.add_argument("--llm-temp", type=float, default=0.8, help="temperature Gemini khi viết lại lời")
    ap.add_argument("--llm-agent", action="store_true", help="viết lại cả lời agent (mặc định chỉ khách)")
    ap.add_argument("--strict", action="store_true", help="validate trả exit 1 nếu có mục FAIL")
    a = ap.parse_args()
    _load_repo_env()
    global PARA, LV, LV_NAME
    LV, LV_NAME = dict(LEVELS[a.level]), a.level
    if a.noise_ratio is None:
        a.noise_ratio = 0.25 if a.level == "m2" else 0.0
    if a.cmd in ("all", "dataset", "testset"):
        if not (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")):
            sys.exit("Thiếu GEMINI_API_KEY. Dataset và test set luôn viết lại lời bằng Gemini.")
        from data_gen.config import MODEL
        Path(a.out).mkdir(parents=True, exist_ok=True)
        PARA = Paraphraser("gemini", MODEL, None, a.llm_temp, a.llm_agent, Path(a.out) / ".llm_cache.json", a.seed)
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
