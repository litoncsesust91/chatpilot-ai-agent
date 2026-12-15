import type { PropsWithChildren } from "react";
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { colors } from "../lib/theme";

export function Page({ children }: PropsWithChildren) {
  return <SafeAreaView style={styles.page}>{children}</SafeAreaView>;
}

export function Card({ children }: PropsWithChildren) {
  return <View style={styles.card}>{children}</View>;
}

export function PrimaryButton({ label, onPress, busy, disabled }: {
  label: string;
  onPress: () => void;
  busy?: boolean;
  disabled?: boolean;
}) {
  return (
    <Pressable style={[styles.primary, (busy || disabled) && styles.disabled]} onPress={onPress} disabled={busy || disabled}>
      {busy ? <ActivityIndicator color="white" /> : <Text style={styles.primaryLabel}>{label}</Text>}
    </Pressable>
  );
}

export function InlineError({ children }: PropsWithChildren) {
  return <Text accessibilityRole="alert" style={styles.error}>{children}</Text>;
}

export function EmptyState({ title, body }: { title: string; body: string }) {
  return (
    <View style={styles.empty}>
      <Text style={styles.emptyTitle}>{title}</Text>
      <Text style={styles.emptyBody}>{body}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  page: { flex: 1, backgroundColor: colors.background, padding: 16, gap: 14 },
  card: { backgroundColor: colors.surface, borderWidth: 1, borderColor: colors.line, borderRadius: 14, padding: 15, gap: 7 },
  primary: { minHeight: 46, borderRadius: 11, paddingHorizontal: 16, alignItems: "center", justifyContent: "center", backgroundColor: colors.primary },
  primaryLabel: { color: "white", fontWeight: "800", fontSize: 14 },
  disabled: { opacity: 0.65 },
  error: { color: colors.danger, backgroundColor: "#fff1f0", borderRadius: 10, padding: 12, overflow: "hidden" },
  empty: { alignItems: "center", padding: 28, gap: 7 },
  emptyTitle: { color: colors.ink, fontSize: 16, fontWeight: "800", textAlign: "center" },
  emptyBody: { color: colors.muted, lineHeight: 20, textAlign: "center" },
});

