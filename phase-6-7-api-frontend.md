# Phase 6 — FastAPI Layer (Routes + Background Tasks)

> Goal: HTTP API works end-to-end. Upload 3 files → pipeline runs → poll for status → get report.
> Test: `pytest tests/test_phase6_api.py` + manual Swagger UI test with real files.
> Requires: Phases 1-5 complete.

---

## 6.1 API Dependencies — `app/api/dependencies.py`

```python
from fastapi import Depends
from sqlalchemy.orm import Session
from ..db.database import get_db
from ..db.repositories.upload import UploadRepository
from ..db.repositories.rules import AuditRulesRepository
from ..db.repositories.reports import ReportRepository


def get_upload_repo(db: Session = Depends(get_db)) -> UploadRepository:
    return UploadRepository(db)


def get_rules_repo(db: Session = Depends(get_db)) -> AuditRulesRepository:
    return AuditRulesRepository(db)


def get_report_repo(db: Session = Depends(get_db)) -> ReportRepository:
    return ReportRepository(db)
```

---

## 6.2 Upload Routes — `app/api/routes/upload.py`

```python
import uuid
from pathlib import Path
from fastapi import APIRouter, UploadFile, BackgroundTasks, HTTPException, Depends
import aiofiles

from ...config import settings
from ...api.dependencies import get_upload_repo
from ...db.repositories.upload import UploadRepository
from ...agents.graph import hr_pipeline
from ...agents.pipeline import build_initial_state
from ...schemas.upload import UploadSessionResponse, UploadStatusResponse

router = APIRouter(prefix="/api", tags=["Upload"])

# In-memory status tracking (suitable for single-user POC)
# Key: session_id → Value: status dict
_pipeline_status: dict[str, dict] = {}


@router.post("/upload", response_model=UploadSessionResponse)
async def upload_documents(
    files: list[UploadFile],
    company_id: int,
    background_tasks: BackgroundTasks,
    upload_repo: UploadRepository = Depends(get_upload_repo),
):
    """
    Accept exactly 3 HR document files for one audit session.
    Files are saved to disk, DB records created, pipeline starts async.
    Returns session_id immediately — client polls /upload/{session_id}/status.
    """
    if len(files) != 3:
        raise HTTPException(
            status_code=400,
            detail=f"Exactly 3 files required (salary sheet, PF challan, payment receipt). Got {len(files)}.",
        )

    session_id = str(uuid.uuid4())
    file_paths: list[str] = []
    upload_ids: list[int] = []

    for file in files:
        # Create session directory
        dest_dir = Path(settings.upload_dir) / session_id
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_path = dest_dir / file.filename

        # Save file to disk
        async with aiofiles.open(dest_path, "wb") as f:
            content = await file.read()
            await f.write(content)

        # Create DB record — doc_type filled in by classifier later
        upload = upload_repo.create({
            "company_id":        company_id,
            "session_id":        session_id,
            "original_filename": file.filename,
            "file_path":         str(dest_path),
            "doc_type":          "pending",
            "status":            "processing",
        })

        file_paths.append(str(dest_path))
        upload_ids.append(upload.id)

    # Set initial status
    _pipeline_status[session_id] = {
        "status":       "processing",
        "current_node": "fanout",
        "errors":       [],
    }

    # Start pipeline in background — returns immediately
    background_tasks.add_task(
        _run_pipeline_background,
        session_id, company_id, file_paths, upload_ids,
    )

    return {
        "session_id": session_id,
        "status":     "processing",
        "upload_ids": upload_ids,
    }


async def _run_pipeline_background(
    session_id: str,
    company_id: int,
    file_paths: list[str],
    upload_ids: list[int],
) -> None:
    """Background task: runs the full LangGraph pipeline."""
    initial_state = build_initial_state(session_id, company_id, file_paths, upload_ids)

    try:
        result = await hr_pipeline.ainvoke(initial_state)
        _pipeline_status[session_id] = {
            "status":       result.get("status", "complete"),
            "current_node": "done",
            "report_id":    result.get("report_id"),
            "errors":       result.get("errors", []),
        }
    except Exception as e:
        _pipeline_status[session_id] = {
            "status":       "failed",
            "current_node": "error",
            "error":        str(e),
            "errors":       [str(e)],
        }


@router.get("/upload/{session_id}/status", response_model=UploadStatusResponse)
def get_upload_status(session_id: str):
    """Poll this endpoint every 2 seconds to track pipeline progress."""
    status = _pipeline_status.get(session_id)
    if not status:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")
    return status
```

