import { Feather } from '@expo/vector-icons';
import React from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { colors, radius, ratingColors, space, tabular, type } from '../theme';
import { relativeTime } from '../format';
import { Strategy, personalScore } from '../strategy';
import { TradeScore } from '../types';
import { WatchlistEntry } from '../watchlist';

function ratingColor(rating: string): string {
  return ratingColors[rating] ?? colors.textDim;
}

export default function WatchlistCard({
  entry,
  strategy,
  onPress,
  onLongPress,
}: {
  entry: WatchlistEntry;
  strategy: Strategy;
  onPress: () => void;
  onLongPress: () => void;
}) {
  // Recompute under the active lens when dimensions are stored; fall back to the
  // saved score/rating for older entries.
  const { score, rating } =
    entry.quality_score != null
      ? (() => {
          const p = personalScore(
            {
              quality_score: entry.quality_score!,
              value_score: entry.value_score,
              risk_score: entry.risk_score!,
            } as TradeScore,
            strategy
          );
          return { score: p.total, rating: p.rating };
        })()
      : { score: entry.score, rating: entry.rating };
  const tint = ratingColor(rating);
  return (
    <Pressable
      style={({ pressed }) => [styles.card, pressed && styles.pressed]}
      onPress={onPress}
      onLongPress={onLongPress}
      accessibilityRole="button"
      accessibilityLabel={`${entry.companyName}, score ${score.toFixed(0)}, ${rating}. Long-press to remove.`}
    >
      <View style={[styles.scoreBlock, { borderColor: tint }]}>
        <Text style={[styles.score, { color: tint }]}>{score.toFixed(0)}</Text>
      </View>
      <View style={styles.body}>
        <Text style={styles.company} numberOfLines={1}>
          {entry.companyName}
        </Text>
        <Text style={styles.meta} numberOfLines={1}>
          <Text style={styles.ticker}>{entry.ticker}</Text>
          <Text style={{ color: tint }}>{`  ·  ${rating}`}</Text>
          <Text style={styles.dim}>{`  ·  ${relativeTime(entry.analyzedAt)}`}</Text>
        </Text>
      </View>
      <Feather name="chevron-right" size={20} color={colors.textFaint} />
    </Pressable>
  );
}

const styles = StyleSheet.create({
  card: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: space.md,
    backgroundColor: colors.surface,
    borderRadius: radius.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: space.md,
    marginBottom: space.sm,
  },
  pressed: { opacity: 0.9, transform: [{ scale: 0.99 }] },
  scoreBlock: {
    width: 52,
    height: 52,
    borderRadius: radius.md,
    borderWidth: 1.5,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: colors.surfaceAlt,
  },
  score: { ...tabular, fontSize: 22, fontWeight: '800' },
  body: { flex: 1 },
  company: { fontSize: 16, fontWeight: '700', color: colors.text },
  meta: { fontSize: 13, marginTop: 2 },
  ticker: { ...type.caps, color: colors.accent, fontSize: 12 },
  dim: { color: colors.textDim },
});
