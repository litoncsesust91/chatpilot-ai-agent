import { useCallback, useEffect, useState } from "react";
import { Link } from "expo-router";
import { RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";
import { ApiError } from "../../lib/api";
import { colors } from "../../lib/theme";
import { useAuth } from "../../providers/auth-provider";
import { Card, EmptyState, InlineError, Page } from "../../components/ui";

export default function DashboardScreen() {
  const { profile, refreshProfile } = useAuth();
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState("");

  const refresh = useCallback(async () => {
    setRefreshing(true);
    try {
      await refreshProfile();
      setError("");
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : "Could not refresh your workspace.");
    } finally {
      setRefreshing(false);
    }
  }, [refreshProfile]);

  // Start the profile request after the screen mounts.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { void refresh(); }, [refresh]);

  const usage = profile?.usage;
  const used = usage?.drafts_used ?? 0;
  const limit = usage?.draft_limit ?? 0;
  const usagePercent = limit > 0 ? Math.min(100, (used / limit) * 100) : 0;

  return (
    <Page>
      <ScrollView
        contentContainerStyle={styles.content}
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={() => void refresh()} tintColor={colors.primary} />}
      >
        <View>
          <Text style={styles.eyebrow}>YOUR WORKSPACE</Text>
          <Text style={styles.title}>Good to see you{profile?.user.name ? `, ${profile.user.name.split(" ")[0]}` : ""}</Text>
          <Text style={styles.subtitle}>{profile?.workspace.name ?? "Support overview"}</Text>
        </View>
        {error ? <InlineError>{error}</InlineError> : null}
        {!profile ? (
          <Card><EmptyState title="Loading workspace" body="Your account and support activity will appear here." /></Card>
        ) : (
          <>
            <View style={styles.metrics}>
              <Card><Text style={styles.metricLabel}>Plan</Text><Text style={styles.metricValue}>{profile.plan.toUpperCase()}</Text></Card>
              <Card><Text style={styles.metricLabel}>Drafts this period</Text><Text style={styles.metricValue}>{used} / {limit}</Text></Card>
            </View>
            <Card>
              <Text style={styles.sectionTitle}>AI draft usage</Text>
              <View style={styles.progressTrack} accessibilityRole="progressbar" accessibilityValue={{ min: 0, max: limit, now: used }}>
                <View style={[styles.progressFill, { width: `${usagePercent}%` }]} />
              </View>
              <Text style={styles.muted}>{usage?.drafts_reserved ?? 0} draft requests currently processing</Text>
            </Card>

            <Card>
              <Text style={styles.sectionTitle}>Product value this period</Text>
              <View style={styles.valueGrid}>
                <Value label="Email conversations" value={usage?.value_metrics.email_conversations ?? 0} />
                <Value label="Approved AI replies" value={usage?.value_metrics.approved_ai_replies ?? 0} />
                <Value label="Helpful drafts" value={usage?.value_metrics.helpful_drafts ?? 0} />
                <Value label="Needs work" value={usage?.value_metrics.unhelpful_drafts ?? 0} />
              </View>
            </Card>

            <View style={styles.quickLinks}>
              <Link href="/(tabs)/inbox" style={styles.quickLink}>Open inbox</Link>
              <Link href="/(tabs)/knowledge" style={styles.quickLink}>Review knowledge</Link>
            </View>

            <View style={styles.sectionHeading}>
              <Text style={styles.sectionTitle}>Recent AI activity</Text>
              <Text style={styles.muted}>Content is not shown here</Text>
            </View>
            {usage?.recent_runs.length ? usage.recent_runs.slice(0, 8).map((run) => (
              <Card key={run.id}>
                <View style={styles.runHeading}>
                  <Text style={styles.runStatus}>{run.status.replaceAll("_", " ").toUpperCase()}</Text>
                  <Text style={styles.muted}>{new Date(run.created_at).toLocaleString()}</Text>
                </View>
                <Text style={styles.runModel}>{run.model}</Text>
                <Text style={styles.muted}>
                  {((run.prompt_tokens ?? 0) + (run.completion_tokens ?? 0)).toLocaleString()} tokens
                  {run.cost_usd === null ? " · Cost not reported" : ` · $${run.cost_usd.toFixed(4)}`}
                </Text>
              </Card>
            )) : <Card><EmptyState title="No AI runs yet" body="Create a draft from a conversation to see activity here." /></Card>}
          </>
        )}
      </ScrollView>
    </Page>
  );
}

function Value({ label, value }: { label: string; value: number }) {
  return <View style={styles.valueItem}><Text style={styles.valueNumber}>{value.toLocaleString()}</Text><Text style={styles.muted}>{label}</Text></View>;
}

const styles = StyleSheet.create({
  content: { gap: 14, paddingBottom: 28 },
  eyebrow: { color: colors.primary, fontWeight: "800", fontSize: 10, letterSpacing: 1.1 },
  title: { color: colors.ink, fontWeight: "800", fontSize: 25, marginTop: 4 },
  subtitle: { color: colors.muted, marginTop: 3 },
  metrics: { flexDirection: "row", gap: 10 },
  metricLabel: { color: colors.muted, fontSize: 12, fontWeight: "700" },
  metricValue: { color: colors.ink, fontSize: 20, fontWeight: "800" },
  sectionTitle: { color: colors.ink, fontSize: 16, fontWeight: "800" },
  progressTrack: { height: 10, overflow: "hidden", borderRadius: 6, backgroundColor: colors.line, marginVertical: 5 },
  progressFill: { height: "100%", borderRadius: 6, backgroundColor: colors.primary },
  muted: { color: colors.muted, fontSize: 12, lineHeight: 18 },
  valueGrid: { flexDirection: "row", flexWrap: "wrap", gap: 14, marginTop: 5 },
  valueItem: { width: "46%", gap: 2 },
  valueNumber: { color: colors.ink, fontSize: 20, fontWeight: "800" },
  quickLinks: { flexDirection: "row", gap: 10 },
  quickLink: { flex: 1, overflow: "hidden", borderRadius: 11, padding: 14, backgroundColor: colors.primarySoft, color: colors.primary, fontWeight: "800", textAlign: "center" },
  sectionHeading: { flexDirection: "row", justifyContent: "space-between", alignItems: "baseline", gap: 8 },
  runHeading: { flexDirection: "row", justifyContent: "space-between", alignItems: "center", gap: 8 },
  runStatus: { color: colors.primary, fontSize: 10, fontWeight: "800", letterSpacing: 0.5 },
  runModel: { color: colors.ink, fontWeight: "700" },
});
