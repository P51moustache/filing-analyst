"""
Deterministic financials from SEC XBRL (companyfacts API).

Instead of asking the model to read numbers out of flattened HTML tables, we
pull the exact reported figures the company tagged in XBRL. No parsing, no AI,
no tokens, no hallucination. Returns raw line items (in $millions) for a target
fiscal year; the ratios are derived from these in AIAnalyzer._derive_metrics.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Any, Dict, List, Optional

import httpx

from app.services.edgar_client import USER_AGENT

logger = logging.getLogger(__name__)

_FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"

# field -> candidate us-gaap concept tags (first present wins). Companies tag the
# same line item under different concepts, so each has fallbacks.
_CONCEPTS: Dict[str, List[str]] = {
    "revenue": [
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "Revenues",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
        "SalesRevenueNet",
    ],
    "cogs": ["CostOfGoodsAndServicesSold", "CostOfRevenue", "CostOfGoodsSold"],
    "gross_profit": ["GrossProfit"],
    "operating_income": ["OperatingIncomeLoss"],
    "net_income": ["NetIncomeLoss"],
    "accounts_receivable": ["AccountsReceivableNetCurrent"],
    "inventory": ["InventoryNet"],
    "accounts_payable": ["AccountsPayableCurrent"],
    "cash": ["CashAndCashEquivalentsAtCarryingValue"],
    "st_investments": ["ShortTermInvestments", "MarketableSecuritiesCurrent", "AvailableForSaleSecuritiesCurrent"],
    "lt_investments": ["MarketableSecuritiesNoncurrent", "LongTermInvestments"],
    "lt_debt": ["LongTermDebtNoncurrent", "LongTermDebt"],
    "st_debt": ["LongTermDebtCurrent", "DebtCurrent"],
    "commercial_paper": ["CommercialPaper"],
    "depreciation_amortization": [
        "DepreciationDepletionAndAmortization",
        "DepreciationAmortizationAndAccretionNet",
        "DepreciationAndAmortization",
        "DepreciationAmortizationAndOther",
    ],
    "interest_expense": ["InterestExpense", "InterestExpenseDebt"],
    "cash_from_operations": [
        "NetCashProvidedByUsedInOperatingActivities",
        "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
    ],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"],
    "total_assets": ["Assets"],
    "sbc_amount": ["ShareBasedCompensation", "AllocatedShareBasedCompensationExpense"],
    "buybacks": ["PaymentsForRepurchaseOfCommonStock"],
    "dividends": ["PaymentsOfDividendsCommonStock", "PaymentsOfDividends"],
    "shares_diluted": ["WeightedAverageNumberOfDilutedSharesOutstanding"],
    "shares_basic": [
        "WeightedAverageNumberOfSharesOutstandingBasic",
        "WeightedAverageNumberOfShareOutstandingBasicAndDiluted",
    ],
    "deferred_revenue": ["ContractWithCustomerLiabilityCurrent", "DeferredRevenueCurrent"],
}

# Items summed from components rather than taken from one concept.
_SHARE_FIELDS = {"shares_diluted", "shares_basic"}  # keep as raw counts (ratios cancel units)


def _span_days(fact: Dict[str, Any]) -> Optional[int]:
    try:
        return (date.fromisoformat(fact["end"]) - date.fromisoformat(fact["start"])).days
    except Exception:
        return None


def _annual_10k_facts(node: Dict[str, Any], duration: bool) -> List[Dict[str, Any]]:
    """All 10-K facts for a concept; for flows, restrict to ~annual durations."""
    out: List[Dict[str, Any]] = []
    for facts in node.get("units", {}).values():
        for f in facts:
            if not str(f.get("form", "")).startswith("10-K"):
                continue
            if duration:
                if "start" not in f:
                    continue
                d = _span_days(f)
                if d is None or not (350 <= d <= 380):
                    continue
            out.append(f)
    return out


def _merged_facts(gaap: Dict[str, Any], concepts: List[str], duration: bool) -> List[Dict[str, Any]]:
    """Merge annual 10-K facts across ALL candidate concepts for a field.

    Companies switch concept tags over time (e.g. NVIDIA tags recent revenue under
    `Revenues` but older years under `RevenueFromContractWithCustomer...`), so we
    pool every candidate rather than trusting the first one present.
    """
    out: List[Dict[str, Any]] = []
    for concept in concepts:
        node = gaap.get(concept)
        if node:
            out += _annual_10k_facts(node, duration)
    return out


def _pick(facts: List[Dict[str, Any]], period_end: str) -> Optional[float]:
    if not facts:
        return None
    match = [f for f in facts if f.get("end") == period_end]
    chosen = match[0] if match else max(facts, key=lambda x: x.get("end", ""))
    val = chosen.get("val")
    return float(val) if isinstance(val, (int, float)) else None


class XBRLClient:
    def __init__(self) -> None:
        self._cache: Dict[int, Dict[str, Any]] = {}

    async def _companyfacts(self, cik: int) -> Optional[Dict[str, Any]]:
        if cik in self._cache:
            return self._cache[cik]
        try:
            async with httpx.AsyncClient(headers={"User-Agent": USER_AGENT}, timeout=40.0) as client:
                resp = await client.get(_FACTS_URL.format(cik=cik))
                resp.raise_for_status()
                data = resp.json()
        except httpx.HTTPError as exc:
            logger.warning("XBRL companyfacts fetch failed for CIK %s: %s", cik, exc)
            return None
        self._cache[cik] = data
        return data

    async def fetch_financials(self, cik: int, period_end: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Return raw line items (in $M) for the fiscal year ending `period_end`
        (or the latest annual period if not given). None if XBRL is unavailable."""
        data = await self._companyfacts(cik)
        if not data:
            return None
        gaap = data.get("facts", {}).get("us-gaap", {})
        if not gaap:
            return None

        flow_fields = {
            "revenue", "cogs", "gross_profit", "operating_income", "net_income",
            "depreciation_amortization", "interest_expense", "cash_from_operations",
            "capex", "sbc_amount", "buybacks", "dividends", "shares_diluted", "shares_basic",
        }

        # Anchor on revenue's annual periods (pooled across concepts) to pick the
        # target fiscal-year end. The filing's report_date is authoritative when present.
        rev_facts = _merged_facts(gaap, _CONCEPTS["revenue"], True) or _merged_facts(gaap, _CONCEPTS["net_income"], True)
        if not rev_facts:
            return None
        ends = sorted({f["end"] for f in rev_facts})
        target_end = period_end if (period_end and period_end in ends) else ends[-1]

        raw: Dict[str, Any] = {}
        for field, concepts in _CONCEPTS.items():
            facts = _merged_facts(gaap, concepts, field in flow_fields)
            val = _pick(facts, target_end)
            if val is None:
                continue
            # Monetary -> millions; shares stay as raw counts (used only in ratios).
            raw[field] = val if field in _SHARE_FIELDS else round(val / 1_000_000, 1)

        # D&A fallback: some companies (e.g. MSFT) split depreciation and
        # amortization into separate concepts with no combined tag — sum them.
        if "depreciation_amortization" not in raw:
            dep = _pick(_merged_facts(gaap, ["Depreciation"], True), target_end)
            amort = _pick(_merged_facts(gaap, ["AmortizationOfIntangibleAssets"], True), target_end)
            parts = [v for v in (dep, amort) if v is not None]
            if parts:
                raw["depreciation_amortization"] = round(sum(parts) / 1_000_000, 1)

        # Composite figures.
        debt = sum(raw.get(k, 0) for k in ("lt_debt", "st_debt", "commercial_paper"))
        if debt:
            raw["total_debt"] = round(debt, 1)
        cash_inv = sum(raw.get(k, 0) for k in ("cash", "st_investments", "lt_investments"))
        if cash_inv:
            raw["cash_and_investments"] = round(cash_inv, 1)

        # Shares outstanding (cover-page, most recent) from the DEI taxonomy — for market cap.
        dei = data.get("facts", {}).get("dei", {})
        so_node = dei.get("EntityCommonStockSharesOutstanding")
        if so_node:
            so_facts = [f for arr in so_node.get("units", {}).values() for f in arr]
            if so_facts:
                latest = max(so_facts, key=lambda x: x.get("end", ""))
                if isinstance(latest.get("val"), (int, float)):
                    raw["shares_outstanding"] = float(latest["val"])

        raw["_period_end"] = target_end
        raw["_fiscal_year"] = int(target_end[:4])
        logger.info("XBRL: pulled %d line items for CIK %s FY ending %s", len([k for k in raw if not k.startswith("_")]), cik, target_end)
        return raw
