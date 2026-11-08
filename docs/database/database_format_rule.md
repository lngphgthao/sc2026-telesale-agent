# Field Format Rules — All Tables — SC2026 Supabase

> **Source:** `docs/database/supabase_current_schema.md` + live DB + `data/catalog/`  
> **DB:** `aws-0-ap-southeast-2.pooler.supabase.com` (PostgreSQL 17.11)  
> **ID philosophy:** Không dùng UUID trừ khi bắt buộc. Ưu tiên ID có ý nghĩa, dễ trace trong log.

---

## Legend

| Symbol | Meaning |
|---|---|
| 🔑 | Primary Key |
| 🔗 | Foreign Key |
| 🚫 | NOT NULL |
| ✅ | Nullable (can be NULL) |
| 🔒 | UNIQUE constraint |
| ⚙️ | Auto-generated (default / sequence) |
| 🕐 | Timestamp — auto `now()` |
| 🆔 | ID field — xem format rule |

---

## UUID Replacement Map

Tất cả các cột từng là UUID đều được thay thế. Bảng dưới là tra cứu nhanh:

| Table | Old (UUID) | New Format | Example | Type |
|---|---|---|---|---|
| `callbacks` | `callback_id uuid` | `CB` + 6-digit seq | `CB000001` | Sequential |
| `episodes` | `episode_id uuid` | `EP` + 6-digit seq | `EP000001` | Sequential |
| `inventory_snapshots` | `snapshot_id uuid` | `SNAP` + 8-digit seq | `SNAP00000001` | Sequential |
| `memory_outbox` | `outbox_id uuid` | `OBX` + 8-digit seq | `OBX00000001` | Sequential |
| `order_items` | `order_item_id uuid` | `{order_id}-I{2-digit}` | `OD188213-I01` | Composite natural |
| `policy_versions` | `policy_version_id uuid` | `{policy_id}@{YYYY-MM-DD}` | `return-policy@2026-10-01` | Composite natural |
| `profile_facts` | `fact_id uuid` | `PF` + 6-digit seq | `PF000001` | Sequential |
| `profile_fact_versions` | `version_id uuid` | `{fact_id}-V{3-digit}` | `PF000001-V001` | Composite |
| `tool_calls` | `tool_call_id uuid` | `TC` + 8-digit seq | `TC00000001` | Sequential |
| `turns` | `turn_id uuid` | `{session_id}-T{3-digit}` | `S000001-T001` | Composite natural |

> [!NOTE]
> `conversation_sessions.session_id` hiện có 2 format: `S000001` (catalog/seed) và UUID (runtime). Sau khi chuẩn hóa chỉ giữ `S\d{6}`.

---

## Table of Contents

