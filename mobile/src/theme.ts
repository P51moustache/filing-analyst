import { Platform, TextStyle } from 'react-native';

/**
 * "Terminal" design system — a dark, bold, pro-instrument look for a 10-K
 * analysis tool. One sharp accent, near-black surfaces, monospace numerals.
 *
 * Everything in the app references these tokens; no raw hex in components.
 */

export const colors = {
  // Surfaces (darkest -> most elevated)
  bg: '#0B0E14',
  surface: '#141925',
  surfaceAlt: '#1B2230',
  // Hairlines / borders
  border: '#222A3A',
  borderStrong: '#2E3850',
  // Text
  text: '#E6EAF2',
  textDim: '#8A95AD',
  textFaint: '#5C6780',
  // Brand accent (electric green) + tints
  accent: '#16E0A3',
  accentDim: 'rgba(22, 224, 163, 0.12)',
  accentInk: '#04221A', // text/icons that sit ON the accent
  // Status
  danger: '#FF5C6C',
  dangerDim: 'rgba(255, 92, 108, 0.10)',
  warn: '#FFB020',
  warnDim: 'rgba(255, 176, 32, 0.10)',
} as const;

/** Trade-score rating -> accent color. */
export const ratingColors: Record<string, string> = {
  'Strong Buy': colors.accent,
  Buy: '#6CE0B0',
  Hold: colors.warn,
  Avoid: colors.danger,
};

/** 4-based spacing scale. Use these names, never one-off numbers. */
export const space = {
  xs: 4,
  sm: 8,
  md: 12,
  lg: 16,
  xl: 24,
  xxl: 32,
} as const;

export const radius = {
  sm: 8,
  md: 12,
  lg: 16,
  pill: 999,
} as const;

/** iOS gets true SF Mono via Menlo; Android falls back to its monospace. */
export const mono = Platform.select({ ios: 'Menlo', default: 'monospace' }) as string;

/** Numeric styling: monospace + tabular figures so columns of numbers align. */
export const tabular: TextStyle = {
  fontFamily: mono,
  fontVariant: ['tabular-nums'],
};

/** Type scale. `caps` is the mono, letter-spaced label voice used throughout. */
export const type = {
  wordmark: { fontFamily: mono, fontSize: 18, fontWeight: '700', letterSpacing: 1, color: colors.text } as TextStyle,
  title: { fontSize: 26, fontWeight: '800', color: colors.text, letterSpacing: -0.4 } as TextStyle,
  cardTitle: { fontSize: 15, fontWeight: '700', color: colors.text, letterSpacing: -0.2 } as TextStyle,
  body: { fontSize: 15, color: colors.text, lineHeight: 22 } as TextStyle,
  bodyDim: { fontSize: 14, color: colors.textDim, lineHeight: 21 } as TextStyle,
  caps: {
    fontFamily: mono,
    fontSize: 11,
    fontWeight: '600',
    letterSpacing: 1.2,
    color: colors.textFaint,
    textTransform: 'uppercase',
  } as TextStyle,
} as const;

/** Spring config for press/scale micro-interactions (iOS feel). */
export const spring = { damping: 16, stiffness: 180, mass: 0.6 } as const;
