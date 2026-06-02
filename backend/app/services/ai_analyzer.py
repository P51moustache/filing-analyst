"""AI-powered 10-K analysis using the xAI Grok API (OpenAI-compatible).

Design notes:
  * Structured outputs - the model is forced to return a schema-valid object via
    the OpenAI SDK's `chat.completions.parse(response_format=...)`, so there is no
    brittle regex JSON scraping.
  * Current, configurable model - defaults to grok-4.3, overridable per deploy.
  * Resilience - the SDK retries 429/5xx with exponential backoff (`max_retries`).
  * Token budgeting - filings are trimmed to a char-equivalent of the token budget
    transparently (logged), never silently sliced, and kept under Grok's long-context
    threshold to avoid the 2x price tier.
  * Observability - token usage is logged per request.

The 0-100 trade score is computed deterministically in Python (`calculate_trade_score`),
not by the model - the model only extracts facts from the filing.
"""

import logging
from typing import Any, Dict, Optional

import openai

from app.config import settings
from app.models.schemas import ExtractedAnalysis

logger = logging.getLogger(__name__)

# Rough chars-per-token for budgeting English/financial text without a tokenizer call.
_CHARS_PER_TOKEN = 3.8

# Static analyst framework. This never changes between filings, so it lives in the
# system prompt and is marked for prompt caching. (It carries no company data and no
# output-format instructions - the structured-outputs schema enforces the shape.)
ANALYST_FRAMEWORK = """You are an expert financial analyst specializing in SEC 10-K analysis for retail swing traders. Read the filing supplied by the user and extract every relevant fact into the required structured fields, following this framework.

1. FAST TRIAGE (Business, MD&A, Risks, Liquidity, Capital Allocation)
   - Identify near-term catalysts across all sections.
   - Flag any major changes from the prior year.

2. ITEM 1 - BUSINESS
   - Business segments and revenue mix (flag high-margin segments gaining share).
   - Geographic concentration and top customer concentration (>10% of revenue is a renewal catalyst).
   - Backlog/RPO/bookings vs revenue (RPO growth > revenue growth implies future acceleration).
   - Supply, capacity, and long-term agreements and prepayments. Extract actual numbers.

3. ITEM 1A - RISK FACTORS
   - Identify NEW or ELEVATED risks vs last year (export controls, reimbursement, credit, cyber, key-person).
   - Assess guidance risk from the risk-factor changes.

4. MD&A (ITEM 7) - BUILD THE BRIDGES
   - Revenue bridge: total revenue and YoY %, organic = total - FX - M&A, organic growth rate.
   - Margins: gross and operating margin % and YoY change; operating leverage = d(OpInc)/d(Rev).
   - Cash-flow quality: FCF, NI, FCF/NI (target >= 90% multi-year), accruals ratio.
   - Working capital: DSO = AR/(Rev/365), DIO = Inv/(COGS/365), DPO = AP/(COGS/365), CCC = DSO + DIO - DPO. Watch DSO or DIO rising with flat revenue.

5. ITEM 7A - MARKET RISK
   - Interest-rate, FX, and commodity exposure and hedge tenor; map macro moves to EPS.

6. ITEM 8 - FINANCIALS & NOTES
   - Segment gross margins, revenue, and growth.
   - SBC: total expense, % of revenue, dilution %.
   - Recurring "one-time" adjustments and serial non-GAAP exclusions.
   - Debt & leverage: total debt, cash, net debt, EBITDA, Net Debt/EBITDA, interest coverage, maturity ladder (next 6-24 months).
   - Deferred revenue balance and YoY %. Goodwill/intangible impairment setup. Purchase, off-balance-sheet, and lease commitments. Subsequent events.

7. ITEM 9A - CONTROLS
   - Any NEW material weakness in internal controls?

8. GOVERNANCE & CAPITAL ALLOCATION
   - Insider ownership, CEO comp changes, buyback authorization remaining, dividend policy, equity overhang and SBC burn, related-party transactions.

9. ACCOUNTING POLICIES
   - Revenue recognition timing and variable consideration, inventory method, allowance for doubtful accounts, capitalization policies, and how each affects optics vs cash.

10. VALUATION INPUTS
    - Shares outstanding or market cap, EV = market cap + net debt, P/E, EV/EBITDA, EV/Sales, P/FCF; Rule of 40 for SaaS; EV/RPO or EV/Backlog where relevant.

11. RED FLAGS (hard)
    - FCF conversion < 60% for 2+ years; rising DSO/DIO with slowing revenue; annual "restructuring" charges; new control weaknesses; >20% revenue from a single customer up for renewal; buybacks funded by short-term debt; large step-up in purchase commitments into a soft macro.

12. CATALYST CALENDAR
    - Customer renewal windows, product launches / fab ramps, regulatory milestones, debt refinancing dates, board dates for capital return, seasonality.

13. SECTOR-SPECIFIC METRICS (identify the sector and extract its key metrics)
    - SaaS: RPO, current RPO, billings, Rule of 40, capitalized commissions.
    - Semis/Hardware: capacity & prepayments, node/process mix, GM drivers, inventory, export-control language.
    - Defense/Industrials: funded vs unfunded backlog, book-to-bill, FFP vs cost-plus, long-term-contract working capital.
    - Retail/CPG: same-store sales, inventory turns, shrink, lease liabilities.
    - Biotech/MedTech: cash runway, milestone calendar, burn rate.
    - Banks/Fintech: NIM sensitivity, deposit beta, CECL reserves, AOCI.
    - Energy: hedge-book tenor, LOE/BOE, decline rates.
    - REITs: same-store NOI, lease expiries, debt ladder, AFFO payout ratio.

RAW LINE ITEMS - ALWAYS EXTRACT (so ratios can be derived): from the actual financial statements, extract these stated figures into their fields whenever present, even if you cannot compute the ratios yourself: revenue, COGS (or cost of sales), accounts receivable, inventory, accounts payable, total debt (short + long term), cash & short-term investments, operating income (EBIT), depreciation & amortization, interest expense, net income, cash from operations, capital expenditures, total assets, and diluted & basic shares outstanding. These are usually stated plainly in the income statement, balance sheet, and cash-flow statement - extract them rather than leaving them null. Working-capital and leverage ratios are derived from them downstream.

Rules: express all percentages as decimals (15% -> 0.15); all monetary values in millions; use null only when a figure is genuinely absent from the filing; perform calculations accurately; explain every red flag clearly. Write `ai_insights` as a concise narrative for a swing trader and `key_takeaways` as the 5-7 most important points."""


