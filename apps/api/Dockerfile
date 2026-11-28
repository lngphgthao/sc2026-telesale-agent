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
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

# Install the application as a wheel, independently of its source checkout path.
FROM dependencies AS builder
COPY apps/api/pyproject.toml ./apps/api/pyproject.toml
COPY apps/api/requirements.txt ./apps/api/requirements.txt
COPY apps/api/src ./apps/api/src
RUN pip wheel --no-cache-dir --no-deps --wheel-dir /wheels ./apps/api

# Stage 2: Lean Production Runner (No compilers or cached build files)
FROM python:3.11-slim AS runtime

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# Copy prepared virtual environment from builder
COPY --from=dependencies /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

FROM runtime AS runner
COPY --from=builder /wheels /wheels
RUN pip install --no-cache-dir --no-deps --force-reinstall /wheels/*.whl && rm -rf /wheels

# Application code is installed in /opt/venv. Indexes and models are mounted
# by Compose; reference resources are copied separately from the package.
COPY reference/catalog ./reference/catalog
COPY reference/policy ./reference/policy
COPY reference/schemas ./reference/schemas
COPY reference/rag ./reference/rag
RUN mkdir -p /app/data

ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1
ENV VECTORIIS_ROOT=/app

EXPOSE 8000

CMD ["uvicorn", "vectoriis.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
