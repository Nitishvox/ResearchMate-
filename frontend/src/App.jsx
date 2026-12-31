import React, { useCallback, useEffect, useRef, useState } from "react";
import ResearchView from "./ResearchView.jsx";
import { timeAgo } from "./format.js";
import {
  createResearch,
  deleteResearch,
  getHealth,
  getResearch,
  listResearch,
} from "./api.js";

const DEPTHS = [
  { label: "Quick", value: 8 },
  { label: "Standard", value: 20 },
  { label: "Deep", value: 40 },
];

const EXAMPLES = [
  "Impact of AI on healthcare",
  "Large language models in education",
  "Quantum error correction",
  "CRISPR gene therapy safety",
  "Climate change and coastal cities",
];

const LOADING_STEPS = [
  "Searching arXiv, OpenAlex, Hugging Face and Semantic Scholar",
  "Removing duplicate papers",
  "Checking every paper with the validation matrix",
  "Research agent: collecting key findings",
  "Review agent: checking findings against abstracts",
  "Report writer: drafting the report and references",
];

const DEPTH_KEY = "rm-depth";

function savedDepth() {
  try {
    const value = Number(window.localStorage.getItem(DEPTH_KEY));
    if (DEPTHS.some((option) => option.value === value)) return value;
  } catch {
    // Use the default when storage is blocked.
  }
  return 8;
}

