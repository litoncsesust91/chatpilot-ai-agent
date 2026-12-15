import { useCallback, useEffect, useState } from "react";
import { Alert, Modal, Pressable, RefreshControl, ScrollView, StyleSheet, Text, TextInput, View } from "react-native";
import { ApiError, type FAQ } from "../../lib/api";
import { colors } from "../../lib/theme";
import { useAuth } from "../../providers/auth-provider";
import { Card, EmptyState, InlineError, Page, PrimaryButton } from "../../components/ui";

type FAQPage = { items: FAQ[]; total: number; page: number; page_size: number };
const pageSize = 25;

export default function KnowledgeScreen() {
  const { request } = useAuth();
  const [items, setItems] = useState<FAQ[]>([]);
  const [page, setPage] = useState(1);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [showForm, setShowForm] = useState(false);
  const [editing, setEditing] = useState<string | null>(null);
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState("");
  const [tags, setTags] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const refresh = useCallback(async (nextPage = 1, append = false) => {
    try {
      const result = await request<FAQPage>(`/api/faqs?page=${nextPage}&page_size=${pageSize}`);
      setItems((current) => append ? [...current, ...result.items] : result.items);
      setPage(result.page);
      setTotal(result.total);
      setError("");
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : "Could not load knowledge.");
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [request]);

  // Load the first page after mounting.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { void refresh(); }, [refresh]);

  function beginCreate() {
    setEditing(null);
    setQuestion("");
    setAnswer("");
    setTags("");
    setError("");
    setShowForm(true);
  }

  function beginEdit(item: FAQ) {
    setEditing(item.id);
    setQuestion(item.question);
    setAnswer(item.answer);
    setTags(item.tags.join(", "));
    setError("");
    setShowForm(true);
  }

  async function saveFAQ() {
    if (!question.trim() || !answer.trim()) return;
    setBusy(true);
    setError("");
    setNotice("");
    const payload = {
      question: question.trim(),
      answer: answer.trim(),
      tags: [...new Set(tags.split(",").map((tag) => tag.trim()).filter(Boolean))],
    };
    try {
      await request(editing ? `/api/faqs/${encodeURIComponent(editing)}` : "/api/faqs", {
        method: editing ? "PATCH" : "POST",
        body: JSON.stringify(payload),
      });
      setShowForm(false);
      setNotice(editing ? "Knowledge entry updated." : "Knowledge entry added.");
      await refresh(page);
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : "Could not save this answer.");
    } finally {
      setBusy(false);
    }
  }

  function confirmDelete(item: FAQ) {
    Alert.alert("Delete this answer?", "Existing conversations and replies will remain unchanged.", [
      { text: "Cancel", style: "cancel" },
      { text: "Delete", style: "destructive", onPress: () => void deleteFAQ(item) },
    ]);
  }

  async function deleteFAQ(item: FAQ) {
    setError("");
    setNotice("");
    try {
      await request(`/api/faqs/${encodeURIComponent(item.id)}`, { method: "DELETE" });
      const nextPage = items.length === 1 && page > 1 ? page - 1 : page;
      setNotice("Knowledge entry deleted.");
      await refresh(nextPage);
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : "Could not delete this answer.");
    }
  }

  return (
    <Page>
      <ScrollView
        contentContainerStyle={styles.content}
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={() => { setRefreshing(true); void refresh(); }} tintColor={colors.primary} />}
      >
        <View style={styles.heading}>
          <View style={styles.headingCopy}>
            <Text style={styles.eyebrow}>WORKSPACE KNOWLEDGE</Text>
            <Text style={styles.title}>Knowledge</Text>
          </View>
          <Pressable style={styles.addButton} onPress={beginCreate}>
            <Text style={styles.addButtonText}>+ Add answer</Text>
          </Pressable>
        </View>
        <Text style={styles.subtitle}>Manage the approved answers used to ground support drafts.</Text>
        <Text style={styles.count}>{total} answers</Text>
        {error ? <InlineError>{error}</InlineError> : null}
        {notice ? <Text accessibilityRole="status" style={styles.notice}>{notice}</Text> : null}
        {loading ? <Text style={styles.muted}>Loading knowledge…</Text> : items.length === 0 ? (
          <Card><EmptyState title="No answers yet" body="Add common questions, business policies, and approved responses." /></Card>
        ) : items.map((item) => (
          <Card key={item.id}>
            <Text style={styles.question}>{item.question}</Text>
            <Text style={styles.answer}>{item.answer}</Text>
            {!!item.tags.length && <Text style={styles.tags}>{item.tags.join(" · ")}</Text>}
            <View style={styles.actions}>
              <Pressable accessibilityRole="button" style={styles.action} onPress={() => beginEdit(item)}><Text style={styles.actionText}>Edit</Text></Pressable>
              <Pressable accessibilityRole="button" style={[styles.action, styles.deleteAction]} onPress={() => confirmDelete(item)}><Text style={styles.deleteText}>Delete</Text></Pressable>
            </View>
          </Card>
        ))}
        {items.length < total && <PrimaryButton label="Load more answers" busy={loadingMore} onPress={() => { setLoadingMore(true); void refresh(page + 1, true).finally(() => setLoadingMore(false)); }} />}
      </ScrollView>

      <Modal visible={showForm} animationType="slide" transparent onRequestClose={() => setShowForm(false)}>
        <View style={styles.modalBackdrop}>
          <View style={styles.modalCard}>
            <Text style={styles.modalTitle}>{editing ? "Edit support answer" : "Add a support answer"}</Text>
            <TextInput style={styles.input} placeholder="Customer question" value={question} onChangeText={setQuestion} maxLength={500} accessibilityLabel="Customer question" />
            <TextInput style={[styles.input, styles.multiline]} placeholder="Approved answer" value={answer} onChangeText={setAnswer} multiline maxLength={20000} accessibilityLabel="Approved answer" />
            <TextInput style={styles.input} placeholder="Tags separated by commas" value={tags} onChangeText={setTags} maxLength={500} accessibilityLabel="Tags" />
            {!!error && <InlineError>{error}</InlineError>}
            <PrimaryButton label={editing ? "Save changes" : "Save answer"} busy={busy} disabled={!question.trim() || !answer.trim()} onPress={() => void saveFAQ()} />
            <Pressable style={styles.cancel} disabled={busy} onPress={() => setShowForm(false)}><Text style={styles.cancelText}>Cancel</Text></Pressable>
          </View>
        </View>
      </Modal>
    </Page>
  );
}