class AIAnalyzer:
    """AI-powered 10-K analysis using Grok with structured outputs."""

    def __init__(self) -> None:
        # The OpenAI SDK retries connection errors, 408/409/429, and 5xx with
        # exponential backoff automatically; we just raise the ceiling. Pointed at
        # xAI's OpenAI-compatible endpoint.
        self.client = openai.OpenAI(
            api_key=settings.xai_api_key,
            base_url=settings.xai_base_url,
            max_retries=settings.max_retries,
        )
        self.model = settings.xai_model

    def analyze_10k(
        self,
        sections: Dict[str, str],
        metadata: Dict[str, Optional[str]],
        custom_prompt: Optional[str] = None,
        xbrl_financials: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Extract a structured analysis of a 10-K filing.

        When `xbrl_financials` is supplied (exact SEC-reported line items), those
        override the model's number extraction and the ratios are recomputed from
        them; the model's contribution is then the qualitative analysis.

        Returns a plain dict in the shape the scoring + reporting pipeline expects.
        Raises RuntimeError on an API failure or an unparseable / refused response.
        """
        # When XBRL supplies the numbers, the model doesn't need Item 8 (the
        # financial statements) — drop it to cut tokens; it focuses on the prose.
        filing_content = self._build_filing_content(
            sections, metadata, custom_prompt, skip_financials=bool(xbrl_financials)
        )
        filing_content = self._enforce_token_budget(filing_content)

        try:
            response = self.client.beta.chat.completions.parse(
                model=self.model,
                max_tokens=16000,
                messages=[
                    {"role": "system", "content": ANALYST_FRAMEWORK},
                    {"role": "user", "content": filing_content},
                ],
                response_format=ExtractedAnalysis,
            )
        except openai.APIStatusError as exc:
            logger.error(
                "xAI API error (status=%s, request_id=%s): %s",
                getattr(exc, "status_code", "?"),
                getattr(exc, "request_id", "?"),
                exc,
            )
            raise RuntimeError(f"AI analysis failed: {exc}") from exc
        except openai.APIConnectionError as exc:
            logger.error("xAI API connection error: %s", exc)
            raise RuntimeError("AI analysis failed: could not reach the xAI API") from exc

        self._log_usage(response)

        message = response.choices[0].message
        if getattr(message, "refusal", None):
            logger.error("Grok refused the analysis: %s", message.refusal)
            raise RuntimeError("AI analysis was refused by the model")

        extracted: Optional[ExtractedAnalysis] = message.parsed
        if extracted is None:
            finish = response.choices[0].finish_reason
            logger.error("Grok returned no parseable analysis (finish_reason=%s)", finish)
            raise RuntimeError("AI analysis returned no parseable result")

        return self._to_analysis_dict(extracted, metadata, xbrl_financials)

    # ------------------------------------------------------------------ helpers

    def _build_filing_content(
        self,
        sections: Dict[str, str],
        metadata: Dict[str, Optional[str]],
        custom_prompt: Optional[str],
        skip_financials: bool = False,
    ) -> str:
        """Assemble the user-message content: company header + filing text + custom focus.

        The static framework lives in the (cached) system prompt; only this varies.
        Section text is included whole here - the global token budget governs trimming,
        rather than arbitrary per-section slices.
        """
        header = (
            f"COMPANY: {metadata.get('company_name', 'Unknown')} "
            f"(ticker {metadata.get('ticker', 'Unknown')}, "
            f"fiscal year {metadata.get('fiscal_year', 'Unknown')})\n"
        )

        if custom_prompt:
            header += f"\nADDITIONAL FOCUS FROM THE USER:\n{custom_prompt}\n"

        labeled = [
            ("Item 1 - Business", sections.get("item_1_business", "")),
            ("Item 1A - Risk Factors", sections.get("item_1a_risk_factors", "")),
            ("Item 7 - MD&A", sections.get("item_7_mda", "")),
            ("Item 7A - Market Risk", sections.get("item_7a_market_risk", "")),
        ]
        if not skip_financials:
            labeled.append(("Item 8 - Financials", sections.get("item_8_financials", "")))
        labeled.append(("Item 9A - Controls", sections.get("item_9a_controls", "")))
        sections_valid = any(len(text) > 500 for _, text in labeled)

        body_parts = [header, "\nFILING:\n"]
        if sections_valid:
            for label, text in labeled:
                body_parts.append(f"\n## {label}\n{text or 'Not found'}\n")
        else:
            # The parser could not isolate sections; hand the model the full text and
            # let it locate the sections itself.
            full_text = sections.get("full_text", "")
            if full_text:
                body_parts.append(
                    "\nThe sections could not be isolated automatically. Locate and "
                    "analyze Business, Risk Factors, MD&A, Financials, and Controls in "
                    "this full document:\n\n" + full_text
                )
            else:
                body_parts.append("\nERROR: no document content was found.")

        return "".join(body_parts)

    def _enforce_token_budget(self, content: str) -> str:
        """Trim the filing to a char-equivalent of the token budget, transparently.

        Without a local tokenizer we approximate tokens via a chars-per-token ratio.
        Logs exactly how much was dropped so a truncated run is never silent.
        """
        budget_chars = int(settings.max_input_tokens * _CHARS_PER_TOKEN)
        if len(content) <= budget_chars:
            logger.info("Filing fits the budget (~%d chars <= ~%d)", len(content), budget_chars)
            return content

        keep = max(1, int(budget_chars * 0.97))  # 3% headroom for the framework + output
        logger.warning(
            "Filing is ~%d chars, over the ~%d-char budget; trimming to ~%d "
            "(%.0f%% kept). Raise MAX_INPUT_TOKENS to analyze more of the filing.",
            len(content), budget_chars, keep, (keep / len(content)) * 100,
        )
        return content[:keep] + "\n\n[NOTE: filing truncated to fit the model context budget.]"

    def _log_usage(self, response: Any) -> None:
        """Log token usage for the request."""
        usage = getattr(response, "usage", None)
        if usage is None:
            return
        cached = getattr(getattr(usage, "prompt_tokens_details", None), "cached_tokens", 0) or 0
        logger.info(
            "Grok usage: model=%s prompt=%d completion=%d cached=%d",
            self.model,
            getattr(usage, "prompt_tokens", 0),
            getattr(usage, "completion_tokens", 0),
            cached,
        )

    # Ratios recomputed from raw line items; cleared so XBRL raw drives them.
    _DERIVED_KEYS = [
        "gross_margin", "operating_margin", "sbc_pct_revenue", "cogs",
        "fcf", "fcf_margin", "fcf_to_ni", "dso", "dio", "dpo", "ccc",
        "net_debt", "debt_to_ebitda", "interest_coverage", "dilution_pct", "accruals_ratio",
        "shareholder_yield",
    ]

    def _to_analysis_dict(
        self,
        extracted: ExtractedAnalysis,
        metadata: Dict[str, Optional[str]],
        xbrl_financials: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Map the closed extraction schema back to the dict shape the pipeline expects."""
        segments = {
            s.name: {"revenue": s.revenue, "margin": s.margin, "growth": s.growth}
            for s in extracted.segments
            if s.name
        }
        geo = {
            g.region: g.revenue_pct
            for g in extracted.geographic_concentration
            if g.region and g.revenue_pct is not None
        }

        fiscal_year = extracted.fiscal_year
        if fiscal_year is None and metadata.get("fiscal_year"):
            try:
                fiscal_year = int(metadata["fiscal_year"])  # type: ignore[arg-type]
            except (TypeError, ValueError):
                fiscal_year = None

        # Financial metrics: prefer exact XBRL line items when available, recomputing
        # all ratios from them; otherwise fall back to the model's extraction.
        ai_fm = extracted.financial_metrics.model_dump()
        if xbrl_financials:
            merged = dict(ai_fm)
            for k, v in xbrl_financials.items():
                if not k.startswith("_") and v is not None:
                    merged[k] = v  # XBRL raw line items are authoritative
            for k in self._DERIVED_KEYS:
                merged[k] = None  # force recompute from XBRL raw
            financial_metrics = self._derive_metrics(merged)
            if xbrl_financials.get("_fiscal_year"):
                fiscal_year = xbrl_financials["_fiscal_year"]
        else:
            financial_metrics = self._derive_metrics(ai_fm)

        return {
            "ticker": extracted.ticker or metadata.get("ticker") or "Unknown",
            "company_name": extracted.company_name or metadata.get("company_name") or "Unknown",
            "fiscal_year": fiscal_year,
            "sector": extracted.sector.value,
            "financial_metrics": financial_metrics,
            "sector_metrics": extracted.sector_metrics.model_dump(),
            "risk_indicators": extracted.risk_indicators.model_dump(),
            "catalysts": list(extracted.catalysts),
            "segments": segments,
            "geographic_concentration": geo,
            "top_customers": [c.model_dump() for c in extracted.top_customers],
            "ai_insights": extracted.ai_insights,
            "key_takeaways": list(extracted.key_takeaways),
        }

    @staticmethod
    def _derive_metrics(fm: Dict[str, Any]) -> Dict[str, Any]:
        """Fill derived ratios from raw line items when the model left them null.

        Computing these in Python (rather than trusting the model's arithmetic)
        keeps them accurate and consistent. Model-provided values are preserved.
        """
        def g(k: str) -> Optional[float]:
            v = fm.get(k)
            return float(v) if isinstance(v, (int, float)) else None

        rev = g("revenue")
        ni, ebit = g("net_income"), g("operating_income")
        cogs, gp = g("cogs"), g("gross_profit")
        if cogs is None and gp is not None and rev is not None:
            cogs = round(rev - gp, 1)
            fm["cogs"] = cogs

        # Margins
        if fm.get("gross_margin") is None and rev:
            if gp is not None:
                fm["gross_margin"] = round(gp / rev, 4)
            elif cogs is not None:
                fm["gross_margin"] = round((rev - cogs) / rev, 4)
        if cogs is None and rev is not None and fm.get("gross_margin") is not None:
            cogs = round(rev * (1 - fm["gross_margin"]), 1)
            fm["cogs"] = cogs
        if fm.get("operating_margin") is None and ebit is not None and rev:
            fm["operating_margin"] = round(ebit / rev, 4)
        if fm.get("sbc_pct_revenue") is None and g("sbc_amount") is not None and rev:
            fm["sbc_pct_revenue"] = round(g("sbc_amount") / rev, 4)

        # Working capital
        ar, inv, ap = g("accounts_receivable"), g("inventory"), g("accounts_payable")
        if fm.get("dso") is None and ar is not None and rev:
            fm["dso"] = round(ar * 365 / rev, 1)
        if fm.get("dio") is None and inv is not None and cogs:
            fm["dio"] = round(inv * 365 / cogs, 1)
        if fm.get("dpo") is None and ap is not None and cogs:
            fm["dpo"] = round(ap * 365 / cogs, 1)
        if fm.get("ccc") is None and all(g(k) is not None for k in ("dso", "dio", "dpo")):
            fm["ccc"] = round(g("dso") + g("dio") - g("dpo"), 1)

        # Cash flow: FCF = CFO - capex (capex is reported positive)
        cfo, capex = g("cash_from_operations"), g("capex")
        if fm.get("fcf") is None and cfo is not None and capex is not None:
            fm["fcf"] = round(cfo - abs(capex), 1)
        fcf = g("fcf")
        if fm.get("fcf_margin") is None and fcf is not None and rev:
            fm["fcf_margin"] = round(fcf / rev, 3)
        if fm.get("fcf_to_ni") is None and fcf is not None and ni:
            fm["fcf_to_ni"] = round(fcf / ni, 3)

        # EBITDA = EBIT + D&A when not stated
        ebitda = g("ebitda")
        da = g("depreciation_amortization")
        if ebitda is None and ebit is not None and da is not None:
            ebitda = round(ebit + da, 1)
            fm["ebitda"] = ebitda

        # Leverage
        debt, cash = g("total_debt"), g("cash_and_investments")
        if fm.get("net_debt") is None and debt is not None and cash is not None:
            fm["net_debt"] = round(debt - cash, 1)
        if fm.get("debt_to_ebitda") is None and debt is not None and ebitda and ebitda > 0:
            fm["debt_to_ebitda"] = round(debt / ebitda, 2)
        interest = g("interest_expense")
        if fm.get("interest_coverage") is None and ebit is not None and interest and interest > 0:
            fm["interest_coverage"] = round(ebit / interest, 1)

        sd, sb = g("shares_diluted"), g("shares_basic")
        if fm.get("dilution_pct") is None and sd is not None and sb and sb > 0:
            fm["dilution_pct"] = round((sd - sb) / sb, 4)
        ni, cfo, ta = g("net_income"), g("cash_from_operations"), g("total_assets")
        if fm.get("accruals_ratio") is None and ni is not None and cfo is not None and ta and ta > 0:
            fm["accruals_ratio"] = round((ni - cfo) / ta, 4)

        # Valuation (needs a price + shares outstanding). All $ figures are in $M.
        price, shares_out = g("price"), g("shares_outstanding")
        if price is not None and shares_out:
            mcap = round(price * shares_out / 1_000_000, 1)
            fm["market_cap"] = mcap
            ni2 = g("net_income")
            if fm.get("pe_ratio") is None and ni2 and ni2 > 0:
                fm["pe_ratio"] = round(mcap / ni2, 1)
            nd = g("net_debt")
            ev = mcap + (nd if nd is not None else 0)
            fm["ev"] = round(ev, 1)
            ebitda2 = g("ebitda")
            if fm.get("ev_ebitda") is None and ebitda2 and ebitda2 > 0:
                fm["ev_ebitda"] = round(ev / ebitda2, 1)
            if fm.get("ev_sales") is None and rev:
                fm["ev_sales"] = round(ev / rev, 2)
            bb, dv = g("buybacks"), g("dividends")
            if fm.get("shareholder_yield") is None and (bb is not None or dv is not None):
                fm["shareholder_yield"] = round(((bb or 0) + (dv or 0)) / mcap, 4)

        return fm

    def calculate_trade_score(self, analysis: Dict[str, Any]) -> Dict[str, Any]:
        """Deterministic 0-100 score, Jitta-inspired: a wonderful business (quality)
        at a fair price (value), net of risk.

        Quality 0-50, Value 0-30 (only when a market price is available), Risk 0-20.
        With no price, Quality+Risk are rescaled to 100.
        """
        m = analysis.get("financial_metrics", {})
        risks = analysis.get("risk_indicators", {})

        def val(key: str) -> Optional[float]:
            v = m.get(key)
            return float(v) if isinstance(v, (int, float)) else None

        def band(x: Optional[float], *tiers) -> float:
            """tiers = (threshold, points) descending by quality; first hit wins."""
            if x is None:
                return 0.0
            for thresh, pts in tiers:
                if x >= thresh:
                    return pts
            return 0.0

        # ---- Quality (0-50): the wonderful business ----
        q = 0.0
        q += band(val("gross_margin"), (0.5, 5), (0.35, 3), (0.2, 1))
        q += band(val("operating_margin"), (0.25, 6), (0.15, 4), (0.08, 2))
        q += band(val("fcf_to_ni"), (0.9, 8), (0.7, 5), (0.5, 2))
        q += band(val("fcf_margin"), (0.15, 4), (0.08, 2))
        nd, de = val("net_debt"), val("debt_to_ebitda")
        if nd is not None and nd < 0:
            q += 7  # net cash
        elif de is not None:
            q += 6 if de <= 1 else 4 if de <= 2 else 2 if de <= 3 else 0
        q += band(val("interest_coverage"), (10, 5), (5, 3), (3, 1))
        acc = val("accruals_ratio")
        if acc is not None:
            q += 4 if abs(acc) <= 0.05 else 2 if abs(acc) <= 0.1 else 0
        dil = val("dilution_pct")
        if dil is not None:
            q += 3 if dil <= 0.01 else 2 if dil <= 0.02 else 0
        ccc = val("ccc")
        if ccc is not None:  # negative/low cash-conversion cycle is excellent (e.g. Apple)
            q += 4 if ccc <= 0 else 3 if ccc <= 30 else 2 if ccc <= 60 else 1 if ccc <= 90 else 0
        q += band(val("organic_growth"), (0.15, 4), (0.08, 3), (0.03, 1))
        quality = min(q, 50.0)

        # ---- Value (0-30): a fair price (skipped when no market price) ----
        mcap, fcf = val("market_cap"), val("fcf")
        value: Optional[float] = None
        if mcap and mcap > 0:
            v = 0.0
            if fcf is not None:
                v += band(fcf / mcap, (0.06, 9), (0.04, 6), (0.025, 3))
            pe = val("pe_ratio")
            if pe is not None and pe > 0:
                v += 8 if pe <= 15 else 5 if pe <= 25 else 2 if pe <= 35 else 0
            eve = val("ev_ebitda")
            if eve is not None and eve > 0:
                v += 7 if eve <= 12 else 4 if eve <= 18 else 2 if eve <= 25 else 0
            v += band(val("shareholder_yield"), (0.04, 6), (0.02, 3), (0.0001, 1))
            value = min(v, 30.0)

        # ---- Risk (0-20): penalties ----
        r = 20.0
        r -= min(len(risks.get("red_flags", []) or []) * 4, 12)
        if risks.get("material_weakness"):
            r -= 6
        if risks.get("new_top_risks"):
            r -= 3
        if risks.get("customer_concentration"):
            r -= 3
        risk = max(r, 0.0)

        if value is None:
            total = (quality + risk) / 70.0 * 100.0  # rescale quality+risk to 0-100
        else:
            total = quality + value + risk

        # Strong Buy requires a genuinely high-quality business, not just a high total.
        if total >= 78 and quality / 50.0 >= 0.7:
            rating = "Strong Buy"
        elif total >= 62:
            rating = "Buy"
        elif total >= 48:
            rating = "Hold"
        else:
            rating = "Avoid"

        return {
            "total_score": round(total, 1),
            "quality_score": round(quality, 1),
            "value_score": round(value, 1) if value is not None else None,
            "risk_score": round(risk, 1),
            "rating": rating,
        }