---

## 6.3 Rules Routes — `app/api/routes/rules.py`

```python
from fastapi import APIRouter, Depends, HTTPException
from ...api.dependencies import get_rules_repo
from ...db.repositories.rules import AuditRulesRepository
from ...schemas.rules import RuleResponse, RuleUpdateRequest

router = APIRouter(prefix="/api/rules", tags=["Rules"])


@router.get("/{company_id}", response_model=list[RuleResponse])
def get_rules_for_company(
    company_id: int,
    rules_repo: AuditRulesRepository = Depends(get_rules_repo),
):
    """Return all active audit rules for a company."""
    rules = rules_repo.get_active_for_company(company_id)
    return [
        RuleResponse(
            id=r.id, rule_key=r.rule_key, rule_name=r.rule_name,
            description=r.description, rule_config=r.rule_config, is_active=r.is_active,
        )
        for r in rules
    ]


@router.patch("/{rule_id}", response_model=RuleResponse)
def update_rule(
    rule_id: int,
    body: RuleUpdateRequest,
    rules_repo: AuditRulesRepository = Depends(get_rules_repo),
):
    """Update a rule — toggle active/inactive or edit name/config."""
    update_data = body.model_dump(exclude_none=True)
    if not update_data:
        raise HTTPException(status_code=400, detail="No update data provided")

    updated = rules_repo.update(rule_id, update_data)
    if not updated:
        raise HTTPException(status_code=404, detail=f"Rule {rule_id} not found")

    return RuleResponse(
        id=updated.id, rule_key=updated.rule_key, rule_name=updated.rule_name,
        description=updated.description, rule_config=updated.rule_config, is_active=updated.is_active,
    )
```

---

## 6.4 Reports Routes — `app/api/routes/reports.py`

```python
from fastapi import APIRouter, Depends, HTTPException
from ...api.dependencies import get_report_repo
from ...db.repositories.reports import ReportRepository

router = APIRouter(prefix="/api/report", tags=["Reports"])


@router.get("/{session_id}")
def get_report(
    session_id: str,
    report_repo: ReportRepository = Depends(get_report_repo),
):
    """Fetch the completed audit report for a session."""
    report = report_repo.get_by_session(session_id)
    if not report:
        raise HTTPException(
            status_code=404,
            detail="Report not found — pipeline may still be running",
        )

    return {
        "session_id":    session_id,
        "stats": {
            "total": report.total_employees,
            "pass":  report.pass_count,
            "fail":  report.fail_count,
            "warn":  report.warn_count,
        },
        "summary":      report.summary,
        "results":      report.full_results,
        "generated_at": report.generated_at.isoformat(),
    }
```

---

## 6.5 Updated `app/main.py`

```python
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from .db.database import engine
from .db.models import Base
from .api.routes import upload, rules, reports

app = FastAPI(
    title="HR Audit System",
    version="1.0.0",
    description="Multi-agent HR document auditing with LangGraph + Claude",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Create all tables on startup
Base.metadata.create_all(bind=engine)

# Register routes
app.include_router(upload.router)
app.include_router(rules.router)
app.include_router(reports.router)


@app.get("/health", tags=["Health"])
def health():
    return {"status": "ok", "version": "1.0.0"}
```

---

## 6.6 Phase 6 Tests — `tests/test_phase6_api.py`

