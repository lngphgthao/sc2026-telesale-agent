# Database schemas

Schema backend hiện tại đi theo `supabase/migrations/`. Tài liệu thiết kế và
migration app lịch sử được giữ để tra cứu các phiên bản tương ứng.

|             | Target schema                                                                                            | App schema lịch sử                                                                                            |
| ----------- | -------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------- |
| Dùng để     | CRM, catalog, session, turn, profile và episode của backend hiện tại                                   | Tương thích các database app cũ                                                                               |
| SQL         | `supabase/schema-target/20261028150000_initial_customer_service_schema.sql`                              | `backend/src/memory/migrations/001_schema_v1.sql`, `002_simplified_schema.sql`, `003_record_id_sequences.sql` |
| Áp dụng     | Chuỗi `supabase/migrations/`, gồm text business IDs và secure runtime checkpoints                       | `python scripts/database/run_migration.py`                                                                    |
| Dữ liệu mẫu | `supabase/seed.sql`, sinh bởi `scripts/database/import_reference_data.py --write-seed`                   | Không có seed trong bộ migration này                                                                          |
| Cách dùng   | `docs/database/local_and_remote.md`                                                                      | Trỏ `SUPABASE_DATABASE_URL` rồi chạy runner ở trên                                                            |

`supabase/schema-target/` giữ thiết kế ban đầu. Chuỗi `supabase/migrations/`
bổ sung cấu trúc runtime và bảo mật. Runner app lịch sử chọn host theo helper
`default_database_url()`, ưu tiên URL pooler trong cấu hình. Xác nhận host trước
khi chạy lệnh ghi. `npx supabase db reset` dựng lại Postgres local.

## Local design

Các bảng trong migration local:

`customers`, `conversation_sessions`, `turns`, `tool_calls`, `profile_facts`, `profile_fact_versions`, `episodes`, `memory_outbox`, `orders`, `order_items`, `callbacks`, `products`, `product_variants`, `inventory_snapshots`, `promotions`, `promotion_products`, `order_promotions`, `policies`, `policy_versions`.

`orders.order_id` và `conversation_sessions.session_id` là text (`OD188213`, `S000001`).

## App schema

`001_schema_v1.sql` tạo CRM và memory theo bảng tách (`customer_identities`, `customer_addresses`, `working_events`, `profile_fact_candidates`, `profile_fact_history`, `episodic_memory`). `002_simplified_schema.sql` gộp một phần cột vào `customers` và thêm `orders` / `order_items`. `003_record_id_sequences.sql` thêm sequence. Checkpoint LangGraph do thư viện tạo khi app chạy.

Backend hiện hỗ trợ `turns` và `episodes`, đồng thời giữ nhánh tương thích
`working_events` và `episodic_memory`. Caller chọn nhánh theo cột thực tế của
database. Schema đang phục vụ backend dùng chuỗi `supabase/migrations/`.

Migration `20261029140000_text_business_ids.sql` bổ sung ID text, sequence và
các bảng/cột nghiệp vụ. Migration `20261109154944_secure_runtime_checkpoints.sql`
tạo lại bốn bảng checkpoint sau bước `match_target_schema`, áp dụng cấu trúc
LangGraph 3.2.0 (migration 0–9), bật RLS và thu hồi quyền client. Dữ liệu checkpoint
đã có được giữ nguyên. Role backend cần sở hữu bảng hoặc có BYPASSRLS.

Runner app lịch sử dừng trước DDL khi gặp bảng thuộc target schema. Xem
`local_and_remote.md` để nâng cấp và `database-tasks.md` để tra bằng chứng kiểm tra.

## Tài liệu cũ

Các bản mô tả trước đó nằm trong `docs/database/archive/`. Script một lần và seeder CRM cũ nằm trong `scripts/database/archive/`.
