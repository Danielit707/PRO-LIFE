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
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/requirements-ml.txt /app/backend/requirements-ml.txt
RUN if [ "$INSTALL_ML_DEPS" = "true" ]; then pip install --no-cache-dir -r requirements-ml.txt; fi

COPY backend /app/backend
RUN pip install --no-cache-dir --no-deps -e .

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