```python
import pytest
from httpx import AsyncClient
from app.main import app


@pytest.mark.asyncio
async def test_health_endpoint():
    async with AsyncClient(app=app, base_url="http://test") as client:
        res = await client.get("/health")
        assert res.status_code == 200
        assert res.json()["status"] == "ok"


@pytest.mark.asyncio
async def test_upload_requires_three_files():
    async with AsyncClient(app=app, base_url="http://test") as client:
        # Send only 1 file — should get 400
        files = [("files", ("one.pdf", b"fake content", "application/pdf"))]
        res = await client.post("/api/upload?company_id=1", files=files)
        assert res.status_code == 400
        assert "3 files" in res.json()["detail"]


@pytest.mark.asyncio
async def test_upload_returns_session_id():
    async with AsyncClient(app=app, base_url="http://test") as client:
        files = [
            ("files", ("salary.xlsx", b"fake", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
            ("files", ("challan.pdf", b"fake", "application/pdf")),
            ("files", ("receipt.pdf", b"fake", "application/pdf")),
        ]
        res = await client.post("/api/upload?company_id=1", files=files)
        assert res.status_code == 200
        data = res.json()
        assert "session_id" in data
        assert len(data["session_id"]) == 36   # UUID format
        assert data["status"] == "processing"
        assert len(data["upload_ids"]) == 3


@pytest.mark.asyncio
async def test_status_endpoint_returns_processing():
    async with AsyncClient(app=app, base_url="http://test") as client:
        # Upload files first
        files = [
            ("files", ("s.xlsx", b"x", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
            ("files", ("p.pdf",  b"x", "application/pdf")),
            ("files", ("r.pdf",  b"x", "application/pdf")),
        ]
        upload_res = await client.post("/api/upload?company_id=1", files=files)
        session_id = upload_res.json()["session_id"]

        # Check status
        status_res = await client.get(f"/api/upload/{session_id}/status")
        assert status_res.status_code == 200
        assert status_res.json()["status"] in ("processing", "complete", "failed")


@pytest.mark.asyncio
async def test_status_404_for_unknown_session():
    async with AsyncClient(app=app, base_url="http://test") as client:
        res = await client.get("/api/upload/nonexistent-session/status")
        assert res.status_code == 404


@pytest.mark.asyncio
async def test_get_rules_for_company():
    async with AsyncClient(app=app, base_url="http://test") as client:
        res = await client.get("/api/rules/1")
        assert res.status_code == 200
        rules = res.json()
        assert isinstance(rules, list)
        # Seeded rules should be present if seed.py was run
        if rules:
            assert "rule_key" in rules[0]
            assert "is_active" in rules[0]


@pytest.mark.asyncio
async def test_report_404_before_pipeline():
    async with AsyncClient(app=app, base_url="http://test") as client:
        res = await client.get("/api/report/fake-session-12345")
        assert res.status_code == 404
```

---

## 6.7 Manual API Test with Real Files

```bash
# Start server
uvicorn app.main:app --reload --port 8000

# Upload 3 real files
curl -X POST "http://localhost:8000/api/upload?company_id=1" \
  -F "files=@sample_data/salary_sheet_sample.xlsx" \
  -F "files=@sample_data/pf_challan_sample.pdf" \
  -F "files=@sample_data/payment_receipt_sample.pdf"

# Response: {"session_id": "abc-123", "status": "processing", "upload_ids": [1, 2, 3]}

# Poll status
curl http://localhost:8000/api/upload/abc-123/status

# When status = complete:
curl http://localhost:8000/api/report/abc-123 | python -m json.tool
```

---

## ✅ Phase 6 Complete When

- `POST /api/upload` with 3 files returns `session_id` immediately
- `GET /api/upload/{session_id}/status` shows `processing` then `complete`
- `GET /api/report/{session_id}` returns report with stats + summary + results
- `GET /api/rules/1` returns seeded rules
- All 6 API tests pass

---
---

# Phase 7 — Next.js Frontend

> Goal: Upload page → progress → report page working end-to-end.
> Test: Manual browser test with real files. Verify all 3 stages render correctly.
> Requires: Phase 6 API running on port 8000.

