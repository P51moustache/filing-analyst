from fastapi import APIRouter, UploadFile, File, HTTPException, BackgroundTasks, Form
from fastapi.responses import FileResponse
from typing import Optional
from pydantic import BaseModel
import os
import uuid
import aiofiles
import httpx

from app.config import settings
from app.models.schemas import (
    UploadResponse,
    AnalysisStatusResponse,
    AnalysisStatus
)
from app.services.analysis_orchestrator import AnalysisOrchestrator
from app.services import edgar_client
from app.services.comparison import compare_results


class TickerRequest(BaseModel):
    ticker: str
    # Optionally target a specific filing (e.g. the prior year) instead of the latest.
    accession: Optional[str] = None

router = APIRouter(prefix="/api", tags=["analysis"])

# Initialize orchestrator
orchestrator = AnalysisOrchestrator(reports_dir=settings.reports_dir)

# Ensure directories exist
os.makedirs(settings.upload_dir, exist_ok=True)
os.makedirs(settings.reports_dir, exist_ok=True)


@router.post("/upload", response_model=UploadResponse)
async def upload_10k(file: UploadFile = File(...)) -> UploadResponse:
    """
    Upload a 10-K document for analysis
    Accepts PDF, HTML, or TXT files
    """
    # Validate file extension
    allowed_extensions = ['.pdf', '.html', '.htm', '.txt']
    file_ext = os.path.splitext(file.filename)[1].lower()

    if file_ext not in allowed_extensions:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid file type. Allowed: {', '.join(allowed_extensions)}"
        )

    # Check file size
    file.file.seek(0, 2)  # Seek to end
    file_size = file.file.tell()
    file.file.seek(0)  # Reset

    if file_size > settings.max_file_size:
        raise HTTPException(
            status_code=400,
            detail=f"File too large. Max size: {settings.max_file_size / 1024 / 1024}MB"
        )

    # Save under a generated name to avoid path traversal and filename collisions;
    # the original filename is kept only as a display label.
    safe_name = f"{uuid.uuid4().hex}{file_ext}"
    file_path = os.path.join(settings.upload_dir, safe_name)

    async with aiofiles.open(file_path, 'wb') as out_file:
        content = await file.read()
        await out_file.write(content)

    # Create analysis
    analysis_id = orchestrator.create_analysis(file_path, file.filename, file_size)

    return UploadResponse(
        analysis_id=analysis_id,
        filename=file.filename,
        file_size=file_size,
        status=AnalysisStatus.PENDING
    )


async def _resolve_target(req: TickerRequest):
    """Resolve the company and the target 10-K (specific accession, else latest)."""
    try:
        company = await edgar_client.get_company_filings(req.ticker, limit=5)
    except edgar_client.EdgarError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except httpx.HTTPError:
        raise HTTPException(
            status_code=502,
            detail="SEC EDGAR is unavailable right now. Please try again shortly.",
        )
    if req.accession:
        target = next((f for f in company.filings if f.accession == req.accession), None)
        if target is None:
            raise HTTPException(status_code=404, detail="Requested filing not found.")
    else:
        target = company.filings[0]
    return company, target


@router.post("/upload-ticker")
async def upload_ticker(req: TickerRequest) -> dict:
    """
    Fetch a company's 10-K from SEC EDGAR by ticker (latest, or a specific
    accession) and hand it to the analysis pipeline. If this exact filing has
    already been analyzed by anyone, return the cached result instantly — no
    model tokens spent.
    """
    company, target = await _resolve_target(req)
    display = f"{company.ticker} 10-K ({target.filing_date})"
    base = {
        "filename": display,
        "ticker": company.ticker,
        "company_name": company.company_name,
        "filing_date": target.filing_date,
    }

    # Cache hit: materialize a completed job from the cached result, no download.
    cached = orchestrator.get_cached_result(target.accession)
    if cached is not None:
        analysis_id = orchestrator.create_completed_from_cache("", display, 0, cached)
        return {**base, "analysis_id": analysis_id, "file_size": 0,
                "status": AnalysisStatus.COMPLETED, "cached": True}

    # Cache miss: download the primary document and queue a real analysis.
    try:
        content = await edgar_client.download_filing(company.cik, target)
    except httpx.HTTPError:
        raise HTTPException(status_code=502, detail="Couldn't download the filing from SEC EDGAR.")

    ext = ".txt" if target.primary_document.lower().endswith(".txt") else ".html"
    safe_name = f"{uuid.uuid4().hex}{ext}"
    file_path = os.path.join(settings.upload_dir, safe_name)
    async with aiofiles.open(file_path, "wb") as out_file:
        await out_file.write(content)

    analysis_id = orchestrator.create_analysis(
        file_path, display, len(content), target.accession,
        cik=company.cik, period_end=target.report_date or None, ticker=company.ticker,
        sic=company.sic,
    )
    return {**base, "analysis_id": analysis_id, "file_size": len(content),
            "status": AnalysisStatus.PENDING, "cached": False}


