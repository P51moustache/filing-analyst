import { Feather } from '@expo/vector-icons';
import React from 'react';
import { StyleSheet, Text, View } from 'react-native';

import { YoYComparison } from '../types';
import { changeDirection, formatMetric } from '../format';
import { colors, radius, space, tabular, type } from '../theme';

function dirColor(d: 'good' | 'bad' | 'flat'): string {
  return d === 'good' ? colors.accent : d === 'bad' ? colors.danger : colors.textDim;
}

export default function YoYView({ data }: { data: YoYComparison }) {
  const priorYear = data.prior?.filing_year;
  const delta = data.score_delta ?? 0;
  const up = delta > 0;
  const deltaColor = delta === 0 ? colors.textDim : up ? colors.accent : colors.danger;

  return (
    <View style={styles.card}>
      <View style={styles.head}>
        <Feather name="git-commit" size={15} color={colors.accent} />
        <Text style={styles.title}>
          What changed{priorYear ? ` since FY ${priorYear}` : ' vs. last year'}
        </Text>
      </View>

      {/* Score move */}
      <View style={styles.scoreRow}>
        <Text style={styles.scorePrior}>{data.prior?.score?.toFixed(1) ?? '—'}</Text>
        <Feather name="arrow-right" size={16} color={colors.textFaint} />
        <Text style={styles.scoreCurrent}>{data.current?.score?.toFixed(1) ?? '—'}</Text>
        <View style={[styles.deltaPill, { borderColor: deltaColor }]}>
          <Feather name={up ? 'arrow-up-right' : delta === 0 ? 'minus' : 'arrow-down-right'} size={13} color={deltaColor} />
          <Text style={[styles.deltaText, { color: deltaColor }]}>
            {delta > 0 ? '+' : ''}{delta.toFixed(1)}
          </Text>
        </View>
      </View>
      {data.rating_changed && (
        <Text style={styles.ratingChange}>
          Rating: {data.prior?.rating} → <Text style={{ color: colors.accent }}>{data.current?.rating}</Text>
        </Text>
      )}

      {/* Metric moves */}
      {!!data.metric_changes?.length && (
        <View style={styles.section}>
          <Text style={styles.sectionLabel}>Metrics</Text>
          {data.metric_changes.map((m) => {
            const dir = changeDirection(m.key, m.delta);
            return (
              <View key={m.key} style={styles.metricRow}>
                <Text style={styles.metricLabel}>{m.label}</Text>
                <Text style={styles.metricVals}>
                  <Text style={styles.metricPrior}>{formatMetric(m.key, m.prior)}</Text>
                  <Text style={styles.metricArrow}>{'  →  '}</Text>
                  <Text style={[styles.metricCurrent, { color: dirColor(dir) }]}>
                    {formatMetric(m.key, m.current)}
                  </Text>
                </Text>
              </View>
            );
          })}
        </View>
      )}

      {/* Risk factor changes */}
      {!!data.risk_flags_added?.length && (
        <View style={styles.section}>
          <Text style={[styles.sectionLabel, { color: colors.danger }]}>New risk factors</Text>
          {data.risk_flags_added.map((f, i) => (
            <View key={i} style={styles.flagRow}>
              <Feather name="plus" size={13} color={colors.danger} />
              <Text style={styles.flagText}>{f}</Text>
            </View>
          ))}
        </View>
      )}
      {!!data.risk_flags_removed?.length && (
        <View style={styles.section}>
          <Text style={[styles.sectionLabel, { color: colors.accent }]}>Resolved risk factors</Text>
          {data.risk_flags_removed.map((f, i) => (
            <View key={i} style={styles.flagRow}>
              <Feather name="minus" size={13} color={colors.accent} />
              <Text style={styles.flagText}>{f}</Text>
            </View>
          ))}
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    backgroundColor: colors.surface,
    borderRadius: radius.lg,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    padding: space.lg,
    marginBottom: space.md,
  },
  head: { flexDirection: 'row', alignItems: 'center', gap: space.sm, marginBottom: space.lg },
  title: type.cardTitle,

  scoreRow: { flexDirection: 'row', alignItems: 'center', gap: space.sm },
  scorePrior: { ...tabular, fontSize: 24, fontWeight: '700', color: colors.textDim },
  scoreCurrent: { ...tabular, fontSize: 32, fontWeight: '800', color: colors.text },
  deltaPill: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 2,
    borderWidth: 1,
    borderRadius: radius.pill,
    paddingHorizontal: space.sm,
    paddingVertical: 3,
    marginLeft: space.sm,
  },
  deltaText: { ...tabular, fontSize: 14, fontWeight: '700' },
  ratingChange: { ...type.bodyDim, marginTop: space.sm },

  section: { marginTop: space.lg },
  sectionLabel: { ...type.caps, marginBottom: space.sm },
  metricRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginBottom: space.sm },
  metricLabel: { ...type.caps, fontSize: 11, color: colors.textDim },
  metricVals: { fontSize: 14 },
  metricPrior: { ...tabular, color: colors.textFaint, fontSize: 13 },
  metricArrow: { color: colors.textFaint },
  metricCurrent: { ...tabular, fontWeight: '700', fontSize: 14 },

  flagRow: { flexDirection: 'row', gap: space.sm, marginBottom: space.xs, alignItems: 'flex-start' },
  flagText: { flex: 1, ...type.body, fontSize: 13, lineHeight: 19 },
});