function LoadingSteps({ topic }) {
  const [step, setStep] = useState(0);
  useEffect(() => {
    setStep(0);
    const timer = window.setInterval(() => {
      setStep((value) => Math.min(value + 1, LOADING_STEPS.length - 1));
    }, 4500);
    return () => window.clearInterval(timer);
  }, [topic]);

  return (
    <ol className="load-steps" aria-label="Search progress">
      {LOADING_STEPS.map((label, index) => {
        const state = index < step ? "done" : index === step ? "active" : "todo";
        return (
          <li key={label} className={state}>
            <span className="step-mark" aria-hidden="true">
              {state === "done" ? "✓" : state === "active" ? "●" : "·"}
            </span>
            <span>
              {label}
              {state === "active" && <span className="sr-only"> (in progress)</span>}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

const METHOD_STEPS = [
  {
    title: "Search four sources",
    text: "arXiv, OpenAlex, Hugging Face papers and Semantic Scholar run together.",
  },
  {
    title: "Remove duplicates",
    text: "The same DOI, arXiv ID or title is kept only once.",
  },
  {
    title: "Validate every paper",
    text: "A 9-check validation matrix marks each paper authorised, partial or not authorised.",
  },
  {
    title: "Research, review and write",
    text: "A research agent collects findings, a review agent checks them, and a report writer drafts the report with a citation editor.",
  },
];

function Logo() {
  return (
    <span className="logo" aria-hidden="true">
      <svg
        viewBox="0 0 24 24"
        width="18"
        height="18"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      >
        <path d="M4 19.5V5a2 2 0 0 1 2-2h13v15H6a2 2 0 0 0-2 2z" />
        <path d="M4 19.5A2.5 2.5 0 0 0 6.5 22H19v-4" />
        <path d="M9 9h6M9 12.5h4" />
      </svg>
    </span>
  );
}

function SearchIcon() {
  return (
    <svg
      className="search-icon"
      viewBox="0 0 24 24"
      width="18"
      height="18"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      aria-hidden="true"
    >
      <circle cx="11" cy="11" r="7" />
      <path d="m20 20-3.5-3.5" />
    </svg>
  );
}

function SearchForm({
  topic,
  setTopic,
  depth,
  setDepth,
  focus,
  setFocus,
  onSubmit,
  busy,
  compact,
  inputRef,
}) {
  return (
    <form className={`search-card ${compact ? "compact" : ""}`} onSubmit={onSubmit} role="search">
      <div className="search-row">
        <SearchIcon />
        <input
          ref={inputRef}
          className="search-input"
          type="text"
          placeholder={
            compact
              ? "Ask another research question…"
              : "Enter a topic, question or paper title…"
          }
          aria-label="Research topic"
          value={topic}
          onChange={(event) => setTopic(event.target.value)}
          maxLength={300}
          autoComplete="off"
        />
        <button className="btn btn-primary search-btn" type="submit" disabled={busy}>
          {busy ? "Researching…" : compact ? "Search" : "Research"}
        </button>
      </div>
      {!compact && (
        <div className="depth-row">
          <span className="depth-label" id="depth-label">
            Research depth <span className="depth-note">papers per source</span>
          </span>
          <div className="segmented" role="group" aria-labelledby="depth-label">
            {DEPTHS.map((option) => (
              <button
                key={option.value}
                type="button"
                className={depth === option.value ? "on" : ""}
                aria-pressed={depth === option.value}
                onClick={() => setDepth(option.value)}
              >
                {option.label} <span className="num">{option.value}</span>
              </button>
            ))}
          </div>
        </div>
      )}
      {!compact && (
        <div className="depth-row focus-row">
          <label className="depth-label" htmlFor="focus-input">
            Focus areas
          </label>
          <input
            id="focus-input"
            className="focus-input"
            type="text"
            placeholder="Optional: privacy, cost, safety (comma separated)"
            value={focus}
            onChange={(event) => setFocus(event.target.value)}
            maxLength={240}
            autoComplete="off"
          />
        </div>
      )}
      {!compact && (
        <p className="search-tip">
          Tip: press <kbd>/</kbd> to focus this box from anywhere on the page.
        </p>
      )}
    </form>
  );
}

export default function App() {
  const [health, setHealth] = useState(undefined);
  const [history, setHistory] = useState([]);
  const [active, setActive] = useState(null);
  const [topic, setTopic] = useState("");
  const [depth, setDepthState] = useState(savedDepth);
  const [focus, setFocus] = useState("");
  const [showTop, setShowTop] = useState(false);
  const [busy, setBusy] = useState(false);
  const [loadingTopic, setLoadingTopic] = useState("");
  const [error, setError] = useState("");
  const [showHistory, setShowHistory] = useState(false);
  const inputRef = useRef(null);

  const setDepth = useCallback((value) => {
    setDepthState(value);
    try {
      window.localStorage.setItem(DEPTH_KEY, String(value));
    } catch {
      // Ignore when storage is blocked.
    }
  }, []);

  useEffect(() => {
    const onScroll = () => setShowTop(window.scrollY > 600);
    window.addEventListener("scroll", onScroll, { passive: true });
    onScroll();
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  const refreshHistory = useCallback(async () => {
    try {
      const items = await listResearch();
      setHistory(items);
    } catch {
      // The health banner already tells the user when the server is down.
    }
  }, []);

  const clearHash = () => {
    if (window.location.hash) {
      window.history.replaceState(null, "", window.location.pathname + window.location.search);
    }
  };

  const showNew = useCallback(() => {
    setActive(null);
    setBusy(false);
    setError("");
    setTopic("");
    setFocus("");
    clearHash();
    setShowHistory(false);
    window.scrollTo({ top: 0 });
    window.setTimeout(() => inputRef.current?.focus(), 0);
  }, []);

  const openRecord = useCallback(
    async (id) => {
      setShowHistory(false);
      setError("");
      setBusy(true);
      setLoadingTopic("");
      setActive(null);
      try {
        const record = await getResearch(id);
        setActive(record);
        window.location.hash = `r/${record.id}`;
        window.scrollTo({ top: 0 });
      } catch (err) {
        setError(err.message);
        clearHash();
        refreshHistory();
      } finally {
        setBusy(false);
      }
    },
    [refreshHistory]
  );

  useEffect(() => {
    let alive = true;
    getHealth()
      .then((data) => {
        if (alive) setHealth(data);
      })
      .catch(() => {
        if (alive) setHealth(null);
      });
    refreshHistory();

    const match = window.location.hash.match(/^#r\/(.+)$/);
    if (match) {
      openRecord(decodeURIComponent(match[1]));
    }
    return () => {
      alive = false;
    };
  }, [openRecord, refreshHistory]);

  const submitTopic = useCallback(
    async (rawTopic) => {
      const text = (rawTopic ?? topic).trim();
      if (text.length < 2) {
        setError("Type a topic with at least 2 characters.");
        return;
      }
      setError("");
      setLoadingTopic(text);
      setBusy(true);
      setActive(null);
      setShowHistory(false);
      clearHash();
      window.scrollTo({ top: 0 });
      const areas = focus
        .split(",")
        .map((item) => item.trim())
        .filter(Boolean)
        .slice(0, 8);
      try {
        const record = await createResearch(text, depth, areas);
        setActive(record);
        setTopic(record.topic);
        setFocus((record.focus_areas || []).join(", "));
        window.location.hash = `r/${record.id}`;
        refreshHistory();
      } catch (err) {
        setError(err.message);
      } finally {
        setBusy(false);
      }
    },
    [topic, depth, focus, refreshHistory]
  );

  const handleSubmit = (event) => {
    event.preventDefault();
    if (!busy) submitTopic();
  };

  const removeRecord = async (id, event) => {
    event.preventDefault();
    event.stopPropagation();
    try {
      await deleteResearch(id);
      if (active?.id === id) {
        showNew();
      }
      refreshHistory();
    } catch (err) {
      setError(err.message);
    }
  };

  useEffect(() => {
    const onKeyDown = (event) => {
      if (event.key !== "/" || event.ctrlKey || event.metaKey || event.altKey) return;
      const target = event.target;
      const tag = (target?.tagName || "").toLowerCase();
      if (tag === "input" || tag === "textarea" || tag === "select" || target?.isContentEditable) {
        return;
      }
      event.preventDefault();
      inputRef.current?.focus();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const serverDown = health === null;
  const agentsOn = health?.crewai_available && health?.langchain_available;

  return (
    <div className="app">
      <a className="skip-link" href="#main-content">
        Skip to content
      </a>

      <aside className="sidebar" aria-label="Search history and system status">
        <button type="button" className="brand" onClick={showNew} aria-label="ResearchMate home">
          <Logo />
          <span className="brand-text">
            <span className="brand-name">ResearchMate</span>
            <span className="brand-sub">Literature workspace</span>
          </span>
        </button>

        <button type="button" className="btn btn-primary new-search" onClick={showNew}>
          + New research
        </button>

        <div className="history-head">
          <span>Recent searches</span>
          <button
            type="button"
            className="history-toggle"
            aria-expanded={showHistory}
            onClick={() => setShowHistory((value) => !value)}
          >
            {showHistory ? "Hide" : `Show (${history.length})`}
          </button>
        </div>

        <div className={`history ${showHistory ? "open" : ""}`}>
          {history.length === 0 ? (
            <p className="history-empty">Your searches will appear here.</p>
          ) : (
            history.map((item) => (
              <div
                key={item.id}
                className={`history-item ${active?.id === item.id ? "active" : ""}`}
              >
                <button
                  type="button"
                  className="history-open"
                  onClick={() => openRecord(item.id)}
                  disabled={busy}
                >
                  <span className="history-topic">{item.topic}</span>
                  <span className="history-meta num">
                    {item.paper_count} {item.paper_count === 1 ? "paper" : "papers"} ·{" "}
                    {timeAgo(item.created_at)}
                  </span>
                </button>
                <button
                  type="button"
                  className="history-delete"
                  title="Delete search"
                  aria-label={`Delete search ${item.topic}`}
                  onClick={(event) => removeRecord(item.id, event)}
                >
                  ×
                </button>
              </div>
            ))
          )}
        </div>

        <div className="sidebar-foot">
          <span className="sidebar-label">System</span>
          <span className="status-row">
            <span className={`dot ${health?.groq_configured ? "on" : "off"}`} />
            {health === undefined
              ? "AI brief: checking…"
              : health === null
                ? "Backend offline"
                : health.groq_configured
                  ? `AI brief on · ${health.groq_model}`
                  : "AI brief off · add GROQ_API_KEY"}
          </span>
          <span className="status-row">
            <span className={`dot ${agentsOn ? "on" : "off"}`} />
            {health === undefined
              ? "Agents: checking…"
              : health === null
                ? "Agents: offline"
                : agentsOn
                  ? `Agents on · ${health.agent_stack || "CrewAI + LangChain"}`
                  : "Agents off · direct writer"}
          </span>
          <span className="status-row">
            <span className={`dot ${health?.openalex_enabled ? "on" : "off"}`} />
            {health === undefined
              ? "OpenAlex: checking…"
              : health === null
                ? "OpenAlex: offline"
                : health.openalex_enabled
                  ? "OpenAlex on"
                  : "OpenAlex off"}
          </span>
          <span className="status-row">
            <span className={`dot ${health?.huggingface_enabled ? "on" : "off"}`} />
            {health === undefined
              ? "Hugging Face: checking…"
              : health === null
                ? "Hugging Face: offline"
                : health.huggingface_enabled
                  ? `Hugging Face on${health.hf_month ? ` · ${health.hf_month}` : ""}`
                  : "Hugging Face off"}
          </span>
          <span className="status-row">
            <span className={`dot ${health?.semantic_scholar_configured ? "on" : "off"}`} />
            {health === undefined
              ? "Semantic Scholar: checking…"
              : health === null
                ? "Semantic Scholar: offline"
                : health.semantic_scholar_configured
                  ? "Semantic Scholar on"
                  : "Semantic Scholar off · add key"}
          </span>
        </div>
      </aside>

      <main className="main" id="main-content">
        {serverDown && (
          <div className="error-banner" role="alert">
            <span>
              Cannot reach the backend. Start it in the <code>backend</code> folder with{" "}
              <code>python -m uvicorn app.main:app --host 127.0.0.1 --port 8000</code>, then
              reload this page.
            </span>
          </div>
        )}

        {error && (
          <div className="error-banner" role="alert">
            <span>{error}</span>
            <button type="button" onClick={() => setError("")}>
              Dismiss
            </button>
          </div>
        )}

        {busy && !active && (
          <section className="loading-wrap" aria-live="polite">
            <div className="loading-card">
              <h2>{loadingTopic ? `Researching “${loadingTopic}”…` : "Opening your search…"}</h2>
              <p>
                Searching arXiv, OpenAlex, Hugging Face and Semantic Scholar, removing duplicates,
                checking every paper, then running the research, review and report agents with a
                citation editor. A new search usually takes 20–60 seconds.
              </p>
              {loadingTopic && <LoadingSteps topic={loadingTopic} />}
            </div>
            <div className="loading-skeleton" aria-hidden="true">
              <div className="sk-row sk-head">
                <span className="sk" />
                <span className="sk" />
                <span className="sk sk-year" />
                <span className="sk sk-source" />
                <span className="sk sk-check" />
                <span className="sk sk-action" />
              </div>
              {[0, 1, 2, 3, 4].map((row) => (
                <div className="sk-row" key={row}>
                  <span className="sk" />
                  <span className="sk sk-line" />
                  <span className="sk sk-year" />
                  <span className="sk sk-source" />
                  <span className="sk sk-check" />
                  <span className="sk sk-action" />
                </div>
              ))}
            </div>
          </section>
        )}

        {!busy && !active && (
          <section className="hero">
            <p className="eyebrow">Academic literature workspace</p>
            <h1>
              Search the papers.
              <br />
              Read the evidence.
            </h1>
            <p className="lede">
              ResearchMate searches four paper sources, removes duplicates, checks every record
              with a validation matrix, and writes a structured research report with numbered
              citations you can open in the reader.
            </p>

            <SearchForm
              topic={topic}
              setTopic={setTopic}
              depth={depth}
              setDepth={setDepth}
              focus={focus}
              setFocus={setFocus}
              onSubmit={handleSubmit}
              busy={busy}
              compact={false}
              inputRef={inputRef}
            />

            <div className="examples">
              <span>Try:</span>
              {EXAMPLES.map((example) => (
                <button
                  key={example}
                  type="button"
                  className="chip"
                  onClick={() => {
                    setTopic(example);
                    submitTopic(example);
                  }}
                >
                  {example}
                </button>
              ))}
            </div>

            <ol className="method" aria-label="How ResearchMate works">
              {METHOD_STEPS.map((step, index) => (
                <li key={step.title}>
                  <span className="method-num num" aria-hidden="true">
                    {String(index + 1).padStart(2, "0")}
                  </span>
                  <b>{step.title}</b>
                  <span>{step.text}</span>
                </li>
              ))}
            </ol>
          </section>
        )}

        {!busy && active && (
          <>
            <SearchForm
              topic={topic}
              setTopic={setTopic}
              depth={depth}
              setDepth={setDepth}
              focus={focus}
              setFocus={setFocus}
              onSubmit={handleSubmit}
              busy={busy}
              compact
              inputRef={inputRef}
            />
            <ResearchView
              key={active.id}
              record={active}
              askEnabled={health === undefined ? undefined : Boolean(health?.groq_configured)}
            />
          </>
        )}

        {showTop && (
          <button
            type="button"
            className="to-top"
            onClick={() => window.scrollTo({ top: 0, behavior: "smooth" })}
            aria-label="Back to top"
          >
            ↑ Top
          </button>
        )}

        <footer className="foot">
          ResearchMate uses the official arXiv, OpenAlex, Hugging Face papers and Semantic Scholar
          APIs and respects their rate limits. Searches are saved on the server, so your history
          stays after a restart. Citation numbers in the brief link to the paper table, and every
          arXiv paper opens in the side-by-side PDF reader.
        </footer>
      </main>
    </div>
  );
}