1. [callbacks](#1-callbacks)
2. [conversation_sessions](#2-conversation_sessions)
3. [customers](#3-customers)
4. [episodes](#4-episodes)
5. [inventory_snapshots](#5-inventory_snapshots)
6. [memory_outbox](#6-memory_outbox)
7. [order_items](#7-order_items)
8. [order_promotions](#8-order_promotions)
9. [orders](#9-orders)
10. [policies](#10-policies)
11. [policy_versions](#11-policy_versions)
12. [product_variants](#12-product_variants)
13. [products](#13-products)
14. [profile_fact_versions](#14-profile_fact_versions)
15. [profile_facts](#15-profile_facts)
16. [promotion_products](#16-promotion_products)
17. [promotions](#17-promotions)
18. [tool_calls](#18-tool_calls)
19. [turns](#19-turns)
20. [handoff_requests](#20-handoff_requests)
21. [order_requests](#21-order_requests)

---

## 1. `callbacks`

Lịch hẹn gọi lại cho khách hàng. 0 bản ghi.

| Col | Type | Flags | Format Rule | Regex / Enum | Example |
|---|---|---|---|---|---|
| `callback_id` | `text` | 🔑 🚫 ⚙️ 🆔 | `CB` + 6-digit zero-padded sequential | `^CB\d{6}$` | `CB000001` |
| `customer_id` | `text` | 🔗→`customers` 🚫 | `C` + 3-digit | `^C\d{3}$` | `C049` |
| `source_session_id` | `text` | 🔗→`conversation_sessions` ✅ | `S` + 6-digit | `^S\d{6}$` | `S000003` |
| `requested_at` | `timestamptz` | 🚫 ⚙️ | ISO 8601 UTC | — | `2026-10-29T13:00:00+00:00` |
| `scheduled_at` | `timestamptz` | ✅ | ISO 8601 UTC or NULL | — | `2026-10-30T08:00:00+00:00` |
| `status` | `text` | ✅ | Enum slug | `^(pending\|done\|cancelled)$` | `pending` |
| `note` | `text` | ✅ | Ghi chú khách nêu khi hẹn gọi lại | — | `Gọi sau 18h` |

**`callback_id` generation:**
```python
callback_id = f"CB{next_seq:06d}"   # CB000001 – CB999999
```

**`callbacks.status` values:**

| Value | Meaning |
|---|---|
| `pending` | Chưa gọi lại |
| `done` | Đã gọi lại xong |
| `cancelled` | Đã huỷ lịch |

---

## 2. `conversation_sessions`

Mỗi phiên tương tác / cuộc gọi. 2 bản ghi hiện tại.

| Col | Type | Flags | Format Rule | Regex / Enum | Example |
|---|---|---|---|---|---|
| `session_id` | `text` | 🔑 🚫 🆔 | `S` + 6-digit zero-padded sequential | `^S\d{6}$` | `S000001`, `S000002` |
| `customer_id` | `text` | 🔗→`customers` ✅ | `C\d{3}` | `^C\d{3}$` | `C003` |
| `channel` | `text` | ✅ | Enum slug | `^(hotline\|zalo_oa\|chat_fanpage\|facebook\|web_chat)$` | `zalo_oa` |
| `status` | `text` | ✅ | Enum slug | `^(active\|ended\|abandoned)$` | `ended` |
| `started_at` | `timestamptz` | 🚫 ⚙️ | ISO 8601 UTC | — | `2026-10-26T09:59:15.659259+00:00` |
| `ended_at` | `timestamptz` | ✅ | ISO 8601 UTC or NULL | — | `2026-10-26T10:03:48.172543+00:00` |
| `outcome` | `text` | ✅ | Enum slug | `^(chot_don\|hen_goi_lai\|tu_choi\|chuyen_may\|tu_van\|khieu_nai\|khac)$` | `chot_don` |
| `call_brief_json` | `jsonb` | ✅ | JSON theo CallBrief schema | — | `{"customer_phone": "...", ...}` |
| `call_date` | `date` | ✅ | `YYYY-MM-DD` | `^\d{4}-\d{2}-\d{2}$` | `2026-10-29` |

**`session_id` generation:**
```python
session_id = f"S{next_seq:06d}"   # S000001 – S999999
```

> [!IMPORTANT]
> DB hiện có 1 session với UUID `5aca48e1-f5eb-4927-...` (tạo từ runtime). Cần migrate về `S\d{6}` khi cập nhật schema.

**`channel` values:**

| Value | Kênh |
|---|---|
| `hotline` | Điện thoại trực tiếp |
| `zalo_oa` | Zalo Official Account |
| `chat_fanpage` | Facebook Fanpage chat |
| `facebook` | Facebook Messenger |
| `web_chat` | Chat trên website |

**`outcome` values:**

| Value | Meaning |
|---|---|
| `chot_don` | Chốt đơn thành công |
| `hen_goi_lai` | Hẹn gọi lại |
| `tu_choi` | Khách từ chối |
| `chuyen_may` | Chuyển máy nội bộ |
| `tu_van` | Tư vấn, không action |
| `khieu_nai` | Giải quyết khiếu nại |
| `khac` | Khác |

**`call_brief_json` structure** (schema: [`call_brief.schema.json`](file:///d:/SC2026/data/schemas/call_brief.schema.json)):

| Key | Type | Req | Description |
|---|---|---|---|
| `customer_phone` | string | ✅ | SĐT 10 số |
| `customer_name` | string\|null | — | Tên khách |
| `honorific` | string\|null | — | `anh`/`chị`/`cô`/`chú` |
| `is_returning` | boolean | ✅ | Khách cũ không |
| `n_previous_sessions` | integer | ✅ | Số phiên trước |
| `last_session` | object\|null | ✅ | Phiên gần nhất |
| `products_advised` | array | ✅ | SKU đã tư vấn |
| `open_blockers` | array | ✅ | Rào cản tồn đọng |
| `must_not_ask` | array | ✅ | Slots đã có giá trị |
| `suggested_opening` | string | ✅ | Câu mở đầu đề xuất |
| `generated_at` | datetime | ✅ | Thời điểm generate |
| `latency_ms` | integer | ✅ | Độ trễ end-to-end (ms) |

---

## 3. `customers`

Hồ sơ khách hàng CRM. 51 bản ghi hiện tại.

| Col | Type | Flags | Format Rule | Regex / Enum | Example |
|---|---|---|---|---|---|
| `customer_id` | `text` | 🔑 🚫 🆔 | `C` + 3-digit zero-padded sequential | `^C\d{3}$` | `C001`, `C049`, `C050` |
| `name` | `text` | ✅ | Tên riêng (first name), UTF-8, có dấu | — | `Hoa`, `Tuấn`, `Lan` |
| `honorific` | `text` | ✅ | Enum xưng hô | `^(anh\|chị\|cô\|chú\|em)$` | `chị`, `anh`, `cô` |
| `status` | `text` | ✅ | Enum | `^(active\|inactive)$` | `active` |
| `phone` | `text` | ✅ | 10-digit VN mobile | `^0[3-9]\d{8}$` | `0984726714` |
| `zalo_id` | `text` | 🔒 ✅ | `zalo_` + name + 2-digit | `^zalo_.+\d{2}$` | `zalo_hoa73` |
| `fb_id` | `text` | 🔒 ✅ | `fb.` + name + `.` + 3-digit | `^fb\..+\.\d{3}$` | `fb.hoa.479` |
| `region` | `text` | ✅ | Enum vùng miền | `^(bac\|trung\|nam)$` | `bac` |
| `address_line` | `text` | ✅ | Địa chỉ giao hàng tự do | — | `12 ngõ 38 Hoàng Cầu, HN` |
| `created_at` | `timestamptz` | 🚫 ⚙️ 🕐 | ISO 8601 UTC | — | `2026-10-19T09:41:59+00:00` |
| `updated_at` | `timestamptz` | 🚫 ⚙️ 🕐 | ISO 8601 UTC | — | `2026-10-19T09:41:59+00:00` |

**`customer_id` generation:**
```python
customer_id = f"C{next_seq:03d}"   # C001 – C999. Next: C051
```

**`honorific` values:**

| Value | Dùng cho |
|---|---|
| `anh` | Nam, ngang/nhỏ tuổi hơn |
| `chị` | Nữ, ngang/lớn tuổi hơn |
| `cô` | Nữ, lớn tuổi đáng kể |
| `chú` | Nam, lớn tuổi đáng kể |
| `em` | Tự xưng (hiếm trong CRM) |

> [!WARNING]
> `phone` **KHÔNG** có UNIQUE constraint. C034 và C035 chia sẻ `0958421083` — đây là thiết kế có chủ đích (gia đình chung máy).

---

## 4. `episodes`

Bộ nhớ dài hạn — tóm tắt mỗi phiên sau khi kết thúc. 0 bản ghi.

| Col | Type | Flags | Format Rule | Regex | Example |
|---|---|---|---|---|---|
| `episode_id` | `text` | 🔑 🚫 ⚙️ 🆔 | `EP` + 6-digit zero-padded sequential | `^EP\d{6}$` | `EP000001` |
| `session_id` | `text` | 🔗→`conversation_sessions` 🚫 🔒 | `S\d{6}` | `^S\d{6}$` | `S000001` |
| `customer_id` | `text` | 🔗→`customers` ✅ | `C\d{3}` | `^C\d{3}$` | `C003` |
| `summary_masked` | `text` | ✅ | Văn bản tóm tắt, đã ẩn PII | — | `Khách hỏi máy lọc không khí...` |
| `useful_context` | `jsonb` | ✅ | JSON object context giữ lại | — | `{"room_area_m2": 20}` |
| `generated_at` | `timestamptz` | 🚫 ⚙️ | ISO 8601 UTC | — | `2026-10-26T10:03:48+00:00` |

**`episode_id` generation:**
```python
episode_id = f"EP{next_seq:06d}"   # EP000001 – EP999999
```

> [!TIP]
> UNIQUE constraint trên `session_id` → mỗi session có tối đa 1 episode.

**`useful_context` common keys:**

| Key | Type | Example |
|---|---|---|
| `room_area_m2` | number | `20` |
| `budget_vnd` | number | `5000000` |
| `has_children` | boolean | `true` |
| `size` | string | `"39"` |
| `preferred_color` | string | `"den"` |

---

## 5. `inventory_snapshots`

Snapshot tồn kho tại một thời điểm. 0 bản ghi.

| Col | Type | Flags | Format Rule | Regex | Example |
|---|---|---|---|---|---|
| `snapshot_id` | `text` | 🔑 🚫 ⚙️ 🆔 | `SNAP` + 8-digit zero-padded sequential | `^SNAP\d{8}$` | `SNAP00000001` |
| `sku` | `text` | 🔗→`products` ✅ | `SKU-{BRAND}-{MODEL}` | `^SKU-[A-Z0-9]+-[A-Z0-9\-]+$` | `SKU-AP-X` |
| `variant_sku` | `text` | 🔗→`product_variants` ✅ | `{parent_sku}-{SIZE}-{color}` | — | `SKU-SN-RUN1-38-den` |
| `observed_on` | `date` | 🚫 ⚙️ | `YYYY-MM-DD` | `^\d{4}-\d{2}-\d{2}$` | `2026-10-15` |
| `quantity` | `integer` | 🚫 | Non-negative integer | `^\d+$` | `40`, `0`, `12` |

**`snapshot_id` generation:**
```python
snapshot_id = f"SNAP{next_seq:08d}"   # SNAP00000001 – SNAP99999999
```

> [!IMPORTANT]
> CHECK `inventory_snapshot_has_one_target`: đúng **một** trong `sku` hoặc `variant_sku` phải NOT NULL.

---

## 6. `memory_outbox`

Outbox pattern sync episodic memory / profile facts ra mem0. 0 bản ghi.

| Col | Type | Flags | Format Rule | Regex / Enum | Example |
|---|---|---|---|---|---|
| `outbox_id` | `text` | 🔑 🚫 ⚙️ 🆔 | `OBX` + 8-digit zero-padded sequential | `^OBX\d{8}$` | `OBX00000001` |
| `episode_id` | `text` | 🔗→`episodes` ✅ | `EP\d{6}` | `^EP\d{6}$` | `EP000001` |
| `fact_version_id` | `text` | 🔗→`profile_fact_versions` ✅ | `PF\d{6}-V\d{3}` | `^PF\d{6}-V\d{3}$` | `PF000001-V001` |
| `operation` | `text` | 🚫 | Enum | `^(add\|update\|delete)$` | `add` |
| `mem0_memory_id` | `text` | ✅ | External mem0 ID (opaque) | — | `mem_abc123` |
| `status` | `text` | 🚫 ⚙️ | Enum | `^(pending\|done\|failed)$` | `pending` |
| `attempts` | `integer` | 🚫 ⚙️ | Non-negative | `^\d+$` | `0`, `1` |
| `created_at` | `timestamptz` | 🚫 ⚙️ 🕐 | ISO 8601 UTC | — | `2026-10-29T13:00:00+00:00` |
| `processed_at` | `timestamptz` | ✅ | ISO 8601 UTC or NULL | — | `2026-10-29T13:01:00+00:00` |

**`outbox_id` generation:**
```python
outbox_id = f"OBX{next_seq:08d}"   # OBX00000001 – OBX99999999
```

> [!IMPORTANT]
> CHECK `memory_outbox_has_target`: ít nhất một trong `episode_id` hoặc `fact_version_id` phải NOT NULL.

---

## 7. `order_items`

Chi tiết sản phẩm trong từng đơn. 1 bản ghi hiện tại.

| Col | Type | Flags | Format Rule | Regex | Example |
|---|---|---|---|---|---|
| `order_item_id` | `text` | 🔑 🚫 🆔 | `{order_id}-I{2-digit}` — composite natural key | `^OD\d{6}-I\d{2}$` | `OD188213-I01`, `OD188213-I02` |
| `order_id` | `text` | 🔗→`orders` 🚫 | `OD\d{6}` | `^OD\d{6}$` | `OD188213` |
| `sku` | `text` | 🚫 | `SKU-{BRAND}-{MODEL}` | `^SKU-[A-Z0-9]+-[A-Z0-9\-]+$` | `SKU-AP-X` |
| `quantity` | `integer` | 🚫 | Positive integer | `^[1-9]\d*$` | `1`, `2` |
| `unit_price_vnd` | `bigint` | 🚫 | Non-negative VND | `^\d+$` | `4890000` |
| `line_total_vnd` | `bigint` | 🚫 | `= quantity × unit_price_vnd` | `^\d+$` | `4890000` |
| `variant_sku` | `text` | ✅ | `{parent_sku}-{size}-{color}` lowercase | — | `SKU-SN-RUN1-38-den` |
| `product_snapshot` | `jsonb` | ✅ | Snapshot sản phẩm tại thời điểm bán | — | `{"sku": "SKU-AP-X", "name": "..."}` |

**`order_item_id` generation:**
```python
# Seq per order: đếm số items hiện có trong order rồi +1
existing_count = count_items_for_order(order_id)
order_item_id = f"{order_id}-I{existing_count + 1:02d}"
# → OD188213-I01, OD188213-I02, OD188213-I03
```

> [!NOTE]
> CHECKs: `line_total_vnd = quantity * unit_price_vnd`, `quantity > 0`, `unit_price_vnd >= 0`, `line_total_vnd >= 0`.

---

## 8. `order_promotions`

Junction: đơn hàng ↔ mã khuyến mãi áp dụng. 0 bản ghi.

| Col | Type | Flags | Format Rule | Regex | Example |
|---|---|---|---|---|---|
| `order_id` | `text` | 🔑 🔗→`orders` 🚫 | `OD\d{6}` | `^OD\d{6}$` | `OD188213` |
| `promo_code` | `text` | 🔑 🔗→`promotions` 🚫 | Uppercase slug | `^[A-Z0-9][A-Z0-9\-]+$` | `AIR-OCT` |
| `discount_vnd` | `bigint` | 🚫 | Non-negative VND | `^\d+$` | `300000`, `0` |

> Composite PK `(order_id, promo_code)` — không cần trường ID riêng.

---

## 9. `orders`

Đơn hàng. 1 bản ghi hiện tại.

| Col | Type | Flags | Format Rule | Regex / Enum | Example |
|---|---|---|---|---|---|
| `order_id` | `text` | 🔑 🚫 🆔 | `OD` + 6-digit random (range 100000–999999) | `^OD[1-9]\d{5}$` | `OD188213`, `OD301177` |
| `customer_id` | `text` | 🔗→`customers` 🚫 | `C\d{3}` | `^C\d{3}$` | `C031` |
| `order_date` | `date` | 🚫 ⚙️ | `YYYY-MM-DD` | `^\d{4}-\d{2}-\d{2}$` | `2026-10-26` |
| `status` | `text` | ✅ | Enum | `^(pending\|created\|confirmed\|shipping\|delivered\|cancelled\|returned)$` | `created` |
| `created_at` | `timestamptz` | 🚫 ⚙️ 🕐 | ISO 8601 UTC | — | `2026-10-26T10:02:59+00:00` |
| `tracking` | `text` | 🔒 ✅ | `{CARRIER_3}` + 7-digit | `^[A-Z]{3}\d{7}$` | `GHN7781234` |
| `total_vnd` | `bigint` | 🚫 ⚙️ | Non-negative VND | `^\d+$` | `4890000` |
| `source_session_id` | `text` | 🔗→`conversation_sessions` ✅ | `S\d{6}` | `^S\d{6}$` | `S000001` |
| `payment` | `text` | ✅ | Enum kênh thanh toán của `order.create` | `^(COD\|bank\|momo\|zalopay)$` | `COD` |
| `delivery_address` | `text` | ✅ | Địa chỉ giao của đơn, không ghi đè `customers.address_line` | — | `12 ngõ 38 Hoàng Cầu, HN` |
| `idempotency_key` | `text` | 🔒 ✅ | Khóa retry nội bộ, không phải `order_id` | — | `S000001:SKU-AP-X:1` |

**`order_id` generation:**
```python
import random
order_id = f"OD{random.randint(100_000, 999_999)}"
# Retry nếu trùng. KHÔNG dùng sequential (anti-enumeration)
```

**`orders.status` flow:**

```
pending → confirmed → shipping → delivered
                   ↘ cancelled
                              ↘ returned
created (agent-created) → confirmed → ...
```

**`tracking` carrier prefixes:**

| Prefix | Carrier |
|---|---|
| `GHN` | Giao Hàng Nhanh |
| `GHT` | Giao Hàng Tiết Kiệm |
| `VTP` | Viettel Post |
| `JNT` | J&T Express |
| `NJV` | Ninja Van |

---

## 10. `policies`

Chính sách (đổi trả, bảo hành, vận chuyển). 0 bản ghi.

| Col | Type | Flags | Format Rule | Regex | Example |
|---|---|---|---|---|---|
| `policy_id` | `text` | 🔑 🚫 🆔 | Lowercase slug, hyphen-delimited, semantic | `^[a-z][a-z0-9\-]+$` | `return-policy`, `warranty-electronics` |
| `title` | `text` | 🚫 | Tiêu đề UTF-8 | — | `Chính sách đổi trả` |
| `visibility` | `text` | 🚫 | Enum | `^(public\|internal)$` | `public` |

**`policy_id` naming patterns:**

| Pattern | Example |
|---|---|
| `{topic}-policy` | `return-policy`, `shipping-policy` |
| `warranty-{category}` | `warranty-electronics`, `warranty-fashion` |
| `{action}-{scope}` | `freeship-nam`, `cod-all` |

---

## 11. `policy_versions`

Phiên bản policy theo thời gian (SCD Type 2). 0 bản ghi.

| Col | Type | Flags | Format Rule | Regex | Example |
|---|---|---|---|---|---|
| `policy_version_id` | `text` | 🔑 🚫 🆔 | `{policy_id}@{YYYY-MM-DD}` — composite natural key | `^[a-z][a-z0-9\-]+@\d{4}-\d{2}-\d{2}$` | `return-policy@2026-10-01` |
| `policy_id` | `text` | 🔗→`policies` 🚫 | Lowercase slug | `^[a-z][a-z0-9\-]+$` | `return-policy` |
| `effective_from` | `date` | 🚫 | `YYYY-MM-DD` | `^\d{4}-\d{2}-\d{2}$` | `2026-10-01` |
| `effective_to` | `date` | ✅ | `YYYY-MM-DD` or NULL | `^\d{4}-\d{2}-\d{2}$` | `2026-12-31` |

**`policy_version_id` generation:**
```python
policy_version_id = f"{policy_id}@{effective_from}"
# → return-policy@2026-10-01
# Deterministic từ 2 fields. UNIQUE(policy_id, effective_from) đã enforce.
```

> [!TIP]
> Phiên bản đang áp dụng: `effective_from <= today AND (effective_to IS NULL OR effective_to >= today)`.

---

## 12. `product_variants`

Biến thể sản phẩm (size + màu). 96 bản ghi hiện tại.

| Col | Type | Flags | Format Rule | Regex | Example |
|---|---|---|---|---|---|
| `variant_sku` | `text` | 🔑 🚫 🆔 | `{product_sku}-{SIZE}-{color}` | — | `SKU-SN-RUN1-38-den` |
| `product_sku` | `text` | 🔗→`products` 🚫 | `SKU-{BRAND}-{MODEL}` | `^SKU-[A-Z0-9]+-[A-Z0-9\-]+$` | `SKU-SN-RUN1` |
| `size` | `text` | ✅ | Số hoặc code size | `^\d{2}$` or `^(S\|M\|L\|XL\|XXL)$` | `38`, `39`, `L` |
| `color` | `text` | ✅ | **Lowercase** Vietnamese slug | `^[a-z]+$` | `den`, `trang`, `xam` |
| `price_delta_vnd` | `bigint` | 🚫 ⚙️ | Có thể âm, dương, hoặc 0 | — | `0`, `50000` |
| `stock` | `integer` | 🚫 ⚙️ | Non-negative | `^\d+$` | `9`, `5`, `0` |

**`variant_sku` generation:**
```python
variant_sku = f"{product_sku}-{size}-{color.lower()}"
# color PHẢI lowercase — DB thực tế lưu lowercase dù catalog ghi UPPERCASE
```

**`color` registry (lowercase):**

| DB Value | Meaning |
|---|---|
| `den` | Đen / Black |
| `trang` | Trắng / White |
| `xam` | Xám / Grey |
| `navy` | Navy / Dark blue |
| `do` | Đỏ / Red |
| `vang` | Vàng / Yellow |
| `xanh` | Xanh / Blue-Green |

**`size` registry:**

| Values | Category |
|---|---|
| `38`–`45` | Giày (EU numeric) |
| `S`, `M`, `L`, `XL`, `XXL` | Quần áo |

---

## 13. `products`

Danh mục sản phẩm. 40 bản ghi hiện tại.

| Col | Type | Flags | Format Rule | Regex | Example |
|---|---|---|---|---|---|
| `sku` | `text` | 🔑 🚫 🆔 | `SKU-{BRAND_CODE}-{MODEL_CODE}` | `^SKU-[A-Z0-9]+-[A-Z0-9\-]+$` | `SKU-AP-X`, `SKU-SN-RUN1` |
| `name` | `text` | 🚫 | Tên đầy đủ, UTF-8 | — | `Máy lọc không khí AirPure X` |
| `category` | `text` | ✅ | Slug phân cấp với `/` | `^[a-z\-]+(\/[a-z\-]+)*$` | `gia-dung/may-loc-khong-khi` |
| `brand` | `text` | ✅ | Tên thương hiệu đúng cách viết | — | `AirPure`, `Xiaomi`, `Samsung` |
| `list_price_vnd` | `bigint` | ✅ | Positive VND, bội số 1000 | — | `4890000`, `1290000` |
| `attributes` | `jsonb` | 🚫 ⚙️ | JSON object | — | `{"room_area_m2": 25, ...}` |
| `created_at` | `timestamptz` | 🚫 ⚙️ 🕐 | ISO 8601 UTC | — | `2026-10-18T01:40:44+00:00` |
| `updated_at` | `timestamptz` | 🚫 ⚙️ 🕐 | ISO 8601 UTC | — | `2026-10-18T01:40:44+00:00` |
| `stock` | `integer` | 🚫 ⚙️ | Non-negative | `^\d+$` | `40`, `0` |

**Brand code → Brand name:**

| Code | Brand | Category |
|---|---|---|
| `AP` | AirPure | Máy lọc không khí |
| `XM` | Xiaomi | Đa ngành |
| `SS` | Samsung | Điện tử |
| `WF` | Karofi / Kangaroo / Sunhouse | Máy lọc nước |
| `FAN` | Panasonic / Senko | Quạt |
| `AF` | Philips / Lock&Lock | Nồi chiên |
| `SN` | RunLite | Giày thể thao |
| `JK` | — | Áo khoác |
| `MB` | Spectra | Máy bơm / Mẹ & bé |

**Category tree:**
```
gia-dung/
  may-loc-khong-khi
  may-loc-nuoc
  quat
  noi-chien
thoi-trang/
  giay
  ao-khoac
me-be/
  may-hut-sua
  phu-kien
```

---

## 14. `profile_fact_versions`

Lịch sử thay đổi của mỗi fact. 0 bản ghi.

| Col | Type | Flags | Format Rule | Regex | Example |
|---|---|---|---|---|---|
| `version_id` | `text` | 🔑 🚫 🆔 | `{fact_id}-V{3-digit}` | `^PF\d{6}-V\d{3}$` | `PF000001-V001`, `PF000001-V002` |
| `fact_id` | `text` | 🔗→`profile_facts` 🚫 | `PF\d{6}` | `^PF\d{6}$` | `PF000001` |
| `source_turn_id` | `text` | 🔗→`turns` ✅ | `S\d{6}-T\d{3}` | `^S\d{6}-T\d{3}$` | `S000001-T003` |
| `value` | `jsonb` | ✅ | JSON `{"v": <value>}` | — | `{"v": 20}`, `{"v": "den"}` |
| `source_kind` | `text` | ✅ | Enum | `^(agent\|customer\|import\|inference)$` | `agent` |
| `accepted` | `boolean` | 🚫 ⚙️ | `true` / `false` | — | `false` |
| `recorded_at` | `timestamptz` | 🚫 ⚙️ | ISO 8601 UTC | — | `2026-10-29T13:00:00+00:00` |

**`version_id` generation:**
```python
existing = count_versions_for_fact(fact_id)
version_id = f"{fact_id}-V{existing + 1:03d}"
# → PF000001-V001, PF000001-V002, ...
```

**`source_kind` values:**

| Value | Meaning |
|---|---|
| `agent` | Agent suy ra từ hội thoại |
| `customer` | Khách trực tiếp nói |
| `import` | Import từ hệ thống ngoài |
| `inference` | Inference từ data khác |

---

## 15. `profile_facts`

Facts bền vững về khách hàng (UPSERT theo `customer_id + profile_key`). 0 bản ghi.

| Col | Type | Flags | Format Rule | Regex | Example |
|---|---|---|---|---|---|
| `fact_id` | `text` | 🔑 🚫 ⚙️ 🆔 | `PF` + 6-digit zero-padded sequential | `^PF\d{6}$` | `PF000001`, `PF000042` |
| `customer_id` | `text` | 🔗→`customers` 🚫 | `C\d{3}` | `^C\d{3}$` | `C003` |
| `profile_key` | `text` | 🚫 | Lowercase snake_case | `^[a-z][a-z0-9_]+$` | `room_area_m2`, `budget_vnd` |
| `current_value` | `jsonb` | ✅ | JSON `{"v": <value>}` | — | `{"v": 20}`, `{"v": "den"}` |
| `status` | `text` | ✅ | Enum | `^(active\|superseded\|rejected)$` | `active` |
| `valid_until` | `timestamptz` | ✅ | ISO 8601 UTC or NULL | — | `2026-12-31T23:59:59+00:00` |
| `created_at` | `timestamptz` | 🚫 ⚙️ 🕐 | ISO 8601 UTC | — | — |
| `updated_at` | `timestamptz` | 🚫 ⚙️ 🕐 | ISO 8601 UTC | — | — |

**`fact_id` generation:**
```python
fact_id = f"PF{next_seq:06d}"   # PF000001 – PF999999
```

**`profile_key` registry:**

| Key | Value type | Example |
|---|---|---|
| `room_area_m2` | number | `{"v": 20}` |
| `budget_vnd` | number | `{"v": 5000000}` |
| `has_children` | boolean | `{"v": true}` |
| `shoe_size` | string | `{"v": "39"}` |
| `preferred_color` | string | `{"v": "den"}` |
| `region` | string | `{"v": "bac"}` |
| `honorific_pref` | string | `{"v": "chị"}` |

> [!TIP]
> UNIQUE `(customer_id, profile_key)` → mỗi khách chỉ có 1 active fact per key. `fact_id` là PK kỹ thuật, natural key là cặp `(customer_id, profile_key)`.

---

## 16. `promotion_products`

Junction: promo áp cho SKU hoặc category. 0 bản ghi.

| Col | Type | Flags | Format Rule | Regex / Enum | Example |
|---|---|---|---|---|---|
| `promo_code` | `text` | 🔑 🔗→`promotions` 🚫 | Uppercase slug | `^[A-Z0-9][A-Z0-9\-]+$` | `AIR-OCT` |
| `target_type` | `text` | 🔑 🚫 | Enum | `^(sku\|category\|all)$` | `sku`, `category` |
| `target_value` | `text` | 🔑 🚫 | SKU, category slug, hoặc `all` | — | `SKU-AP-X`, `gia-dung`, `all` |

**`target_type` × `target_value`:**

| `target_type` | `target_value` format | Example |
|---|---|---|
| `sku` | `SKU-{BRAND}-{MODEL}` | `SKU-AP-X` |
| `category` | `{slug}` or `{slug}/{sub}` | `gia-dung/may-loc-khong-khi` |
| `all` | Phải là `"all"` (CHECK enforced) | `all` |

> Composite PK `(promo_code, target_type, target_value)` — không cần ID riêng.

---

## 17. `promotions`

Chương trình khuyến mãi. 0 bản ghi (chưa import từ catalog).

| Col | Type | Flags | Format Rule | Regex / Enum | Example |
|---|---|---|---|---|---|
| `promo_code` | `text` | 🔑 🚫 🆔 | Uppercase slug, hyphen-delimited, semantic | `^[A-Z0-9][A-Z0-9\-]+$` | `AIR-OCT`, `NAM-SHIP0`, `11-11` |
| `name` | `text` | 🚫 | Tên đầy đủ, UTF-8 | — | `Giảm 300.000đ AirPure Pro` |
| `type` | `text` | 🚫 | Enum | `^(fixed\|percent\|percent_second_item\|gift\|freeship\|freecod)$` | `fixed` |
| `gift_sku` | `text` | 🔗→`products` ✅ | `SKU-{BRAND}-{MODEL}` | — | `SKU-AP-FLT-X` |
| `discount_vnd` | `bigint` | ✅ | Non-negative VND | `^\d+$` | `300000`, `0` |
| `discount_percent` | `numeric(5,2)` | ✅ | 0.00–100.00 | — | `10.00`, `50.00` |
| `min_order_vnd` | `bigint` | ✅ | Non-negative VND | `^\d+$` | `500000` |
| `stackable` | `boolean` | 🚫 ⚙️ | `true`/`false` | — | `false` |
| `conditions` | `jsonb` | 🚫 ⚙️ | JSON object điều kiện | — | `{"once_per_customer": true}` |
| `starts_on` | `date` | ✅ | `YYYY-MM-DD` | — | `2026-10-05` |
| `ends_on` | `date` | ✅ | `YYYY-MM-DD` | — | `2026-10-30` |

**`promo_code` naming convention by type:**

| Type | Pattern | Example |
|---|---|---|
| `gift` | `{BRAND}-GIFT` or `GIFT-{PRODUCT}` | `GIFT-FILTER`, `XM-COMBO` |
| `fixed` | `{BRAND}-{MONTH}` | `AIR-OCT`, `AP-SEP` |
| `percent` | `{BRAND}-{PCT}` | `RUN-10`, `RUN2-SALE` |
| `percent_second_item` | `{BRAND}-{N}ND-{PCT}` | `AIR-2ND-50` |
| `freeship` | `{REGION}-SHIP0` | `NAM-SHIP0`, `MOM-FREESHIP` |
| `freecod` | `COD-{scope}` | `COD-0` |
| Special events | date-slug | `11-11` |

**`conditions` keys:**

| Key | Type | Example |
|---|---|---|
| `once_per_customer` | boolean | `true` |
| `min_qty` | integer | `2` |
| `exclude_variant_size` | array[int] | `[43]` |
| `region` | array[string] | `["nam"]` |
| `requires_owned_sku` | string | `"SKU-AP-X-2024"` |

---

## 18. `tool_calls`

Log tool calls trong mỗi turn của agent. 0 bản ghi.

| Col | Type | Flags | Format Rule | Regex | Example |
|---|---|---|---|---|---|
| `tool_call_id` | `text` | 🔑 🚫 ⚙️ 🆔 | `TC` + 8-digit zero-padded sequential | `^TC\d{8}$` | `TC00000001` |
| `turn_id` | `text` | 🔗→`turns` 🚫 | `S\d{6}-T\d{3}` | `^S\d{6}-T\d{3}$` | `S000001-T003` |
| `tool_name` | `text` | 🚫 | Tên dotted chính thức trong `tools.schema.json` | `^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$` | `crm.get_customer`, `catalog.search` |
| `arguments_masked` | `jsonb` | ✅ | JSON args đã mask PII | — | `{"sku": "SKU-AP-X"}` |
| `result_masked` | `jsonb` | ✅ | JSON result đã mask PII | — | `{"stock": 40}` |
| `status` | `text` | ✅ | Enum | `^(running\|success\|error\|timeout)$` | `success` |
| `duration_ms` | `integer` | ✅ | Non-negative ms | `^\d+$` | `150`, `2400` |
| `created_at` | `timestamptz` | 🚫 ⚙️ 🕐 | ISO 8601 UTC | — | `2026-10-29T13:00:00+00:00` |

**`tool_call_id` generation:**
```python
tool_call_id = f"TC{next_seq:08d}"   # TC00000001 – TC99999999
```

> [!NOTE]
> `TC` dùng 8 digits vì volume tool_calls sẽ cao hơn nhiều so với sessions hay customers.

**`tool_name` values:** lưu đúng tên tool dùng để chấm `args_match`. Không dịch sang snake_case.

| Tool | `tool_name` |
|---|---|
| CRM lookup | `crm.get_customer` |
| Catalog | `catalog.search` |
| Inventory | `inventory.check` |
| Pricing | `pricing.get_quote` |
| Orders | `order.create`, `order.status`, `order.update` |
| Callback | `schedule.callback` |
| Handoff | `handoff.transfer` |
| Memory | `memory.read`, `memory.write` |

---

## 19. `turns`

Từng lượt hội thoại (input + output). 0 bản ghi.

| Col | Type | Flags | Format Rule | Regex | Example |
|---|---|---|---|---|---|
| `turn_id` | `text` | 🔑 🚫 🆔 | `{session_id}-T{3-digit}` — composite natural key | `^S\d{6}-T\d{3}$` | `S000001-T001`, `S000001-T002` |
| `session_id` | `text` | 🔗→`conversation_sessions` 🚫 | `S\d{6}` | `^S\d{6}$` | `S000001` |
| `turn_number` | `integer` | 🚫 | Positive integer, sequential per session | `^[1-9]\d*$` | `1`, `2`, `3` |
| `customer_id` | `text` | 🔗→`customers` ✅ | `C\d{3}` | `^C\d{3}$` | `C031` |
| `client_retry_key` | `text` | 🔒 ✅ | Khóa retry của frontend, không phải `turn_id` | `^R[A-Za-z0-9_-]{22}$` | `R0123456789abcdefghijkl` |
| `input_masked` | `text` | ✅ | Input khách đã mask PII | — | `Em muốn hỏi về máy lọc...` |
| `normalized_input_masked` | `text` | ✅ | Input đã normalize | — | `em muon hoi ve may loc...` |
| `assistant_output_masked` | `text` | ✅ | Output agent đã mask PII | — | `Dạ chào chị, em xin giới thiệu...` |
| `trace_json` | `jsonb` | ✅ | LangGraph trace JSON | — | `{"nodes": [...]}` |
| `ttft_ms` | `integer` | ✅ | Time-to-first-token (ms) | `^\d+$` | `350` |
| `total_latency_ms` | `integer` | ✅ | Tổng latency input→output (ms) | `^\d+$` | `2500` |
| `created_at` | `timestamptz` | 🚫 ⚙️ 🕐 | ISO 8601 UTC | — | `2026-10-29T13:00:00+00:00` |

**`turn_id` generation:**
```python
turn_id = f"{session_id}-T{turn_number:03d}"
# Deterministic từ session_id + turn_number
# UNIQUE(session_id, turn_number) đã enforce
# → S000001-T001, S000001-T002, S000001-T003
```

Frontend gửi `client_retry_key`. Backend là nơi duy nhất sinh `turn_id`.

---

## 20. `handoff_requests`

Yêu cầu chuyển máy. Chưa có trên schema cũ.

| Col | Type | Flags | Format Rule | Regex / Enum | Example |
|---|---|---|---|---|---|
| `ticket_id` | `text` | 🔑 🚫 ⚙️ 🆔 | `HT` + 6-digit zero-padded sequential | `^HT\d{6}$` | `HT000001` |
| `customer_id` | `text` | 🔗→`customers` ✅ | `C\d{3}` | `^C\d{3}$` | `C031` |
| `source_session_id` | `text` | 🔗→`conversation_sessions` ✅ | `S\d{6}` | `^S\d{6}$` | `S000004` |
| `brief` | `jsonb` | 🚫 | Đúng `handoff_brief.schema.json` | — | `{"customer_phone": "0985003703"}` |
| `status` | `text` | 🚫 ⚙️ | Enum | `^(queued\|assigned\|closed)$` | `queued` |
| `created_at` | `timestamptz` | 🚫 ⚙️ 🕐 | ISO 8601 UTC | — | `2026-10-29T13:00:00+00:00` |

`status = queued` chỉ sau khi dòng này commit. Không thêm field bắt buộc ngoài brief schema.

---

## 21. `order_requests`

Yêu cầu đổi size, đổi sản phẩm, trả hàng hoặc đổi địa chỉ. `orders.status = returned` chỉ khi yêu cầu trả hàng đã xử lý xong, không phải lúc vừa tiếp nhận.

| Col | Type | Flags | Format Rule | Regex / Enum | Example |
|---|---|---|---|---|---|
| `request_id` | `text` | 🔑 🚫 ⚙️ 🆔 | `RQ` + 6-digit zero-padded sequential | `^RQ\d{6}$` | `RQ000001` |
| `order_id` | `text` | 🔗→`orders` 🚫 | `OD\d{6}` | `^OD[1-9]\d{5}$` | `OD188213` |
| `action` | `text` | 🚫 | Enum tool | `^(exchange_size\|exchange_product\|return\|update_address)$` | `exchange_size` |
| `status` | `text` | 🚫 | Trạng thái yêu cầu, không copy vào `orders.status` khi mới nhận | `^(received\|pickup_scheduled\|updated)$` | `pickup_scheduled` |
| `new_variant_sku` | `text` | ✅ | Variant đích khi đổi | — | `SKU-SN-RUN1-39-den` |
| `new_address` | `text` | ✅ | Địa chỉ mới khi `update_address` | — | `15 Trần Phú, HN` |
| `reason` | `text` | ✅ | Lý do khách nêu | — | `Size chật` |
| `fee_vnd` | `bigint` | 🚫 | Phí đổi theo DT-03; lần đầu là 0 | `^\d+$` | `0`, `60000` |
| `created_at` | `timestamptz` | 🚫 ⚙️ 🕐 | ISO 8601 UTC | — | `2026-10-29T13:00:00+00:00` |

---

## Appendix A — ID Generation Cheat Sheet

```python
# ── Sequential (cần DB sequence hoặc counter) ──────────────────
customer_id    = f"C{next_seq:03d}"         # C001 – C999
session_id     = f"S{next_seq:06d}"         # S000001 – S999999
callback_id    = f"CB{next_seq:06d}"        # CB000001 – CB999999
episode_id     = f"EP{next_seq:06d}"        # EP000001 – EP999999
fact_id        = f"PF{next_seq:06d}"        # PF000001 – PF999999
snapshot_id    = f"SNAP{next_seq:08d}"      # SNAP00000001+
outbox_id      = f"OBX{next_seq:08d}"       # OBX00000001+
tool_call_id   = f"TC{next_seq:08d}"        # TC00000001+
ticket_id      = f"HT{next_seq:06d}"        # HT000001 – HT999999
request_id     = f"RQ{next_seq:06d}"        # RQ000001 – RQ999999

# ── Composite natural keys (deterministic, không cần counter) ───
turn_id          = f"{session_id}-T{turn_number:03d}"
                   # S000001-T001
order_item_id    = f"{order_id}-I{item_position:02d}"
                   # OD188213-I01
version_id       = f"{fact_id}-V{version_number:03d}"
                   # PF000001-V001
policy_version_id = f"{policy_id}@{effective_from}"
                   # return-policy@2026-10-01

# ── Random (anti-enumeration) ───────────────────────────────────
import random
order_id = f"OD{random.randint(100_000, 999_999)}"
           # OD188213 — retry on collision

# ── Derived (từ parts) ──────────────────────────────────────────
sku         = f"SKU-{brand_code}-{model_code}"
variant_sku = f"{parent_sku}-{size}-{color.lower()}"
tracking    = f"{carrier_prefix}{random.randint(1_000_000, 9_999_999)}"
```

---

## Appendix B — Tại sao không dùng UUID?

| Vấn đề với UUID | Giải pháp trong thiết kế này |
|---|---|
| Không đọc được trong log / debug | ID có prefix ngữ nghĩa: `EP000001` rõ hơn `a1b2c3d4-...` |
| Không thể sắp xếp theo thứ tự tạo | Sequential IDs tự nhiên sort được |
| Không thể trace quan hệ từ ID | `S000001-T003` → ngay lập tức biết turn 3 của session S000001 |
| Khó nhớ / nhập tay khi debug | `PF000001` vs `550e8400-e29b-41d4-a716-446655440000` |
| JOIN lookup chậm hơn index text ngắn | Text ngắn index nhỏ hơn, B-tree hiệu quả hơn |

**Trường hợp GIỮ UUID (nếu cần):** `mem0_memory_id` (`memory_outbox.mem0_memory_id`) — đây là ID của hệ thống ngoài (mem0), không kiểm soát được format.

---

## Appendix C — Migration Impact (DB hiện tại)

| Table | Rows hiện tại | UUID col cần đổi | Mức độ |
|---|---|---|---|
| `conversation_sessions` | 2 | `session_id` (1 row có UUID) | ⚠️ Cần migrate 1 row UUID → S-format |
| `order_items` | 1 | `order_item_id` | ⚠️ Cần migrate 1 row |
| `callbacks` | 0 | `callback_id` | ✅ Chỉ đổi schema |
| `episodes` | 0 | `episode_id` | ✅ Chỉ đổi schema |
| `inventory_snapshots` | 0 | `snapshot_id` | ✅ Chỉ đổi schema |
| `memory_outbox` | 0 | `outbox_id` | ✅ Chỉ đổi schema |
| `policy_versions` | 0 | `policy_version_id` | ✅ Chỉ đổi schema |
| `profile_facts` | 0 | `fact_id` | ✅ Chỉ đổi schema |
| `profile_fact_versions` | 0 | `version_id` | ✅ Chỉ đổi schema |
| `tool_calls` | 0 | `tool_call_id` | ✅ Chỉ đổi schema |
| `turns` | 0 | `turn_id` | ✅ Chỉ đổi schema |

---

## Appendix D — All `status` Columns

| Table | Column | Values |
|---|---|---|
| `callbacks` | `status` | `pending`, `done`, `cancelled` |
| `conversation_sessions` | `status` | `active`, `ended`, `abandoned` |
| `customers` | `status` | `active`, `inactive` |
| `memory_outbox` | `status` | `pending`, `done`, `failed` |
| `orders` | `status` | `pending`, `created`, `confirmed`, `shipping`, `delivered`, `cancelled`, `returned` |
| `profile_facts` | `status` | `active`, `superseded`, `rejected` |
| `tool_calls` | `status` | `running`, `success`, `error`, `timeout` |

---

## Appendix E — Timestamp Fields

Format: `YYYY-MM-DDTHH:MM:SS.ffffff+00:00` (UTC).

| Table | Auto `created_at` | App-update `updated_at` | Other |
|---|---|---|---|
| `callbacks` | — | — | `requested_at` (auto), `scheduled_at` (nullable) |
| `conversation_sessions` | — | — | `started_at` (auto), `ended_at` (nullable) |
| `customers` | ✅ auto | ✅ app | — |
| `episodes` | — | — | `generated_at` (auto) |
| `memory_outbox` | ✅ auto | — | `processed_at` (nullable) |
| `orders` | ✅ auto | — | — |
| `products` | ✅ auto | ✅ app | — |
| `profile_fact_versions` | — | — | `recorded_at` (auto) |
| `profile_facts` | ✅ auto | ✅ auto | `valid_until` (nullable TTL) |
| `tool_calls` | ✅ auto | — | — |
| `turns` | ✅ auto | — | — |

---

## Appendix F — Catalog ↔ DB Cross-Reference

| Catalog file | Field | → DB Table | DB Column | Transform |
|---|---|---|---|---|
| `crm_seed.json` | `customer_id` | `customers` | `customer_id` | Direct |
| `crm_seed.json` | `sessions[].session_id` | `conversation_sessions` | `session_id` | Direct |
| `crm_seed.json` | `orders[].order_id` | `orders` | `order_id` | Direct |
| `crm_seed.json` | `orders[].sku` | `order_items` | `sku` | Direct; `order_item_id = order_id + "-I" + pos` |
| `crm_seed.json` | `orders[].price_vnd` | `order_items` | `unit_price_vnd` | Rename |
| `products.json` | `sku` | `products` | `sku` | Direct |
| `products.json` | `variants[].variant_sku` | `product_variants` | `variant_sku` | Direct |
| `products.json` | `variants[].color` | `product_variants` | `color` | → **`.lower()`** |
| `promotions.json` | `promo_code` | `promotions` | `promo_code` | Direct |
| `promotions.json` | `start` | `promotions` | `starts_on` | Rename |
| `promotions.json` | `end` | `promotions` | `ends_on` | Rename |
| `promotions.json` | `applies_to[]` | `promotion_products` | `target_value` | Parse prefix `category:` |
| `inventory_timeline.json` | `events[].sku` | `inventory_snapshots` | `sku` or `variant_sku` | Detect variant by `-` pattern |
| `inventory_timeline.json` | `events[].qty` | `inventory_snapshots` | `quantity` | Rename |
| `inventory_timeline.json` | `events[].date` | `inventory_snapshots` | `observed_on` | Rename |
