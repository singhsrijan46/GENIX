FROM python:3.11-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    git curl ca-certificates && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app/backend

COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt

COPY backend /app/backend
COPY configs /app/configs

RUN pip install --no-cache-dir --no-deps -e /app/backend

ENV GENIX_ROOT_DIR=/app
ENV GENIX_WORKSPACE_DIR=/app/workspace
ENV GENIX_CONFIG_DIR=/app/configs

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