---

## 7.1 TypeScript Types — `frontend/lib/types.ts`

```typescript
export type UploadSession = {
  session_id: string;
  status: string;
  upload_ids: number[];
};

export type PipelineStatus = {
  status: "processing" | "complete" | "failed";
  current_node: string;
  report_id?: number;
  errors?: string[];
};

export type AuditResult = {
  emp_id:    string;
  emp_name:  string;
  rule_key:  string;
  rule_name: string;
  status:    "PASS" | "FAIL" | "WARN";
  message:   string;
};

export type ReportStats = {
  total: number;
  pass:  number;
  fail:  number;
  warn:  number;
};

export type AuditReport = {
  session_id:   string;
  stats:        ReportStats;
  summary:      string;
  results:      AuditResult[];
  generated_at: string;
};

export type AuditRule = {
  id:          number;
  rule_key:    string;
  rule_name:   string;
  description: string;
  rule_config: Record<string, unknown>;
  is_active:   boolean;
};
```

---

## 7.2 API Client — `frontend/lib/api.ts`

```typescript
import type { UploadSession, PipelineStatus, AuditReport, AuditRule } from "./types";

const BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

async function fetchJSON<T>(url: string, options?: RequestInit): Promise<T> {
  const res = await fetch(url, options);
  if (!res.ok) {
    const text = await res.text();
    throw new Error(`${res.status}: ${text}`);
  }
  return res.json();
}

export const api = {
  async uploadDocuments(files: File[], companyId: number): Promise<UploadSession> {
    const form = new FormData();
    files.forEach(f => form.append("files", f));
    return fetchJSON<UploadSession>(
      `${BASE}/api/upload?company_id=${companyId}`,
      { method: "POST", body: form },
    );
  },

  async getStatus(sessionId: string): Promise<PipelineStatus> {
    return fetchJSON<PipelineStatus>(`${BASE}/api/upload/${sessionId}/status`);
  },

  async getReport(sessionId: string): Promise<AuditReport> {
    return fetchJSON<AuditReport>(`${BASE}/api/report/${sessionId}`);
  },

  async getRules(companyId: number): Promise<AuditRule[]> {
    return fetchJSON<AuditRule[]>(`${BASE}/api/rules/${companyId}`);
  },

  async updateRule(ruleId: number, data: Partial<AuditRule>): Promise<AuditRule> {
    return fetchJSON<AuditRule>(`${BASE}/api/rules/${ruleId}`, {
      method:  "PATCH",
      headers: { "Content-Type": "application/json" },
      body:    JSON.stringify(data),
    });
  },
};
```

---

## 7.3 Upload Page — `frontend/app/upload/page.tsx`

