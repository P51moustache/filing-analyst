import React, { useEffect, useRef } from 'react';
import { Animated, Easing, StyleSheet, Text, View } from 'react-native';
import Svg, { Circle } from 'react-native-svg';

import { colors, tabular } from '../theme';

const AnimatedCircle = Animated.createAnimatedComponent(Circle);

/**
 * Circular gauge for the 0-100 trade score. The arc sweeps up on mount and is
 * tinted by the rating color; the score sits in the center in tabular mono.
 */
export default function ScoreGauge({
  value,
  max = 100,
  color,
  size = 132,
  strokeWidth = 12,
}: {
  value: number;
  max?: number;
  color: string;
  size?: number;
  strokeWidth?: number;
}) {
  const radius = (size - strokeWidth) / 2;
  const circumference = 2 * Math.PI * radius;
  const pct = Math.max(0, Math.min(1, value / max));
  const center = size / 2;

  const anim = useRef(new Animated.Value(0)).current;
  useEffect(() => {
    Animated.timing(anim, {
      toValue: pct,
      duration: 950,
      easing: Easing.out(Easing.cubic),
      useNativeDriver: false, // strokeDashoffset isn't native-drivable
    }).start();
  }, [pct, anim]);

  // anim 0->pct maps to a dash offset of full-circumference (empty) -> final.
  const strokeDashoffset = anim.interpolate({
    inputRange: [0, 1],
    outputRange: [circumference, 0],
  });

  return (
    <View style={{ width: size, height: size }}>
      <Svg width={size} height={size}>
        {/* Track */}
        <Circle
          cx={center}
          cy={center}
          r={radius}
          stroke={colors.surfaceAlt}
          strokeWidth={strokeWidth}
          fill="none"
        />
        {/* Progress — rotated so it starts at 12 o'clock */}
        <AnimatedCircle
          cx={center}
          cy={center}
          r={radius}
          stroke={color}
          strokeWidth={strokeWidth}
          fill="none"
          strokeLinecap="round"
          strokeDasharray={`${circumference} ${circumference}`}
          strokeDashoffset={strokeDashoffset}
          transform={`rotate(-90 ${center} ${center})`}
        />
      </Svg>
      <View style={styles.center} pointerEvents="none">
        <Text style={styles.value}>{value.toFixed(1)}</Text>
        <Text style={styles.max}>/{max}</Text>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  center: { ...StyleSheet.absoluteFillObject, alignItems: 'center', justifyContent: 'center' },
  value: { ...tabular, fontSize: 34, fontWeight: '800', color: colors.text },
  max: { ...tabular, fontSize: 12, color: colors.textFaint, marginTop: -2 },
});
