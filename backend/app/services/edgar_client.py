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
        recent = subs.json().get("filings", {}).get("recent", {})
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

        return CompanyFilings(ticker=ticker, cik=cik, company_name=entry["title"], filings=filings)


async def download_filing(cik: int, filing: Filing) -> bytes:
    """Download the primary document for a specific filing."""
    url = _ARCHIVE_URL.format(cik=cik, accession=filing.accession_nodashes, doc=filing.primary_document)
    async with _client() as client:
        resp = await client.get(url)
        resp.raise_for_status()
        return resp.content
