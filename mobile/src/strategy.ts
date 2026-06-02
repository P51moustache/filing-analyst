import AsyncStorage from '@react-native-async-storage/async-storage';

import { TradeScore } from './types';

/**
 * A "strategy lens": how to weigh the objective Quality/Value/Risk dimensions
 * into a personal score + rating. The underlying analysis never changes — only
 * how it's rolled up — so switching lenses recomputes instantly, no re-analysis.
 */
export interface Strategy {
  id: string;
  name: string;
  blurb: string;
  weights: { quality: number; value: number; risk: number }; // sum to 1
}

export const STRATEGIES: Strategy[] = [
  { id: 'quality', name: 'Quality', blurb: 'Wonderful businesses first (Buffett / Jitta).', weights: { quality: 0.5, value: 0.25, risk: 0.25 } },
  { id: 'value', name: 'Value', blurb: 'Cheap and safe — price matters most.', weights: { quality: 0.25, value: 0.55, risk: 0.2 } },
  { id: 'growth', name: 'Growth', blurb: 'Pay up for great, growing businesses.', weights: { quality: 0.6, value: 0.1, risk: 0.3 } },
  { id: 'balanced', name: 'Balanced', blurb: 'An even split across all three.', weights: { quality: 0.4, value: 0.35, risk: 0.25 } },
  { id: 'conservative', name: 'Conservative', blurb: 'Capital preservation — risk-averse.', weights: { quality: 0.35, value: 0.25, risk: 0.4 } },
];

export const DEFAULT_STRATEGY = STRATEGIES[0];

const KEY = 'filing-analyst.strategy.v1';

export async function loadStrategy(): Promise<Strategy> {
  try {
    const id = await AsyncStorage.getItem(KEY);
    return STRATEGIES.find((s) => s.id === id) ?? DEFAULT_STRATEGY;
  } catch {
    return DEFAULT_STRATEGY;
  }
}

export async function saveStrategy(id: string): Promise<void> {
  try {
    await AsyncStorage.setItem(KEY, id);
  } catch {
    // best-effort
  }
}

/** Score dimensions (raw), normalized to 0-100. value may be absent (no price). */
function normalized(ts: TradeScore): { q: number; v: number | null; r: number } {
  return {
    q: (ts.quality_score / 50) * 100,
    v: ts.value_score == null ? null : (ts.value_score / 30) * 100,
    r: (ts.risk_score / 20) * 100,
  };
}

function ratingFor(total: number, qPct: number): string {
  if (total >= 78 && qPct >= 70) return 'Strong Buy';
  if (total >= 62) return 'Buy';
  if (total >= 48) return 'Hold';
  return 'Avoid';
}

/** Apply a strategy lens to the raw dimensions → personalized total + rating. */
export function personalScore(ts: TradeScore, strat: Strategy): { total: number; rating: string } {
  const { q, v, r } = normalized(ts);
  let { quality: wQ, value: wV, risk: wR } = strat.weights;

  if (v == null) {
    // No price -> redistribute the value weight across quality + risk.
    const denom = wQ + wR || 1;
    wQ += wV * (wQ / denom);
    wR += wV * (wR / denom);
    wV = 0;
  }

  const total = q * wQ + (v ?? 0) * wV + r * wR;
  return { total: Math.round(total), rating: ratingFor(total, q) };
}
