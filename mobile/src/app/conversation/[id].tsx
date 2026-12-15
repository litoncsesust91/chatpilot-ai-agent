import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, KeyboardAvoidingView, Platform, Pressable, RefreshControl, ScrollView, StyleSheet, Text, TextInput, View } from "react-native";
import { router, useLocalSearchParams } from "expo-router";
import * as Crypto from "expo-crypto";
import { ApiError, type ConversationDetail } from "../../lib/api";
import { colors } from "../../lib/theme";
import { useAuth } from "../../providers/auth-provider";
import { Card, InlineError, Page, PrimaryButton } from "../../components/ui";

export default function ConversationScreen() {
  const params = useLocalSearchParams<{ id: string }>();
  const conversationId = params.id;
  const { request } = useAuth();
  const [conversation, setConversation] = useState<ConversationDetail | null>(null);
  const [draftContent, setDraftContent] = useState<Record<string, string>>({});
  const [reply, setReply] = useState("");
  const [busy, setBusy] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [feedback, setFeedback] = useState<Record<string, "helpful" | "not_helpful">>({});
  const draftKey = useRef<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      setConversation(await request<ConversationDetail>(`/api/conversations/${encodeURIComponent(conversationId)}`));
      setError("");
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : "Could not load this conversation.");
    } finally {
      setBusy(false);
      setRefreshing(false);
    }
  }, [conversationId, request]);

  // This starts an asynchronous request; state changes only after the network response.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { void refresh(); }, [refresh]);

  function confirmDraft() {
    Alert.alert(
      "Create an AI draft?",
      "The conversation and relevant workspace knowledge will be sent to the AI provider configured for this service. This may use paid API credits.",
      [
        { text: "Cancel", style: "cancel" },
        { text: "Create draft", onPress: () => void createDraft() },
      ],
    );
  }

  async function createDraft() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await request<{ escalated: boolean; reason?: string }>(
        `/api/conversations/${encodeURIComponent(conversationId)}/draft`,
        { method: "POST", headers: { "Idempotency-Key": draftKey.current ?? (draftKey.current = Crypto.randomUUID()) } },
      );
      draftKey.current = null;
      if (result.escalated) setNotice(result.reason ?? "This question needs a human review.");
      else setNotice("Draft created. Review and edit it before approval.");
      await refresh();
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : "Could not create a draft.");
      if (reason instanceof ApiError && reason.status >= 400 && reason.status !== 409) draftKey.current = null;
      setBusy(false);
    }
  }

  async function saveDraft(messageId: string) {
    const content = draftContent[messageId]?.trim();
    if (!content) return;
    setBusy(true);
    setError("");
    try {
      await request(`/api/messages/${encodeURIComponent(messageId)}`, {
        method: "PATCH",
        body: JSON.stringify({ content }),
      });
      setNotice("Draft saved.");
      await refresh();
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : "Could not save the draft.");
      setBusy(false);
    }
  }

  function confirmApproval(messageId: string) {
    const sendsEmail = conversation?.channel === "email";
    Alert.alert(
      sendsEmail ? "Send this reply?" : "Approve this reply?",
      sendsEmail ? "This will send the approved reply to the customer by email." : "This marks the reply as approved in the demo conversation.",
      [
        { text: "Cancel", style: "cancel" },
        { text: sendsEmail ? "Send reply" : "Approve", onPress: () => void approveDraft(messageId) },
      ],
    );
  }

  async function approveDraft(messageId: string) {
    setBusy(true);
    setError("");
    try {
      await request(`/api/messages/${encodeURIComponent(messageId)}/send`, { method: "POST" });
      setNotice(conversation?.channel === "email" ? "Reply sent." : "Reply approved in the demo.");
      await refresh();
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : "Could not approve this reply.");
      setBusy(false);
    }
  }

  function confirmReply() {
    const sendsEmail = conversation?.channel === "email";
    Alert.alert(
      sendsEmail ? "Send your reply?" : "Save your simulated reply?",
      sendsEmail ? "This will send your message to the customer by email." : "This stores a reply in the demo conversation only.",
      [
        { text: "Cancel", style: "cancel" },
        { text: sendsEmail ? "Send reply" : "Save reply", onPress: () => void sendReply() },
      ],
    );
  }

  async function sendReply() {
    if (!reply.trim()) return;
    setBusy(true);
    setError("");
    try {
      await request(`/api/conversations/${encodeURIComponent(conversationId)}/messages`, {
        method: "POST",
        body: JSON.stringify({ content: reply.trim() }),
      });
      setReply("");
      setNotice(conversation?.channel === "email" ? "Reply sent." : "Simulated reply saved.");
      await refresh();
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : "Could not save your reply.");
      setBusy(false);
    }
  }

  async function closeConversation() {
    if (conversation?.status !== "open") return;
    Alert.alert("Close conversation?", "Closed conversations leave the open inbox.", [
      { text: "Cancel", style: "cancel" },
      { text: "Close", onPress: () => void doClose() },
    ]);
  }

  async function submitFeedback(messageId: string, value: "helpful" | "not_helpful") {
    try {
      await request(`/api/messages/${encodeURIComponent(messageId)}/feedback`, { method: "POST", body: JSON.stringify({ value }) });
      setFeedback((current) => ({ ...current, [messageId]: value }));
      setNotice("Thanks for the draft feedback.");
    } catch (reason) { setError(reason instanceof ApiError ? reason.message : "Could not save feedback."); }
  }

  function confirmRetry(messageId: string) {
    Alert.alert("Retry delivery?", "ChatPilot will try to send this queued reply again.", [
      { text: "Cancel", style: "cancel" },
      { text: "Retry", onPress: () => void retryDelivery(messageId) },
    ]);
  }

  async function retryDelivery(messageId: string) {
    setBusy(true); setError("");
    try {
      await request(`/api/messages/${encodeURIComponent(messageId)}/retry-delivery`, { method: "POST" });
      setNotice("Delivery retry started."); await refresh();
    } catch (reason) { setError(reason instanceof ApiError ? reason.message : "Could not retry delivery."); setBusy(false); }
  }

  async function doClose() {
    setBusy(true);
    try {
      await request(`/api/conversations/${encodeURIComponent(conversationId)}`, {
        method: "PATCH",
        body: JSON.stringify({ status: "closed" }),
      });
      router.back();
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : "Could not close this conversation.");
      setBusy(false);
    }
  }

  return (
    <Page>
      <KeyboardAvoidingView style={styles.flex} behavior={Platform.OS === "ios" ? "padding" : undefined}>
        <View style={styles.topBar}>
          <Pressable style={styles.backButton} onPress={() => router.back()}><Text style={styles.backText}>‹ Inbox</Text></Pressable>
          {conversation?.status === "open" && <Pressable style={styles.closeButton} onPress={() => void closeConversation()} disabled={busy}><Text style={styles.closeText}>Close</Text></Pressable>}
        </View>
        <ScrollView
          style={styles.flex}
          contentContainerStyle={styles.content}
          refreshControl={<RefreshControl refreshing={refreshing} onRefresh={() => { setRefreshing(true); void refresh(); }} tintColor={colors.primary} />}
        >
          <View>
            <Text style={styles.title}>{conversation?.subject ?? "Conversation"}</Text>
            <Text style={styles.subtitle}>{conversation?.customer_name ?? ""}{conversation?.channel === "email" ? " · Email" : " · Demo conversation"}</Text>
          </View>
          {error ? <InlineError>{error}</InlineError> : null}
          {notice ? <Text accessibilityRole="status" style={styles.notice}>{notice}</Text> : null}
          {conversation?.status === "closed" && <Text style={styles.closedNotice}>This conversation is closed. It cannot be reopened from the mobile app.</Text>}
          {conversation?.messages.map((item) => {
            const isDraft = item.role === "agent" && item.status === "draft";
            const currentDraft = draftContent[item.id] ?? item.content;
            return (
              <Card key={item.id}>
                <View style={styles.messageHeader}>
                  <Text style={styles.role}>{item.role === "customer" ? conversation.customer_name : item.role === "human" ? "Your reply" : "ChatPilot draft"}</Text>
                  <Text style={styles.status}>{item.status.toUpperCase()}</Text>
                </View>
                {isDraft ? (
                  <>
                    <TextInput
                      value={currentDraft}
                      onChangeText={(value) => setDraftContent((current) => ({ ...current, [item.id]: value }))}
                      multiline
                      maxLength={8000}
                      style={styles.draftInput}
                      accessibilityLabel="Edit AI draft"
                    />
                    <PrimaryButton label="Save draft edits" onPress={() => void saveDraft(item.id)} busy={busy} disabled={conversation.status !== "open" || currentDraft.trim() === item.content.trim()} />
                    <PrimaryButton label="Approve reply" onPress={() => confirmApproval(item.id)} disabled={busy || conversation.status !== "open"} />
                    {!!item.citations?.length && <View style={styles.citations}><Text style={styles.citationTitle}>Based on</Text>{item.citations.map((citation) => <Text key={citation.faq_id} style={styles.citation}>• {citation.question}</Text>)}</View>}
                  </>
                ) : <Text style={styles.messageText}>{item.content}</Text>}
                {item.delivery_error_code ? <Text style={styles.deliveryError}>Delivery issue: {item.delivery_error_code}</Text> : null}
                {item.role === "agent" && item.status !== "draft" && <View style={styles.feedbackRow}><Text style={styles.feedbackLabel}>Was this draft helpful?</Text>{(["helpful", "not_helpful"] as const).map((value) => <Pressable key={value} accessibilityRole="button" accessibilityState={{ selected: feedback[item.id] === value }} style={[styles.feedbackButton, feedback[item.id] === value && styles.feedbackSelected]} onPress={() => void submitFeedback(item.id, value)}><Text style={styles.feedbackText}>{value === "helpful" ? "Helpful" : "Needs work"}</Text></Pressable>)}</View>}
                {(item.role === "agent" || item.role === "human") && item.status === "queued" && <PrimaryButton label="Retry delivery" busy={busy} onPress={() => confirmRetry(item.id)} />}
              </Card>
            );
          })}
        </ScrollView>
        <View style={styles.composer}>
          <TextInput
            value={reply}
            onChangeText={setReply}
            placeholder="Write a human reply"
            multiline
            maxLength={20000}
            style={styles.replyInput}
            editable={conversation?.status === "open" && !busy}
          />
          <View style={styles.actions}>
            <PrimaryButton label="Draft with AI" onPress={confirmDraft} busy={busy} disabled={!conversation || conversation.status !== "open"} />
            <PrimaryButton label={conversation?.channel === "email" ? "Send reply" : "Save demo reply"} onPress={confirmReply} disabled={!reply.trim() || busy || conversation?.status !== "open"} />
          </View>
        </View>
      </KeyboardAvoidingView>
    </Page>
  );
}

