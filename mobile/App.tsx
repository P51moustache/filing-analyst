import { StatusBar } from 'expo-status-bar';
import * as DocumentPicker from 'expo-document-picker';
import * as Haptics from 'expo-haptics';
import { Feather } from '@expo/vector-icons';
import React, { useEffect, useRef, useState } from 'react';
import {
  ActivityIndicator,
  Alert,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import {
  SafeAreaProvider,
  useSafeAreaInsets,
} from 'react-native-safe-area-context';

import AsyncStorage from '@react-native-async-storage/async-storage';

import AnalysisResults from './src/components/AnalysisResults';
import ProgressBar from './src/components/ProgressBar';
import WatchlistCard from './src/components/WatchlistCard';
import YoYView from './src/components/YoYView';
import Disclaimer from './src/components/Disclaimer';
import {
  Strategy,
  STRATEGIES,
  DEFAULT_STRATEGY,
  loadStrategy,
  saveStrategy,
  personalScore,
} from './src/strategy';
import {
  API_BASE_URL,
  compareYoY,
  fetchByTicker,
  getStatus,
  startAnalysis,
  uploadFiling,
} from './src/api';
import {
  AnalysisResult,
  AnalysisStatus,
  AnalysisStatusResponse,
  PickedFile,
  YoYComparison,
} from './src/types';
import {
  WatchlistEntry,
  loadWatchlist,
  removeEntry,
  upsertEntry,
} from './src/watchlist';
import { colors, radius, space, tabular, type } from './src/theme';

const ACCEPTED_TYPES = ['application/pdf', 'text/html', 'text/plain'];
const POLL_INTERVAL_MS = 2000;
const MAX_CONSECUTIVE_ERRORS = 3;
const SUGGESTED = ['AAPL', 'NVDA', 'MSFT', 'AMZN'];

type Screen = 'home' | 'analyzing' | 'results' | 'settings';
const DISCLAIMER_KEY = 'filing-analyst.disclaimer-ack.v1';

function AppInner() {
  const insets = useSafeAreaInsets();
  const [screen, setScreen] = useState<Screen>('home');
  const [watchlist, setWatchlist] = useState<WatchlistEntry[]>([]);
  const [strategy, setStrategy] = useState<Strategy>(DEFAULT_STRATEGY);
  const [showDisclaimerBanner, setShowDisclaimerBanner] = useState(false);
  const [ticker, setTicker] = useState('');
  const [analysisId, setAnalysisId] = useState<string | null>(null);
  const [status, setStatus] = useState<AnalysisStatusResponse | null>(null);
  const [busy, setBusy] = useState(false); // fetching from EDGAR / uploading
  const [error, setError] = useState<string | null>(null);
  const [activeResult, setActiveResult] = useState<AnalysisResult | null>(null);
  const [isCached, setIsCached] = useState(false);
  const [yoy, setYoy] = useState<YoYComparison | null>(null);
  const [yoyLoading, setYoyLoading] = useState(false);
  const [yoyError, setYoyError] = useState<string | null>(null);

  const cancelled = useRef(false);
  const metaRef = useRef<{ ticker?: string; filingDate?: string }>({});
  const savedRef = useRef<string | null>(null);

  useEffect(() => {
    loadWatchlist().then(setWatchlist);
    loadStrategy().then(setStrategy);
    AsyncStorage.getItem(DISCLAIMER_KEY).then((v) => setShowDisclaimerBanner(!v));
    return () => {
      cancelled.current = true;
    };
  }, []);

  const ackDisclaimer = () => {
    setShowDisclaimerBanner(false);
    AsyncStorage.setItem(DISCLAIMER_KEY, '1').catch(() => {});
  };

  const chooseStrategy = (s: Strategy) => {
    Haptics.selectionAsync();
    setStrategy(s);
    saveStrategy(s.id);
    setScreen('home');
  };

  // Poll status while an analysis is running, tolerating transient failures.
  useEffect(() => {
    if (!analysisId) return;
    let consecutiveErrors = 0;
    const interval = setInterval(async () => {
      try {
        const next = await getStatus(analysisId);
        consecutiveErrors = 0;
        if (cancelled.current) return;
        setStatus(next);
        if (
          next.status === AnalysisStatus.COMPLETED ||
          next.status === AnalysisStatus.FAILED
        ) {
          clearInterval(interval);
        }
      } catch (err) {
        consecutiveErrors += 1;
        if (consecutiveErrors >= MAX_CONSECUTIVE_ERRORS && !cancelled.current) {
          setError(err instanceof Error ? err.message : 'Lost connection to the server');
          clearInterval(interval);
        }
      }
    }, POLL_INTERVAL_MS);
    return () => clearInterval(interval);
  }, [analysisId]);

  // React to terminal status: save to watchlist + navigate, or buzz on failure.
  useEffect(() => {
    if (!status) return;
    if (status.status === AnalysisStatus.COMPLETED && status.result) {
      const r = status.result;
      if (savedRef.current !== analysisId) {
        savedRef.current = analysisId;
        Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
        const entry: WatchlistEntry = {
          ticker: r.ticker,
          companyName: r.company_name,
          sector: r.sector,
          score: r.trade_score.total_score,
          rating: r.trade_score.rating,
          quality_score: r.trade_score.quality_score,
          value_score: r.trade_score.value_score,
          risk_score: r.trade_score.risk_score,
          filingDate: metaRef.current.filingDate,
          analyzedAt: Date.now(),
          result: r,
        };
        upsertEntry(entry).then(setWatchlist);
      }
      setActiveResult(r);
      setIsCached(false);
      setScreen('results');
    } else if (status.status === AnalysisStatus.FAILED) {
      Haptics.notificationAsync(Haptics.NotificationFeedbackType.Error);
    }
  }, [status, analysisId]);

  const beginAnalysis = (id: string) => {
    cancelled.current = false;
    savedRef.current = null;
    setAnalysisId(id);
    setStatus(null);
    setActiveResult(null);
    setIsCached(false);
    setYoy(null);
    setYoyError(null);
    setScreen('analyzing');
  };

  const analyzeTicker = async (raw: string, accession?: string) => {
    const t = raw.trim().toUpperCase();
    if (!t || busy) return;
    Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium);
    setBusy(true);
    setError(null);
    setStatus(null);
    setScreen('analyzing');
    metaRef.current = { ticker: t };
    try {
      const fetched = await fetchByTicker(t, accession);
      metaRef.current = { ticker: fetched.ticker, filingDate: fetched.filing_date };
      // Cache hit -> job is already completed; the poll will pick it up. Only kick
      // off the model run on a cache miss.
      if (!fetched.cached) {
        await startAnalysis(fetched.analysis_id);
      }
      beginAnalysis(fetched.analysis_id);
      setTicker('');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not fetch that filing');
      setScreen('home');
    } finally {
      setBusy(false);
    }
  };

  const loadYoY = async () => {
    if (!activeResult) return;
    Haptics.selectionAsync();
    setYoyLoading(true);
    setYoyError(null);
    setYoy(null);
    try {
      setYoy(await compareYoY(activeResult.ticker));
    } catch (err) {
      setYoyError(err instanceof Error ? err.message : 'Comparison failed');
    } finally {
      setYoyLoading(false);
    }
  };

  const analyzeFile = async () => {
    if (busy) return;
    const picked = await DocumentPicker.getDocumentAsync({
      type: ACCEPTED_TYPES,
      copyToCacheDirectory: true,
    });
    if (picked.canceled || picked.assets.length === 0) return;
    const asset = picked.assets[0];
    const file: PickedFile = {
      uri: asset.uri,
      name: asset.name,
      mimeType: asset.mimeType ?? 'application/octet-stream',
    };
    Haptics.selectionAsync();
    setBusy(true);
    setError(null);
    setStatus(null);
    setScreen('analyzing');
    metaRef.current = {};
    try {
      const uploaded = await uploadFiling(file);
      await startAnalysis(uploaded.analysis_id);
      beginAnalysis(uploaded.analysis_id);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Upload failed');
      setScreen('home');
    } finally {
      setBusy(false);
    }
  };

  const openEntry = (entry: WatchlistEntry) => {
    Haptics.selectionAsync();
    cancelled.current = true;
    setAnalysisId(null);
    setStatus(null);
    setActiveResult(entry.result);
    setIsCached(true);
    setError(null);
    setYoy(null);
    setYoyError(null);
    setScreen('results');
  };

  const removeFromWatchlist = (entry: WatchlistEntry) => {
    Alert.alert(`Remove ${entry.ticker}?`, `${entry.companyName} will be removed from your watchlist.`, [
      { text: 'Cancel', style: 'cancel' },
      {
        text: 'Remove',
        style: 'destructive',
        onPress: () => removeEntry(entry.ticker).then(setWatchlist),
      },
    ]);
  };

  const goHome = () => {
    cancelled.current = true;
    setScreen('home');
    setAnalysisId(null);
    setStatus(null);
    setActiveResult(null);
    setError(null);
    setIsCached(false);
    setYoy(null);
    setYoyError(null);
  };

  const isFailed = status?.status === AnalysisStatus.FAILED;
  const lensScore = (e: WatchlistEntry): number =>
    e.quality_score != null
      ? personalScore(
          { quality_score: e.quality_score, value_score: e.value_score, risk_score: e.risk_score } as any,
          strategy
        ).total
      : e.score;
  const sorted = [...watchlist].sort((a, b) => lensScore(b) - lensScore(a));

  return (
    <KeyboardAvoidingView
      style={styles.root}
      behavior={Platform.OS === 'ios' ? 'padding' : undefined}
    >
      <StatusBar style="light" />

      <View style={[styles.header, { paddingTop: insets.top + space.md }]}>
        <View style={styles.headerRow}>
          {screen !== 'home' ? (
            <Pressable
              onPress={goHome}
              style={({ pressed }) => [styles.backRow, pressed && styles.pressed]}
              accessibilityRole="button"
              accessibilityLabel="Back to watchlist"
            >
              <Feather name="chevron-left" size={20} color={colors.accent} />
              <Text style={styles.backText}>Watchlist</Text>
            </Pressable>
          ) : (
            <View>
              <Text style={styles.wordmark}>FILING ANALYST</Text>
              <Text style={styles.tagline}>10-K INTELLIGENCE</Text>
            </View>
          )}
          {screen === 'home' && (
            <Pressable
              onPress={() => { Haptics.selectionAsync(); setScreen('settings'); }}
              style={({ pressed }) => [styles.gearBtn, pressed && styles.pressed]}
              accessibilityRole="button"
              accessibilityLabel="Strategy settings"
            >
              <Feather name="sliders" size={16} color={colors.accent} />
              <Text style={styles.gearText}>{strategy.name}</Text>
            </Pressable>
          )}
        </View>
      </View>

      <ScrollView
        contentContainerStyle={[styles.scroll, { paddingBottom: insets.bottom + space.xxl }]}
        keyboardShouldPersistTaps="handled"
        showsVerticalScrollIndicator={false}
      >
        {!API_BASE_URL && screen === 'home' && (
          <View style={styles.banner}>
            <Feather name="alert-circle" size={16} color={colors.warn} />
            <Text style={styles.bannerText}>
              Couldn't detect the backend host. Set EXPO_PUBLIC_API_URL to your server address.
            </Text>
          </View>
        )}

        {screen === 'home' && showDisclaimerBanner && (
          <View style={styles.ackBanner}>
            <Text style={styles.ackText}>
              Filing Analyst is a research tool — not financial advice. Scores are model- and
              data-driven and can be wrong. Always do your own research.
            </Text>
            <Pressable
              onPress={ackDisclaimer}
              style={({ pressed }) => [styles.ackBtn, pressed && styles.pressed]}
              accessibilityRole="button"
              accessibilityLabel="Acknowledge disclaimer"
            >
              <Text style={styles.ackBtnText}>Got it</Text>
            </Pressable>
          </View>
        )}

        {/* HOME */}
        {screen === 'home' && (
          <View>
            <Text style={styles.label}>Analyze a company</Text>
            <View style={styles.searchRow}>
              <View style={styles.searchInputWrap}>
                <Feather name="search" size={16} color={colors.textFaint} />
                <TextInput
                  style={styles.searchInput}
                  placeholder="Ticker — e.g. AAPL"
                  placeholderTextColor={colors.textFaint}
                  selectionColor={colors.accent}
                  autoCapitalize="characters"
                  autoCorrect={false}
                  returnKeyType="search"
                  maxLength={6}
                  value={ticker}
                  editable={!busy}
                  onChangeText={setTicker}
                  onSubmitEditing={() => analyzeTicker(ticker)}
                />
              </View>
              <Pressable
                style={({ pressed }) => [
                  styles.goBtn,
                  (!ticker.trim() || busy) && styles.goBtnDisabled,
                  pressed && styles.pressed,
                ]}
                onPress={() => analyzeTicker(ticker)}
                disabled={!ticker.trim() || busy}
                accessibilityRole="button"
                accessibilityLabel="Analyze ticker"
              >
                <Feather
                  name="arrow-right"
                  size={20}
                  color={ticker.trim() && !busy ? colors.accentInk : colors.textFaint}
                />
              </Pressable>
            </View>

            <Pressable
              onPress={analyzeFile}
              disabled={busy}
              style={({ pressed }) => [styles.uploadLink, pressed && styles.pressed]}
              accessibilityRole="button"
              accessibilityLabel="Upload a filing instead"
            >
              <Feather name="upload" size={14} color={colors.textDim} />
              <Text style={styles.uploadLinkText}>or upload a filing (PDF · HTML · TXT)</Text>
            </Pressable>

            {!!error && (
              <View style={styles.inlineError}>
                <Feather name="alert-triangle" size={14} color={colors.danger} />
                <Text style={styles.errorText}>{error}</Text>
              </View>
            )}

            {/* Watchlist */}
            {sorted.length > 0 ? (
              <View style={styles.section}>
                <Text style={styles.label}>Watchlist · {sorted.length}</Text>
                {sorted.map((entry) => (
                  <WatchlistCard
                    key={entry.ticker}
                    entry={entry}
                    strategy={strategy}
                    onPress={() => openEntry(entry)}
                    onLongPress={() => removeFromWatchlist(entry)}
                  />
                ))}
                <Text style={styles.hint}>Tap to revisit · long-press to remove · scored with your {strategy.name} lens</Text>
              </View>
            ) : (
              <View style={styles.empty}>
                <View style={styles.emptyIcon}>
                  <Feather name="bar-chart-2" size={24} color={colors.accent} />
                </View>
                <Text style={styles.emptyTitle}>Build your watchlist</Text>
                <Text style={styles.emptyMsg}>
                  Analyze a company and it's saved here with its trade score. Tap one to start:
                </Text>
                <View style={styles.chips}>
                  {SUGGESTED.map((sym) => (
                    <Pressable
                      key={sym}
                      onPress={() => analyzeTicker(sym)}
                      disabled={busy}
                      style={({ pressed }) => [styles.chip, pressed && styles.pressed]}
                      accessibilityRole="button"
                      accessibilityLabel={`Analyze ${sym}`}
                    >
                      <Text style={styles.chipText}>{sym}</Text>
                    </Pressable>
                  ))}
                </View>
              </View>
            )}
          </View>
        )}

        {/* ANALYZING / FAILED */}
        {screen === 'analyzing' && !isFailed && (
          <View style={styles.analyzingCard}>
            <View style={styles.analyzingTop}>
              <ActivityIndicator color={colors.accent} />
              <Text style={styles.analyzingTitle}>
                {metaRef.current.ticker ? `Analyzing ${metaRef.current.ticker}` : 'Analyzing 10-K'}
              </Text>
            </View>
            <Text style={styles.analyzingPct}>{analysisId ? `${status?.progress ?? 0}%` : '···'}</Text>
            <ProgressBar progress={analysisId ? status?.progress ?? 0 : 6} />
            <Text style={styles.analyzingMsg}>
              {analysisId
                ? status?.message ?? 'Starting up'
                : 'Fetching the latest 10-K from SEC EDGAR…'}
            </Text>
          </View>
        )}

        {screen === 'analyzing' && isFailed && (
          <View style={styles.centered}>
            <View style={styles.failIconWrap}>
              <Feather name="alert-triangle" size={26} color={colors.danger} />
            </View>
            <Text style={styles.failTitle}>Analysis failed</Text>
            <Text style={styles.failMsg}>{status?.error ?? error ?? 'Unknown error'}</Text>
            <Pressable
              style={({ pressed }) => [styles.secondaryBtn, pressed && styles.pressed]}
              onPress={goHome}
              accessibilityRole="button"
              accessibilityLabel="Back to watchlist"
            >
              <Feather name="arrow-left" size={16} color={colors.accent} />
              <Text style={styles.secondaryBtnText}>Back to watchlist</Text>
            </Pressable>
          </View>
        )}

        {/* RESULTS */}
        {screen === 'results' && activeResult && (
          <View>
            <AnalysisResults result={activeResult} strategy={strategy} />

            {/* Year-over-year "what changed" */}
            {!yoy && !yoyLoading && (
              <Pressable
                style={({ pressed }) => [styles.yoyTrigger, pressed && styles.pressed]}
                onPress={loadYoY}
                accessibilityRole="button"
                accessibilityLabel="Compare to last year"
              >
                <Feather name="git-commit" size={16} color={colors.accent} />
                <Text style={styles.yoyTriggerText}>What changed vs. last year</Text>
              </Pressable>
            )}
            {yoyLoading && <ActivityIndicator color={colors.accent} style={{ marginVertical: space.lg }} />}
            {!!yoyError && (
              <View style={styles.inlineError}>
                <Feather name="alert-triangle" size={14} color={colors.danger} />
                <Text style={styles.errorText}>{yoyError}</Text>
              </View>
            )}
            {yoy?.status === 'ready' && <YoYView data={yoy} />}
            {yoy?.status === 'needs_analysis' && (
              <View style={styles.yoyNeeds}>
                <Text style={styles.yoyNeedsTitle}>Compare year-over-year</Text>
                <Text style={styles.yoyNeedsMsg}>
                  Last year's 10-K hasn't been analyzed yet. Analyze it once to unlock the
                  comparison — it's cached after, so this stays free.
                </Text>
                <Pressable
                  style={({ pressed }) => [styles.primaryBtn, pressed && styles.pressed]}
                  onPress={() => {
                    const n = yoy.needs?.find((x) => x.label === 'prior') ?? yoy.needs?.[0];
                    if (n) analyzeTicker(yoy.ticker, n.accession);
                  }}
                  accessibilityRole="button"
                  accessibilityLabel="Analyze last year"
                >
                  <Feather name="zap" size={16} color={colors.accentInk} />
                  <Text style={styles.primaryBtnText}>Analyze last year</Text>
                </Pressable>
              </View>
            )}

            {isCached && (
              <Pressable
                style={({ pressed }) => [styles.primaryBtn, pressed && styles.pressed]}
                onPress={() => analyzeTicker(activeResult.ticker)}
                accessibilityRole="button"
                accessibilityLabel="Re-analyze with the latest filing"
              >
                <Feather name="refresh-cw" size={16} color={colors.accentInk} />
                <Text style={styles.primaryBtnText}>Re-analyze latest filing</Text>
              </Pressable>
            )}
            <Pressable
              style={({ pressed }) => [styles.secondaryBtn, pressed && styles.pressed]}
              onPress={goHome}
              accessibilityRole="button"
              accessibilityLabel="Back to watchlist"
            >
              <Feather name="arrow-left" size={16} color={colors.accent} />
              <Text style={styles.secondaryBtnText}>Back to watchlist</Text>
            </Pressable>
            <Disclaimer />
          </View>
        )}

        {/* SETTINGS — strategy lens */}
        {screen === 'settings' && (
          <View>
            <Text style={styles.label}>Strategy lens</Text>
            <Text style={styles.settingsIntro}>
              The analysis stays the same — your lens decides how Quality, Value, and Risk
              roll up into the score and rating. Switch anytime; your watchlist re-scores instantly.
            </Text>
            {STRATEGIES.map((s) => {
              const active = s.id === strategy.id;
              return (
                <Pressable
                  key={s.id}
                  onPress={() => chooseStrategy(s)}
                  style={({ pressed }) => [styles.stratRow, active && styles.stratRowActive, pressed && styles.pressed]}
                  accessibilityRole="button"
                  accessibilityLabel={`${s.name} strategy`}
                >
                  <View style={styles.stratBody}>
                    <Text style={[styles.stratName, active && { color: colors.accent }]}>{s.name}</Text>
                    <Text style={styles.stratBlurb}>{s.blurb}</Text>
                    <Text style={styles.stratWeights}>
                      Quality {Math.round(s.weights.quality * 100)}% · Value {Math.round(s.weights.value * 100)}% · Risk {Math.round(s.weights.risk * 100)}%
                    </Text>
                  </View>
                  {active && <Feather name="check" size={18} color={colors.accent} />}
                </Pressable>
              );
            })}
            <Disclaimer />
          </View>
        )}

        {screen === 'home' && <Disclaimer />}
      </ScrollView>
    </KeyboardAvoidingView>
  );
}

