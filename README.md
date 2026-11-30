# Intelligent Invoice Processing & Decision System

An AI-powered Accounts Payable (AP) MVP that ingests vendor invoice PDFs (machine-readable and scanned), extracts structured data using **PyMuPDF / Tesseract OCR + a Local Open-Source Hugging Face GGUF Model (`Qwen/Qwen2.5-1.5B-Instruct-GGUF` via `llama-cpp-python` — no API key required)**, validates financial and business rules deterministically, matches against Purchase Orders, detects multi-level duplicates, and produces explainable, auditable decisions with Human-in-the-Loop (HITL) review.

---

## Architecture Overview

```
PDF Upload ─► Ingestion (SHA-256 + Classify)
                 │
                 ▼
          Extraction (PyMuPDF / Tesseract OCR ─► Local Hugging Face LLM)
                 │
                 ▼
          Validation (Structural + Business + Financial)
                 │
                 ▼
          Vendor Verification (GSTIN / Exact / Alias / Fuzzy)
                 │
                 ▼
          PO Matching (3-Phase Retrieval, Scoring, Balance Check)
                 │
                 ▼
          Duplicate Detection (Exact Hash / Business Key / Potential)
                 │
                 ▼
          Decision Engine (Deterministic Rules ─► APPROVE | REJECT | MANUAL_REVIEW)
```

### Core Engineering Principles
- **LLM only extracts, never decides**: The local Hugging Face model (`Qwen/Qwen2.5-0.5B-Instruct`, Apache 2.0, zero API key needed) populates a strict Pydantic `InvoiceExtraction` schema with `null` for missing values. All business decisions are made by a deterministic rule engine (`backend/services/decision_engine.py`).
- **Policy separated from code**: Tolerances, date windows, duplicate actions, and confidence thresholds are configured in `backend/rules/policy.yaml`.
- **Recoverable state machine**: Every stage persists its output to SQLite (`WorkflowTransition` + `AuditEvent`). Interrupted invoices are automatically resumed on server startup via `recover_unfinished_invoices()`.
- **Non-destructive HITL**: Human corrections in Manual Review are recorded in `manual_reviews` with reviewer ID, timestamp, original value, and corrected value, then re-validated from `VALIDATING`.

---

## Tech Stack

- **Backend**: Python 3.12, FastAPI, SQLAlchemy (Async + SQLite WAL), Pydantic v2
- **Document Processing**: PyMuPDF (`pymupdf`), `pdfplumber`, Tesseract OCR (`pytesseract`), Hugging Face `transformers` (`Qwen/Qwen2.5-1.5B-Instruct` / `Qwen/Qwen2.5-3B-Instruct`)
- **Frontend**: React 19, TypeScript, Tailwind CSS, Vite, React Query
- **Testing**: `pytest`, `pytest-asyncio`, `httpx`

---

## Project Structure

```
invoice-processing/
├── backend/
│   ├── api/                # FastAPI routers (invoices, review, dashboard, vendors)
│   ├── audit/              # Immutable AuditEvent logger
│   ├── models/             # SQLAlchemy ORM models
│   ├── repositories/       # Sample vendor & PO seeding
│   ├── rules/              # policy.yaml + policy_loader.py
│   ├── schemas/            # Pydantic schemas (extraction, validation, decision)
│   ├── services/           # Ingestion, extraction, validation, vendor, PO, dedup, decision
│   ├── utils/              # Hashing, text normalization, retry
│   ├── workflow/           # State definitions & pipeline orchestrator
│   ├── config.py           # Environment settings
│   ├── database.py         # Async SQLite engine & session
│   └── main.py             # FastAPI app & startup lifespan
├── document_processor/
│   ├── classification/     # Machine-readable vs scanned PDF classifier
│   ├── extraction/         # Local Hugging Face transformers structured extractor
│   ├── ingestion/          # PyMuPDF / pdfplumber text extraction
│   └── ocr/                # Tesseract OCR wrapper
├── frontend/               # React + Tailwind AP Dashboard
├── sample_data/
│   ├── generate_pdfs.py    # Script to generate 16 test scenario PDFs
│   └── invoices/           # Generated sample PDFs
├── tests/
│   ├── unit/               # Validation, normalization, state machine, decision tests
│   └── integration/        # API & end-to-end pipeline tests
├── .env.example
└── requirements.txt
```

