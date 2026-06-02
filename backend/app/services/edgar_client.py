"""
SEC EDGAR client: resolve a ticker to its recent 10-K filings and download them.

The SEC requires a descriptive User-Agent on every request and asks clients to
stay under ~10 requests/second. We make at most a few lightweight requests per
fetch, comfortably within limits.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import List, Optional

import httpx

# SEC asks for a User-Agent identifying the app and a contact. Override in
# production with your real contact address.
USER_AGENT = "FilingAnalyst/1.0 (contact: research@filinganalyst.app)"

_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
_SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
_ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{accession}/{doc}"

_ticker_map: Optional[dict] = None
_ticker_lock = asyncio.Lock()


class EdgarError(Exception):
    """Raised when a ticker can't be resolved or has no 10-K on file."""


@dataclass
class Filing:
    accession: str       # e.g. "0000320193-25-000123"
    primary_document: str
    filing_date: str     # "YYYY-MM-DD"
    report_date: str = "" # fiscal period end ("YYYY-MM-DD"), for XBRL period matching

    @property
    def accession_nodashes(self) -> str:
        return self.accession.replace("-", "")


@dataclass
class CompanyFilings:
    ticker: str
    cik: int
    company_name: str
    filings: List[Filing]  # most recent first
    sic: Optional[int] = None


def sector_from_sic(sic: Optional[int]) -> Optional[str]:
    """Map an SEC SIC code to one of our sector labels (deterministic, no AI)."""
    if sic is None:
        return None
    s = int(sic)
    # Software (7372) and internet/computer services map to the broad Technology
    # bucket; SIC can't distinguish a pure-SaaS model, so SaaS stays AI-only.
    if 7370 <= s <= 7379 or s in (3571, 3572, 3576, 3577):
        return "Technology"
    if s in (3559, 3661, 3663, 3669, 3674) or 3670 <= s <= 3679:
        return "Semiconductors & Hardware"
    if 4800 <= s <= 4899 or 2700 <= s <= 2799 or 7800 <= s <= 7999:
        return "Communications & Media"
    if 3700 <= s <= 3799 or 3400 <= s <= 3569 or 1500 <= s <= 1799:
        return "Defense & Industrials"
    if s in (2833, 2834, 2835, 2836) or 8000 <= s <= 8099 or s in (3826, 3841, 3845):
        return "Biotech & MedTech"
    if 6000 <= s <= 6299 or 6300 <= s <= 6411:
        return "Banks & Fintech"
    if s == 6798:
        return "REITs"
    if s in (1311, 2911) or 1000 <= s <= 1499 or 4900 <= s <= 4991:
        return "Energy"
    if 5200 <= s <= 5999:
        return "Retail & CPG"
    if 2000 <= s <= 2199 or 2080 <= s <= 2090 or 3000 <= s <= 3199:
        return "Consumer Goods"
    return None


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip, deflate"},
        timeout=30.0,
        follow_redirects=True,
    )


async def _load_ticker_map(client: httpx.AsyncClient) -> dict:
    global _ticker_map
    async with _ticker_lock:
        if _ticker_map is None:
            resp = await client.get(_TICKERS_URL)
            resp.raise_for_status()
            raw = resp.json()
            _ticker_map = {
                row["ticker"].upper(): {"cik": int(row["cik_str"]), "title": row["title"]}
                for row in raw.values()
            }
    return _ticker_map


async def get_company_filings(ticker: str, limit: int = 1) -> CompanyFilings:
    """Resolve a ticker and return up to `limit` most-recent 10-K filings (no download)."""
    ticker = ticker.strip().upper()
    if not ticker:
        raise EdgarError("Enter a ticker symbol.")

    async with _client() as client:
        ticker_map = await _load_ticker_map(client)
        entry = ticker_map.get(ticker)
        if not entry:
            raise EdgarError(
                f"Couldn't find '{ticker}' on SEC EDGAR. Check the symbol, or upload the filing directly."
            )

        cik = entry["cik"]
        subs = await client.get(_SUBMISSIONS_URL.format(cik=cik))
        subs.raise_for_status()
        subs_data = subs.json()
        recent = subs_data.get("filings", {}).get("recent", {})
        forms = recent.get("form", [])
        accessions = recent.get("accessionNumber", [])
        documents = recent.get("primaryDocument", [])
        dates = recent.get("filingDate", [])
        report_dates = recent.get("reportDate", [])

        filings = [
            Filing(
                accession=accessions[i],
                primary_document=documents[i],
                filing_date=dates[i],
                report_date=report_dates[i] if i < len(report_dates) else "",
            )
            for i, f in enumerate(forms)
            if f == "10-K"
        ][:limit]

        if not filings:
            raise EdgarError(
                f"{entry['title']} ({ticker}) has no 10-K on file (foreign filers file a 20-F). "
                "Try another ticker or upload the filing directly."
            )

        try:
            sic = int(subs_data.get("sic")) if subs_data.get("sic") else None
        except (TypeError, ValueError):
            sic = None
        return CompanyFilings(ticker=ticker, cik=cik, company_name=entry["title"], filings=filings, sic=sic)


async def download_filing(cik: int, filing: Filing) -> bytes:
    """Download the primary document for a specific filing."""
    url = _ARCHIVE_URL.format(cik=cik, accession=filing.accession_nodashes, doc=filing.primary_document)
    async with _client() as client:
        resp = await client.get(url)
        resp.raise_for_status()
        return resp.content
