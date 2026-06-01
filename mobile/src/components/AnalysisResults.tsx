import { Feather } from '@expo/vector-icons';
import React from 'react';
import { StyleSheet, Text, View } from 'react-native';

import ScoreGauge from './ScoreGauge';
import { AnalysisResult } from '../types';
import { colors, radius, ratingColors, space, tabular, type } from '../theme';

function ratingColor(rating: string): string {
  return ratingColors[rating] ?? colors.textDim;
}

function formatPercent(value?: number): string {
  if (value === undefined || value === null) return '—';
  return `${(value * 100).toFixed(1)}%`;
}

/** Money is stored in millions. Scale to $B above 1,000M, keep a sign for net cash. */
function formatCurrency(value?: number): string {
  if (value === undefined || value === null) return '—';
  const sign = value < 0 ? '−' : '';
  const abs = Math.abs(value);
  if (abs >= 1000) return `${sign}$${(abs / 1000).toFixed(1)}B`;
  return `${sign}$${abs.toFixed(0)}M`;
}

function formatNumber(value: number | undefined, decimals = 1, suffix = ''): string {
  if (value === undefined || value === null) return '—';
  return `${value.toFixed(decimals)}${suffix}`;
}

function ScoreBar({ label, value, max }: { label: string; value: number; max: number }) {
  const pct = Math.max(0, Math.min(100, (value / max) * 100));
  return (
    <View style={styles.scoreRow}>
      <Text style={styles.scoreLabel}>{label}</Text>
      <View style={styles.scoreTrack}>
        <View style={[styles.scoreFill, { width: `${pct}%` }]} />
      </View>
      <Text style={styles.scoreNumber}>
        {value.toFixed(1)}/{max}
      </Text>
    </View>
  );
}

function Metric({ label, value }: { label: string; value: string }) {
  const empty = value === '—';
  return (
    <View style={styles.metric}>
      <Text style={styles.metricLabel}>{label}</Text>
      <Text style={[styles.metricValue, empty && styles.metricValueEmpty]}>{value}</Text>
    </View>
  );
}

function CardHeader({ icon, title, tint }: { icon?: keyof typeof Feather.glyphMap; title: string; tint?: string }) {
  return (
    <View style={styles.cardHeader}>
      {icon && <Feather name={icon} size={15} color={tint ?? colors.textDim} />}
      <Text style={styles.cardTitle}>{title}</Text>
    </View>
  );
}

