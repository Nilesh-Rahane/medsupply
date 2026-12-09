import { useEffect, useState } from 'react'
import {
  AlertCircle,
  BookOpen,
  Bot,
  Database,
  KeyRound,
  RefreshCw,
  Send,
  ShieldAlert,
  Sparkles,
} from 'lucide-react'
import { assistantApi } from '../api/assistantApi'
import PageHeader from '../components/common/PageHeader'
import { useAuth } from '../context/AuthContext'

const ENABLE_DEV_TOKEN_OVERRIDE =
  import.meta.env.DEV && import.meta.env.VITE_ENABLE_DEV_TOKEN === 'true'

const DEFAULT_SUGGESTIONS = [
  'Which medicines are at critical stock levels?',
  'Explain the highest stockout risks and 7/14/30-day forecasts.',
  'Which medicines have expiry risks?',
  'Summarize redistribution opportunities.',
  'Explain the urgent procurement recommendations.',
  'Compare inventory risks across my authorized facilities.',
]

export default function AssistantPage() {
  const { user } = useAuth()
  const [health, setHealth] = useState(null)
  const [suggestions, setSuggestions] = useState(DEFAULT_SUGGESTIONS)
  const [authToken, setAuthToken] = useState('')
  const [question, setQuestion] = useState('')
  const [messages, setMessages] = useState([])
  const [latestMeta, setLatestMeta] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)
  const [lastFailedQuestion, setLastFailedQuestion] = useState('')

  useEffect(() => {
    // Keep any dev-only token strictly in memory; wipe on unmount.
    return () => setAuthToken('')
  }, [])

  useEffect(() => {
    let active = true
    assistantApi
      .getHealth()
      .then((data) => {
        if (active) setHealth(data)
      })
      .catch(() => {
        if (active) setHealth(null)
      })
    return () => {
      active = false
    }
  }, [])

  useEffect(() => {
    if (!user && !authToken.trim()) {
      setSuggestions(DEFAULT_SUGGESTIONS)
      return
    }
    let active = true
    assistantApi
      .getSuggestions(authToken || undefined)
      .then((data) => {
        if (active && Array.isArray(data?.suggestions) && data.suggestions.length > 0) {
          setSuggestions(data.suggestions)
        }
      })
      .catch(() => {
        if (active) setSuggestions(DEFAULT_SUGGESTIONS)
      })
    return () => {
      active = false
    }
  }, [user, authToken])

  const sendQuestion = async (textToSend) => {
    const trimmed = (textToSend ?? question).trim()
    if (!trimmed || loading) return

    setError(null)
    setLastFailedQuestion('')
    const historyPayload = messages.slice(-6).map((m) => ({
      role: m.role,
      content: m.content,
    }))

    const userMsg = { id: `u-${Date.now()}`, role: 'user', content: trimmed }
    setMessages((prev) => [...prev, userMsg])
    if (textToSend === undefined) setQuestion('')
    setLoading(true)

    try {
      const res = await assistantApi.chat(
        { question: trimmed, history: historyPayload },
        authToken
      )
      const assistantMsg = {
        id: res.request_id || `a-${Date.now()}`,
        role: 'assistant',
        content: res.answer,
        meta: res,
      }
      setMessages((prev) => [...prev, assistantMsg])
      setLatestMeta(res)
    } catch (err) {
      setError(err?.message || 'Unable to reach MedSupply AI Assistant.')
      setLastFailedQuestion(trimmed)
    } finally {
      setLoading(false)
    }
  }

  const handleSubmit = (e) => {
    e.preventDefault()
    sendQuestion()
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="MedSupply AI Assistant"
        subtitle="Read-only operational intelligence strictly grounded in authorized MedSupply services."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-cyan-500/30 bg-cyan-500/10 px-3 py-1 text-xs font-semibold text-cyan-400">
              SIMULATED DATA
            </span>
            <span className="inline-flex items-center gap-1.5 rounded-full border border-slate-700 bg-navy-800 px-3 py-1 text-xs text-slate-300">
              {health?.gemini_configured ? `Gemini: ${health.model}` : 'Deterministic Fallback Mode'}
            </span>
          </div>
        }
      />

      <div className="grid gap-6 lg:grid-cols-3">
        {/* Conversation Pane */}
        <section className="lg:col-span-2 flex flex-col rounded-xl border border-slate-800 bg-navy-800/70 overflow-hidden min-h-[520px]">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 bg-navy-900/60 px-4 py-3">
            <div className="flex items-center gap-2 text-sm font-medium text-slate-200">
              <Bot className="h-4 w-4 text-cyan-400" />
              <span>Grounded Advisory Session (Read-Only)</span>
            </div>
            <div className="flex items-center gap-2">
              {ENABLE_DEV_TOKEN_OVERRIDE ? (
                <>
                  <KeyRound className="h-3.5 w-3.5 text-slate-400" />
                  <input
                    type="password"
                    value={authToken}
                    onChange={(e) => setAuthToken(e.target.value)}
                    placeholder="Dev-only Bearer override"
                    aria-label="Authorization Bearer Token"
                    autoComplete="off"
                    spellCheck={false}
                    className="w-48 rounded-lg border border-slate-700 bg-navy-950 px-2.5 py-1 text-xs text-slate-200 placeholder-slate-500 focus:border-electric-500 focus:outline-none"
                  />
                </>
              ) : (
                <span className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-navy-950 px-2.5 py-1 text-[11px] text-slate-300">
                  <KeyRound className="h-3 w-3 text-cyan-400" />
                  {user
                    ? `Authenticated Session (${user.username || user.actor_id} · ${user.role})`
                    : 'Authenticated HttpOnly Session'}
                </span>
              )}
            </div>
          </div>

          <div className="flex-1 space-y-4 overflow-y-auto p-4">
            {messages.length === 0 && !loading && (
              <div className="flex h-full min-h-[260px] flex-col items-center justify-center text-center px-4">
                <Sparkles className="h-8 w-8 text-cyan-400 mb-3" />
                <p className="text-sm font-medium text-slate-200">
                  Ask a question about simulated inventory, stockout predictions, expiry batches, redistribution, or procurement.
                </p>
                <p className="mt-1 text-xs text-slate-400">
                  This assistant is strictly read-only and never approves, dispatches, or modifies supply-chain records.
                </p>
              </div>
            )}

            {messages.map((msg) => (
              <div
                key={msg.id}
                className={`flex flex-col ${msg.role === 'user' ? 'items-end' : 'items-start'}`}
              >
                <div
                  className={`max-w-[88%] rounded-xl px-4 py-3 text-sm whitespace-pre-wrap ${
                    msg.role === 'user'
                      ? 'bg-electric-500/20 border border-electric-500/30 text-slate-100'
                      : 'bg-navy-900 border border-slate-800 text-slate-200'
                  }`}
                >
                  {msg.content}
                </div>
                {msg.meta && (
                  <div className="mt-1.5 space-y-1.5 max-w-[88%]">
                    <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-slate-400">
                      <span className="rounded bg-navy-900 px-2 py-0.5 border border-slate-800 font-mono">
                        {msg.meta.ai_mode}
                      </span>
                      <span className="rounded bg-navy-900 px-2 py-0.5 border border-slate-800 font-mono">
                        {msg.meta.grounding_status}
                      </span>
                      {msg.meta.retrieval_mode && (
                        <span className="rounded bg-electric-500/10 px-2 py-0.5 border border-electric-500/30 font-mono text-electric-300">
                          mode: {msg.meta.retrieval_mode}
                        </span>
                      )}
                      {msg.meta.rag_status && msg.meta.rag_status !== 'not_requested' && (
                        <span
                          className={`rounded px-2 py-0.5 border font-mono ${
                            msg.meta.rag_status.startsWith('degraded_')
                              ? 'bg-amber-500/10 border-amber-500/30 text-amber-300'
                              : 'bg-navy-900 border-slate-800 text-slate-300'
                          }`}
                        >
                          rag: {msg.meta.rag_status}
                        </span>
                      )}
                      {msg.meta.structured_sources?.length > 0
                        ? msg.meta.structured_sources.map((src) => (
                            <span
                              key={`${src.source_type}-${src.source_name}`}
                              title={`${src.source_type} | scope: ${src.entity_scope || 'authorized'}`}
                              className="inline-flex items-center gap-1 rounded bg-cyan-500/10 px-2 py-0.5 text-cyan-400 border border-cyan-500/20"
                            >
                              <Database className="h-3 w-3" />
                              {src.source_name}
                            </span>
                          ))
                        : msg.meta.sources?.map((src) => (
                            <span
                              key={src}
                              className="inline-flex items-center gap-1 rounded bg-cyan-500/10 px-2 py-0.5 text-cyan-400 border border-cyan-500/20"
                            >
                              <Database className="h-3 w-3" />
                              {src}
                            </span>
                          ))}
                      {msg.meta.document_sources?.map((doc) => (
                        <span
                          key={doc.chunk_id || doc.source_name}
                          title={`Document RAG (${doc.content_hash || ''})`}
                          className="inline-flex items-center gap-1 rounded bg-indigo-500/10 px-2 py-0.5 text-indigo-300 border border-indigo-500/30"
                        >
                          <BookOpen className="h-3 w-3" />
                          {doc.document_name} · {doc.section_title}
                        </span>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            ))}

            {loading && (
              <div className="flex items-center gap-2 text-xs text-cyan-400">
                <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                <span>Retrieving authorized MedSupply records and generating grounded explanation...</span>
              </div>
            )}

            {error && (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
                <div className="flex items-center gap-2">
                  <AlertCircle className="h-4 w-4 shrink-0" />
                  <span>{error}</span>
                </div>
                {lastFailedQuestion && (
                  <button
                    type="button"
                    onClick={() => sendQuestion(lastFailedQuestion)}
                    className="rounded border border-rose-400/40 px-2 py-1 text-xs font-medium text-rose-200 hover:bg-rose-500/20"
                  >
                    Retry
                  </button>
                )}
              </div>
            )}
          </div>

          <form onSubmit={handleSubmit} className="border-t border-slate-800 bg-navy-900/60 p-3 flex gap-2">
            <input
              type="text"
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              maxLength={1000}
              placeholder="Ask about stockouts, expiry risks, redistribution, or procurement..."
              aria-label="Assistant Question"
              className="flex-1 rounded-lg border border-slate-700 bg-navy-950 px-3 py-2 text-sm text-slate-100 placeholder-slate-500 focus:border-electric-500 focus:outline-none"
            />
            <button
              type="submit"
              disabled={loading || !question.trim()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-electric-500 px-4 py-2 text-sm font-medium text-white hover:bg-electric-400 disabled:opacity-50"
            >
              <Send className="h-4 w-4" />
              <span>Ask</span>
            </button>
          </form>
        </section>

        {/* Suggestions & Grounding Metadata Inspector */}
        <aside className="space-y-4">
          <div className="rounded-xl border border-slate-800 bg-navy-800/70 p-4">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400 mb-3">
              Suggested Questions
            </h3>
            <div className="space-y-2">
              {suggestions.map((item) => (
                <button
                  key={item}
                  type="button"
                  onClick={() => sendQuestion(item)}
                  disabled={loading}
                  className="w-full text-left rounded-lg border border-slate-800 bg-navy-900/80 px-3 py-2 text-xs text-slate-300 hover:border-electric-500/40 hover:text-white transition-colors"
                >
                  {item}
                </button>
              ))}
            </div>
          </div>

          <div className="rounded-xl border border-slate-800 bg-navy-800/70 p-4 space-y-2 text-xs">
            <div className="flex items-center gap-2 font-semibold uppercase tracking-wider text-slate-400">
              <ShieldAlert className="h-4 w-4 text-amber-400" />
              <span>Grounding &amp; Governance</span>
            </div>
            <p className="text-slate-400">
              Answers use authorized read-only service outputs labeled <span className="text-cyan-400 font-mono">SIMULATED</span>. Confidence indicators are uncalibrated reliability metrics, not probabilities.
            </p>
            {latestMeta && (
              <div className="pt-2 border-t border-slate-800 space-y-1 font-mono text-[11px] text-slate-400">
                <div>Request ID: {latestMeta.request_id}</div>
                <div>Latency: {latestMeta.latency_ms} ms</div>
                <div>Retrieval Mode: {latestMeta.retrieval_mode || 'structured_only'}</div>
                <div>RAG Status: {latestMeta.rag_status || 'not_requested'}</div>
                {latestMeta.vector_backend && <div>Vector Backend: {latestMeta.vector_backend}</div>}
                <div>Authorized Facilities: {latestMeta.authorized_facility_ids?.length ?? 0}</div>
                {latestMeta.structured_sources?.length > 0 && (
                  <div className="text-cyan-300">
                    Structured Sources ({latestMeta.structured_sources.length}):{' '}
                    {latestMeta.structured_sources.map((s) => `${s.source_name} [${s.source_type}]`).join(', ')}
                  </div>
                )}
                {latestMeta.document_sources?.length > 0 && (
                  <div className="text-indigo-300">
                    Document Citations ({latestMeta.document_sources.length}):{' '}
                    {latestMeta.document_sources
                      .map((d) => `${d.document_name} §${d.section_title} (${d.chunk_id})`)
                      .join(' | ')}
                  </div>
                )}
                {latestMeta.data_gaps?.length > 0 && (
                  <div className="text-amber-300">
                    Data Gaps: {latestMeta.data_gaps.join(' | ')}
                  </div>
                )}
              </div>
            )}
          </div>
        </aside>
      </div>
    </div>
  )
}
