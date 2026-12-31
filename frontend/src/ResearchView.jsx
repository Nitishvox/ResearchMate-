import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Markdown from "./Markdown.jsx";
import { PaperCard, PaperTable, Reader } from "./PaperViews.jsx";
import { askResearch } from "./api.js";
import {
  citationText,
  downloadText,
  fileSlug,
  formatDate,
  sourceLabel,
  toBibTeX,
  toMarkdown,
  toRIS,
  validationCountsFor,
  validationPillClass,
  validationPillText,
} from "./format.js";

const ASK_SUGGESTIONS = [
  "What are the main findings?",
  "What methods do these papers use?",
  "What are the limits or gaps?",
  "Where do the papers disagree?",
];

const MIN_YEAR_OPTIONS = [
  { value: "", label: "Any year" },
  { value: "2024", label: "2024 or later" },
  { value: "2022", label: "2022 or later" },
  { value: "2020", label: "2020 or later" },
  { value: "2015", label: "2015 or later" },
];

const SORT_OPTIONS = [
  { value: "relevance", label: "Relevance" },
  { value: "newest", label: "Newest first" },
  { value: "oldest", label: "Oldest first" },
  { value: "cited", label: "Most cited" },
  { value: "title", label: "Title A–Z" },
];

const STATUS_OPTIONS = ["authorised", "partial", "not_authorised"];