---

## Setup Instructions

### 1. Local Open-Source Hugging Face GGUF Setup (No API Key Required)

No external LLM server or API key is needed. Install the prebuilt CPU wheel for `llama-cpp-python`:

```bash
pip install llama-cpp-python --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cpu --only-binary=:all:
```

On first extraction, `llama-cpp-python` automatically downloads `qwen2.5-1.5b-instruct-q4_k_m.gguf` (~1.1 GB) from Hugging Face (`Qwen/Qwen2.5-1.5B-Instruct-GGUF`) and caches it locally.

### 2. Environment Variables

Copy `.env.example` to `.env`:

```bash
cp .env.example .env
```

| Variable | Description | Default |
|---|---|---|
| `HF_MODEL_ID` | Hugging Face GGUF repo ID | `Qwen/Qwen2.5-1.5B-Instruct-GGUF` |
| `HF_GGUF_FILENAME` | Quantized `.gguf` filename inside the repo | `qwen2.5-1.5b-instruct-q4_k_m.gguf` |
| `HF_MAX_NEW_TOKENS` | Max generated tokens per extraction | `2048` |
| `DATABASE_URL` | Async SQLAlchemy database URL | `sqlite+aiosqlite:///./invoice_processing.db` |
| `UPLOAD_DIR` | Directory where uploaded PDFs are stored | `./uploads` |
| `MAX_FILE_SIZE_MB` | Max allowed upload size in MB | `25` |
| `TESSERACT_CMD` | Path to Tesseract executable (needed only for scanned PDFs) | `tesseract` |
| `CORS_ORIGINS` | Allowed frontend origins | `["http://localhost:5173","http://localhost:3000"]` |

*(Optional)* For scanned PDF OCR on Windows, install Tesseract from [UB-Mannheim Tesseract](https://github.com/UB-Mannheim/tesseract/wiki) and set `TESSERACT_CMD` if not on `PATH`.

### 2. Backend Setup

```bash
pip install -r requirements.txt
python -m sample_data.generate_pdfs
python -m uvicorn backend.main:app --reload --port 8000
```

On startup, the backend automatically initializes SQLite tables, seeds sample vendors (`V001`–`V006`) and Purchase Orders (`PO-2026-001`–`PO-2026-005`), and recovers any unfinished workflows.

### 3. Frontend Setup

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173` in your browser.

---

## Running Tests

```bash
python -m pytest tests/ -v
```

---

## Key API Endpoints

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/api/v1/invoices/upload` | Upload PDF invoice; returns `processing_id` |
| `GET` | `/api/v1/invoices` | List invoices with optional `state` and `vendor` filters |
| `GET` | `/api/v1/invoices/{id}` | Full invoice details, extraction, validation, PO match, decision & timeline |
| `GET` | `/api/v1/invoices/{id}/status` | Lightweight status polling |
| `GET` | `/api/v1/invoices/{id}/pdf` | Stream original uploaded PDF |
| `POST` | `/api/v1/invoices/{id}/review` | Submit human corrections (`RESUME`, `APPROVE_OVERRIDE`, or `REJECT`) |
| `GET` | `/api/v1/dashboard/stats` | Aggregate AP counts |
| `GET` | `/api/v1/vendors` | Search vendor registry |
| `GET` | `/api/v1/purchase-orders` | List purchase orders and remaining balances |
| `GET` | `/health` | Health check |

---

## Known Limitations (3-Day MVP Scope)
- **Single-user / no auth**: Reviewer identity is recorded as a submitted `reviewer_id` string rather than backed by an OAuth/JWT user directory.
- **SQLite concurrency**: Uses SQLite WAL mode for local development; production multi-worker deployments should swap `DATABASE_URL` to PostgreSQL (`asyncpg`).
- **Single-PO per invoice**: Invoices referencing multiple POs are flagged for manual review rather than auto-split.