```tsx
"use client";
import { useState, useCallback } from "react";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";

const COMPANY_ID = 1;

const NODE_LABELS: Record<string, string> = {
  fanout:           "Dispatching 3 document agents...",
  process_document: "Processing documents in parallel...",
  join:             "Merging all document data...",
  load_rules:       "Loading audit rules...",
  audit:            "Running compliance checks per employee...",
  aggregate:        "Tallying results...",
  write_report:     "Writing executive summary...",
  done:             "Audit complete!",
};

const REQUIRED_DOCS = ["Salary sheet", "PF challan", "Payment receipt"];

export default function UploadPage() {
  const router = useRouter();
  const [files, setFiles]       = useState<File[]>([]);
  const [status, setStatus]     = useState<"idle" | "uploading" | "processing" | "done" | "failed">("idle");
  const [currentNode, setNode]  = useState("");
  const [errors, setErrors]     = useState<string[]>([]);

  const onDrop = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    setFiles(Array.from(e.dataTransfer.files).slice(0, 3));
  }, []);

  const handleUpload = async () => {
    if (files.length !== 3) return;
    setStatus("uploading");
    setErrors([]);

    try {
      const { session_id } = await api.uploadDocuments(files, COMPANY_ID);
      setStatus("processing");

      const poll = setInterval(async () => {
        try {
          const s = await api.getStatus(session_id);
          setNode(s.current_node);

          if (s.status === "complete") {
            clearInterval(poll);
            setStatus("done");
            router.push(`/reports/${session_id}`);
          } else if (s.status === "failed") {
            clearInterval(poll);
            setStatus("failed");
            setErrors(s.errors ?? ["Pipeline failed — check server logs"]);
          }
        } catch (_) {
          // Poll can fail transiently — keep polling
        }
      }, 2000);

    } catch (err: unknown) {
      setStatus("failed");
      setErrors([err instanceof Error ? err.message : "Upload failed"]);
    }
  };

  const progressPct = (() => {
    const nodes = Object.keys(NODE_LABELS);
    const idx = nodes.indexOf(currentNode);
    return idx >= 0 ? Math.round(((idx + 1) / nodes.length) * 100) : 10;
  })();

  return (
    <main style={{ maxWidth: 640, margin: "60px auto", padding: "0 24px", fontFamily: "system-ui, sans-serif" }}>
      <h1 style={{ fontSize: 26, fontWeight: 600, marginBottom: 6 }}>HR Audit System</h1>
      <p style={{ color: "#64748b", marginBottom: 36 }}>Upload 3 documents for the same month to run an audit</p>

      {/* Required doc labels */}
      <div style={{ display: "flex", gap: 8, marginBottom: 16 }}>
        {REQUIRED_DOCS.map((label, i) => (
          <span key={label} style={{
            padding: "4px 14px", borderRadius: 20, fontSize: 13,
            background: files[i] ? "#f0fdf4" : "#f1f5f9",
            color: files[i] ? "#16a34a" : "#475569",
            border: `1px solid ${files[i] ? "#bbf7d0" : "#e2e8f0"}`,
          }}>
            {files[i] ? `✓ ${label}` : label}
          </span>
        ))}
      </div>

      {/* Drop zone */}
      <div
        onDrop={onDrop}
        onDragOver={e => e.preventDefault()}
        onClick={() => document.getElementById("file-input")?.click()}
        style={{
          border: "2px dashed #cbd5e1", borderRadius: 12, padding: "40px 24px",
          textAlign: "center", cursor: "pointer", marginBottom: 24,
          background: files.length === 3 ? "#f0fdf4" : "transparent",
          transition: "background 0.2s",
        }}
      >
        <input
          id="file-input" type="file" multiple
          accept=".pdf,.xlsx,.xls,.csv,.docx,.png,.jpg,.jpeg"
          style={{ display: "none" }}
          onChange={e => setFiles(Array.from(e.target.files ?? []).slice(0, 3))}
        />
        {files.length === 0 ? (
          <p style={{ color: "#94a3b8", margin: 0 }}>Drop 3 files here or click to select</p>
        ) : (
          files.map((f, i) => (
            <p key={i} style={{ margin: "4px 0", color: "#334155", fontSize: 14 }}>
              {f.name} <span style={{ color: "#94a3b8" }}>({(f.size / 1024).toFixed(1)} KB)</span>
            </p>
          ))
        )}
      </div>

      {/* Upload button */}
      <button
        onClick={handleUpload}
        disabled={files.length !== 3 || status === "uploading" || status === "processing"}
        style={{
          width: "100%", padding: "13px 0", borderRadius: 8, border: "none", fontSize: 16,
          fontWeight: 500, cursor: files.length === 3 ? "pointer" : "not-allowed",
          background: files.length === 3 ? "#6366f1" : "#e2e8f0",
          color: files.length === 3 ? "#fff" : "#94a3b8",
          transition: "background 0.2s",
        }}
      >
        {status === "uploading"   ? "Uploading..."   :
         status === "processing"  ? "Processing..."  : "Run Audit"}
      </button>

      {/* Progress bar */}
      {status === "processing" && (
        <div style={{ marginTop: 28 }}>
          <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 8 }}>
            <span style={{ fontSize: 14, color: "#475569" }}>
              {NODE_LABELS[currentNode] ?? "Processing..."}
            </span>
            <span style={{ fontSize: 14, color: "#94a3b8" }}>{progressPct}%</span>
          </div>
          <div style={{ height: 6, background: "#e2e8f0", borderRadius: 3 }}>
            <div style={{
              height: "100%", borderRadius: 3, background: "#6366f1",
              width: `${progressPct}%`, transition: "width 0.5s ease",
            }} />
          </div>
        </div>
      )}

      {/* Errors */}
      {errors.map((e, i) => (
        <p key={i} style={{ color: "#ef4444", marginTop: 16, fontSize: 14 }}>{e}</p>
      ))}
    </main>
  );
}
```