export default function App() {
  return (
    <SafeAreaProvider>
      <AppInner />
    </SafeAreaProvider>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: colors.bg },
  header: {
    paddingHorizontal: space.lg,
    paddingBottom: space.md,
    borderBottomWidth: StyleSheet.hairlineWidth,
    borderBottomColor: colors.border,
  },
  headerRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  wordmark: type.wordmark,
  tagline: { ...type.caps, color: colors.accent, marginTop: 3 },
  backRow: { flexDirection: 'row', alignItems: 'center', gap: 2 },
  backText: { color: colors.accent, fontSize: 16, fontWeight: '600' },
  gearBtn: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: space.xs,
    paddingHorizontal: space.md,
    paddingVertical: space.sm,
    borderRadius: radius.pill,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.surface,
  },
  gearText: { ...type.caps, fontSize: 11, color: colors.accent },
  scroll: { padding: space.lg },

  ackBanner: {
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    padding: space.md,
    marginBottom: space.lg,
  },
  ackText: { ...type.bodyDim, fontSize: 12, lineHeight: 18 },
  ackBtn: { alignSelf: 'flex-start', marginTop: space.sm, paddingVertical: space.xs, paddingHorizontal: space.md, borderRadius: radius.sm, backgroundColor: colors.surfaceAlt },
  ackBtnText: { color: colors.accent, fontSize: 13, fontWeight: '700' },

  settingsIntro: { ...type.bodyDim, marginBottom: space.lg },
  stratRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: space.md,
    backgroundColor: colors.surface,
    borderRadius: radius.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: space.lg,
    marginBottom: space.sm,
  },
  stratRowActive: { borderColor: colors.accent },
  stratBody: { flex: 1 },
  stratName: { fontSize: 16, fontWeight: '700', color: colors.text },
  stratBlurb: { ...type.bodyDim, fontSize: 13, marginTop: 2 },
  stratWeights: { ...type.caps, fontSize: 10, color: colors.textFaint, marginTop: space.sm },

  banner: {
    flexDirection: 'row',
    gap: space.sm,
    backgroundColor: colors.warnDim,
    borderRadius: radius.md,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.warn,
    padding: space.md,
    marginBottom: space.lg,
  },
  bannerText: { flex: 1, color: colors.warn, fontSize: 13, lineHeight: 19 },

  label: { ...type.caps, marginBottom: space.sm },
  searchRow: { flexDirection: 'row', gap: space.sm },
  searchInputWrap: {
    flex: 1,
    flexDirection: 'row',
    alignItems: 'center',
    gap: space.sm,
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    paddingHorizontal: space.md,
  },
  searchInput: {
    flex: 1,
    paddingVertical: space.md,
    fontSize: 17,
    fontWeight: '700',
    letterSpacing: 1,
    color: colors.text,
  },
  goBtn: {
    width: 52,
    borderRadius: radius.md,
    backgroundColor: colors.accent,
    alignItems: 'center',
    justifyContent: 'center',
  },
  goBtnDisabled: { backgroundColor: colors.surfaceAlt },

  uploadLink: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: space.sm,
    paddingVertical: space.md,
    marginTop: space.sm,
  },
  uploadLinkText: { color: colors.textDim, fontSize: 13 },

  inlineError: { flexDirection: 'row', gap: space.xs, justifyContent: 'center', marginTop: space.sm },
  errorText: { color: colors.danger, fontSize: 14, flexShrink: 1 },

  section: { marginTop: space.xl },
  hint: { ...type.bodyDim, fontSize: 12, textAlign: 'center', marginTop: space.sm },

  empty: { alignItems: 'center', marginTop: space.xxl, paddingHorizontal: space.lg },
  emptyIcon: {
    width: 56,
    height: 56,
    borderRadius: radius.pill,
    backgroundColor: colors.accentDim,
    alignItems: 'center',
    justifyContent: 'center',
    marginBottom: space.md,
  },
  emptyTitle: { fontSize: 18, fontWeight: '700', color: colors.text },
  emptyMsg: { ...type.bodyDim, textAlign: 'center', marginTop: space.sm },
  chips: { flexDirection: 'row', flexWrap: 'wrap', justifyContent: 'center', gap: space.sm, marginTop: space.lg },
  chip: {
    paddingHorizontal: space.lg,
    paddingVertical: space.sm,
    borderRadius: radius.pill,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    backgroundColor: colors.surface,
  },
  chipText: { ...tabular, color: colors.text, fontSize: 14, fontWeight: '700' },

  primaryBtn: {
    flexDirection: 'row',
    gap: space.sm,
    backgroundColor: colors.accent,
    borderRadius: radius.md,
    paddingVertical: space.lg,
    alignItems: 'center',
    justifyContent: 'center',
    marginBottom: space.md,
  },
  primaryBtnText: { color: colors.accentInk, fontSize: 16, fontWeight: '800', letterSpacing: 0.2 },
  secondaryBtn: {
    flexDirection: 'row',
    gap: space.sm,
    paddingVertical: space.md,
    alignItems: 'center',
    justifyContent: 'center',
  },
  secondaryBtnText: { color: colors.accent, fontSize: 15, fontWeight: '600' },
  pressed: { opacity: 0.85, transform: [{ scale: 0.98 }] },

  yoyTrigger: {
    flexDirection: 'row',
    gap: space.sm,
    alignItems: 'center',
    justifyContent: 'center',
    paddingVertical: space.md,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    backgroundColor: colors.surface,
    marginBottom: space.md,
  },
  yoyTriggerText: { color: colors.accent, fontSize: 15, fontWeight: '700' },
  yoyNeeds: {
    backgroundColor: colors.surface,
    borderRadius: radius.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: space.lg,
    marginBottom: space.md,
  },
  yoyNeedsTitle: { ...type.cardTitle, marginBottom: space.sm },
  yoyNeedsMsg: { ...type.bodyDim, marginBottom: space.lg },

  analyzingCard: {
    backgroundColor: colors.surface,
    borderRadius: radius.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: space.xl,
    marginTop: space.xl,
  },
  analyzingTop: { flexDirection: 'row', alignItems: 'center', gap: space.md },
  analyzingTitle: { fontSize: 18, fontWeight: '700', color: colors.text },
  analyzingPct: { ...tabular, fontSize: 44, fontWeight: '800', color: colors.text, marginVertical: space.md },
  analyzingMsg: { ...type.bodyDim, marginTop: space.md },

  centered: { alignItems: 'center', paddingVertical: 48 },
  failIconWrap: {
    width: 56,
    height: 56,
    borderRadius: radius.pill,
    backgroundColor: colors.dangerDim,
    alignItems: 'center',
    justifyContent: 'center',
    marginBottom: space.lg,
  },
  failTitle: { fontSize: 20, fontWeight: '700', color: colors.text },
  failMsg: { ...type.bodyDim, marginTop: space.sm, textAlign: 'center', paddingHorizontal: space.lg },
});
