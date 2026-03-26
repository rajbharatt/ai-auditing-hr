from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from .db.database import engine
from .db.models import Base
from .api.routes import upload, rules, reports, audit
from .config import settings

app = FastAPI(
    title="HR Audit System",
    version="1.0.0",
    description="Multi-agent HR document auditing with LangGraph + Claude",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_url],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Create all tables on startup
Base.metadata.create_all(bind=engine)

# Register routes
app.include_router(upload.router)
app.include_router(rules.router)
app.include_router(reports.router)
app.include_router(audit.router)


@app.get("/health", tags=["Health"])
def health():
    return {"status": "ok", "version": "1.0.0"}