---

## 7.4 Report Page — `frontend/app/reports/[sessionId]/page.tsx`

```tsx
"use client";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { AuditReport, AuditResult } from "@/lib/types";

const STATUS_STYLE: Record<string, { bg: string; text: string; border: string }> = {
  PASS: { bg: "#f0fdf4", text: "#16a34a", border: "#bbf7d0" },
  FAIL: { bg: "#fef2f2", text: "#dc2626", border: "#fecaca" },
  WARN: { bg: "#fffbeb", text: "#d97706", border: "#fde68a" },
};

export default function ReportPage({ params }: { params: { sessionId: string } }) {
  const [report, setReport]   = useState<AuditReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [filter, setFilter]   = useState<"ALL" | "FAIL" | "WARN" | "PASS">("ALL");

  useEffect(() => {
    api.getReport(params.sessionId)
      .then(setReport)
      .catch(() => setReport(null))
      .finally(() => setLoading(false));
  }, [params.sessionId]);

  if (loading) return (
    <div style={{ padding: 60, textAlign: "center", color: "#64748b", fontFamily: "system-ui" }}>
      Loading report...
    </div>
  );

  if (!report) return (
    <div style={{ padding: 60, textAlign: "center", color: "#ef4444", fontFamily: "system-ui" }}>
      Report not found or still processing.
      <br /><a href="/upload" style={{ color: "#6366f1" }}>Start a new audit</a>
    </div>
  );

  const { stats, summary, results } = report;

  const filteredResults = filter === "ALL"
    ? results
    : results.filter((r: AuditResult) => r.status === filter);

  return (
    <main style={{ maxWidth: 960, margin: "40px auto", padding: "0 24px", fontFamily: "system-ui, sans-serif" }}>

      {/* Header */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 28 }}>
        <div>
          <h1 style={{ fontSize: 24, fontWeight: 600, margin: 0 }}>Audit Report</h1>
          <p style={{ color: "#64748b", margin: "4px 0 0", fontSize: 14 }}>
            Generated {new Date(report.generated_at).toLocaleString()}
          </p>
        </div>
        <a href="/upload" style={{
          padding: "8px 20px", borderRadius: 8, background: "#f1f5f9",
          color: "#475569", textDecoration: "none", fontSize: 14,
        }}>New audit</a>
      </div>

      {/* Stats row */}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 16, marginBottom: 32 }}>
        {[
          { label: "Employees",  value: stats.total, color: "#6366f1" },
          { label: "Passed",     value: stats.pass,  color: "#16a34a" },
          { label: "Failed",     value: stats.fail,  color: "#dc2626" },
          { label: "Warnings",   value: stats.warn,  color: "#d97706" },
        ].map(s => (
          <div key={s.label} style={{
            padding: "20px 16px", borderRadius: 12, background: "#f8fafc",
            textAlign: "center", border: "1px solid #f1f5f9",
          }}>
            <p style={{ margin: 0, fontSize: 32, fontWeight: 700, color: s.color }}>{s.value}</p>
            <p style={{ margin: "4px 0 0", fontSize: 13, color: "#64748b" }}>{s.label}</p>
          </div>
        ))}
      </div>

      {/* Summary */}
      <div style={{ padding: "24px", background: "#f8fafc", borderRadius: 12, marginBottom: 32, border: "1px solid #f1f5f9" }}>
        <h2 style={{ fontSize: 16, fontWeight: 600, marginTop: 0, marginBottom: 12 }}>Executive Summary</h2>
        <p style={{ margin: 0, lineHeight: 1.8, color: "#374151", fontSize: 15 }}>{summary}</p>
      </div>

      {/* Filter tabs */}
      <div style={{ display: "flex", gap: 8, marginBottom: 16 }}>
        {(["ALL", "FAIL", "WARN", "PASS"] as const).map(f => (
          <button key={f} onClick={() => setFilter(f)} style={{
            padding: "6px 18px", borderRadius: 20, border: "1px solid",
            cursor: "pointer", fontSize: 13, fontWeight: filter === f ? 500 : 400,
            background: filter === f ? (STATUS_STYLE[f]?.bg ?? "#f1f5f9") : "transparent",
            color: filter === f ? (STATUS_STYLE[f]?.text ?? "#475569") : "#64748b",
            borderColor: filter === f ? (STATUS_STYLE[f]?.border ?? "#e2e8f0") : "#e2e8f0",
          }}>
            {f} {f !== "ALL" && `(${results.filter((r: AuditResult) => r.status === f).length})`}
          </button>
        ))}
      </div>

      {/* Results table */}
      <div style={{ borderRadius: 12, overflow: "hidden", border: "1px solid #f1f5f9" }}>
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 14 }}>
          <thead>
            <tr style={{ background: "#f8fafc" }}>
              {["Employee", "Rule", "Status", "Finding"].map(h => (
                <th key={h} style={{
                  padding: "12px 16px", textAlign: "left", fontWeight: 500,
                  color: "#475569", borderBottom: "1px solid #f1f5f9",
                }}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {filteredResults.length === 0 ? (
              <tr>
                <td colSpan={4} style={{ padding: "32px 16px", textAlign: "center", color: "#94a3b8" }}>
                  No results for this filter
                </td>
              </tr>
            ) : filteredResults.map((r: AuditResult, i: number) => {
              const s = STATUS_STYLE[r.status] ?? STATUS_STYLE.WARN;
              return (
                <tr key={i} style={{ borderBottom: "1px solid #f8fafc" }}>
                  <td style={{ padding: "12px 16px" }}>
                    <div style={{ fontWeight: 500, color: "#1e293b" }}>{r.emp_name}</div>
                    <div style={{ fontSize: 12, color: "#94a3b8" }}>{r.emp_id}</div>
                  </td>
                  <td style={{ padding: "12px 16px", color: "#475569" }}>
                    {r.rule_name || r.rule_key}
                  </td>
                  <td style={{ padding: "12px 16px" }}>
                    <span style={{
                      padding: "3px 12px", borderRadius: 20, fontSize: 12, fontWeight: 500,
                      background: s.bg, color: s.text, border: `1px solid ${s.border}`,
                    }}>{r.status}</span>
                  </td>
                  <td style={{ padding: "12px 16px", color: "#64748b", fontSize: 13 }}>
                    {r.message || "—"}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </main>
  );
}
```