export default function AnalysisResults({ result }: { result: AnalysisResult }) {
  const { financial_metrics: m, risk_indicators: risks, trade_score: score } = result;
  const catalysts = result.catalyst_info?.catalysts ?? [];

  return (
    <View>
      {/* Company */}
      <View style={styles.companyHeader}>
        <Text style={styles.ticker}>{result.ticker}</Text>
        <Text style={styles.company}>{result.company_name}</Text>
        <Text style={styles.subhead}>
          {result.sector}
          {result.fiscal_year ? `  ·  FY ${result.fiscal_year}` : ''}
        </Text>
      </View>

      {/* Trade score */}
      <View style={styles.card}>
        <CardHeader icon="target" title="Trade Score" />
        <View style={styles.scoreHeader}>
          <ScoreGauge value={score.total_score} color={ratingColor(score.rating)} />
          <View style={styles.scoreHeaderRight}>
            <View style={[styles.ratingBadge, { borderColor: ratingColor(score.rating) }]}>
              <View style={[styles.ratingDot, { backgroundColor: ratingColor(score.rating) }]} />
              <Text style={[styles.ratingText, { color: ratingColor(score.rating) }]}>
                {score.rating}
              </Text>
            </View>
            <Text style={styles.ratingCaption}>Composite of catalyst, quality &amp; risk</Text>
          </View>
        </View>
        <ScoreBar label="CATALYST" value={score.catalyst_trend_score} max={40} />
        <ScoreBar label="QUALITY" value={score.quality_cash_score} max={35} />
        <ScoreBar label="RISK" value={score.risk_score} max={25} />
      </View>

      {/* Key takeaways */}
      {result.key_takeaways.length > 0 && (
        <View style={styles.card}>
          <CardHeader icon="check-circle" title="Key Takeaways" tint={colors.accent} />
          {result.key_takeaways.map((t, i) => (
            <View key={i} style={styles.bulletRow}>
              <Text style={styles.bulletMark}>›</Text>
              <Text style={styles.bullet}>{t}</Text>
            </View>
          ))}
        </View>
      )}

      {/* Financial metrics */}
      <View style={styles.card}>
        <CardHeader icon="bar-chart-2" title="Financial Metrics" />
        <View style={styles.metricsGrid}>
          <Metric label="REVENUE" value={formatCurrency(m.revenue)} />
          <Metric label="ORGANIC GROWTH" value={formatPercent(m.organic_growth)} />
          <Metric label="GROSS MARGIN" value={formatPercent(m.gross_margin)} />
          <Metric label="OPERATING MARGIN" value={formatPercent(m.operating_margin)} />
          <Metric label="FCF" value={formatCurrency(m.fcf)} />
          <Metric label="FCF / NI" value={formatNumber(m.fcf_to_ni, 2)} />
          <Metric label="DSO" value={formatNumber(m.dso, 0, ' days')} />
          <Metric label="CASH CONV. CYCLE" value={formatNumber(m.ccc, 0, ' days')} />
          <Metric label="NET DEBT" value={formatCurrency(m.net_debt)} />
          <Metric label="DEBT / EBITDA" value={formatNumber(m.debt_to_ebitda, 1, 'x')} />
          <Metric label="SBC % REVENUE" value={formatPercent(m.sbc_pct_revenue)} />
          <Metric label="SHAREHOLDER YIELD" value={formatPercent(m.shareholder_yield)} />
        </View>
      </View>

      {/* Red flags */}
      {risks.red_flags.length > 0 && (
        <View style={[styles.card, styles.riskCard]}>
          <CardHeader icon="alert-triangle" title="Red Flags" tint={colors.danger} />
          {risks.red_flags.map((flag, i) => (
            <View key={i} style={styles.bulletRow}>
              <Text style={[styles.bulletMark, { color: colors.danger }]}>›</Text>
              <Text style={styles.bullet}>{flag}</Text>
            </View>
          ))}
        </View>
      )}

      {/* Catalysts */}
      {catalysts.length > 0 && (
        <View style={styles.card}>
          <CardHeader icon="trending-up" title="Catalysts" tint={colors.accent} />
          {catalysts.map((c, i) => (
            <View key={i} style={styles.bulletRow}>
              <Text style={[styles.bulletMark, { color: colors.accent }]}>›</Text>
              <Text style={styles.bullet}>{c}</Text>
            </View>
          ))}
        </View>
      )}

      {/* AI insights */}
      {!!result.ai_insights && (
        <View style={styles.card}>
          <CardHeader icon="cpu" title="AI Analysis" />
          <Text style={styles.insights}>{result.ai_insights}</Text>
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  companyHeader: { marginBottom: space.lg },
  ticker: { ...type.caps, color: colors.accent, fontSize: 13, letterSpacing: 1.5 },
  company: { fontSize: 24, fontWeight: '800', color: colors.text, letterSpacing: -0.4, marginTop: 2 },
  subhead: { ...type.bodyDim, marginTop: space.xs },

  card: {
    backgroundColor: colors.surface,
    borderRadius: radius.lg,
    padding: space.lg,
    marginBottom: space.md,
    borderWidth: 1,
    borderColor: colors.border,
  },
  riskCard: { borderColor: 'rgba(255, 92, 108, 0.4)', backgroundColor: colors.dangerDim },
  cardHeader: { flexDirection: 'row', alignItems: 'center', gap: space.sm, marginBottom: space.lg },
  cardTitle: type.cardTitle,

  scoreHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: space.lg,
    marginBottom: space.xl,
  },
  scoreHeaderRight: { flex: 1, alignItems: 'flex-start' },
  ratingCaption: { ...type.bodyDim, fontSize: 12, marginTop: space.sm },
  ratingBadge: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: space.sm,
    paddingHorizontal: space.md,
    paddingVertical: space.sm,
    borderRadius: radius.pill,
    borderWidth: 1,
  },
  ratingDot: { width: 8, height: 8, borderRadius: radius.pill },
  ratingText: { fontWeight: '700', fontSize: 14, letterSpacing: 0.2 },

  scoreRow: { flexDirection: 'row', alignItems: 'center', marginBottom: space.md },
  scoreLabel: { ...type.caps, width: 92 },
  scoreTrack: {
    flex: 1,
    height: 6,
    backgroundColor: colors.surfaceAlt,
    borderRadius: radius.pill,
    overflow: 'hidden',
    marginHorizontal: space.sm,
  },
  scoreFill: { height: 6, backgroundColor: colors.accent, borderRadius: radius.pill },
  scoreNumber: { ...tabular, width: 56, fontSize: 12, color: colors.textDim, textAlign: 'right' },

  bulletRow: { flexDirection: 'row', gap: space.sm, marginBottom: space.sm },
  bulletMark: { ...tabular, color: colors.textDim, fontSize: 15, lineHeight: 22 },
  bullet: { flex: 1, ...type.body, fontSize: 14, lineHeight: 21 },

  metricsGrid: { flexDirection: 'row', flexWrap: 'wrap', marginHorizontal: -space.sm },
  metric: { width: '50%', paddingHorizontal: space.sm, marginBottom: space.lg },
  metricLabel: { ...type.caps, fontSize: 10, marginBottom: space.xs },
  metricValue: { ...tabular, fontSize: 17, fontWeight: '600', color: colors.text },
  metricValueEmpty: { color: colors.textFaint, fontWeight: '400' },

  insights: { ...type.body, fontSize: 14, color: colors.text, lineHeight: 22 },
});
