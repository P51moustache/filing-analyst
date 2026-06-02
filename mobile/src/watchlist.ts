import AsyncStorage from '@react-native-async-storage/async-storage';

import { AnalysisResult } from './types';

const KEY = 'filing-analyst.watchlist.v1';

/** A scored company the user is tracking. The full result is cached so revisits
 *  are instant and free (no re-analysis until the user asks). */
export interface WatchlistEntry {
  ticker: string;
  companyName: string;
  sector?: string;
  score: number;
  rating: string;
  // Raw score dimensions, so the displayed score/rating can be recomputed under
  // the user's chosen strategy lens without re-analyzing.
  quality_score?: number;
  value_score?: number | null;
  risk_score?: number;
  filingDate?: string;
  analyzedAt: number;
  result: AnalysisResult;
}

export async function loadWatchlist(): Promise<WatchlistEntry[]> {
  try {
    const raw = await AsyncStorage.getItem(KEY);
    return raw ? (JSON.parse(raw) as WatchlistEntry[]) : [];
  } catch {
    return [];
  }
}

async function persist(list: WatchlistEntry[]): Promise<void> {
  try {
    await AsyncStorage.setItem(KEY, JSON.stringify(list));
  } catch {
    // Best-effort: a failed write just means the watchlist isn't saved this time.
  }
}

/** Insert or replace the entry for a ticker, keeping the most-recent first. */
export async function upsertEntry(entry: WatchlistEntry): Promise<WatchlistEntry[]> {
  const list = await loadWatchlist();
  const next = [entry, ...list.filter((e) => e.ticker !== entry.ticker)];
  await persist(next);
  return next;
}

export async function removeEntry(ticker: string): Promise<WatchlistEntry[]> {
  const list = await loadWatchlist();
  const next = list.filter((e) => e.ticker !== ticker);
  await persist(next);
  return next;
}
