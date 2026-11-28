# Contracts

`openapi.json` là hợp đồng HTTP của `apps/api`, sinh từ FastAPI. Sửa router hoặc schema xong thì chạy:

```powershell
python scripts/export_openapi.py          # ghi lại
python scripts/export_openapi.py --check  # kiểm tra lệch (test_openapi_contract.py chạy cùng)
```

Frontend hiện dùng kiểu viết tay ở `apps/web/src/types/api.ts`; chưa sinh kiểu từ file này.
