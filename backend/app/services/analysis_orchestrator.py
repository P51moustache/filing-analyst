from typing import Dict, Optional
import asyncio

from app.config import settings
from app.services.document_parser import DocumentParser
from app.services.ai_analyzer import AIAnalyzer
from app.services.job_store import JobStore
from app.services.xbrl_client import XBRLClient
from app.services import quotes_client
from app.services.edgar_client import sector_from_sic
from app.models.schemas import AnalysisStatus, AnalysisResult


class AnalysisOrchestrator:
    """Orchestrates the entire 10-K analysis workflow"""

    def __init__(self, reports_dir: str = "./reports"):
        self.parser = DocumentParser()
        self.analyzer = AIAnalyzer()
        self.xbrl = XBRLClient()
        # Durable, bounded job store (survives restarts; old jobs + files are pruned).
        self.store = JobStore(settings.db_path)
        self.store.prune_expired(settings.retention_hours)

    def create_analysis(
        self,
        file_path: str,
        filename: str,
        file_size: int,
        filing_key: Optional[str] = None,
        cik: Optional[int] = None,
        period_end: Optional[str] = None,
        ticker: Optional[str] = None,
        sic: Optional[int] = None,
    ) -> str:
        """
        Create a new analysis job
        Returns analysis_id
        """
        return self.store.create(file_path, filename, file_size, filing_key, cik, period_end, ticker, sic)

    def get_cached_result(self, filing_key: str) -> Optional[Dict]:
        """Return a cached analysis result for a filing key, or None."""
        return self.store.get_cached(filing_key)

    def create_completed_from_cache(
        self, file_path: str, filename: str, file_size: int, cached_result: Dict
    ) -> str:
        """Create a job already marked COMPLETED with a cached result (no model call)."""
        analysis_id = self.store.create(file_path, filename, file_size)
        result = dict(cached_result)
        result["analysis_id"] = analysis_id
        self.store.update(
            analysis_id, AnalysisStatus.COMPLETED, 100, "Loaded from cache", result
        )
        return analysis_id

    async def run_analysis(self, analysis_id: str, custom_prompt: Optional[str] = None):
        """
        Run the complete analysis workflow asynchronously
        """
        try:
            job = self.store.get(analysis_id)
            if job is None:
                return

            # Update status
            self._update_status(analysis_id, AnalysisStatus.PROCESSING, 10, "Parsing document...")

            # Parse document
            file_path = job["file_path"]
            sections = await asyncio.to_thread(self.parser.parse, file_path)
            metadata = await asyncio.to_thread(self.parser.extract_metadata, sections)

            # Pull exact financials from SEC XBRL when we know the company (ticker
            # filings). These override the model's number extraction; the model is
            # left to the qualitative analysis. Uploaded files have no CIK -> AI only.
            xbrl_financials = None
            if job.get("cik"):
                self._update_status(analysis_id, AnalysisStatus.PROCESSING, 25, "Fetching financials from SEC XBRL...")
                xbrl_financials = await self.xbrl.fetch_financials(job["cik"], job.get("period_end") or None)
                # Add a current price (best-effort) so valuation can be computed.
                if xbrl_financials and job.get("ticker"):
                    price = await quotes_client.get_price(job["ticker"])
                    if price is not None:
                        xbrl_financials["price"] = price

            self._update_status(analysis_id, AnalysisStatus.PROCESSING, 35, "Running AI analysis...")

            # AI Analysis (qualitative + any numbers XBRL didn't supply)
            analysis_result = await asyncio.to_thread(
                self.analyzer.analyze_10k,
                sections,
                metadata,
                custom_prompt,
                xbrl_financials,
            )

            # Sector deterministically from the SEC SIC code (overrides the model's guess).
            mapped_sector = sector_from_sic(job.get("sic"))
            if mapped_sector:
                analysis_result["sector"] = mapped_sector

            self._update_status(analysis_id, AnalysisStatus.PROCESSING, 80, "Calculating trade score...")

            # Calculate trade score
            trade_score = self.analyzer.calculate_trade_score(analysis_result)
            analysis_result['trade_score'] = trade_score

            # Build final result
            result = AnalysisResult(
                analysis_id=analysis_id,
                ticker=analysis_result.get('ticker') or 'Unknown',
                company_name=analysis_result.get('company_name') or 'Unknown',
                fiscal_year=analysis_result.get('fiscal_year'),
                sector=analysis_result.get('sector') or 'Other',
                financial_metrics=analysis_result.get('financial_metrics', {}),
                sector_metrics=analysis_result.get('sector_metrics', {}),
                risk_indicators=analysis_result.get('risk_indicators', {}),
                catalyst_info={
                    "catalysts": analysis_result.get('catalysts', []),
                    "catalyst_calendar": {}
                },
                trade_score=trade_score,
                segments=analysis_result.get('segments'),
                geographic_concentration=analysis_result.get('geographic_concentration'),
                top_customers=analysis_result.get('top_customers'),
                ai_insights=analysis_result.get('ai_insights', ''),
                key_takeaways=analysis_result.get('key_takeaways', []),
            )

            result_dict = result.model_dump()
            self._update_status(
                analysis_id,
                AnalysisStatus.COMPLETED,
                100,
                "Analysis complete",
                result_dict
            )

            # Cache the result under the filing key so this filing is never
            # re-analyzed (by this or any other user).
            filing_key = job.get("filing_key")
            if filing_key:
                self.store.put_cached(filing_key, result_dict)

        except Exception as e:
            self._update_status(
                analysis_id,
                AnalysisStatus.FAILED,
                0,
                "Analysis failed",
                error=str(e)
            )
            raise

    def _update_status(
        self,
        analysis_id: str,
        status: AnalysisStatus,
        progress: int,
        message: str,
        result: Optional[Dict] = None,
        error: Optional[str] = None
    ):
        """Update analysis status"""
        self.store.update(analysis_id, status, progress, message, result, error)

    def get_status(self, analysis_id: str) -> Optional[Dict]:
        """Get analysis status"""
        return self.store.get(analysis_id)
