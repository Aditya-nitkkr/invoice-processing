# Stage 1: Build React + Vite frontend
FROM node:20-alpine AS frontend-builder
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# Stage 2: Python FastAPI + Tesseract + built frontend
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UPLOAD_DIR=/app/uploads \
    DATABASE_URL=sqlite+aiosqlite:////app/data/invoice_processing.db \
    API_HOST=0.0.0.0 \
    API_PORT=7860

WORKDIR /app

# Install Tesseract OCR and runtime dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cpu -r requirements.txt

COPY backend/ ./backend/
COPY document_processor/ ./document_processor/
COPY sample_data/ ./sample_data/
COPY --from=frontend-builder /app/frontend/dist ./frontend/dist

# Hugging Face Spaces runs containers as non-root user (UID 1000)
RUN mkdir -p /app/uploads /app/data && chmod -R 777 /app/uploads /app/data

EXPOSE 7860

CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "7860"]
