# Multi-stage Dockerfile for FastAPI Backend
# Stage 1: Build & install dependencies
FROM python:3.11-slim AS dependencies

WORKDIR /app

# Install minimal build tooling needed for any source compilation
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

# Create isolated virtual environment
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Install Python dependencies
COPY apps/api/requirements.txt ./requirements.txt
COPY apps/api/src/vectoriis/modules/speech/requirements.txt ./src/asr/requirements.txt
# Mặc định cài torch bản CPU trước để không kéo theo vài GB thư viện CUDA;
# compose.gpu.yaml đổi TORCH_INDEX_URL sang bản CUDA.
ARG TORCH_INDEX_URL=https://download.pytorch.org/whl/cpu
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir torch --index-url "$TORCH_INDEX_URL" && \
    pip install --no-cache-dir -r requirements.txt

# Stage 2: Lean Production Runner (No compilers or cached build files)
FROM python:3.11-slim AS runtime

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# Copy prepared virtual environment from builder
COPY --from=dependencies /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

FROM runtime AS runner
# Cài editable để mã nguồn nằm trong /app như trên máy phát triển: runner ASR ghi hash
# từng file nguồn theo đường dẫn tương đối với gốc repo.
COPY apps/api/pyproject.toml apps/api/requirements.txt ./apps/api/
COPY apps/api/src ./apps/api/src
RUN pip install --no-cache-dir --no-deps -e ./apps/api

# Indexes and models are mounted by Compose.
COPY config.env run_eval.py ./
COPY reference ./reference
COPY datasets ./datasets
# Cùng image này chạy bước init và eval: cần script, công cụ chấm và schema eval.
COPY scripts ./scripts
COPY tools ./tools
COPY supabase/schema-target ./supabase/schema-target
RUN pip install --no-cache-dir -e ./tools/data-generation -e ./tools/evaluation
RUN mkdir -p /app/data /app/runs

ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1
ENV VECTORIIS_ROOT=/app
# Thư mục được gắn ra máy host: run_eval ghi trace vào đây.
ENV SC2026_OUTPUT_DIR=runs

EXPOSE 8000

CMD ["uvicorn", "vectoriis.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
