"""
SEC EDGAR client: resolve a ticker to its most recent 10-K and download it.

The SEC requires a descriptive User-Agent on every request and asks clients to
stay under ~10 requests/second. We make at most three lightweight requests per
fetch (ticker map, submissions, document), so we are comfortably within limits.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Optional

import httpx

# SEC asks for a User-Agent identifying the app and a contact. Override via env
# in production with your real contact address.
USER_AGENT = "FilingAnalyst/1.0 (contact: research@filinganalyst.app)"

_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
_SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
_ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{accession}/{doc}"

# company_tickers.json is ~1 MB and changes rarely; cache it for the process.
_ticker_map: Optional[dict] = None
_ticker_lock = asyncio.Lock()


class EdgarError(Exception):
    """Raised when a ticker can't be resolved or has no 10-K on file."""


@dataclass
class FetchedFiling:
    ticker: str
    cik: int
    company_name: str
    filing_date: str
    primary_document: str
    content: bytes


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
            # raw is {"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."}, ...}
            _ticker_map = {
                row["ticker"].upper(): {"cik": int(row["cik_str"]), "title": row["title"]}
                for row in raw.values()
            }
    return _ticker_map


async def fetch_latest_10k(ticker: str) -> FetchedFiling:
    """Resolve `ticker` to its most recent 10-K and download the primary document."""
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
        data = subs.json()
        recent = data.get("filings", {}).get("recent", {})
        forms = recent.get("form", [])
        accessions = recent.get("accessionNumber", [])
        documents = recent.get("primaryDocument", [])
        dates = recent.get("filingDate", [])

        idx = next((i for i, f in enumerate(forms) if f == "10-K"), None)
        if idx is None:
            raise EdgarError(
                f"{entry['title']} ({ticker}) has no 10-K on file (foreign filers file a 20-F). "
                "Try another ticker or upload the filing directly."
            )

        accession_nodashes = accessions[idx].replace("-", "")
        primary_doc = documents[idx]
        url = _ARCHIVE_URL.format(cik=cik, accession=accession_nodashes, doc=primary_doc)
        doc_resp = await client.get(url)
        doc_resp.raise_for_status()

        return FetchedFiling(
            ticker=ticker,
            cik=cik,
            company_name=entry["title"],
            filing_date=dates[idx],
            primary_document=primary_doc,
            content=doc_resp.content,
        )