@router.post("/compare-yoy")
async def compare_yoy(req: TickerRequest) -> dict:
    """
    Year-over-year diff of a company's two most recent 10-Ks. The diff itself is
    free (computed from cached results). If a year hasn't been analyzed yet, we
    say so and return what to analyze — we never spend tokens implicitly.
    """
    try:
        company = await edgar_client.get_company_filings(req.ticker, limit=2)
    except edgar_client.EdgarError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except httpx.HTTPError:
        raise HTTPException(status_code=502, detail="SEC EDGAR is unavailable right now.")

    if len(company.filings) < 2:
        raise HTTPException(
            status_code=400,
            detail=f"{company.company_name} has only one 10-K on file — nothing to compare yet.",
        )

    current, prior = company.filings[0], company.filings[1]
    cur_cached = orchestrator.get_cached_result(current.accession)
    prior_cached = orchestrator.get_cached_result(prior.accession)

    needs = []
    for label, filing, cached in (("current", current, cur_cached), ("prior", prior, prior_cached)):
        if cached is None:
            needs.append({
                "label": label,
                "filing_date": filing.filing_date,
                "accession": filing.accession,
            })

    base = {"ticker": company.ticker, "company_name": company.company_name}
    if needs:
        return {**base, "status": "needs_analysis", "needs": needs}

    return {**base, "status": "ready", **compare_results(cur_cached, prior_cached)}


@router.post("/analyze")
async def start_analysis(
    background_tasks: BackgroundTasks,
    analysis_id: str = Form(...),
    custom_prompt: Optional[str] = Form(None)
) -> dict:
    """
    Start analysis of uploaded document
    """
    # Check if analysis exists
    status = orchestrator.get_status(analysis_id)
    if not status:
        raise HTTPException(status_code=404, detail="Analysis not found")

    # Check if already processing or completed
    if status["status"] in [AnalysisStatus.PROCESSING, AnalysisStatus.COMPLETED]:
        raise HTTPException(
            status_code=400,
            detail=f"Analysis already {status['status']}"
        )

    # Start analysis in background
    background_tasks.add_task(orchestrator.run_analysis, analysis_id, custom_prompt)

    return {
        "analysis_id": analysis_id,
        "message": "Analysis started",
        "status": "processing"
    }


@router.get("/status/{analysis_id}", response_model=AnalysisStatusResponse)
async def get_analysis_status(analysis_id: str) -> AnalysisStatusResponse:
    """
    Get status of an analysis
    """
    status = orchestrator.get_status(analysis_id)

    if not status:
        raise HTTPException(status_code=404, detail="Analysis not found")

    return AnalysisStatusResponse(
        analysis_id=analysis_id,
        status=status["status"],
        progress=status["progress"],
        message=status["message"],
        result=status.get("result"),
        error=status.get("error")
    )


@router.get("/report/{analysis_id}")
async def download_report(analysis_id: str):
    """
    Download Excel report for completed analysis
    """
    report_path = orchestrator.get_report_path(analysis_id)

    if not report_path or not os.path.exists(report_path):
        raise HTTPException(status_code=404, detail="Report not found")

    return FileResponse(
        report_path,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename=os.path.basename(report_path)
    )


@router.get("/health")
async def health_check():
    """Health check endpoint"""
    return {"status": "healthy", "message": "10-K Analysis API is running"}
