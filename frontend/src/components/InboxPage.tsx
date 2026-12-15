import { useCallback, useEffect, useState, type FormEvent } from "react";
import { ApiError, api } from "../lib/api";

type Summary = { id: string; customer_name: string; subject: string; status: string; channel: string; latest_message: string | null };
type Message = { id: string; role: string; content: string; status: string; delivery_error_code: string | null; citations: { faq_id: string; question: string }[]; feedback: string | null; created_at: string };
type Detail = { id: string; customer_name: string; customer_email: string | null; channel: string; subject: string; status: string; messages: Message[] };
type Page = { items: Summary[]; total: number };

export default function InboxPage() {
  const [items, setItems] = useState<Summary[]>([]);
  const [selected, setSelected] = useState<Detail | null>(null);
  const [reply, setReply] = useState("");
  const [customer, setCustomer] = useState("");
  const [subject, setSubject] = useState("");
  const [message, setMessage] = useState("");
  const [showNew, setShowNew] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [draftBusy, setDraftBusy] = useState(false);
  const [editingDraft, setEditingDraft] = useState<string | null>(null);
  const [draftText, setDraftText] = useState("");

  const refresh = useCallback(async () => {
    const response = await api<Page>("/api/conversations?status=open&page_size=100");
    setItems(response.items);
    if (selected && !response.items.some((item) => item.id === selected.id)) setSelected(null);
  }, [selected]);

  useEffect(() => { void refresh().catch((reason: unknown) => setError(explain(reason))); }, [refresh]);

  async function openConversation(id: string) {
    try { setSelected(await api<Detail>(`/api/conversations/${id}`)); setError(""); }
    catch (reason) { setError(explain(reason)); }
  }

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setError("");
    try {
      const detail = await api<Detail>("/api/conversations", { method: "POST", body: JSON.stringify({ customer_name: customer, subject, first_message: message }) });
      setCustomer(""); setSubject(""); setMessage(""); setShowNew(false); setSelected(detail); await refresh();
    } catch (reason) { setError(explain(reason)); }
  }

  async function sendReply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!selected) return;
    try {
      const sent = await api<Message>(`/api/conversations/${selected.id}/messages`, { method: "POST", body: JSON.stringify({ content: reply }) });
      setNotice(sent.status === "sent" ? "Reply sent." : "Reply saved and queued. Check its delivery status in the conversation.");
      setReply(""); await openConversation(selected.id); await refresh();
    } catch (reason) { setError(explain(reason)); }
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
      setNotice(sent.status === "sent" ? (selected?.channel === "email" ? "Approved reply sent." : "Draft marked sent in demo mode.") : "Approved reply is queued for delivery.");
      await openConversation(selected!.id);
    }
    catch (reason) { setError(explain(reason)); }
  }

  async function retryDelivery(messageId: string) {
    if (!selected) return;
    try {
      const result = await api<Message>(`/api/messages/${messageId}/retry-delivery`, { method: "POST" });
      setNotice(result.status === "sent" ? "Reply sent." : "Delivery remains queued. You can retry safely.");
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

  return <div className="page-layout">
    <div className="page-title"><div><p className="eyebrow">SUPPORT WORKSPACE</p><h1>Inbox</h1><p>Review grounded drafts and approve replies. Email delivery is human-approved.</p></div><button className="primary-button" onClick={() => setShowNew((value) => !value)}>＋ Simulate customer message</button></div>
    {error && <p className="form-error" role="alert">{error}</p>}{notice && <p className="form-success" role="status">{notice}</p>}
    {showNew && <form className="panel new-conversation" onSubmit={create}><div className="form-heading"><h2>New simulated conversation</h2><button type="button" className="quiet-button" onClick={() => setShowNew(false)}>Close</button></div><div className="new-conversation-fields"><label>Customer<input value={customer} onChange={(event) => setCustomer(event.target.value)} required maxLength={160} /></label><label>Subject<input value={subject} onChange={(event) => setSubject(event.target.value)} required maxLength={300} /></label><label className="full-field">First message<textarea value={message} onChange={(event) => setMessage(event.target.value)} required maxLength={20_000} rows={3} /></label></div><button className="primary-button">Create conversation</button></form>}
    <div className="inbox-layout">
      <section className="panel conversation-list" aria-label="Open conversations">
        <div className="list-heading"><h2>Open</h2><span>{items.length}</span></div>
        {items.map((item) => <button className={`conversation-item ${selected?.id === item.id ? "active" : ""}`} key={item.id} onClick={() => void openConversation(item.id)}><strong>{item.customer_name}</strong><span>{item.subject}</span><small>{item.channel === "email" ? "Email" : "Demo"} · {item.latest_message || "No message"}</small></button>)}
        {!items.length && <p className="empty-list">No open conversations. Simulate one to explore the workflow.</p>}
      </section>
      <section className="panel thread-panel">
        {selected ? <>
          <header className="thread-heading"><div><h2>{selected.subject}</h2><span>{selected.customer_name}{selected.customer_email ? ` · ${selected.customer_email}` : ""} · {selected.channel === "email" ? "Email" : "Demo conversation"}</span></div><div className="thread-actions"><button className="quiet-button" onClick={() => void generateDraft()} disabled={draftBusy}>{draftBusy ? "Preparing draft…" : "✦ Draft with AI"}</button><button className="quiet-button" onClick={() => void closeConversation()}>Close conversation</button></div></header>
          <div className="message-thread">{selected.messages.map((item) => <article key={item.id} className={`message-bubble ${item.role} ${item.status}`}><span>{item.role === "customer" ? selected.customer_name : item.role === "human" ? `You · ${deliveryLabel(item.status)}` : `ChatPilot · ${deliveryLabel(item.status)}`}</span>{editingDraft === item.id ? <><textarea aria-label="Edit AI draft" value={draftText} onChange={(event) => setDraftText(event.target.value)} rows={4} /><div className="draft-actions"><button onClick={() => void saveDraft(item.id)}>Save edit</button><button onClick={() => setEditingDraft(null)}>Cancel</button></div></> : <p>{item.content}</p>}{item.delivery_error_code && <small className="delivery-error">Delivery issue ({item.delivery_error_code}).</small>}{item.citations?.length > 0 && <div className="citation-list"><span>Based on</span>{item.citations.map((citation) => <small key={citation.faq_id}>{citation.question}</small>)}</div>}{(item.role === "agent" || item.role === "human") && <div className="draft-actions">{item.role === "agent" && item.status === "draft" && <><button onClick={() => { setEditingDraft(item.id); setDraftText(item.content); }}>Edit</button><button className="approve-action" onClick={() => void approveDraft(item.id)}>{selected.channel === "email" ? "Approve & send email" : "Approve & mark sent"}</button></>}{item.status === "queued" && <button className="approve-action" onClick={() => void retryDelivery(item.id)}>Retry delivery</button>}{item.role === "agent" && <><button onClick={() => void feedback(item.id, "helpful")}>Helpful</button><button onClick={() => void feedback(item.id, "not_helpful")}>Needs work</button></>}</div>}</article>)}</div>
          <form className="reply-form" onSubmit={sendReply}><label htmlFor="human-reply">Your reply</label><textarea id="human-reply" value={reply} onChange={(event) => setReply(event.target.value)} required maxLength={20_000} rows={3} /><button className="primary-button">{selected.channel === "email" ? "Send reply" : "Save simulated reply"}</button><small>{selected.channel === "email" ? "Your reply is sent to the customer by email." : "Demo mode stores the reply without contacting a customer."}</small></form>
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
