"""
Year-over-year comparison of two analysis results.

This is a pure, deterministic diff computed entirely from two already-analyzed
results — no model call — so "what changed" costs zero tokens once both years
are in the cache.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

# Metrics surfaced in the "what changed" view, with display labels.
_TRACKED_METRICS = [
    ("revenue", "Revenue"),
    ("organic_growth", "Organic Growth"),
    ("gross_margin", "Gross Margin"),
    ("operating_margin", "Operating Margin"),
    ("fcf", "Free Cash Flow"),
    ("fcf_to_ni", "FCF / NI"),
    ("net_debt", "Net Debt"),
    ("debt_to_ebitda", "Debt / EBITDA"),
    ("shareholder_yield", "Shareholder Yield"),
]


def _num(value: Any) -> Optional[float]:
    return float(value) if isinstance(value, (int, float)) else None


def _summary(result: Dict[str, Any]) -> Dict[str, Any]:
    score = result.get("trade_score", {}) or {}
    return {
        "filing_year": result.get("fiscal_year"),
        "score": score.get("total_score"),
        "rating": score.get("rating"),
    }


def compare_results(current: Dict[str, Any], prior: Dict[str, Any]) -> Dict[str, Any]:
    """Diff two analysis-result dicts (current vs. prior year)."""
    cur_score = (current.get("trade_score", {}) or {}).get("total_score")
    prior_score = (prior.get("trade_score", {}) or {}).get("total_score")
    score_delta = (
        round(cur_score - prior_score, 1)
        if isinstance(cur_score, (int, float)) and isinstance(prior_score, (int, float))
        else None
    )

    cur_metrics = current.get("financial_metrics", {}) or {}
    prior_metrics = prior.get("financial_metrics", {}) or {}
    metric_changes: List[Dict[str, Any]] = []
    for key, label in _TRACKED_METRICS:
        c, p = _num(cur_metrics.get(key)), _num(prior_metrics.get(key))
        if c is None and p is None:
            continue
        metric_changes.append(
            {
                "key": key,
                "label": label,
                "current": c,
                "prior": p,
                "delta": round(c - p, 4) if c is not None and p is not None else None,
            }
        )

    cur_flags = set((current.get("risk_indicators", {}) or {}).get("red_flags", []) or [])
    prior_flags = set((prior.get("risk_indicators", {}) or {}).get("red_flags", []) or [])

    return {
        "current": _summary(current),
        "prior": _summary(prior),
        "score_delta": score_delta,
        "rating_changed": _summary(current)["rating"] != _summary(prior)["rating"],
        "metric_changes": metric_changes,
        "risk_flags_added": sorted(cur_flags - prior_flags),
        "risk_flags_removed": sorted(prior_flags - cur_flags),
    }
