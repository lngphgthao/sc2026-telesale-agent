# Supabase Database Schema Report

- **Host / Target:** `aws-0-ap-southeast-2.pooler.supabase.com:5432/postgres sslmode=unset`
- **Generated at:** 2026-10-29 13:15:50

> **Database Engine:** PostgreSQL 17.11 on aarch64-unknown-linux-gnu, compiled by gcc (GCC) 15.2.0, 64-bit

## 1. Tổng quan bảng (Public Schema)

| STT | Tên bảng | Số dòng (Rows) | RLS | Ghi chú |
|---|---|---|---|---|
| 1 | [`callbacks`](#callbacks) | 0 | Enabled | - |
| 2 | [`conversation_sessions`](#conversation-sessions) | 2 | Enabled | - |
| 3 | [`customers`](#customers) | 51 | Enabled | - |
| 4 | [`episodes`](#episodes) | 0 | Enabled | - |
| 5 | [`inventory_snapshots`](#inventory-snapshots) | 0 | Enabled | - |
| 6 | [`memory_outbox`](#memory-outbox) | 0 | Enabled | - |
| 7 | [`order_items`](#order-items) | 1 | Enabled | - |
| 8 | [`order_promotions`](#order-promotions) | 0 | Enabled | - |
| 9 | [`orders`](#orders) | 1 | Enabled | - |
| 10 | [`policies`](#policies) | 0 | Enabled | - |
| 11 | [`policy_versions`](#policy-versions) | 0 | Enabled | - |
| 12 | [`product_variants`](#product-variants) | 96 | Enabled | - |
| 13 | [`products`](#products) | 40 | Enabled | - |
| 14 | [`profile_fact_versions`](#profile-fact-versions) | 0 | Enabled | - |
| 15 | [`profile_facts`](#profile-facts) | 0 | Enabled | - |
| 16 | [`promotion_products`](#promotion-products) | 0 | Enabled | - |
| 17 | [`promotions`](#promotions) | 0 | Enabled | - |
| 18 | [`tool_calls`](#tool-calls) | 0 | Enabled | - |
| 19 | [`turns`](#turns) | 0 | Enabled | - |

---

## 2. Chi tiết từng bảng

### `callbacks`

- **Số bản ghi hiện tại:** `0`
- **RLS (Row Level Security):** `Bật`

#### Cột (Columns)

| Cột | Kiểu dữ liệu | Nullable | Khóa chính | Mặc định | Mô tả |
|---|---|---|---|---|---|
| **`callback_id`** | `uuid` | NOT NULL | PK | `gen_random_uuid()` | - |
| **`customer_id`** | `text` | NOT NULL |  | - | - |
| **`source_session_id`** | `text` | NULL |  | - | - |
| **`requested_at`** | `timestamp with time zone` | NOT NULL |  | `now()` | - |
| **`scheduled_at`** | `timestamp with time zone` | NULL |  | - | - |
| **`status`** | `text` | NULL |  | - | - |

#### Khóa ngoại (Foreign Keys)

| Tên ràng buộc | Cột tham chiếu | Bảng đích (Cột đích) | On Delete |
|---|---|---|---|
| `callbacks_customer_id_fkey` | `customer_id` | [`customers`](#customers) (`customer_id`) | `CASCADE` |
| `callbacks_source_session_id_fkey` | `source_session_id` | [`conversation_sessions`](#conversation-sessions) (`session_id`) | `SET NULL` |

#### Chỉ mục (Indexes)

| Tên Index | Loại | Định nghĩa |
|---|---|---|
| `callbacks_pkey` | `PRIMARY KEY` | `CREATE UNIQUE INDEX callbacks_pkey ON public.callbacks USING btree (callback_id)` |
| `callbacks_customer_scheduled_idx` | `INDEX` | `CREATE INDEX callbacks_customer_scheduled_idx ON public.callbacks USING btree (customer_id, scheduled_at)` |
| `callbacks_status_scheduled_idx` | `INDEX` | `CREATE INDEX callbacks_status_scheduled_idx ON public.callbacks USING btree (status, scheduled_at)` |

---

### `conversation_sessions`

- **Số bản ghi hiện tại:** `2`
- **RLS (Row Level Security):** `Bật`

#### Cột (Columns)

| Cột | Kiểu dữ liệu | Nullable | Khóa chính | Mặc định | Mô tả |
|---|---|---|---|---|---|
| **`session_id`** | `text` | NOT NULL | PK | - | - |
| **`customer_id`** | `text` | NULL |  | - | - |
| **`channel`** | `text` | NULL |  | - | - |
| **`status`** | `text` | NULL |  | - | - |
| **`started_at`** | `timestamp with time zone` | NOT NULL |  | `now()` | - |
| **`ended_at`** | `timestamp with time zone` | NULL |  | - | - |
| **`outcome`** | `text` | NULL |  | - | - |
| **`call_brief_json`** | `jsonb` | NULL |  | - | - |
| **`call_date`** | `date` | NULL |  | - | - |

#### Khóa ngoại (Foreign Keys)

| Tên ràng buộc | Cột tham chiếu | Bảng đích (Cột đích) | On Delete |
|---|---|---|---|
| `conversation_sessions_customer_id_fkey` | `customer_id` | [`customers`](#customers) (`customer_id`) | `SET NULL` |

#### Ràng buộc kiểm tra (Check Constraints)

- `conversation_sessions_time_check`: `CHECK (((ended_at IS NULL) OR (ended_at >= started_at)))`

#### Chỉ mục (Indexes)

| Tên Index | Loại | Định nghĩa |
|---|---|---|
| `conversation_sessions_pkey` | `PRIMARY KEY` | `CREATE UNIQUE INDEX conversation_sessions_pkey ON public.conversation_sessions USING btree (session_id)` |
| `conversation_sessions_customer_started_idx` | `INDEX` | `CREATE INDEX conversation_sessions_customer_started_idx ON public.conversation_sessions USING btree (customer_id, started_at DESC)` |
| `conversation_sessions_status_idx` | `INDEX` | `CREATE INDEX conversation_sessions_status_idx ON public.conversation_sessions USING btree (status)` |

---

### `customers`

- **Số bản ghi hiện tại:** `51`
- **RLS (Row Level Security):** `Bật`

#### Cột (Columns)

| Cột | Kiểu dữ liệu | Nullable | Khóa chính | Mặc định | Mô tả |
|---|---|---|---|---|---|
| **`customer_id`** | `text` | NOT NULL | PK | - | - |
| **`name`** | `text` | NULL |  | - | - |
| **`honorific`** | `text` | NULL |  | - | - |
| **`status`** | `text` | NULL |  | - | - |
| **`phone`** | `text` | NULL |  | - | - |
| **`zalo_id`** | `text` | NULL |  | - | - |
| **`fb_id`** | `text` | NULL |  | - | - |
| **`region`** | `text` | NULL |  | - | - |
| **`address_line`** | `text` | NULL |  | - | - |
| **`created_at`** | `timestamp with time zone` | NOT NULL |  | `now()` | - |
| **`updated_at`** | `timestamp with time zone` | NOT NULL |  | `now()` | - |

#### Chỉ mục (Indexes)

| Tên Index | Loại | Định nghĩa |
|---|---|---|
| `customers_pkey` | `PRIMARY KEY` | `CREATE UNIQUE INDEX customers_pkey ON public.customers USING btree (customer_id)` |
| `customers_fb_id_key` | `UNIQUE` | `CREATE UNIQUE INDEX customers_fb_id_key ON public.customers USING btree (fb_id)` |
| `customers_zalo_id_key` | `UNIQUE` | `CREATE UNIQUE INDEX customers_zalo_id_key ON public.customers USING btree (zalo_id)` |

---

### `episodes`

- **Số bản ghi hiện tại:** `0`
- **RLS (Row Level Security):** `Bật`

#### Cột (Columns)

| Cột | Kiểu dữ liệu | Nullable | Khóa chính | Mặc định | Mô tả |
|---|---|---|---|---|---|
| **`episode_id`** | `uuid` | NOT NULL | PK | `gen_random_uuid()` | - |
| **`session_id`** | `text` | NOT NULL |  | - | - |
| **`customer_id`** | `text` | NULL |  | - | - |
| **`summary_masked`** | `text` | NULL |  | - | - |
| **`useful_context`** | `jsonb` | NULL |  | - | - |
| **`generated_at`** | `timestamp with time zone` | NOT NULL |  | `now()` | - |

#### Khóa ngoại (Foreign Keys)

| Tên ràng buộc | Cột tham chiếu | Bảng đích (Cột đích) | On Delete |
|---|---|---|---|
| `episodes_customer_id_fkey` | `customer_id` | [`customers`](#customers) (`customer_id`) | `SET NULL` |
| `episodes_session_id_fkey` | `session_id` | [`conversation_sessions`](#conversation-sessions) (`session_id`) | `CASCADE` |

#### Chỉ mục (Indexes)

| Tên Index | Loại | Định nghĩa |
|---|---|---|
| `episodes_pkey` | `PRIMARY KEY` | `CREATE UNIQUE INDEX episodes_pkey ON public.episodes USING btree (episode_id)` |
| `episodes_customer_generated_idx` | `INDEX` | `CREATE INDEX episodes_customer_generated_idx ON public.episodes USING btree (customer_id, generated_at DESC)` |
| `episodes_session_id_key` | `UNIQUE` | `CREATE UNIQUE INDEX episodes_session_id_key ON public.episodes USING btree (session_id)` |

---

### `inventory_snapshots`

- **Số bản ghi hiện tại:** `0`
- **RLS (Row Level Security):** `Bật`

#### Cột (Columns)

| Cột | Kiểu dữ liệu | Nullable | Khóa chính | Mặc định | Mô tả |
|---|---|---|---|---|---|
| **`snapshot_id`** | `uuid` | NOT NULL | PK | `gen_random_uuid()` | - |
| **`sku`** | `text` | NULL |  | - | - |
| **`variant_sku`** | `text` | NULL |  | - | - |
| **`observed_on`** | `date` | NOT NULL |  | `CURRENT_DATE` | - |
| **`quantity`** | `integer` | NOT NULL |  | - | - |

#### Khóa ngoại (Foreign Keys)

| Tên ràng buộc | Cột tham chiếu | Bảng đích (Cột đích) | On Delete |
|---|---|---|---|
| `inventory_snapshots_sku_fkey` | `sku` | [`products`](#products) (`sku`) | `CASCADE` |
| `inventory_snapshots_variant_sku_fkey` | `variant_sku` | [`product_variants`](#product-variants) (`variant_sku`) | `CASCADE` |

#### Ràng buộc kiểm tra (Check Constraints)

- `inventory_snapshot_has_one_target`: `CHECK ((num_nonnulls(sku, variant_sku) = 1))`
- `inventory_snapshots_quantity_check`: `CHECK ((quantity >= 0))`

#### Chỉ mục (Indexes)

| Tên Index | Loại | Định nghĩa |
|---|---|---|
| `inventory_snapshots_pkey` | `PRIMARY KEY` | `CREATE UNIQUE INDEX inventory_snapshots_pkey ON public.inventory_snapshots USING btree (snapshot_id)` |
| `inventory_snapshots_sku_observed_idx` | `INDEX` | `CREATE INDEX inventory_snapshots_sku_observed_idx ON public.inventory_snapshots USING btree (sku, observed_on DESC)` |
| `inventory_snapshots_variant_observed_idx` | `INDEX` | `CREATE INDEX inventory_snapshots_variant_observed_idx ON public.inventory_snapshots USING btree (variant_sku, observed_on DESC)` |

---

### `memory_outbox`

- **Số bản ghi hiện tại:** `0`
- **RLS (Row Level Security):** `Bật`

#### Cột (Columns)

| Cột | Kiểu dữ liệu | Nullable | Khóa chính | Mặc định | Mô tả |
|---|---|---|---|---|---|
| **`outbox_id`** | `uuid` | NOT NULL | PK | `gen_random_uuid()` | - |
| **`episode_id`** | `uuid` | NULL |  | - | - |
| **`fact_version_id`** | `uuid` | NULL |  | - | - |
| **`operation`** | `text` | NOT NULL |  | - | - |
| **`mem0_memory_id`** | `text` | NULL |  | - | - |
| **`status`** | `text` | NOT NULL |  | `'pending'::text` | - |
| **`attempts`** | `integer` | NOT NULL |  | `0` | - |
| **`created_at`** | `timestamp with time zone` | NOT NULL |  | `now()` | - |
| **`processed_at`** | `timestamp with time zone` | NULL |  | - | - |

#### Khóa ngoại (Foreign Keys)

| Tên ràng buộc | Cột tham chiếu | Bảng đích (Cột đích) | On Delete |
|---|---|---|---|
| `memory_outbox_episode_id_fkey` | `episode_id` | [`episodes`](#episodes) (`episode_id`) | `CASCADE` |
| `memory_outbox_fact_version_id_fkey` | `fact_version_id` | [`profile_fact_versions`](#profile-fact-versions) (`version_id`) | `CASCADE` |

#### Ràng buộc kiểm tra (Check Constraints)

- `memory_outbox_attempts_check`: `CHECK ((attempts >= 0))`
- `memory_outbox_has_target`: `CHECK (((episode_id IS NOT NULL) OR (fact_version_id IS NOT NULL)))`

#### Chỉ mục (Indexes)

| Tên Index | Loại | Định nghĩa |
|---|---|---|
| `memory_outbox_pkey` | `PRIMARY KEY` | `CREATE UNIQUE INDEX memory_outbox_pkey ON public.memory_outbox USING btree (outbox_id)` |
| `memory_outbox_status_created_idx` | `INDEX` | `CREATE INDEX memory_outbox_status_created_idx ON public.memory_outbox USING btree (status, created_at)` |

---

### `order_items`

- **Số bản ghi hiện tại:** `1`
- **RLS (Row Level Security):** `Bật`

#### Cột (Columns)

| Cột | Kiểu dữ liệu | Nullable | Khóa chính | Mặc định | Mô tả |
|---|---|---|---|---|---|
| **`order_item_id`** | `uuid` | NOT NULL | PK | `gen_random_uuid()` | - |
| **`order_id`** | `text` | NOT NULL |  | - | - |
| **`sku`** | `text` | NOT NULL |  | - | - |
| **`quantity`** | `integer` | NOT NULL |  | - | - |
| **`unit_price_vnd`** | `bigint` | NOT NULL |  | - | - |
| **`line_total_vnd`** | `bigint` | NOT NULL |  | - | - |
| **`variant_sku`** | `text` | NULL |  | - | - |
| **`product_snapshot`** | `jsonb` | NULL |  | - | - |

#### Khóa ngoại (Foreign Keys)

| Tên ràng buộc | Cột tham chiếu | Bảng đích (Cột đích) | On Delete |
|---|---|---|---|
| `order_items_order_id_fkey` | `order_id` | [`orders`](#orders) (`order_id`) | `CASCADE` |

#### Ràng buộc kiểm tra (Check Constraints)

- `order_items_line_total_check`: `CHECK ((line_total_vnd = (quantity * unit_price_vnd)))`
- `order_items_line_total_vnd_check`: `CHECK ((line_total_vnd >= 0))`
- `order_items_quantity_check`: `CHECK ((quantity > 0))`
- `order_items_unit_price_vnd_check`: `CHECK ((unit_price_vnd >= 0))`

#### Chỉ mục (Indexes)

| Tên Index | Loại | Định nghĩa |
|---|---|---|
| `order_items_pkey` | `PRIMARY KEY` | `CREATE UNIQUE INDEX order_items_pkey ON public.order_items USING btree (order_item_id)` |
| `order_items_order_idx` | `INDEX` | `CREATE INDEX order_items_order_idx ON public.order_items USING btree (order_id)` |
| `order_items_sku_idx` | `INDEX` | `CREATE INDEX order_items_sku_idx ON public.order_items USING btree (sku)` |

---

### `order_promotions`

- **Số bản ghi hiện tại:** `0`
- **RLS (Row Level Security):** `Bật`

#### Cột (Columns)

| Cột | Kiểu dữ liệu | Nullable | Khóa chính | Mặc định | Mô tả |
|---|---|---|---|---|---|
| **`order_id`** | `text` | NOT NULL | PK | - | - |
| **`promo_code`** | `text` | NOT NULL | PK | - | - |
| **`discount_vnd`** | `bigint` | NOT NULL |  | - | - |

#### Khóa ngoại (Foreign Keys)

| Tên ràng buộc | Cột tham chiếu | Bảng đích (Cột đích) | On Delete |
|---|---|---|---|
| `order_promotions_order_id_fkey` | `order_id` | [`orders`](#orders) (`order_id`) | `CASCADE` |
| `order_promotions_promo_code_fkey` | `promo_code` | [`promotions`](#promotions) (`promo_code`) | `RESTRICT` |

#### Ràng buộc kiểm tra (Check Constraints)

- `order_promotions_discount_vnd_check`: `CHECK ((discount_vnd >= 0))`

#### Chỉ mục (Indexes)

| Tên Index | Loại | Định nghĩa |
|---|---|---|
| `order_promotions_pkey` | `PRIMARY KEY` | `CREATE UNIQUE INDEX order_promotions_pkey ON public.order_promotions USING btree (order_id, promo_code)` |
| `order_promotions_promo_idx` | `INDEX` | `CREATE INDEX order_promotions_promo_idx ON public.order_promotions USING btree (promo_code)` |

---

### `orders`

- **Số bản ghi hiện tại:** `1`
- **RLS (Row Level Security):** `Bật`

#### Cột (Columns)

| Cột | Kiểu dữ liệu | Nullable | Khóa chính | Mặc định | Mô tả |
|---|---|---|---|---|---|
| **`order_id`** | `text` | NOT NULL | PK | - | - |
| **`customer_id`** | `text` | NOT NULL |  | - | - |
| **`order_date`** | `date` | NOT NULL |  | `CURRENT_DATE` | - |
| **`status`** | `text` | NULL |  | - | - |
| **`created_at`** | `timestamp with time zone` | NOT NULL |  | `now()` | - |
| **`tracking`** | `text` | NULL |  | - | - |
| **`total_vnd`** | `bigint` | NOT NULL |  | `0` | - |
| **`source_session_id`** | `text` | NULL |  | - | - |

#### Khóa ngoại (Foreign Keys)

| Tên ràng buộc | Cột tham chiếu | Bảng đích (Cột đích) | On Delete |
|---|---|---|---|
| `orders_customer_id_fkey` | `customer_id` | [`customers`](#customers) (`customer_id`) | `RESTRICT` |
| `orders_source_session_id_fkey` | `source_session_id` | [`conversation_sessions`](#conversation-sessions) (`session_id`) | `SET NULL` |

#### Ràng buộc kiểm tra (Check Constraints)

- `orders_total_vnd_check`: `CHECK ((total_vnd >= 0))`

#### Chỉ mục (Indexes)

| Tên Index | Loại | Định nghĩa |
|---|---|---|
| `orders_pkey` | `PRIMARY KEY` | `CREATE UNIQUE INDEX orders_pkey ON public.orders USING btree (order_id)` |
| `orders_customer_date_idx` | `INDEX` | `CREATE INDEX orders_customer_date_idx ON public.orders USING btree (customer_id, order_date DESC)` |
| `orders_source_session_idx` | `INDEX` | `CREATE INDEX orders_source_session_idx ON public.orders USING btree (source_session_id)` |
| `orders_tracking_unique` | `UNIQUE` | `CREATE UNIQUE INDEX orders_tracking_unique ON public.orders USING btree (tracking) WHERE (tracking IS NOT NULL)` |

---

### `policies`

- **Số bản ghi hiện tại:** `0`
- **RLS (Row Level Security):** `Bật`

#### Cột (Columns)

| Cột | Kiểu dữ liệu | Nullable | Khóa chính | Mặc định | Mô tả |
|---|---|---|---|---|---|
| **`policy_id`** | `text` | NOT NULL | PK | - | - |
| **`title`** | `text` | NOT NULL |  | - | - |
| **`visibility`** | `text` | NOT NULL |  | - | - |

#### Chỉ mục (Indexes)

| Tên Index | Loại | Định nghĩa |
|---|---|---|
| `policies_pkey` | `PRIMARY KEY` | `CREATE UNIQUE INDEX policies_pkey ON public.policies USING btree (policy_id)` |

---

### `policy_versions`

- **Số bản ghi hiện tại:** `0`
- **RLS (Row Level Security):** `Bật`

#### Cột (Columns)

| Cột | Kiểu dữ liệu | Nullable | Khóa chính | Mặc định | Mô tả |
|---|---|---|---|---|---|
| **`policy_version_id`** | `uuid` | NOT NULL | PK | `gen_random_uuid()` | - |
| **`policy_id`** | `text` | NOT NULL |  | - | - |
| **`effective_from`** | `date` | NOT NULL |  | - | - |
| **`effective_to`** | `date` | NULL |  | - | - |

#### Khóa ngoại (Foreign Keys)

| Tên ràng buộc | Cột tham chiếu | Bảng đích (Cột đích) | On Delete |
|---|---|---|---|
| `policy_versions_policy_id_fkey` | `policy_id` | [`policies`](#policies) (`policy_id`) | `CASCADE` |

#### Ràng buộc kiểm tra (Check Constraints)

- `policy_versions_date_range_check`: `CHECK (((effective_to IS NULL) OR (effective_to >= effective_from)))`

#### Chỉ mục (Indexes)

| Tên Index | Loại | Định nghĩa |
|---|---|---|
| `policy_versions_pkey` | `PRIMARY KEY` | `CREATE UNIQUE INDEX policy_versions_pkey ON public.policy_versions USING btree (policy_version_id)` |
| `policy_versions_policy_effective_idx` | `INDEX` | `CREATE INDEX policy_versions_policy_effective_idx ON public.policy_versions USING btree (policy_id, effective_from DESC)` |
| `policy_versions_start_unique` | `UNIQUE` | `CREATE UNIQUE INDEX policy_versions_start_unique ON public.policy_versions USING btree (policy_id, effective_from)` |

---

### `product_variants`

- **Số bản ghi hiện tại:** `96`
- **RLS (Row Level Security):** `Bật`

#### Cột (Columns)

| Cột | Kiểu dữ liệu | Nullable | Khóa chính | Mặc định | Mô tả |
|---|---|---|---|---|---|
| **`variant_sku`** | `text` | NOT NULL | PK | - | - |
| **`product_sku`** | `text` | NOT NULL |  | - | - |
| **`size`** | `text` | NULL |  | - | - |
| **`color`** | `text` | NULL |  | - | - |
| **`price_delta_vnd`** | `bigint` | NOT NULL |  | `0` | - |
| **`stock`** | `integer` | NOT NULL |  | `0` | - |

#### Khóa ngoại (Foreign Keys)

| Tên ràng buộc | Cột tham chiếu | Bảng đích (Cột đích) | On Delete |
|---|---|---|---|
| `product_variants_product_sku_fkey` | `product_sku` | [`products`](#products) (`sku`) | `CASCADE` |

#### Ràng buộc kiểm tra (Check Constraints)

- `product_variants_stock_check`: `CHECK ((stock >= 0))`

#### Chỉ mục (Indexes)

| Tên Index | Loại | Định nghĩa |
|---|---|---|
| `product_variants_pkey` | `PRIMARY KEY` | `CREATE UNIQUE INDEX product_variants_pkey ON public.product_variants USING btree (variant_sku)` |
| `product_variants_attributes_unique` | `UNIQUE` | `CREATE UNIQUE INDEX product_variants_attributes_unique ON public.product_variants USING btree (product_sku, size, color)` |
| `product_variants_product_idx` | `INDEX` | `CREATE INDEX product_variants_product_idx ON public.product_variants USING btree (product_sku)` |

---

### `products`

- **Số bản ghi hiện tại:** `40`
- **RLS (Row Level Security):** `Bật`

#### Cột (Columns)

| Cột | Kiểu dữ liệu | Nullable | Khóa chính | Mặc định | Mô tả |
|---|---|---|---|---|---|
| **`sku`** | `text` | NOT NULL | PK | - | - |
| **`name`** | `text` | NOT NULL |  | - | - |
| **`category`** | `text` | NULL |  | - | - |
| **`brand`** | `text` | NULL |  | - | - |
| **`list_price_vnd`** | `bigint` | NULL |  | - | - |
| **`attributes`** | `jsonb` | NOT NULL |  | `'{}'::jsonb` | - |
| **`created_at`** | `timestamp with time zone` | NOT NULL |  | `now()` | - |
| **`updated_at`** | `timestamp with time zone` | NOT NULL |  | `now()` | - |
| **`stock`** | `integer` | NOT NULL |  | `0` | - |

#### Ràng buộc kiểm tra (Check Constraints)

- `products_list_price_vnd_check`: `CHECK (((list_price_vnd IS NULL) OR (list_price_vnd >= 0)))`
- `products_stock_check`: `CHECK ((stock >= 0))`

#### Chỉ mục (Indexes)

| Tên Index | Loại | Định nghĩa |
|---|---|---|
| `products_pkey` | `PRIMARY KEY` | `CREATE UNIQUE INDEX products_pkey ON public.products USING btree (sku)` |

---

### `profile_fact_versions`

- **Số bản ghi hiện tại:** `0`
- **RLS (Row Level Security):** `Bật`

#### Cột (Columns)

| Cột | Kiểu dữ liệu | Nullable | Khóa chính | Mặc định | Mô tả |
|---|---|---|---|---|---|
| **`version_id`** | `uuid` | NOT NULL | PK | `gen_random_uuid()` | - |
| **`fact_id`** | `uuid` | NOT NULL |  | - | - |
| **`source_turn_id`** | `uuid` | NULL |  | - | - |
| **`value`** | `jsonb` | NULL |  | - | - |
| **`source_kind`** | `text` | NULL |  | - | - |
| **`accepted`** | `boolean` | NOT NULL |  | `false` | - |
| **`recorded_at`** | `timestamp with time zone` | NOT NULL |  | `now()` | - |

#### Khóa ngoại (Foreign Keys)

| Tên ràng buộc | Cột tham chiếu | Bảng đích (Cột đích) | On Delete |
|---|---|---|---|
| `profile_fact_versions_fact_id_fkey` | `fact_id` | [`profile_facts`](#profile-facts) (`fact_id`) | `CASCADE` |
| `profile_fact_versions_source_turn_id_fkey` | `source_turn_id` | [`turns`](#turns) (`turn_id`) | `SET NULL` |

#### Chỉ mục (Indexes)

| Tên Index | Loại | Định nghĩa |
|---|---|---|
| `profile_fact_versions_pkey` | `PRIMARY KEY` | `CREATE UNIQUE INDEX profile_fact_versions_pkey ON public.profile_fact_versions USING btree (version_id)` |
| `profile_fact_versions_fact_recorded_idx` | `INDEX` | `CREATE INDEX profile_fact_versions_fact_recorded_idx ON public.profile_fact_versions USING btree (fact_id, recorded_at DESC)` |
| `profile_fact_versions_source_turn_idx` | `INDEX` | `CREATE INDEX profile_fact_versions_source_turn_idx ON public.profile_fact_versions USING btree (source_turn_id)` |

---

### `profile_facts`

- **Số bản ghi hiện tại:** `0`
- **RLS (Row Level Security):** `Bật`

#### Cột (Columns)

| Cột | Kiểu dữ liệu | Nullable | Khóa chính | Mặc định | Mô tả |
|---|---|---|---|---|---|
| **`customer_id`** | `text` | NOT NULL |  | - | - |
| **`profile_key`** | `text` | NOT NULL |  | - | - |
| **`updated_at`** | `timestamp with time zone` | NOT NULL |  | `now()` | - |
| **`fact_id`** | `uuid` | NOT NULL | PK | `gen_random_uuid()` | - |
| **`current_value`** | `jsonb` | NULL |  | - | - |
| **`status`** | `text` | NULL |  | - | - |
| **`valid_until`** | `timestamp with time zone` | NULL |  | - | - |
| **`created_at`** | `timestamp with time zone` | NOT NULL |  | `now()` | - |

#### Khóa ngoại (Foreign Keys)

| Tên ràng buộc | Cột tham chiếu | Bảng đích (Cột đích) | On Delete |
|---|---|---|---|
| `profile_facts_customer_id_fkey` | `customer_id` | [`customers`](#customers) (`customer_id`) | `CASCADE` |

#### Chỉ mục (Indexes)

| Tên Index | Loại | Định nghĩa |
|---|---|---|
| `profile_facts_pkey` | `PRIMARY KEY` | `CREATE UNIQUE INDEX profile_facts_pkey ON public.profile_facts USING btree (fact_id)` |
| `profile_facts_customer_key_unique` | `UNIQUE` | `CREATE UNIQUE INDEX profile_facts_customer_key_unique ON public.profile_facts USING btree (customer_id, profile_key)` |
| `profile_facts_customer_status_idx` | `INDEX` | `CREATE INDEX profile_facts_customer_status_idx ON public.profile_facts USING btree (customer_id, status)` |

---

### `promotion_products`

- **Số bản ghi hiện tại:** `0`
- **RLS (Row Level Security):** `Bật`

#### Cột (Columns)

| Cột | Kiểu dữ liệu | Nullable | Khóa chính | Mặc định | Mô tả |
|---|---|---|---|---|---|
| **`promo_code`** | `text` | NOT NULL | PK | - | - |
| **`target_type`** | `text` | NOT NULL | PK | - | - |
| **`target_value`** | `text` | NOT NULL | PK | - | - |

#### Khóa ngoại (Foreign Keys)

| Tên ràng buộc | Cột tham chiếu | Bảng đích (Cột đích) | On Delete |
|---|---|---|---|
| `promotion_products_promo_code_fkey` | `promo_code` | [`promotions`](#promotions) (`promo_code`) | `CASCADE` |

#### Ràng buộc kiểm tra (Check Constraints)

- `promotion_products_all_target_check`: `CHECK (((target_type <> 'all'::text) OR (target_value = 'all'::text)))`
- `promotion_products_target_type_check`: `CHECK ((target_type = ANY (ARRAY['sku'::text, 'category'::text, 'all'::text])))`

#### Chỉ mục (Indexes)

| Tên Index | Loại | Định nghĩa |
|---|---|---|
| `promotion_products_pkey` | `PRIMARY KEY` | `CREATE UNIQUE INDEX promotion_products_pkey ON public.promotion_products USING btree (promo_code, target_type, target_value)` |
| `promotion_products_target_idx` | `INDEX` | `CREATE INDEX promotion_products_target_idx ON public.promotion_products USING btree (target_type, target_value)` |

---

### `promotions`

- **Số bản ghi hiện tại:** `0`
- **RLS (Row Level Security):** `Bật`

#### Cột (Columns)

| Cột | Kiểu dữ liệu | Nullable | Khóa chính | Mặc định | Mô tả |
|---|---|---|---|---|---|
| **`promo_code`** | `text` | NOT NULL | PK | - | - |
| **`name`** | `text` | NOT NULL |  | - | - |
| **`type`** | `text` | NOT NULL |  | - | - |
| **`gift_sku`** | `text` | NULL |  | - | - |
| **`discount_vnd`** | `bigint` | NULL |  | - | - |
| **`discount_percent`** | `numeric(5,2)` | NULL |  | - | - |
| **`min_order_vnd`** | `bigint` | NULL |  | - | - |
| **`stackable`** | `boolean` | NOT NULL |  | `false` | - |
| **`conditions`** | `jsonb` | NOT NULL |  | `'{}'::jsonb` | - |
| **`starts_on`** | `date` | NULL |  | - | - |
| **`ends_on`** | `date` | NULL |  | - | - |

#### Khóa ngoại (Foreign Keys)

| Tên ràng buộc | Cột tham chiếu | Bảng đích (Cột đích) | On Delete |
|---|---|---|---|
| `promotions_gift_sku_fkey` | `gift_sku` | [`products`](#products) (`sku`) | `SET NULL` |

#### Ràng buộc kiểm tra (Check Constraints)

- `promotions_date_range_check`: `CHECK (((starts_on IS NULL) OR (ends_on IS NULL) OR (ends_on >= starts_on)))`
- `promotions_discount_percent_check`: `CHECK (((discount_percent IS NULL) OR ((discount_percent >= (0)::numeric) AND (discount_percent <= (100)::numeric))))`
- `promotions_discount_vnd_check`: `CHECK (((discount_vnd IS NULL) OR (discount_vnd >= 0)))`
- `promotions_min_order_vnd_check`: `CHECK (((min_order_vnd IS NULL) OR (min_order_vnd >= 0)))`

#### Chỉ mục (Indexes)

| Tên Index | Loại | Định nghĩa |
|---|---|---|
| `promotions_pkey` | `PRIMARY KEY` | `CREATE UNIQUE INDEX promotions_pkey ON public.promotions USING btree (promo_code)` |
| `promotions_active_dates_idx` | `INDEX` | `CREATE INDEX promotions_active_dates_idx ON public.promotions USING btree (starts_on, ends_on)` |

---

### `tool_calls`

- **Số bản ghi hiện tại:** `0`
- **RLS (Row Level Security):** `Bật`

#### Cột (Columns)

| Cột | Kiểu dữ liệu | Nullable | Khóa chính | Mặc định | Mô tả |
|---|---|---|---|---|---|
| **`tool_call_id`** | `uuid` | NOT NULL | PK | `gen_random_uuid()` | - |
| **`turn_id`** | `uuid` | NOT NULL |  | - | - |
| **`tool_name`** | `text` | NOT NULL |  | - | - |
| **`arguments_masked`** | `jsonb` | NULL |  | - | - |
| **`result_masked`** | `jsonb` | NULL |  | - | - |
| **`status`** | `text` | NULL |  | - | - |
| **`duration_ms`** | `integer` | NULL |  | - | - |
| **`created_at`** | `timestamp with time zone` | NOT NULL |  | `now()` | - |

#### Khóa ngoại (Foreign Keys)

| Tên ràng buộc | Cột tham chiếu | Bảng đích (Cột đích) | On Delete |
|---|---|---|---|
| `tool_calls_turn_id_fkey` | `turn_id` | [`turns`](#turns) (`turn_id`) | `CASCADE` |

#### Ràng buộc kiểm tra (Check Constraints)

- `tool_calls_duration_ms_check`: `CHECK (((duration_ms IS NULL) OR (duration_ms >= 0)))`

#### Chỉ mục (Indexes)

| Tên Index | Loại | Định nghĩa |
|---|---|---|
| `tool_calls_pkey` | `PRIMARY KEY` | `CREATE UNIQUE INDEX tool_calls_pkey ON public.tool_calls USING btree (tool_call_id)` |
| `tool_calls_turn_created_idx` | `INDEX` | `CREATE INDEX tool_calls_turn_created_idx ON public.tool_calls USING btree (turn_id, created_at)` |

---

### `turns`

- **Số bản ghi hiện tại:** `0`
- **RLS (Row Level Security):** `Bật`

#### Cột (Columns)

| Cột | Kiểu dữ liệu | Nullable | Khóa chính | Mặc định | Mô tả |
|---|---|---|---|---|---|
| **`turn_id`** | `uuid` | NOT NULL | PK | `gen_random_uuid()` | - |
| **`session_id`** | `text` | NOT NULL |  | - | - |
| **`turn_number`** | `integer` | NOT NULL |  | - | - |
| **`input_masked`** | `text` | NULL |  | - | - |
| **`normalized_input_masked`** | `text` | NULL |  | - | - |
| **`assistant_output_masked`** | `text` | NULL |  | - | - |
| **`trace_json`** | `jsonb` | NULL |  | - | - |
| **`ttft_ms`** | `integer` | NULL |  | - | - |
| **`total_latency_ms`** | `integer` | NULL |  | - | - |
| **`created_at`** | `timestamp with time zone` | NOT NULL |  | `now()` | - |

#### Khóa ngoại (Foreign Keys)

| Tên ràng buộc | Cột tham chiếu | Bảng đích (Cột đích) | On Delete |
|---|---|---|---|
| `turns_session_id_fkey` | `session_id` | [`conversation_sessions`](#conversation-sessions) (`session_id`) | `CASCADE` |

#### Ràng buộc kiểm tra (Check Constraints)

- `turns_total_latency_ms_check`: `CHECK (((total_latency_ms IS NULL) OR (total_latency_ms >= 0)))`
- `turns_ttft_ms_check`: `CHECK (((ttft_ms IS NULL) OR (ttft_ms >= 0)))`
- `turns_turn_number_check`: `CHECK ((turn_number > 0))`

#### Chỉ mục (Indexes)

| Tên Index | Loại | Định nghĩa |
|---|---|---|
| `turns_pkey` | `PRIMARY KEY` | `CREATE UNIQUE INDEX turns_pkey ON public.turns USING btree (turn_id)` |
| `turns_session_created_idx` | `INDEX` | `CREATE INDEX turns_session_created_idx ON public.turns USING btree (session_id, created_at)` |
| `turns_session_turn_number_unique` | `UNIQUE` | `CREATE UNIQUE INDEX turns_session_turn_number_unique ON public.turns USING btree (session_id, turn_number)` |

---
