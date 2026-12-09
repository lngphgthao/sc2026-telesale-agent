# Kiến trúc hiện tại

> **English summary.** A request flows browser → Next.js (its API proxy holds the internal token) → FastAPI router → LangGraph agent → business tools plus memory → answer and trace. Folders map to responsibilities: `agent/` (graph, nodes, guardrails, prompts), `modules/` (commerce, customers, memory, knowledge/RAG, speech, conversations), `integrations/` (LLM, embeddings, Qdrant, MCP, Langfuse, Telegram). Chat uses DeepSeek by default, embeddings are local BGE-M3, and customer profiles live in PostgreSQL. In production mode the backend requires an internal token, hides `/docs`, and restricts CORS. The rest of this page is in Vietnamese.

## Đường một request

```text
Trình duyệt → app Next.js → proxy /api của Next.js → router FastAPI
            → graph LangGraph → tool nghiệp vụ và memory
            → câu trả lời, trace → trình duyệt
```

Frontend giữ giao diện. Proxy Next.js giữ `BACKEND_INTERNAL_TOKEN` và không đưa token ra trình duyệt. Router FastAPI đổi HTTP thành một lượt agent. Graph điều phối lượt; tool giữ nghiệp vụ; memory và service giữ dữ liệu và client ngoài.

## Ai sở hữu thư mục nào

- `apps/web/src/app/`: route Next.js và proxy API.
- `apps/web/src/features/`: giao diện theo tính năng.
- `apps/api/src/vectoriis/api/`: schema HTTP, dependency và router.
- `apps/api/src/vectoriis/agent/`: graph, state, node, routing, trace; `guardrails/` (kiểm tra câu trả lời, cổng tool, PII) và `prompts/`.
- `apps/api/src/vectoriis/modules/`: nghiệp vụ theo miền: `commerce` (catalog, tồn kho, giá, đơn), `customers` (profile), `memory` (working, migrations), `knowledge` (RAG, Knowledge Gap), `speech` (ASR), `conversations` (phiên).
- `apps/api/src/vectoriis/integrations/`: ranh giới với dịch vụ ngoài: `llm`, `embeddings`, `qdrant`, `mcp`, `langfuse`, `telegram`.
- `apps/api/src/vectoriis/bootstrap.py`, `settings.py`, `common/`: khởi tạo client dùng chung, nạp env, định danh và che dữ liệu nhạy cảm.
- `apps/api/src/vectoriis/eval/`: hook của runtime cho chế độ đánh giá (scope, cô lập, xuất trace); không phải evaluator.
- `reference/`: dữ liệu tham chiếu của BTC; các lệnh benchmark dùng đường dẫn này.
- `tools/data-generation/`: pipeline sinh dataset; kết quả ở `datasets/telesales-v1/`.
- `tools/evaluation/`: runner, kiểm tra trace, chấm điểm (`vectoriis_eval`).
- `scripts/`: lệnh database và lệnh phát triển.
- `apps/api/tests/`: unit và integration backend.
- `tests/`: smoke xuyên service và Docker.

Package Python là `vectoriis`, source ở `apps/api/src/vectoriis/`. Cài bằng `python -m pip install -e ./apps/api`, rồi chạy `python -m uvicorn vectoriis.api.app:app --port 8000`; không cần đặt `PYTHONPATH`. Docker cài package vào virtualenv và đặt `VECTORIIS_ROOT=/app` để tìm dữ liệu tham chiếu, model và cấu hình ngoài package.

## Ranh giới khi có người ngoài gọi được

Chat mặc định chỉ dùng DeepSeek (`LLM_PROVIDER_ORDER=deepseek`); có thể cấu hình một hoặc cả hai provider DeepSeek/OpenAI. Embedding RAG mặc định là BGE-M3 local (`dense_bge`, 1024 chiều), không cần OpenAI key. Profile khách nằm ở PostgreSQL.

`ENV=production` bắt buộc `BACKEND_INTERNAL_TOKEN`, tắt `/docs`, và từ chối `/api` nếu token rỗng. CORS chỉ origin trong `FRONTEND_ORIGIN`. MCP HTTP tắt trừ khi `MCP_HTTP_ENABLED=true`; graph không cần mount đó. Eval dùng token và schema riêng, xem [tools/evaluation/README.md](../../tools/evaluation/README.md).
