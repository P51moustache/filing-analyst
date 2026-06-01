import { StatusBar } from 'expo-status-bar';
import * as DocumentPicker from 'expo-document-picker';
import * as Haptics from 'expo-haptics';
import * as WebBrowser from 'expo-web-browser';
import { Feather } from '@expo/vector-icons';
import React, { useEffect, useRef, useState } from 'react';
import {
  ActivityIndicator,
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

import AnalysisResults from './src/components/AnalysisResults';
import ProgressBar from './src/components/ProgressBar';
import {
  API_BASE_URL,
  getStatus,
  reportUrl,
  startAnalysis,
  uploadFiling,
} from './src/api';
import {
  AnalysisStatus,
  AnalysisStatusResponse,
  PickedFile,
} from './src/types';
import { colors, radius, space, tabular, type } from './src/theme';

const ACCEPTED_TYPES = ['application/pdf', 'text/html', 'text/plain'];
const POLL_INTERVAL_MS = 2000;
const MAX_CONSECUTIVE_ERRORS = 3;

function AppInner() {
  const insets = useSafeAreaInsets();
  const [file, setFile] = useState<PickedFile | null>(null);
  const [customPrompt, setCustomPrompt] = useState('');
  const [analysisId, setAnalysisId] = useState<string | null>(null);
  const [status, setStatus] = useState<AnalysisStatusResponse | null>(null);
  const [isUploading, setIsUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Avoid a state update after the screen is reset/unmounted mid-poll.
  const cancelled = useRef(false);

  useEffect(() => {
    return () => {
      cancelled.current = true;
    };
  }, []);

  // Poll for status once an analysis is running, tolerating transient failures.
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

  const isAnalyzing =
    status?.status === AnalysisStatus.PROCESSING ||
    status?.status === AnalysisStatus.PENDING ||
    (!!analysisId && !status);
  const isDone = status?.status === AnalysisStatus.COMPLETED && !!status.result;
  const isFailed = status?.status === AnalysisStatus.FAILED || (!analysisId && !!error);

  // Fire a single haptic when the analysis resolves.
  useEffect(() => {
    if (status?.status === AnalysisStatus.COMPLETED) {
      Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
    } else if (status?.status === AnalysisStatus.FAILED) {
      Haptics.notificationAsync(Haptics.NotificationFeedbackType.Error);
    }
  }, [status?.status]);

  const pickFile = async () => {
    const result = await DocumentPicker.getDocumentAsync({
      type: ACCEPTED_TYPES,
      copyToCacheDirectory: true,
    });
    if (result.canceled || result.assets.length === 0) return;
    const asset = result.assets[0];
    Haptics.selectionAsync();
    setFile({
      uri: asset.uri,
      name: asset.name,
      mimeType: asset.mimeType ?? 'application/octet-stream',
    });
    setError(null);
  };

  const analyze = async () => {
    if (!file) return;
    Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium);
    setIsUploading(true);
    setError(null);
    try {
      const uploaded = await uploadFiling(file);
      await startAnalysis(uploaded.analysis_id, customPrompt.trim() || undefined);
      cancelled.current = false;
      setAnalysisId(uploaded.analysis_id);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Upload failed');
    } finally {
      setIsUploading(false);
    }
  };

  const openReport = () => {
    if (analysisId) {
      Haptics.selectionAsync();
      WebBrowser.openBrowserAsync(reportUrl(analysisId));
    }
  };

  const reset = () => {
    Haptics.selectionAsync();
    cancelled.current = true;
    setFile(null);
    setCustomPrompt('');
    setAnalysisId(null);
    setStatus(null);
    setError(null);
  };

  return (
    <KeyboardAvoidingView
      style={styles.root}
      behavior={Platform.OS === 'ios' ? 'padding' : undefined}
    >
      <StatusBar style="light" />

      {/* Header */}
      <View style={[styles.header, { paddingTop: insets.top + space.md }]}>
        <Text style={styles.wordmark}>FILING ANALYST</Text>
        <Text style={styles.tagline}>10-K INTELLIGENCE</Text>
      </View>

      <ScrollView
        contentContainerStyle={[styles.scroll, { paddingBottom: insets.bottom + space.xxl }]}
        keyboardShouldPersistTaps="handled"
        showsVerticalScrollIndicator={false}
      >
        {!API_BASE_URL && (
          <View style={styles.banner}>
            <Feather name="alert-circle" size={16} color={colors.warn} />
            <Text style={styles.bannerText}>
              Couldn't detect the backend host. Set EXPO_PUBLIC_API_URL to your
              machine's address, e.g. http://192.168.1.20:8000
            </Text>
          </View>
        )}

        {/* Upload */}
        {!analysisId && !isFailed && (
          <View>
            <Pressable
              style={({ pressed }) => [
                styles.dropzone,
                file && styles.dropzoneFilled,
                pressed && styles.pressed,
              ]}
              onPress={pickFile}
              disabled={isUploading}
              accessibilityRole="button"
              accessibilityLabel={
                file ? `Selected ${file.name}. Tap to choose a different file.` : 'Choose a 10-K file'
              }
            >
              <View style={[styles.dropIconWrap, file && styles.dropIconWrapFilled]}>
                <Feather
                  name={file ? 'file-text' : 'upload'}
                  size={22}
                  color={file ? colors.accent : colors.textDim}
                />
              </View>
              {file ? (
                <>
                  <Text style={styles.fileName} numberOfLines={1}>
                    {file.name}
                  </Text>
                  <Text style={styles.dropHint}>Tap to choose a different file</Text>
                </>
              ) : (
                <>
                  <Text style={styles.dropTitle}>Drop a 10-K filing</Text>
                  <Text style={styles.dropHint}>PDF · HTML · TXT</Text>
                </>
              )}
            </Pressable>

            <Text style={styles.label}>Focus · optional</Text>
            <TextInput
              style={styles.input}
              placeholder="e.g. semiconductor capacity and export controls"
              placeholderTextColor={colors.textFaint}
              selectionColor={colors.accent}
              value={customPrompt}
              onChangeText={setCustomPrompt}
              editable={!isUploading}
              multiline
            />

            <Pressable
              style={({ pressed }) => [
                styles.primaryBtn,
                (!file || isUploading) && styles.btnDisabled,
                pressed && styles.pressed,
              ]}
              onPress={analyze}
              disabled={!file || isUploading}
              accessibilityRole="button"
              accessibilityLabel="Analyze 10-K"
              accessibilityState={{ disabled: !file || isUploading, busy: isUploading }}
            >
              {isUploading ? (
                <ActivityIndicator color={colors.accentInk} />
              ) : (
                <>
                  <Feather
                    name="zap"
                    size={17}
                    color={file ? colors.accentInk : colors.textFaint}
                  />
                  <Text style={[styles.primaryBtnText, !file && styles.primaryBtnTextDisabled]}>
                    Analyze 10-K
                  </Text>
                </>
              )}
            </Pressable>

            {!!error && (
              <View style={styles.inlineError}>
                <Feather name="alert-triangle" size={14} color={colors.danger} />
                <Text style={styles.errorText}>{error}</Text>
              </View>
            )}
          </View>
        )}

        {/* Analyzing */}
        {isAnalyzing && (
          <View style={styles.analyzingCard}>
            <View style={styles.analyzingTop}>
              <ActivityIndicator color={colors.accent} />
              <Text style={styles.analyzingTitle}>Analyzing 10-K</Text>
            </View>
            <Text style={styles.analyzingPct}>{status?.progress ?? 0}%</Text>
            <ProgressBar progress={status?.progress ?? 0} />
            <Text style={styles.analyzingMsg}>{status?.message ?? 'Starting up'}</Text>
          </View>
        )}

        {/* Results */}
        {isDone && status?.result && (
          <View>
            <AnalysisResults result={status.result} />
            <Pressable
              style={({ pressed }) => [styles.primaryBtn, pressed && styles.pressed]}
              onPress={openReport}
              accessibilityRole="button"
              accessibilityLabel="Open Excel report"
            >
              <Feather name="download" size={17} color={colors.accentInk} />
              <Text style={styles.primaryBtnText}>Open Excel Report</Text>
            </Pressable>
            <Pressable
              style={({ pressed }) => [styles.secondaryBtn, pressed && styles.pressed]}
              onPress={reset}
              accessibilityRole="button"
              accessibilityLabel="Analyze another 10-K"
            >
              <Feather name="arrow-left" size={16} color={colors.accent} />
              <Text style={styles.secondaryBtnText}>Analyze another 10-K</Text>
            </Pressable>
          </View>
        )}

        {/* Failure */}
        {isFailed && (
          <View style={styles.centered}>
            <View style={styles.failIconWrap}>
              <Feather name="alert-triangle" size={26} color={colors.danger} />
            </View>
            <Text style={styles.failTitle}>Analysis failed</Text>
            <Text style={styles.failMsg}>{status?.error ?? error ?? 'Unknown error'}</Text>
            <Pressable
              style={({ pressed }) => [styles.secondaryBtn, pressed && styles.pressed]}
              onPress={reset}
              accessibilityRole="button"
              accessibilityLabel="Try again"
            >
              <Feather name="rotate-ccw" size={16} color={colors.accent} />
              <Text style={styles.secondaryBtnText}>Try again</Text>
            </Pressable>
          </View>
        )}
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
  wordmark: type.wordmark,
  tagline: {
    ...type.caps,
    color: colors.accent,
    marginTop: 3,
  },
  scroll: { padding: space.lg },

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

  dropzone: {
    backgroundColor: colors.surface,
    borderRadius: radius.lg,
    borderWidth: 1,
    borderColor: colors.border,
    paddingVertical: space.xl,
    paddingHorizontal: space.lg,
    alignItems: 'center',
    marginBottom: space.xl,
  },
  dropzoneFilled: { borderColor: colors.accent },
  dropIconWrap: {
    width: 52,
    height: 52,
    borderRadius: radius.md,
    backgroundColor: colors.surfaceAlt,
    alignItems: 'center',
    justifyContent: 'center',
    marginBottom: space.md,
  },
  dropIconWrapFilled: { backgroundColor: colors.accentDim },
  dropTitle: { fontSize: 16, fontWeight: '700', color: colors.text },
  dropHint: { ...type.bodyDim, color: colors.textFaint, marginTop: space.xs },
  fileName: {
    fontSize: 15,
    fontWeight: '600',
    color: colors.text,
    textAlign: 'center',
    paddingHorizontal: space.md,
  },

  label: { ...type.caps, marginBottom: space.sm },
  input: {
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: space.md,
    minHeight: 84,
    textAlignVertical: 'top',
    fontSize: 15,
    color: colors.text,
    marginBottom: space.xl,
  },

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
  primaryBtnTextDisabled: { color: colors.textFaint },
  btnDisabled: { backgroundColor: colors.surfaceAlt },
  secondaryBtn: {
    flexDirection: 'row',
    gap: space.sm,
    paddingVertical: space.md,
    alignItems: 'center',
    justifyContent: 'center',
  },
  secondaryBtnText: { color: colors.accent, fontSize: 15, fontWeight: '600' },
  pressed: { opacity: 0.9, transform: [{ scale: 0.98 }] },

  inlineError: { flexDirection: 'row', gap: space.xs, justifyContent: 'center', marginTop: space.sm },
  errorText: { color: colors.danger, fontSize: 14 },

  centered: { alignItems: 'center', paddingVertical: 48 },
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