---

## 7.5 Rules Page — `frontend/app/rules/page.tsx`

```tsx
"use client";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { AuditRule } from "@/lib/types";

const COMPANY_ID = 1;

export default function RulesPage() {
  const [rules, setRules]     = useState<AuditRule[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    api.getRules(COMPANY_ID).then(setRules).finally(() => setLoading(false));
  }, []);

  const toggleRule = async (rule: AuditRule) => {
    const updated = await api.updateRule(rule.id, { is_active: !rule.is_active });
    setRules(prev => prev.map(r => r.id === rule.id ? { ...r, ...updated } : r));
  };

  if (loading) return <p style={{ padding: 40 }}>Loading rules...</p>;

  return (
    <main style={{ maxWidth: 800, margin: "40px auto", padding: "0 24px", fontFamily: "system-ui" }}>
      <h1 style={{ fontSize: 24, fontWeight: 600, marginBottom: 8 }}>Audit Rules</h1>
      <p style={{ color: "#64748b", marginBottom: 28 }}>
        Toggle rules on/off for this company. Changes apply to the next audit run.
      </p>

      <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
        {rules.map(rule => (
          <div key={rule.id} style={{
            padding: "20px 24px", borderRadius: 12,
            background: rule.is_active ? "#fff" : "#f8fafc",
            border: `1px solid ${rule.is_active ? "#e2e8f0" : "#f1f5f9"}`,
            display: "flex", alignItems: "flex-start", gap: 20,
            opacity: rule.is_active ? 1 : 0.6,
          }}>
            {/* Toggle */}
            <label style={{ cursor: "pointer", marginTop: 3, flexShrink: 0 }}>
              <input
                type="checkbox"
                checked={rule.is_active}
                onChange={() => toggleRule(rule)}
                style={{ display: "none" }}
              />
              <div style={{
                width: 40, height: 22, borderRadius: 11, transition: "background 0.2s",
                background: rule.is_active ? "#6366f1" : "#cbd5e1",
                position: "relative",
              }}>
                <div style={{
                  position: "absolute", top: 3,
                  left: rule.is_active ? 21 : 3,
                  width: 16, height: 16, borderRadius: 8,
                  background: "#fff", transition: "left 0.2s",
                }} />
              </div>
            </label>

            {/* Rule info */}
            <div style={{ flex: 1 }}>
              <div style={{ fontWeight: 500, color: "#1e293b", marginBottom: 4 }}>
                {rule.rule_name}
              </div>
              <div style={{ fontSize: 13, color: "#64748b" }}>{rule.description}</div>
              <code style={{ fontSize: 11, color: "#94a3b8", display: "block", marginTop: 8 }}>
                {rule.rule_key}
              </code>
            </div>
          </div>
        ))}
      </div>
    </main>
  );
}
```

