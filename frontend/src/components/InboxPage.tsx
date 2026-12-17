import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { ApiError, api } from "../lib/api";
import {
  deliveryErrorText,
  deliveryNotice,
  inboxRefreshDelay,
  shouldMarkConversationRead,
} from "../lib/inbox";

type Summary = { id: string; customer_name: string; subject: string; status: string; channel: string; channel_account_id: string | null; channel_account_name: string | null; latest_message: string | null; unread_count: number };
type Message = { id: string; role: string; content: string; status: string; is_automatic_ack: boolean; delivery_error_code: string | null; citations: { faq_id: string; question: string; source?: string }[]; feedback: string | null; created_at: string };
type Detail = { id: string; customer_name: string; customer_email: string | null; channel: string; channel_account_id: string | null; channel_account_name: string | null; subject: string; status: string; unread_count: number; messages: Message[] };
type Page = { items: Summary[]; total: number; unread_total: number; page: number; page_size: number };
const PAGE_SIZE = 25;

export default function InboxPage() {
  const [items, setItems] = useState<Summary[]>([]);
  const [total, setTotal] = useState(0);
  const [unreadTotal, setUnreadTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<Detail | null>(null);
  const [reply, setReply] = useState("");
  const [customer, setCustomer] = useState("");
  const [subject, setSubject] = useState("");
  const [message, setMessage] = useState("");
  const [showNew, setShowNew] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [sendBusy, setSendBusy] = useState(false);
  const [draftBusy, setDraftBusy] = useState(false);
  const [editingDraft, setEditingDraft] = useState<string | null>(null);
  const [draftText, setDraftText] = useState("");
  const [channelFilter, setChannelFilter] = useState("all");
  const [searchInput, setSearchInput] = useState("");
  const [searchTerm, setSearchTerm] = useState("");
  const [lastSyncedAt, setLastSyncedAt] = useState<Date | null>(null);
  const syncInFlight = useRef(false);
  const sendInFlight = useRef(false);
  const replySubmission = useRef<{ conversationId: string; content: string; key: string } | null>(null);

  const refresh = useCallback(async () => {
    const query = new URLSearchParams({
      status: "open",
      page: String(page),
      page_size: String(PAGE_SIZE),
    });
    if (channelFilter !== "all") query.set("channel", channelFilter);
    if (searchTerm) query.set("search", searchTerm);
    const response = await api<Page>(`/api/conversations?${query}`);
    setItems(response.items);
    setTotal(response.total);
    setUnreadTotal(response.unread_total);
    const pageCount = Math.max(1, Math.ceil(response.total / PAGE_SIZE));
    if (page > pageCount) setPage(pageCount);
    return response.items;
  }, [channelFilter, page, searchTerm]);

  const pageCount = Math.max(1, Math.ceil(total / PAGE_SIZE));

  const selectedId = selected?.id;
  useEffect(() => {
    const sync = async () => {
      if (syncInFlight.current) return;
      syncInFlight.current = true;
      try {
        await refresh();
        if (selectedId) {
          const detail = await fetchConversation(selectedId);
          if (detail.status === "closed") {
            setSelected(null);
          } else {
            if (shouldMarkConversationRead(
              detail.unread_count,
              document.visibilityState === "visible",
              document.hasFocus(),
            )) {
              await markConversationRead(selectedId);
              detail.unread_count = 0;
              setItems((current) => current.map((item) => (
                item.id === selectedId ? { ...item, unread_count: 0 } : item
              )));
              await refresh();
            }
            setSelected(detail);
          }
        }
        setLastSyncedAt(new Date());
      } catch (reason) {
        setError(explain(reason));
      } finally {
        syncInFlight.current = false;
      }
    };
    const syncWhenActive = () => {
      if (document.visibilityState === "visible") void sync().finally(scheduleNextSync);
      else scheduleNextSync();
    };
    let timeout: number | undefined;
    const scheduleNextSync = () => {
      window.clearTimeout(timeout);
      const delay = inboxRefreshDelay(
        document.visibilityState === "visible",
        document.hasFocus(),
      );
      if (delay !== null) {
        timeout = window.setTimeout(() => {
          void sync().finally(scheduleNextSync);
        }, delay);
      }
    };
    void sync().finally(scheduleNextSync);
    window.addEventListener("focus", syncWhenActive);
    window.addEventListener("blur", scheduleNextSync);
    document.addEventListener("visibilitychange", syncWhenActive);
    return () => {
      window.clearTimeout(timeout);
      window.removeEventListener("focus", syncWhenActive);
      window.removeEventListener("blur", scheduleNextSync);
      document.removeEventListener("visibilitychange", syncWhenActive);
    };
  }, [refresh, selectedId]);

  useEffect(() => {
    const timeout = window.setTimeout(() => {
      setSearchTerm(searchInput.trim());
      setPage(1);
    }, 250);
    return () => window.clearTimeout(timeout);
  }, [searchInput]);

  async function openConversation(id: string) {
    try { setSelected(await loadConversation(id)); setError(""); await refresh(); }
    catch (reason) { setError(explain(reason)); }
  }

  async function loadConversation(id: string): Promise<Detail> {
    await markConversationRead(id);
    return fetchConversation(id);
  }

  async function markConversationRead(id: string): Promise<void> {
    await api(`/api/conversations/${id}/read`, { method: "POST" });
  }

  function fetchConversation(id: string): Promise<Detail> {
    return api<Detail>(`/api/conversations/${id}`);
  }

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setError("");
    try {
      const detail = await api<Detail>("/api/conversations", { method: "POST", body: JSON.stringify({ customer_name: customer, subject, first_message: message }) });
      await api(`/api/conversations/${detail.id}/read`, { method: "POST" });
      setCustomer(""); setSubject(""); setMessage(""); setShowNew(false); setSelected({ ...detail, unread_count: 0 });
      if (page !== 1) setPage(1);
      else await refresh();
    } catch (reason) { setError(explain(reason)); }
  }

  async function sendReply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!selected || sendInFlight.current) return;
    const content = reply.trim();
    if (
      !replySubmission.current
      || replySubmission.current.conversationId !== selected.id
      || replySubmission.current.content !== content
    ) {
      replySubmission.current = { conversationId: selected.id, content, key: crypto.randomUUID() };
    }
    const submission = replySubmission.current;
    sendInFlight.current = true;
    setSendBusy(true);
    try {
      const sent = await api<Message>(`/api/conversations/${selected.id}/messages`, {
        method: "POST",
        headers: { "Idempotency-Key": submission.key },
        body: JSON.stringify({ content }),
      });
      replySubmission.current = null;
      setNotice(deliveryNotice(
        sent.status,
        "Reply sent.",
        "Reply saved and queued. Check its delivery status in the conversation.",
        "Reply failed. Review the delivery error before sending another reply.",
      ));
      setReply(""); await openConversation(selected.id); await refresh();
    } catch (reason) { setError(explain(reason)); }
    finally {
      sendInFlight.current = false;
      setSendBusy(false);
    }
  }

  async function closeConversation() {
    if (!selected) return;
    try { await api(`/api/conversations/${selected.id}`, { method: "PATCH", body: JSON.stringify({ status: "closed" }) }); setSelected(null); await refresh(); }
    catch (reason) { setError(explain(reason)); }
  }

  async function generateDraft() {
    if (!selected) return;
    setDraftBusy(true); setError(""); setNotice("");
    try {
      const result = await api<{ escalated: boolean; reason?: string }>(`/api/conversations/${selected.id}/draft`, {
        method: "POST",
        headers: { "Idempotency-Key": crypto.randomUUID() },
      });
      if (result.escalated) setNotice(result.reason ?? "The agent escalated this question for human review.");
      await openConversation(selected.id);
    } catch (reason) { setError(explain(reason)); }
    finally { setDraftBusy(false); }
  }

  async function saveDraft(messageId: string) {
    try {
      await api(`/api/messages/${messageId}`, { method: "PATCH", body: JSON.stringify({ content: draftText }) });
      setEditingDraft(null); setDraftText(""); await openConversation(selected!.id);
    } catch (reason) { setError(explain(reason)); }
  }

  async function approveDraft(messageId: string) {
    try {
      const sent = await api<Message>(`/api/messages/${messageId}/send`, { method: "POST" });
      setNotice(deliveryNotice(
        sent.status,
        selected?.channel === "simulated" ? "Draft marked sent in demo mode." : "Approved reply sent.",
        "Approved reply is queued for delivery.",
        "Approved reply failed. Review the delivery error before sending another reply.",
      ));
      await openConversation(selected!.id);
    }
    catch (reason) { setError(explain(reason)); }
  }

  async function retryDelivery(messageId: string) {
    if (!selected) return;
    try {
      const result = await api<Message>(`/api/messages/${messageId}/retry-delivery`, { method: "POST" });
      setNotice(deliveryNotice(
        result.status,
        "Reply sent.",
        "Delivery is still queued. You can retry when the channel is available.",
        "Delivery failed. Review the error before sending another reply.",
      ));
      await openConversation(selected.id);
    } catch (reason) {
      setError(explain(reason));
      await openConversation(selected.id);
    }
  }

  async function feedback(messageId: string, value: "helpful" | "not_helpful") {
    try { await api(`/api/messages/${messageId}/feedback`, { method: "POST", body: JSON.stringify({ value }) }); await openConversation(selected!.id); }
    catch (reason) { setError(explain(reason)); }
  }

  const replyTooLong = selected?.channel === "instagram"
    ? new TextEncoder().encode(reply).length > 1000
    : selected?.channel === "whatsapp" && reply.length > 4096;

  return <div className="page-layout">
    <div className="page-title"><div><p className="eyebrow">SUPPORT WORKSPACE</p><h1>Inbox</h1><p>Find conversations across channels and reply from the account that received them.</p></div><button className="primary-button" onClick={() => setShowNew((value) => !value)}>＋ Simulate customer message</button></div>
    {error && <p className="form-error" role="alert">{error}</p>}{notice && <p className="form-success" role="status">{notice}</p>}
    {showNew && <form className="panel new-conversation" onSubmit={create}><div className="form-heading"><h2>New simulated conversation</h2><button type="button" className="quiet-button" onClick={() => setShowNew(false)}>Close</button></div><div className="new-conversation-fields"><label>Customer<input value={customer} onChange={(event) => setCustomer(event.target.value)} required maxLength={160} /></label><label>Subject<input value={subject} onChange={(event) => setSubject(event.target.value)} required maxLength={300} /></label><label className="full-field">First message<textarea value={message} onChange={(event) => setMessage(event.target.value)} required maxLength={20_000} rows={3} /></label></div><button className="primary-button">Create conversation</button></form>}
    <div className="inbox-layout">
      <section className="panel conversation-list" aria-label="Open conversations">
        <div className="list-heading"><h2>All channels</h2><span className="inbox-unread-total">{unreadTotal} unread</span><span className="live-sync" role="status"><i />Auto-updates{lastSyncedAt ? ` · ${lastSyncedAt.toLocaleTimeString()}` : ""}</span></div>
        <label className="inbox-search"><span className="sr-only">Search conversations</span><input value={searchInput} onChange={(event) => setSearchInput(event.target.value)} placeholder="Search customers, subjects, or messages" /><span aria-hidden="true">⌕</span></label>
        <nav className="channel-filters" aria-label="Filter conversations by channel">
          {["all", "email", "facebook", "instagram", "whatsapp", "simulated"].map((channel) => <button key={channel} type="button" className={channelFilter === channel ? "active" : ""} aria-pressed={channelFilter === channel} onClick={() => { setChannelFilter(channel); setPage(1); }}>{channelLabel(channel)}</button>)}
        </nav>
        {items.map((item) => <button className={`conversation-item ${selected?.id === item.id ? "active" : ""} ${item.unread_count ? "unread" : ""}`} key={item.id} onClick={() => void openConversation(item.id)}><strong>{item.customer_name}{item.unread_count > 0 && <span className="unread-indicator">{item.unread_count}</span>}</strong><span>{item.subject}</span><small><span className={`channel-badge ${item.channel}`}>{channelLabel(item.channel)}</span>{item.channel_account_name && <span className="account-label">{item.channel_account_name}</span>} · {item.latest_message || "No message"}</small></button>)}
        {!items.length && <p className="empty-list">No open conversations. Simulate one to explore the workflow.</p>}
        {pageCount > 1 && <nav className="conversation-pagination" aria-label="Conversation pages"><button type="button" onClick={() => setPage((current) => Math.max(1, current - 1))} disabled={page <= 1}>Previous</button><span>Page {page} of {pageCount} · {total} conversations</span><button type="button" onClick={() => setPage((current) => Math.min(pageCount, current + 1))} disabled={page >= pageCount}>Next</button></nav>}
      </section>
      <section className="panel thread-panel">
        {selected ? <>
          <header className="thread-heading"><div><h2>{selected.subject}</h2><span>{selected.customer_name}{selected.customer_email ? ` · ${selected.customer_email}` : ""}</span><p className="thread-channel"><span className={`channel-badge ${selected.channel}`}>{channelLabel(selected.channel)}</span>{selected.channel_account_name && <span>{selected.channel_account_name}</span>}</p></div><div className="thread-actions"><button className="quiet-button" onClick={() => void generateDraft()} disabled={draftBusy}>{draftBusy ? "Preparing draft…" : "✦ Draft with AI"}</button><button className="quiet-button" onClick={() => void closeConversation()}>Close conversation</button></div></header>
          <div className="message-thread">{selected.messages.map((item) => <article key={item.id} className={`message-bubble ${item.role} ${item.status}`}><span>{item.role === "customer" ? selected.customer_name : item.role === "human" ? `You · ${deliveryLabel(item.status)}` : `ChatPilot · ${item.is_automatic_ack ? "Automatic acknowledgment" : deliveryLabel(item.status)}`}</span>{editingDraft === item.id ? <><textarea aria-label="Edit AI draft" value={draftText} onChange={(event) => setDraftText(event.target.value)} rows={4} /><div className="draft-actions"><button onClick={() => void saveDraft(item.id)}>Save edit</button><button onClick={() => setEditingDraft(null)}>Cancel</button></div></> : <p>{item.content}</p>}{item.delivery_error_code && <small className="delivery-error">{deliveryErrorText(item.delivery_error_code)}</small>}{item.citations?.length > 0 && <div className="citation-list"><span>Based on</span>{item.citations.map((citation) => <small key={citation.faq_id}>{citation.question}</small>)}</div>}{(item.role === "agent" || item.role === "human") && <div className="draft-actions">{item.role === "agent" && item.status === "draft" && <><button onClick={() => { setEditingDraft(item.id); setDraftText(item.content); }}>Edit</button><button className="approve-action" onClick={() => void approveDraft(item.id)}>{selected.channel === "simulated" ? "Approve demo reply" : `Approve & send via ${channelLabel(selected.channel)}`}</button></>}{item.status === "queued" && <button className="approve-action" onClick={() => void retryDelivery(item.id)}>Retry delivery</button>}{item.role === "agent" && !item.is_automatic_ack && <><button onClick={() => void feedback(item.id, "helpful")}>Helpful</button><button onClick={() => void feedback(item.id, "not_helpful")}>Needs work</button></>}</div>}</article>)}</div>
          <form className="reply-form" onSubmit={sendReply}><label htmlFor="human-reply">Your reply</label><textarea id="human-reply" value={reply} onChange={(event) => setReply(event.target.value)} required maxLength={selected.channel === "instagram" ? 1000 : selected.channel === "whatsapp" ? 4096 : 20_000} rows={3} /><button className="primary-button" disabled={sendBusy || replyTooLong || !reply.trim()}>{sendBusy ? "Sending…" : selected.channel === "simulated" ? "Save simulated reply" : `Send via ${channelLabel(selected.channel)}`}</button><small>{selected.channel === "simulated" ? "Demo mode stores the reply without contacting a customer." : `Reply will be sent through ${selected.channel_account_name ?? channelLabel(selected.channel)}.${selected.channel === "instagram" ? ` ${new TextEncoder().encode(reply).length}/1,000 UTF-8 bytes.` : selected.channel === "whatsapp" ? ` ${reply.length}/4,096 characters.` : ""}`}</small></form>
        </> : <div className="empty-thread"><h2>Select a conversation</h2><p>Choose a customer message from the list or create a simulated one.</p></div>}
      </section>
    </div>
  </div>;
}

function explain(reason: unknown): string {
  return reason instanceof ApiError ? reason.message : "The inbox could not be loaded. Please try again.";
}

function deliveryLabel(status: string): string {
  if (status === "draft") return "Draft";
  if (status === "queued") return "Queued";
  if (status === "failed") return "Failed";
  return "Sent";
}

function channelLabel(channel: string): string {
  const labels: Record<string, string> = { all: "All", email: "Email", facebook: "Messenger", instagram: "Instagram", whatsapp: "WhatsApp", simulated: "Demo" };
  return labels[channel] ?? channel;
}
