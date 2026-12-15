import { useCallback, useEffect, useState, type FormEvent } from "react";
import { ApiError, api } from "../lib/api";

type FAQ = { id: string; question: string; answer: string; tags: string[]; created_at: string };
type Page = { items: FAQ[]; total: number; page: number; page_size: number };

export default function FaqsPage() {
  const [page, setPage] = useState<Page | null>(null);
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState("");
  const [tags, setTags] = useState("");
  const [editing, setEditing] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loading, setLoading] = useState(false);

  const refresh = useCallback(async () => {
    setPage(await api<Page>("/api/faqs?page=1&page_size=100"));
  }, []);

  useEffect(() => { void refresh().catch((reason: unknown) => setError(message(reason))); }, [refresh]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setNotice("");
    setLoading(true);
    const payload = { question, answer, tags: tags.split(",").map((tag) => tag.trim()).filter(Boolean) };
    try {
      await api(editing ? `/api/faqs/${editing}` : "/api/faqs", { method: editing ? "PATCH" : "POST", body: JSON.stringify(payload) });
      setQuestion(""); setAnswer(""); setTags(""); setEditing(null);
      setNotice(editing ? "FAQ updated." : "FAQ added.");
      await refresh();
    } catch (reason) {
      setError(message(reason));
    } finally {
      setLoading(false);
    }
  }

  function edit(faq: FAQ) {
    setEditing(faq.id); setQuestion(faq.question); setAnswer(faq.answer); setTags(faq.tags.join(", ")); setNotice(""); setError("");
    document.getElementById("faq-question")?.focus();
  }

  async function remove(id: string) {
    if (!window.confirm("Delete this FAQ? Existing conversations will remain.")) return;
    try { await api(`/api/faqs/${id}`, { method: "DELETE" }); setNotice("FAQ deleted."); await refresh(); }
    catch (reason) { setError(message(reason)); }
  }

  return <div className="page-layout">
    <div className="page-title"><div><p className="eyebrow">SUPPORT KNOWLEDGE</p><h1>FAQs and policies</h1><p>Add the answers ChatPilot can use to prepare grounded drafts.</p></div><span className="count-pill">{page?.total ?? 0} entries</span></div>
    <div className="knowledge-grid">
      <form className="panel form-panel" onSubmit={submit}>
        <h2>{editing ? "Edit entry" : "Add an answer"}</h2>
        <label>Customer question<input id="faq-question" value={question} onChange={(event) => setQuestion(event.target.value)} required minLength={3} maxLength={500} placeholder="How long does shipping take?" /></label>
        <label>Approved answer<textarea value={answer} onChange={(event) => setAnswer(event.target.value)} required maxLength={20_000} rows={7} placeholder="Orders usually arrive within 3–5 business days…" /></label>
        <label>Tags <span className="muted">(comma separated)</span><input value={tags} onChange={(event) => setTags(event.target.value)} maxLength={500} placeholder="shipping, delivery" /></label>
        {error && <p className="form-error" role="alert">{error}</p>}{notice && <p className="form-success" role="status">{notice}</p>}
        <div className="form-actions"><button className="primary-button" disabled={loading}>{loading ? "Saving…" : editing ? "Save changes" : "Add FAQ"}</button>{editing && <button type="button" className="quiet-button" onClick={() => { setEditing(null); setQuestion(""); setAnswer(""); setTags(""); }}>Cancel</button>}</div>
      </form>
      <section className="faq-list" aria-label="Saved knowledge">
        {page?.items.length ? page.items.map((faq) => <article className="panel faq-card" key={faq.id}>
          <div className="faq-card-heading"><h2>{faq.question}</h2><div className="card-actions"><button onClick={() => edit(faq)}>Edit</button><button className="danger-link" onClick={() => void remove(faq.id)}>Delete</button></div></div>
          <p>{faq.answer}</p>
          {!!faq.tags.length && <div className="tag-list">{faq.tags.map((tag) => <span key={tag}>{tag}</span>)}</div>}
        </article>) : <div className="panel empty-panel"><h2>No answers yet</h2><p>Start with the questions customers ask most often. The agent will cite matching entries in its drafts.</p></div>}
      </section>
    </div>
  </div>;
}

function message(reason: unknown): string {
  return reason instanceof ApiError ? reason.message : "Something went wrong. Please try again.";
}
