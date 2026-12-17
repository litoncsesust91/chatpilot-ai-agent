import { useCallback, useEffect, useRef, useState } from "react";
import { Modal, Pressable, RefreshControl, ScrollView, StyleSheet, Text, TextInput, View } from "react-native";
import { router } from "expo-router";
import { ApiError, type ConversationSummary } from "../../lib/api";
import { colors } from "../../lib/theme";
import { useAuth } from "../../providers/auth-provider";
import { Card, EmptyState, InlineError, Page, PrimaryButton } from "../../components/ui";

type ConversationPage = { items: ConversationSummary[]; total: number; page: number; page_size: number };

export default function InboxScreen() {
  const { request } = useAuth();
  const [items, setItems] = useState<ConversationSummary[]>([]);
  const [status, setStatus] = useState<"open" | "closed">("open");
  const [page, setPage] = useState(1);
  const [total, setTotal] = useState(0);
  const [searchInput, setSearchInput] = useState("");
  const [searchTerm, setSearchTerm] = useState("");
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [showCreate, setShowCreate] = useState(false);
  const [customerName, setCustomerName] = useState("");
  const [subject, setSubject] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const requestSequence = useRef(0);

  const refresh = useCallback(async (nextPage = 1, append = false) => {
    const requestId = ++requestSequence.current;
    try {
      const search = searchTerm ? `&search=${encodeURIComponent(searchTerm)}` : "";
      const result = await request<ConversationPage>(`/api/conversations?status=${status}&page=${nextPage}&page_size=25${search}`);
      if (requestId !== requestSequence.current) return;
      setItems((current) => append ? [...current, ...result.items] : result.items);
      setPage(result.page);
      setTotal(result.total);
      setError("");
    } catch (reason) {
      if (requestId === requestSequence.current) {
        setError(reason instanceof ApiError ? reason.message : "Could not load conversations.");
      }
    } finally {
      if (requestId === requestSequence.current) {
        setLoading(false);
        setRefreshing(false);
      }
    }
  }, [request, searchTerm, status]);

  // This starts an asynchronous request; state changes only after the network response.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { void refresh(); }, [refresh]);

  useEffect(() => {
    const timeout = setTimeout(() => {
      const nextTerm = searchInput.trim();
      if (nextTerm !== searchTerm) {
        setItems([]);
        setPage(1);
        setTotal(0);
        setLoading(true);
        setSearchTerm(nextTerm);
      }
    }, 250);
    return () => clearTimeout(timeout);
  }, [searchInput, searchTerm]);

  async function createConversation() {
    if (!customerName.trim() || !subject.trim() || !message.trim()) return;
    setBusy(true);
    setError("");
    try {
      const conversation = await request<{ id: string }>("/api/conversations", {
        method: "POST",
        body: JSON.stringify({ customer_name: customerName.trim(), subject: subject.trim(), first_message: message.trim() }),
      });
      setShowCreate(false);
      setCustomerName("");
      setSubject("");
      setMessage("");
      setStatus("open");
      await refresh();
      router.push({ pathname: "/conversation/[id]", params: { id: conversation.id } });
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : "Could not create the conversation.");
    } finally {
      setBusy(false);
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
            <Text style={styles.eyebrow}>SUPPORT WORKSPACE</Text>
            <Text style={styles.title}>Inbox</Text>
          </View>
          <Pressable style={styles.addButton} onPress={() => { setError(""); setShowCreate(true); }}>
            <Text style={styles.addButtonText}>＋ New test message</Text>
          </Pressable>
        </View>
        <Text style={styles.subtitle}>Review support conversations and approve replies.</Text>
        <View style={styles.searchField}>
          <TextInput
            accessibilityLabel="Search conversations"
            value={searchInput}
            onChangeText={setSearchInput}
            placeholder="Search customers, subjects, or messages"
            placeholderTextColor={colors.muted}
            autoCapitalize="none"
            returnKeyType="search"
            style={styles.searchInput}
          />
          {searchInput.length > 0 && <Pressable accessibilityRole="button" accessibilityLabel="Clear search" onPress={() => setSearchInput("")} hitSlop={8}>
            <Text style={styles.clearSearch}>Clear</Text>
          </Pressable>}
        </View>
        <View style={styles.filters} accessibilityRole="tablist" accessibilityLabel="Conversation status">
          {(["open", "closed"] as const).map((value) => (
            <Pressable
              key={value}
              accessibilityRole="tab"
              accessibilityState={{ selected: status === value }}
              style={[styles.filter, status === value && styles.filterSelected]}
              onPress={() => {
                if (status !== value) {
                  setItems([]);
                  setPage(1);
                  setTotal(0);
                  setStatus(value);
                }
              }}
            >
              <Text style={[styles.filterText, status === value && styles.filterTextSelected]}>
                {value === "open" ? "Open" : "Closed"}
              </Text>
            </Pressable>
          ))}
          <Text style={styles.total}>{total} conversations</Text>
        </View>
        {error ? <InlineError>{error}</InlineError> : null}
        {loading ? <Text style={styles.muted}>Loading conversations...</Text> : !error && searchTerm && items.length === 0 ? (
          <Card><EmptyState title="No matching conversations" body={`No ${status} conversations match "${searchTerm}". Try another search.`} /></Card>
        ) : items.length === 0 ? (
          <Card><EmptyState title={status === "open" ? "Your inbox is clear" : "No closed conversations"} body={status === "open" ? "New customer messages and demo conversations appear here." : "Closed conversations stay available here for reference."} /></Card>
        ) : items.map((item) => (
          <Pressable key={item.id} onPress={() => router.push({ pathname: "/conversation/[id]", params: { id: item.id } })}>
            <Card>
              <View style={styles.conversationHeading}>
                <Text style={styles.customer}>{item.customer_name}</Text>
                <Text style={styles.channel}>{item.channel === "email" ? "EMAIL" : "DEMO"}</Text>
              </View>
              <Text style={styles.subject}>{item.subject}</Text>
              <Text style={styles.preview} numberOfLines={2}>{item.latest_message ?? "No message"}</Text>
            </Card>
          </Pressable>
        ))}
        {items.length < total && <PrimaryButton label="Load more" busy={loadingMore} onPress={() => { setLoadingMore(true); void refresh(page + 1, true).finally(() => setLoadingMore(false)); }} />}
      </ScrollView>

      <Modal visible={showCreate} animationType="slide" transparent onRequestClose={() => setShowCreate(false)}>
        <View style={styles.modalBackdrop}>
          <View style={styles.modalCard}>
            <Text style={styles.modalTitle}>Simulate a customer message</Text>
            <TextInput style={styles.input} placeholder="Customer name" value={customerName} onChangeText={setCustomerName} maxLength={160} />
            <TextInput style={styles.input} placeholder="Subject" value={subject} onChangeText={setSubject} maxLength={300} />
            <TextInput style={[styles.input, styles.multiline]} placeholder="Customer's first message" value={message} onChangeText={setMessage} multiline maxLength={20000} />
            {error ? <InlineError>{error}</InlineError> : null}
            <PrimaryButton label="Create demo conversation" busy={busy} disabled={!customerName.trim() || !subject.trim() || !message.trim()} onPress={() => void createConversation()} />
            <Pressable style={styles.cancel} onPress={() => setShowCreate(false)}><Text style={styles.cancelText}>Cancel</Text></Pressable>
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
  subtitle: { color: colors.muted, marginBottom: 3 },
  searchField: { minHeight: 46, flexDirection: "row", alignItems: "center", gap: 8, borderWidth: 1, borderColor: colors.line, borderRadius: 11, backgroundColor: colors.surface, paddingHorizontal: 12 },
  searchInput: { flex: 1, minWidth: 0, minHeight: 44, paddingVertical: 8, color: colors.ink, fontSize: 14 },
  clearSearch: { color: colors.primary, fontSize: 12, fontWeight: "700" },
  muted: { color: colors.muted, paddingVertical: 12 },
  filters: { flexDirection: "row", alignItems: "center", gap: 8 },
  filter: { borderWidth: 1, borderColor: colors.line, borderRadius: 9, paddingHorizontal: 12, paddingVertical: 8, backgroundColor: colors.surface },
  filterSelected: { borderColor: colors.primary, backgroundColor: colors.primarySoft },
  filterText: { color: colors.muted, fontSize: 12, fontWeight: "700" },
  filterTextSelected: { color: colors.primary },
  total: { marginLeft: "auto", color: colors.muted, fontSize: 11 },
  addButton: { backgroundColor: colors.primarySoft, borderRadius: 10, paddingHorizontal: 12, paddingVertical: 10 },
  addButtonText: { color: colors.primary, fontSize: 12, fontWeight: "800" },
  conversationHeading: { flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
  customer: { color: colors.ink, fontWeight: "800", fontSize: 15 },
  channel: { color: colors.primary, fontSize: 10, fontWeight: "800", letterSpacing: 0.7 },
  subject: { color: colors.ink, fontWeight: "700", marginTop: 3 },
  preview: { color: colors.muted, fontSize: 13, lineHeight: 19, marginTop: 1 },
  modalBackdrop: { flex: 1, justifyContent: "flex-end", backgroundColor: "rgba(15,23,42,0.4)" },
  modalCard: { backgroundColor: colors.surface, borderTopLeftRadius: 22, borderTopRightRadius: 22, padding: 20, gap: 12 },
  modalTitle: { color: colors.ink, fontSize: 20, fontWeight: "800", marginBottom: 3 },
  input: { backgroundColor: "#fff", borderWidth: 1, borderColor: colors.line, borderRadius: 10, minHeight: 48, paddingHorizontal: 12, color: colors.ink },
  multiline: { minHeight: 100, paddingTop: 12, textAlignVertical: "top" },
  cancel: { alignItems: "center", paddingVertical: 9 },
  cancelText: { color: colors.muted, fontWeight: "700" },
});

