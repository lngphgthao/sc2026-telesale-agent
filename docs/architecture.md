# Kiến trúc hiện tại

## Đường một request

```text
Trình duyệt → app Next.js → proxy /api của Next.js → router FastAPI
            → graph LangGraph → tool nghiệp vụ và memory
            → câu trả lời, trace → trình duyệt
```

Frontend giữ giao diện. Proxy Next.js giữ `BACKEND_INTERNAL_TOKEN` và không đưa token ra trình duyệt. Router FastAPI đổi HTTP thành một lượt agent. Graph điều phối lượt; tool giữ nghiệp vụ; memory và service giữ dữ liệu và client ngoài.

## Ai sở hữu thư mục nào

- `frontend/src/app/`: route Next.js và proxy API.
- `frontend/src/features/`: giao diện theo tính năng.
- `backend/src/api/`: schema HTTP, dependency và router.
- `backend/src/graph/`: state, node, routing, trace.
- `backend/src/tools/`: tool nghiệp vụ.
- `backend/src/memory/`: working memory, profile PostgreSQL, RAG.
- `backend/src/services/`: client LLM, embedding, Qdrant, ASR, Telegram.
- `data/`: dữ liệu tham chiếu. Giữ nguyên đường dẫn benchmark.
- `generated/`: scenario và transcript đã sinh.
- `data_gen/`: pipeline sinh dataset và audio.
- `eval/`: runner, kiểm tra trace, chấm điểm.
- `scripts/`: lệnh database và lệnh phát triển.
- `backend/tests/`: unit và integration backend.
- `tests/`: smoke xuyên service và Docker.

Package Python tên `src`. Lệnh từ root repo cần `backend` trên `PYTHONPATH`. Container backend tự đặt đường này.

## Ranh giới khi có người ngoài gọi được

Chat đang chạy dùng OpenAI và DeepSeek theo `LLM_PROVIDER_ORDER`. Embedding RAG mặc định là OpenAI; BGE-M3 chỉ khi được bật. Profile khách nằm ở PostgreSQL.

`ENV=production` bắt buộc `BACKEND_INTERNAL_TOKEN`, tắt `/docs`, và từ chối `/api` nếu token rỗng. CORS chỉ origin trong `FRONTEND_ORIGIN`. MCP HTTP tắt trừ khi `MCP_HTTP_ENABLED=true`; graph không cần mount đó. Eval dùng token và schema riêng, xem [eval/README.md](../eval/README.md).