// Top-level report sections (## headings). Ids match the ones Markdown gives
// each heading, in the same order, so the section chips can jump to them.
function reportSections(markdown) {
  const sections = [];
  let index = -1;
  for (const raw of (markdown || "").replace(/\r\n/g, "\n").split("\n")) {
    const match = raw.trim().match(/^(#{1,6})\s+(.*)$/);
    if (!match) continue;
    index += 1;
    if (match[1].length === 2) {
      const title = match[2].replace(/[*`]/g, "").trim();
      if (title) sections.push({ id: `md-sec-${index}`, title });
    }
  }
  return sections;
}

function compareRows(sort) {
  return (a, b) => {
    if (sort === "newest") {
      const diff = (b.paper.year ?? -1) - (a.paper.year ?? -1);
      return diff || a.number - b.number;
    }
    if (sort === "oldest") {
      const diff = (a.paper.year ?? 9999) - (b.paper.year ?? 9999);
      return diff || a.number - b.number;
    }
    if (sort === "cited") {
      const diff = (b.paper.cited_by_count ?? -1) - (a.paper.cited_by_count ?? -1);
      return diff || a.number - b.number;
    }
    if (sort === "title") {
      return a.paper.title.localeCompare(b.paper.title) || a.number - b.number;
    }
    return a.number - b.number;
  };
}

export default function ResearchView({ record, askEnabled }) {
  const papers = record.papers || [];
  const [tab, setTab] = useState("brief");
  const [view, setView] = useState("table");
  const [sort, setSort] = useState("relevance");
  const [expandedNumber, setExpandedNumber] = useState(null);
  const [readerIndex, setReaderIndex] = useState(null);
  const [query, setQuery] = useState("");
  const [sourceFilter, setSourceFilter] = useState("all");
  const [statusFilter, setStatusFilter] = useState("all");
  const [minYear, setMinYear] = useState("");
  const [copied, setCopied] = useState(null);
  const [askItems, setAskItems] = useState([]);
  const [askInput, setAskInput] = useState("");
  const [asking, setAsking] = useState(false);
  const [askError, setAskError] = useState("");
  const copyTimer = useRef(null);
  const askId = useRef(0);
  const tabRefs = useRef({});

  useEffect(
    () => () => {
      window.clearTimeout(copyTimer.current);
    },
    []
  );

  const counts = validationCountsFor(papers);
  const validationCounts = counts;
  const sourceCounts = {};
  for (const paper of papers) {
    sourceCounts[paper.source] = (sourceCounts[paper.source] || 0) + 1;
  }
  const sources = Object.keys(sourceCounts);
  const activeSources = sources.map(sourceLabel);

  const filtersActive = query.trim() !== "" || sourceFilter !== "all" || statusFilter !== "all" || minYear !== "";

  const rows = useMemo(() => {
    const terms = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
    return papers
      .map((paper, index) => ({ paper, number: index + 1 }))
      .filter(({ paper }) => sourceFilter === "all" || paper.source === sourceFilter)
      .filter(({ paper }) => statusFilter === "all" || paper.validation?.status === statusFilter)
      .filter(({ paper }) => !minYear || (paper.year !== null && paper.year !== undefined && paper.year >= Number(minYear)))
      .filter(({ paper }) => {
        if (terms.length === 0) return true;
        const haystack = [
          paper.title,
          (paper.authors || []).join(" "),
          paper.abstract,
          paper.venue || "",
          sourceLabel(paper.source),
          paper.doi || "",
          paper.arxiv_id || "",
          paper.year || "",
        ]
          .join(" ")
          .toLowerCase();
        return terms.every((term) => haystack.includes(term));
      })
      .sort(compareRows(sort));
  }, [papers, query, sourceFilter, statusFilter, minYear, sort]);

  const resetFilters = useCallback(() => {
    setQuery("");
    setSourceFilter("all");
    setStatusFilter("all");
    setMinYear("");
  }, []);

  const sections = useMemo(() => reportSections(record.report), [record.report]);

  const jumpToSection = useCallback((id) => {
    const node = document.getElementById(id);
    if (!node) return;
    const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    node.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "start" });
  }, []);

  const handleCopy = useCallback(async (text, key) => {
    let ok = false;
    if (navigator.clipboard && window.isSecureContext) {
      try {
        await navigator.clipboard.writeText(text);
        ok = true;
      } catch {
        ok = false;
      }
    }
    if (!ok) {
      try {
        const area = document.createElement("textarea");
        area.value = text;
        area.setAttribute("readonly", "");
        area.style.position = "fixed";
        area.style.top = "-1000px";
        document.body.appendChild(area);
        area.select();
        ok = document.execCommand("copy");
        document.body.removeChild(area);
      } catch {
        ok = false;
      }
    }
    setCopied(ok ? key : "error");
    window.clearTimeout(copyTimer.current);
    copyTimer.current = window.setTimeout(() => setCopied(null), 1600);
  }, []);

  const openReader = useCallback(
    (number) => {
      if (number < 1 || number > papers.length) return;
      setReaderIndex(number);
      setExpandedNumber(null);
      setTab("reader");
      window.scrollTo({ top: 0 });
    },
    [papers.length]
  );

  const submitAsk = useCallback(
    async (rawQuestion) => {
      const question = (rawQuestion ?? askInput).trim();
      if (question.length < 2) {
        setAskError("Type a question with at least 2 characters.");
        return;
      }
      if (asking) return;
      askId.current += 1;
      const id = askId.current;
      setAskError("");
      setAsking(true);
      setAskInput("");
      setAskItems((items) => [...items, { id, question, answer: "", model: "", error: "" }]);
      try {
        const data = await askResearch(record.id, question);
        setAskItems((items) =>
          items.map((item) =>
            item.id === id ? { ...item, answer: data.answer, model: data.model } : item
          )
        );
      } catch (err) {
        setAskItems((items) =>
          items.map((item) => (item.id === id ? { ...item, error: err.message } : item))
        );
      } finally {
        setAsking(false);
      }
    },
    [askInput, asking, record.id]
  );

  const availableTabs = [
    "brief",
    "papers",
    ...(papers.length > 0 ? ["ask"] : []),
    ...(readerIndex !== null ? ["reader"] : []),
  ];
  const slug = fileSlug(record.topic);

  const handleTabKeyDown = (event) => {
    if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
    event.preventDefault();
    const current = availableTabs.indexOf(tab);
    const step = event.key === "ArrowRight" ? 1 : -1;
    const next = availableTabs[(current + step + availableTabs.length) % availableTabs.length];
    setTab(next);
    tabRefs.current[next]?.focus();
  };

  const tabClass = (name) => (tab === name ? "tab on" : "tab");
  const readerPaper = readerIndex !== null ? papers[readerIndex - 1] : null;
  const copyMessage = copied === "error" ? "Copy failed" : copied ? "Copied to clipboard" : "";

  return (
    <article className="result">
      <header className="result-head">
        <h1>{record.topic}</h1>
        <div className="meta">
          <span className="meta-time">{formatDate(record.created_at)}</span>
          <span className="pill">
            {papers.length} {papers.length === 1 ? "paper" : "papers"}
          </span>
          {activeSources.length > 0 && <span className="pill">{activeSources.join(" · ")}</span>}
          {papers.length > 0 && (
            <span className={`pill ${validationPillClass(validationCounts)}`}>
              {validationPillText(validationCounts)}
            </span>
          )}
          {papers.length > 0 &&
            (record.llm_used ? (
              <span className="pill ai">AI report · {record.llm_model}</span>
            ) : (
              <span className="pill plain">Automatic summary</span>
            ))}
          {record.agent_stack && <span className="pill stack">{record.agent_stack}</span>}
        </div>
        {record.focus_areas && record.focus_areas.length > 0 && (
          <p className="focus-line">Focus areas: {record.focus_areas.join(", ")}</p>
        )}
        <div className="export-row" role="group" aria-label="Export this research">
          <span className="export-label">Export</span>
          {papers.length > 0 && (
            <>
              <button
                type="button"
                className="btn btn-ghost btn-xs"
                onClick={() => downloadText(`${slug}.bib`, toBibTeX(record), "application/x-bibtex")}
              >
                Citations (.bib)
              </button>
              <button
                type="button"
                className="btn btn-ghost btn-xs"
                onClick={() => downloadText(`${slug}.ris`, toRIS(record), "application/x-research-info-systems")}
              >
                Citations (.ris)
              </button>
            </>
          )}
          <button
            type="button"
            className="btn btn-ghost btn-xs"
            onClick={() => downloadText(`${slug}.md`, toMarkdown(record), "text/markdown")}
          >
            Report + references (.md)
          </button>
        </div>
      </header>

      {record.notes && record.notes.length > 0 && (
        <div className="notes" role="status">
          {record.notes.map((note) => (
            <p key={note}>{note}</p>
          ))}
        </div>
      )}

      <div className="tabs" role="tablist" aria-label="Result views" onKeyDown={handleTabKeyDown}>
        <button
          type="button"
          role="tab"
          id="tab-brief"
          aria-selected={tab === "brief"}
          aria-controls="panel-brief"
          tabIndex={tab === "brief" ? 0 : -1}
          ref={(node) => {
            tabRefs.current.brief = node;
          }}
          className={tabClass("brief")}
          onClick={() => setTab("brief")}
        >
          Report
        </button>
        <button
          type="button"
          role="tab"
          id="tab-papers"
          aria-selected={tab === "papers"}
          aria-controls="panel-papers"
          tabIndex={tab === "papers" ? 0 : -1}
          ref={(node) => {
            tabRefs.current.papers = node;
          }}
          className={tabClass("papers")}
          onClick={() => setTab("papers")}
        >
          Papers <span className="tab-count num">{papers.length}</span>
        </button>
        {papers.length > 0 && (
          <button
            type="button"
            role="tab"
            id="tab-ask"
            aria-selected={tab === "ask"}
            aria-controls="panel-ask"
            tabIndex={tab === "ask" ? 0 : -1}
            ref={(node) => {
              tabRefs.current.ask = node;
            }}
            className={tabClass("ask")}
            onClick={() => setTab("ask")}
          >
            Ask
          </button>
        )}
        {readerIndex !== null && (
          <button
            type="button"
            role="tab"
            id="tab-reader"
            aria-selected={tab === "reader"}
            aria-controls="panel-reader"
            tabIndex={tab === "reader" ? 0 : -1}
            ref={(node) => {
              tabRefs.current.reader = node;
            }}
            className={tabClass("reader")}
            onClick={() => setTab("reader")}
          >
            Reader <span className="tab-count num">{readerIndex}</span>
          </button>
        )}
      </div>

      <span className="sr-only" role="status" aria-live="polite">
        {copyMessage}
      </span>

      {tab === "brief" && (
        <section
          className="brief card"
          id="panel-brief"
          role="tabpanel"
          aria-labelledby="tab-brief"
          tabIndex={0}
        >
          <div className="brief-head">
            <span className="brief-label">Research report</span>
            <button
              type="button"
              className="btn btn-ghost btn-xs"
              onClick={() => handleCopy(record.report, "brief")}
            >
              {copied === "brief" ? "Copied" : copied === "error" ? "Copy failed" : "Copy report"}
            </button>
          </div>
          {sections.length > 1 && (
            <nav className="toc" aria-label="Report sections">
              <span className="toc-label">Sections</span>
              {sections.map((section) => (
                <button
                  key={section.id}
                  type="button"
                  className="chip toc-chip"
                  onClick={() => jumpToSection(section.id)}
                >
                  {section.title}
                </button>
              ))}
            </nav>
          )}
          <Markdown text={record.report} onCitation={papers.length > 0 ? openReader : undefined} />
          {papers.length > 0 && (
            <p className="brief-hint">
              Click a citation mark like [1] to open that paper in the reader. Numbering matches
              the paper table.
            </p>
          )}
        </section>
      )}

      {tab === "papers" && (
        <section
          className="papers-panel"
          id="panel-papers"
          role="tabpanel"
          aria-labelledby="tab-papers"
          tabIndex={0}
        >
          <div className="papers-head">
            <h2>Papers</h2>
            <span className="papers-count">
              {papers.length} {papers.length === 1 ? "paper" : "papers"} · numbered as cited in the
              report
            </span>
          </div>

          {papers.length === 0 ? (
            <div className="empty">
              <b>No papers found</b>
              Try fewer or broader words. Very narrow topics can return nothing.
            </div>
          ) : (
            <>
              <div className="toolbar">
                <div className="toolbar-row">
                  <div className="search-field">
                    <label className="sr-only" htmlFor="paper-text-filter">
                      Filter papers by text
                    </label>
                    <input
                      id="paper-text-filter"
                      type="search"
                      placeholder="Filter papers by title, author, venue or abstract…"
                      value={query}
                      onChange={(event) => setQuery(event.target.value)}
                      autoComplete="off"
                    />
                  </div>
                  <div className="toolbar-actions">
                    <div className="segmented" role="group" aria-label="Paper view">
                      <button
                        type="button"
                        className={view === "table" ? "on" : ""}
                        aria-pressed={view === "table"}
                        onClick={() => setView("table")}
                      >
                        Table
                      </button>
                      <button
                        type="button"
                        className={view === "cards" ? "on" : ""}
                        aria-pressed={view === "cards"}
                        onClick={() => setView("cards")}
                      >
                        Cards
                      </button>
                    </div>
                    <label className="select-field" htmlFor="paper-sort">
                      <span>Sort</span>
                      <select
                        id="paper-sort"
                        value={sort}
                        onChange={(event) => setSort(event.target.value)}
                      >
                        {SORT_OPTIONS.map((option) => (
                          <option key={option.value} value={option.value}>
                            {option.label}
                          </option>
                        ))}
                      </select>
                    </label>
                  </div>
                </div>

                <div className="filter-row" role="group" aria-label="Paper filters">
                  <div className="filter-group">
                    <span className="filter-label">Source</span>
                    <button
                      type="button"
                      className={`chip ${sourceFilter === "all" ? "on" : ""}`}
                      aria-pressed={sourceFilter === "all"}
                      onClick={() => setSourceFilter("all")}
                    >
                      All <span className="chip-count">{papers.length}</span>
                    </button>
                    {sources.map((source) => (
                      <button
                        key={source}
                        type="button"
                        className={`chip ${sourceFilter === source ? "on" : ""}`}
                        aria-pressed={sourceFilter === source}
                        onClick={() => setSourceFilter(source)}
                      >
                        {sourceLabel(source)} <span className="chip-count">{sourceCounts[source]}</span>
                      </button>
                    ))}
                  </div>

                  <div className="filter-group">
                    <span className="filter-label">Check</span>
                    <button
                      type="button"
                      className={`chip ${statusFilter === "all" ? "on" : ""}`}
                      aria-pressed={statusFilter === "all"}
                      onClick={() => setStatusFilter("all")}
                    >
                      All
                    </button>
                    {STATUS_OPTIONS.filter((status) => validationCounts[status] > 0).map((status) => (
                      <button
                        key={status}
                        type="button"
                        className={`chip ${statusFilter === status ? "on" : ""}`}
                        aria-pressed={statusFilter === status}
                        onClick={() => setStatusFilter(status)}
                      >
                        {status === "authorised"
                          ? "Authorised"
                          : status === "partial"
                            ? "Partial"
                            : "Not authorised"}{" "}
                        <span className="chip-count">{validationCounts[status]}</span>
                      </button>
                    ))}
                  </div>

                  <label className="select-field" htmlFor="paper-year-filter">
                    <span>Year</span>
                    <select
                      id="paper-year-filter"
                      value={minYear}
                      onChange={(event) => setMinYear(event.target.value)}
                    >
                      {MIN_YEAR_OPTIONS.map((option) => (
                        <option key={option.value} value={option.value}>
                          {option.label}
                        </option>
                      ))}
                    </select>
                  </label>

                  {filtersActive && (
                    <button type="button" className="btn-link" onClick={resetFilters}>
                      Reset filters
                    </button>
                  )}
                </div>
              </div>

              <p className="filter-status" aria-live="polite">
                {filtersActive
                  ? `Showing ${rows.length} of ${papers.length} papers. Citation numbers stay the same as in the brief.`
                  : `Showing all ${papers.length} papers.`}
              </p>

              {rows.length === 0 ? (
                <div className="empty">
                  <b>No papers match these filters</b>
                  <p>Try a shorter search, another source, or clear the filters.</p>
                  <button type="button" className="btn btn-secondary btn-sm" onClick={resetFilters}>
                    Reset filters
                  </button>
                </div>
              ) : view === "table" ? (
                <PaperTable
                  rows={rows}
                  sort={sort}
                  onSort={setSort}
                  expandedNumber={expandedNumber}
                  onToggle={(number) =>
                    setExpandedNumber((current) => (current === number ? null : number))
                  }
                  onRead={openReader}
                  onCopy={handleCopy}
                  copied={copied}
                />
              ) : (
                <div className="papers-list">
                  {rows.map(({ paper, number }) => (
                    <PaperCard
                      key={number}
                      paper={paper}
                      number={number}
                      onRead={openReader}
                      onCopy={handleCopy}
                      copied={copied}
                    />
                  ))}
                </div>
              )}
            </>
          )}
        </section>
      )}

      {tab === "ask" && (
        <section
          className="ask-panel card"
          id="panel-ask"
          role="tabpanel"
          aria-labelledby="tab-ask"
          tabIndex={0}
        >
          <div className="brief-head">
            <span className="brief-label">Ask about these papers</span>
            {askEnabled === false && (
              <span className="ask-off">Add GROQ_API_KEY to the backend to ask questions.</span>
            )}
          </div>
          <form
            className="ask-form"
            onSubmit={(event) => {
              event.preventDefault();
              submitAsk();
            }}
          >
            <label className="sr-only" htmlFor="ask-input">
              Question about these papers
            </label>
            <input
              id="ask-input"
              className="ask-input"
              type="text"
              placeholder="Ask a question about the papers…"
              value={askInput}
              onChange={(event) => setAskInput(event.target.value)}
              maxLength={500}
              autoComplete="off"
            />
            <button
              className="btn btn-primary btn-sm"
              type="submit"
              disabled={asking || askInput.trim().length < 2}
            >
              {asking ? "Thinking…" : "Ask"}
            </button>
          </form>
          {askError && (
            <p className="ask-error" role="alert">
              {askError}
            </p>
          )}
          {askItems.length === 0 && (
            <div className="examples ask-suggestions">
              <span>Try:</span>
              {ASK_SUGGESTIONS.map((question) => (
                <button
                  key={question}
                  type="button"
                  className="chip"
                  onClick={() => submitAsk(question)}
                  disabled={asking}
                >
                  {question}
                </button>
              ))}
            </div>
          )}
          {askItems.length > 0 && (
            <ol className="ask-list">
              {askItems.map((item) => (
                <li key={item.id} className="ask-item">
                  <p className="ask-question">{item.question}</p>
                  {item.answer && (
                    <>
                      <Markdown text={item.answer} onCitation={openReader} />
                      {item.model && (
                        <p className="ask-meta">
                          Answer from {item.model}. Click a citation mark like [1] to open that
                          paper in the reader.
                        </p>
                      )}
                    </>
                  )}
                  {!item.answer && !item.error && (
                    <p className="ask-meta">Reading the papers…</p>
                  )}
                  {item.error && (
                    <p className="ask-error" role="alert">
                      {item.error}
                    </p>
                  )}
                </li>
              ))}
            </ol>
          )}
        </section>
      )}

      {tab === "reader" && (
        <section
          className="reader-panel"
          id="panel-reader"
          role="tabpanel"
          aria-labelledby="tab-reader"
          tabIndex={0}
        >
          {readerPaper ? (
            <Reader
              paper={readerPaper}
              number={readerIndex}
              total={papers.length}
              onBack={() => setTab("papers")}
              onCopy={handleCopy}
              copied={copied}
            />
          ) : (
            <div className="empty">
              <b>No paper selected</b>
              Open a paper from the table or click a citation mark in the brief.
            </div>
          )}
        </section>
      )}
    </article>
  );
}
