# syntax=docker/dockerfile:1.7
FROM python:3.11-slim

ARG INSTALL_ML_DEPS=false

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    g++ \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY engine_cpp /app/engine_cpp
COPY backend/requirements.txt /app/backend/requirements.txt

WORKDIR /app/backend
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install -r requirements.txt
COPY backend/requirements-ml.txt /app/backend/requirements-ml.txt
RUN --mount=type=cache,target=/root/.cache/pip \
    if [ "$INSTALL_ML_DEPS" = "true" ]; then pip install -r requirements-ml.txt; fi

COPY backend/pyproject.toml backend/setup.py /app/backend/
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --no-deps --no-build-isolation -e .
COPY backend /app/backend

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