const styles = StyleSheet.create({
  flex: { flex: 1 },
  content: { gap: 12, paddingBottom: 18 },
  topBar: { flexDirection: "row", justifyContent: "space-between", alignItems: "center", paddingBottom: 10 },
  backButton: { paddingVertical: 7, paddingRight: 15 },
  backText: { color: colors.primary, fontWeight: "800", fontSize: 15 },
  closeButton: { padding: 8 },
  closeText: { color: colors.muted, fontWeight: "700" },
  title: { color: colors.ink, fontWeight: "800", fontSize: 22, lineHeight: 28 },
  subtitle: { color: colors.muted, marginTop: 3 },
  notice: { color: colors.success, backgroundColor: "#e8f8f2", padding: 11, borderRadius: 9, overflow: "hidden" },
  messageHeader: { flexDirection: "row", justifyContent: "space-between", gap: 10 },
  role: { color: colors.ink, fontWeight: "800" },
  status: { color: colors.muted, fontSize: 10, fontWeight: "800" },
  messageText: { color: colors.ink, fontSize: 14, lineHeight: 21 },
  draftInput: { minHeight: 100, borderWidth: 1, borderColor: colors.line, borderRadius: 10, padding: 10, color: colors.ink, textAlignVertical: "top" },
  citations: { gap: 5, paddingTop: 5 },
  citationTitle: { color: colors.muted, fontSize: 11, fontWeight: "800", textTransform: "uppercase" },
  citation: { color: colors.primary, fontSize: 12 },
  deliveryError: { color: colors.danger, fontSize: 12 },
  closedNotice: { color: colors.muted, backgroundColor: colors.primarySoft, padding: 11, borderRadius: 9, overflow: "hidden" },
  feedbackRow: { flexDirection: "row", alignItems: "center", gap: 7, flexWrap: "wrap" },
  feedbackLabel: { color: colors.muted, fontSize: 12 }, feedbackButton: { paddingHorizontal: 9, paddingVertical: 6, borderRadius: 8, backgroundColor: colors.primarySoft }, feedbackSelected: { backgroundColor: "#d2f3e7" }, feedbackText: { color: colors.primary, fontSize: 11, fontWeight: "800" },
  composer: { borderTopWidth: 1, borderTopColor: colors.line, paddingTop: 12, gap: 10 },
  replyInput: { minHeight: 74, maxHeight: 150, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.surface, borderRadius: 11, padding: 11, color: colors.ink, textAlignVertical: "top" },
  actions: { flexDirection: "row", gap: 9 },
});

