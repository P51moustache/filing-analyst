import React, { useEffect, useRef } from 'react';
import { Animated, Easing, StyleSheet, View } from 'react-native';

import { colors, radius } from '../theme';

/** Determinate progress bar (0-100) that animates smoothly to each new value. */
export default function ProgressBar({ progress }: { progress: number }) {
  const anim = useRef(new Animated.Value(0)).current;
  const clamped = Math.max(0, Math.min(100, progress));

  useEffect(() => {
    Animated.timing(anim, {
      toValue: clamped,
      duration: 400,
      easing: Easing.out(Easing.quad),
      useNativeDriver: false, // width interpolation isn't native-drivable
    }).start();
  }, [clamped, anim]);

  const width = anim.interpolate({
    inputRange: [0, 100],
    outputRange: ['0%', '100%'],
  });

  return (
    <View style={styles.track}>
      <Animated.View style={[styles.fill, { width }]} />
    </View>
  );
}

const styles = StyleSheet.create({
  track: {
    width: '100%',
    height: 6,
    backgroundColor: colors.surfaceAlt,
    borderRadius: radius.pill,
    overflow: 'hidden',
  },
  fill: { height: 6, backgroundColor: colors.accent, borderRadius: radius.pill },
});