const styles = StyleSheet.create({
  content: { gap: 12, paddingBottom: 28 },
  heading: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 12 },
  headingCopy: { flex: 1 },
  eyebrow: { color: colors.primary, fontWeight: "800", fontSize: 10, letterSpacing: 1.1 },
  title: { color: colors.ink, fontWeight: "800", fontSize: 27, marginTop: 3 },
  subtitle: { color: colors.muted },
  count: { color: colors.muted, fontSize: 12 },
  muted: { color: colors.muted, paddingVertical: 12 },
  notice: { color: colors.success, backgroundColor: "#e8f8f2", padding: 11, borderRadius: 9, overflow: "hidden" },
  addButton: { backgroundColor: colors.primarySoft, borderRadius: 10, paddingHorizontal: 12, paddingVertical: 10 },
  addButtonText: { color: colors.primary, fontSize: 12, fontWeight: "800" },
  question: { color: colors.ink, fontWeight: "800", fontSize: 15, lineHeight: 21 },
  answer: { color: colors.muted, fontSize: 14, lineHeight: 21 },
  tags: { color: colors.primary, fontSize: 12, marginTop: 4 },
  actions: { flexDirection: "row", gap: 8, marginTop: 6 },
  action: { borderRadius: 8, backgroundColor: colors.primarySoft, paddingHorizontal: 12, paddingVertical: 8 },
  actionText: { color: colors.primary, fontSize: 12, fontWeight: "800" },
  deleteAction: { backgroundColor: "#fff1f0" },
  deleteText: { color: colors.danger, fontSize: 12, fontWeight: "800" },
  modalBackdrop: { flex: 1, justifyContent: "flex-end", backgroundColor: "rgba(15,23,42,0.4)" },
  modalCard: { backgroundColor: colors.surface, borderTopLeftRadius: 22, borderTopRightRadius: 22, padding: 20, gap: 12 },
  modalTitle: { color: colors.ink, fontSize: 20, fontWeight: "800", marginBottom: 3 },
  input: { backgroundColor: "#fff", borderWidth: 1, borderColor: colors.line, borderRadius: 10, minHeight: 48, paddingHorizontal: 12, color: colors.ink },
  multiline: { minHeight: 120, paddingTop: 12, textAlignVertical: "top" },
  cancel: { alignItems: "center", paddingVertical: 9 },
  cancelText: { color: colors.muted, fontWeight: "700" },
});