---

## 7.6 Root Layout — `frontend/app/layout.tsx`

```tsx
import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "HR Audit System",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body style={{ margin: 0, background: "#f8fafc", minHeight: "100vh" }}>
        <nav style={{
          background: "#fff", borderBottom: "1px solid #f1f5f9",
          padding: "0 24px", height: 56, display: "flex",
          alignItems: "center", gap: 32,
        }}>
          <span style={{ fontWeight: 600, color: "#1e293b", fontSize: 15 }}>HR Audit</span>
          {[
            { href: "/upload", label: "Upload" },
            { href: "/rules",  label: "Rules" },
          ].map(link => (
            <a key={link.href} href={link.href} style={{
              color: "#64748b", textDecoration: "none", fontSize: 14,
            }}>{link.label}</a>
          ))}
        </nav>
        {children}
      </body>
    </html>
  );
}
```

---

## 7.7 Manual Browser Test Checklist

```
1. Open http://localhost:3000/rules
   ✓ All 5 seeded rules visible
   ✓ Toggle switch turns rule on/off

2. Open http://localhost:3000/upload
   ✓ Drop zone accepts drag-and-drop
   ✓ File input works
   ✓ File names show after selection
   ✓ "Run Audit" button disabled until 3 files selected

3. Upload 3 real files
   ✓ Status label changes as pipeline progresses
   ✓ Progress bar fills over time
   ✓ Auto-redirects to report page when done

4. Report page http://localhost:3000/reports/{session_id}
   ✓ Stats cards show correct numbers
   ✓ Executive summary paragraph visible
   ✓ Filter tabs work (ALL / FAIL / WARN / PASS)
   ✓ Table shows emp_id, emp_name, rule, status badge, message
```

---

## ✅ Phase 7 Complete When

- All 3 pages render without errors
- Upload flow completes and redirects to report
- Report page shows correct data from Phase 6 API
- Filter tabs work correctly
- Rules toggle saves to DB

**→ Move to Phase 8 (E2E Integration Test)**
