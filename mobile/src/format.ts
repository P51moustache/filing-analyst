/** Plain-English, retail-friendly read on a rating. */
export function verdictFor(rating: string): string {
  switch (rating) {
    case 'Strong Buy':
      return 'High-conviction quality at a reasonable risk.';
    case 'Buy':
      return 'Solid fundamentals worth a closer look.';
    case 'Hold':
      return 'Mixed signals — no rush.';
    case 'Avoid':
      return 'Red flags outweigh the upside.';
    default:
      return 'Reviewed.';
  }
}

const PCT_KEYS = ['organic_growth', 'gross_margin', 'operating_margin', 'sbc_pct_revenue', 'shareholder_yield'];
const MONEY_KEYS = ['revenue', 'fcf', 'net_debt'];

/** Format a financial-metric value by its key (currency / percent / ratio). */
export function formatMetric(key: string, value: number | null | undefined): string {
  if (value === null || value === undefined) return '—';
  if (PCT_KEYS.includes(key)) return `${(value * 100).toFixed(1)}%`;
  if (MONEY_KEYS.includes(key)) {
    const sign = value < 0 ? '−' : '';
    const abs = Math.abs(value);
    return abs >= 1000 ? `${sign}$${(abs / 1000).toFixed(1)}B` : `${sign}$${abs.toFixed(0)}M`;
  }
  if (key === 'debt_to_ebitda') return `${value.toFixed(1)}x`;
  if (key === 'fcf_to_ni') return value.toFixed(2);
  return value.toFixed(1);
}

/** Whether a higher value is "better" for a metric (drives delta coloring). */
const HIGHER_IS_BETTER = new Set([
  'revenue', 'organic_growth', 'gross_margin', 'operating_margin', 'fcf', 'fcf_to_ni', 'shareholder_yield',
]);

/** 'good' | 'bad' | 'flat' for a metric's year-over-year move. */
export function changeDirection(key: string, delta: number | null | undefined): 'good' | 'bad' | 'flat' {
  if (!delta) return 'flat';
  const improved = delta > 0 ? HIGHER_IS_BETTER.has(key) : !HIGHER_IS_BETTER.has(key);
  return improved ? 'good' : 'bad';
}

/** Compact "2h ago" / "3d ago" relative time. */
export function relativeTime(ts: number): string {
  const diff = Date.now() - ts;
  const m = Math.floor(diff / 60000);
  if (m < 1) return 'just now';
  if (m < 60) return `${m}m ago`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h}h ago`;
  const d = Math.floor(h / 24);
  if (d < 30) return `${d}d ago`;
  return `${Math.floor(d / 30)}mo ago`;
}
