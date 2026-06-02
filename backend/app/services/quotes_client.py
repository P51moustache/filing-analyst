"""
Current stock price — the one number that isn't in a 10-K (or XBRL), needed for
valuation (market cap, P/E, EV/EBITDA, shareholder yield).

Uses Stooq's free, keyless CSV quote endpoint. Best-effort: returns None on any
failure so valuation is simply omitted rather than blocking the analysis.
"""
from __future__ import annotations

import logging
from typing import Optional

import httpx

logger = logging.getLogger(__name__)

_URL = "https://stooq.com/q/l/?s={symbol}.us&f=sd2t2ohlcv&h&e=csv"


async def get_price(ticker: str) -> Optional[float]:
    """Latest daily close for a US ticker, or None if unavailable."""
    symbol = ticker.strip().lower()
    if not symbol:
        return None
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(_URL.format(symbol=symbol))
            resp.raise_for_status()
        # CSV: Symbol,Date,Time,Open,High,Low,Close,Volume
        rows = resp.text.strip().splitlines()
        if len(rows) < 2:
            return None
        cols = rows[1].split(",")
        close = cols[6]
        if close in ("", "N/D"):
            return None
        return float(close)
    except (httpx.HTTPError, ValueError, IndexError) as exc:
        logger.warning("Price lookup failed for %s: %s", ticker, exc)
        return None
