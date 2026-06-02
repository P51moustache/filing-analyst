import { Feather } from '@expo/vector-icons';
import React from 'react';
import { StyleSheet, Text, View } from 'react-native';

import { colors, space, type } from '../theme';

/** Persistent "not financial advice" notice, shown wherever a rating appears. */
export default function Disclaimer() {
  return (
    <View style={styles.wrap}>
      <Feather name="info" size={12} color={colors.textFaint} />
      <Text style={styles.text}>
        For research and education only — not financial, investment, or trading advice.
        Scores are model- and data-driven and may be wrong. Do your own research.
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: {
    flexDirection: 'row',
    gap: space.sm,
    alignItems: 'flex-start',
    paddingHorizontal: space.xs,
    marginTop: space.lg,
  },
  text: { ...type.bodyDim, flex: 1, fontSize: 11, lineHeight: 16, color: colors.textFaint },
});
