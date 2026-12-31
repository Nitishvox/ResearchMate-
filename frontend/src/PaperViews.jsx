import React, { useState } from "react";
import ValidationPanel from "./ValidationPanel.jsx";
import {
  citationText,
  formatAuthors,
  hostOf,
  pdfUrlFor,
  sourceClass,
  sourceLabel,
} from "./format.js";

function copyLabel(copied, key, base) {
  if (copied === key) return "Copied";
  if (copied === "error") return "Copy failed";
  return base;
}

// Dense, scannable table of papers. Citation numbers stay tied to the brief.
// Year, Cited and Paper headers are buttons that change the sort order.
export function PaperTable({ rows, sort, expandedNumber, onToggle, onRead, onCopy, copied, onSort }) {
  const yearSort = sort === "newest" ? "descending" : sort === "oldest" ? "ascending" : "none";
  const citedSort = sort === "cited" ? "descending" : "none";
  const titleSort = sort === "title" ? "ascending" : "none";
  const sortButton = (label, active, mark, next, ariaLabel) => (
    <button
      type="button"
      className={`th-sort ${active ? "on" : ""}`}
      onClick={() => onSort?.(next())}
      aria-label={ariaLabel}
      title={ariaLabel}
      disabled={!onSort}
    >
      {label}
      <span className="sort-mark" aria-hidden="true">
        {active ? mark : "↕"}
      </span>
    </button>
  );

  return (
    <div className="table-wrap">
      <table className="paper-table">
        <caption className="sr-only">
          Papers for this topic with year, source, citation count and validation status
        </caption>
        <thead>
          <tr>
            <th scope="col" className="col-num">
              #
            </th>
            <th scope="col" className="col-paper" aria-sort={titleSort}>
              {sortButton(
                "Paper",
                sort === "title",
                "↑",
                () => (sort === "title" ? "relevance" : "title"),
                sort === "title" ? "Back to citation order" : "Sort by title A to Z"
              )}
            </th>
            <th scope="col" className="col-year num" aria-sort={yearSort}>
              {sortButton(
                "Year",
                sort === "newest" || sort === "oldest",
                sort === "newest" ? "↓" : "↑",
                () => (sort === "newest" ? "oldest" : "newest"),
                sort === "newest" ? "Sort oldest first" : "Sort newest first"
              )}
            </th>
            <th scope="col" className="col-source">
              Source
            </th>
            <th scope="col" className="col-cited num" aria-sort={citedSort}>
              {sortButton(
                "Cited",
                sort === "cited",
                "↓",
                () => (sort === "cited" ? "relevance" : "cited"),
                sort === "cited" ? "Back to citation order" : "Sort by most cited"
              )}
            </th>
            <th scope="col" className="col-check">
              Check
            </th>
            <th scope="col" className="col-actions">
              <span className="sr-only">Actions</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map(({ paper, number }) => {
            const open = expandedNumber === number;
            const validation = paper.validation;
            const citeKey = `cite-${number}`;
            const pdf = pdfUrlFor(paper);
            return (
              <React.Fragment key={number}>
                <tr className={open ? "is-open" : ""}>
                  <td className="col-num num">{number}</td>
                  <td className="col-paper">
                    <a
                      className="paper-title-link"
                      href={paper.link}
                      target="_blank"
                      rel="noreferrer"
                    >
                      {paper.title}
                    </a>
                    <div className="paper-sub">
                      {paper.authors && paper.authors.length > 0 && (
                        <span>{formatAuthors(paper.authors)}</span>
                      )}
                      {paper.venue && <span>· {paper.venue}</span>}
                    </div>
                  </td>
                  <td className="col-year num">{paper.year || "—"}</td>
                  <td className="col-source">
                    <span className={`source source-${sourceClass(paper.source)}`}>
                      {sourceLabel(paper.source)}
                    </span>
                  </td>
                  <td className="col-cited num">
                    {paper.cited_by_count !== null && paper.cited_by_count !== undefined
                      ? paper.cited_by_count
                      : "—"}
                  </td>
                  <td className="col-check">
                    {validation ? (
                      <span className={`v-badge v-${validation.status}`} title={validation.summary}>
                        {validation.label}
                      </span>
                    ) : (
                      <span className="muted">—</span>
                    )}
                  </td>
                  <td className="col-actions">
                    <div className="row-actions">
                      <button
                        type="button"
                        className="btn btn-secondary btn-xs"
                        onClick={() => onRead(number)}
                      >
                        Read
                      </button>
                      <button
                        type="button"
                        className="btn btn-ghost btn-xs"
                        aria-expanded={open}
                        aria-controls={`paper-details-${number}`}
                        onClick={() => onToggle(number)}
                      >
                        {open ? "Hide" : "Details"}
                      </button>
                    </div>
                  </td>
                </tr>
                {open && (
                  <tr className="detail-row" id={`paper-details-${number}`}>
                    <td colSpan={7}>
                      <div className="paper-detail">
                        <div className="paper-detail-main">
                          {paper.abstract ? (
                            <p className="paper-abstract">{paper.abstract}</p>
                          ) : (
                            <p className="paper-no-abstract">No abstract available.</p>
                          )}
                          <div className="detail-actions">
                            <button
                              type="button"
                              className="btn btn-ghost btn-xs"
                              onClick={() => onCopy(citationText(paper), citeKey)}
                            >
                              {copyLabel(copied, citeKey, "Copy citation")}
                            </button>
                            <a
                              className="btn btn-ghost btn-xs"
                              href={paper.link}
                              target="_blank"
                              rel="noreferrer"
                            >
                              Open paper ↗
                            </a>
                            {pdf && (
                              <a
                                className="btn btn-ghost btn-xs"
                                href={pdf}
                                target="_blank"
                                rel="noreferrer"
                              >
                                Open PDF ↗
                              </a>
                            )}
                          </div>
                        </div>
                        <ValidationPanel validation={validation} defaultOpen />
                      </div>
                    </td>
                  </tr>
                )}
              </React.Fragment>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

// Roomier card view for reading abstracts one by one.
export function PaperCard({ paper, number, onRead, onCopy, copied }) {
  const [open, setOpen] = useState(false);
  const abstract = paper.abstract || "";
  const isLong = abstract.length > 320;
  const authors = formatAuthors(paper.authors);
  const validation = paper.validation;
  const pdf = pdfUrlFor(paper);
  const citeKey = `cite-${number}`;

  return (
    <article className="paper card">
      <div className="paper-num num" aria-hidden="true">
        {number}
      </div>
      <div className="paper-body">
        <div className="paper-badges">
          <span className={`source source-${sourceClass(paper.source)}`}>
            {sourceLabel(paper.source)}
          </span>
          {paper.year && <span className="year num">{paper.year}</span>}
          {validation && (
            <span className={`v-badge v-${validation.status}`} title={validation.summary}>
              {validation.label}
            </span>
          )}
          {paper.cited_by_count !== null && paper.cited_by_count !== undefined && (
            <span className="paper-cited num">{paper.cited_by_count} citations</span>
          )}
        </div>
        <h3 className="paper-title">
          <a href={paper.link} target="_blank" rel="noreferrer">
            {paper.title}
          </a>
        </h3>
        {authors && <p className="paper-authors">{authors}</p>}
        {paper.venue && <p className="paper-venue-line">{paper.venue}</p>}
        {abstract ? (
          <div>
            <p className={`paper-abstract ${open || !isLong ? "" : "clamp"}`}>{abstract}</p>
            {isLong && (
              <button
                type="button"
                className="link-btn"
                aria-expanded={open}
                onClick={() => setOpen((value) => !value)}
              >
                {open ? "Show less" : "Show abstract"}
              </button>
            )}
          </div>
        ) : (
          <p className="paper-no-abstract">No abstract available.</p>
        )}
        <div className="paper-actions">
          <button
            type="button"
            className="btn btn-secondary btn-xs"
            onClick={() => onRead(number)}
          >
            Read with PDF
          </button>
          <button
            type="button"
            className="btn btn-ghost btn-xs"
            onClick={() => onCopy(citationText(paper), citeKey)}
          >
            {copyLabel(copied, citeKey, "Copy citation")}
          </button>
          <a className="btn btn-ghost btn-xs" href={paper.link} target="_blank" rel="noreferrer">
            Open paper ↗
          </a>
          {pdf && (
            <a className="btn btn-ghost btn-xs" href={pdf} target="_blank" rel="noreferrer">
              Open PDF ↗
            </a>
          )}
        </div>
        <ValidationPanel validation={validation} />
      </div>
    </article>
  );
}

// Side-by-side reader: paper facts and checks on the left, embedded PDF on the right.
export function Reader({ paper, number, total, onBack, onCopy, copied }) {
  const validation = paper.validation;
  const basics = validation?.basics || {};
  const pdf = pdfUrlFor(paper);
  const authors = formatAuthors(paper.authors, 8);
  const citeKey = `cite-${number}`;

  return (
    <div className="reader">
      <div className="reader-top">
        <button type="button" className="btn btn-ghost btn-sm" onClick={onBack}>
          ← Back to papers
        </button>
        <div className="reader-top-meta">
          <span className="reader-num">
            Paper {number} of {total}
          </span>
          <button
            type="button"
            className="btn btn-primary btn-sm"
            onClick={() => onCopy(citationText(paper), citeKey)}
          >
            {copyLabel(copied, citeKey, "Copy citation")}
          </button>
          {pdf && (
            <a className="btn btn-ghost btn-sm" href={pdf} target="_blank" rel="noreferrer">
              Open PDF in new tab ↗
            </a>
          )}
        </div>
      </div>

      <div className="reader-split">
        <aside className="reader-info" aria-label="Paper details">
          <div className="paper-badges">
            <span className={`source source-${sourceClass(paper.source)}`}>
              {sourceLabel(paper.source)}
            </span>
            {paper.year && <span className="year num">{paper.year}</span>}
            {validation && (
              <span className={`v-badge v-${validation.status}`} title={validation.summary}>
                {validation.label}
              </span>
            )}
          </div>
          <h2 className="reader-title">{paper.title}</h2>
          {authors && <p className="paper-authors">{authors}</p>}

          <dl className="reader-facts">
            {paper.venue && (
              <div>
                <dt>Venue</dt>
                <dd>{paper.venue}</dd>
              </div>
            )}
            <div>
              <dt>Source</dt>
              <dd>{sourceLabel(paper.source)}</dd>
            </div>
            {paper.year && (
              <div>
                <dt>Year</dt>
                <dd className="num">{paper.year}</dd>
              </div>
            )}
            {basics.doi && (
              <div>
                <dt>DOI</dt>
                <dd className="mono">{basics.doi}</dd>
              </div>
            )}
            {basics.arxiv_id && (
              <div>
                <dt>arXiv ID</dt>
                <dd className="mono">{basics.arxiv_id}</dd>
              </div>
            )}
            {paper.cited_by_count !== null && paper.cited_by_count !== undefined && (
              <div>
                <dt>Citations</dt>
                <dd className="num">{paper.cited_by_count}</dd>
              </div>
            )}
            <div>
              <dt>Links</dt>
              <dd>
                <a href={paper.link} target="_blank" rel="noreferrer">
                  Paper page ↗
                </a>
                {pdf && (
                  <>
                    {" · "}
                    <a href={pdf} target="_blank" rel="noreferrer">
                      PDF ↗
                    </a>
                  </>
                )}
              </dd>
            </div>
          </dl>

          <section className="reader-abstract" aria-label="Abstract">
            <h3>Abstract</h3>
            {paper.abstract ? (
              <p>{paper.abstract}</p>
            ) : (
              <p className="paper-no-abstract">No abstract available.</p>
            )}
          </section>

          <ValidationPanel validation={validation} defaultOpen />
        </aside>

        <div className="reader-pdf">
          {pdf ? (
            <>
              <iframe
                className="pdf-frame"
                title={`PDF of ${paper.title}`}
                src={pdf}
                referrerPolicy="no-referrer"
              />
              <p className="pdf-note">
                PDF from {hostOf(pdf)}. If the viewer stays empty,{" "}
                <a href={pdf} target="_blank" rel="noreferrer">
                  open the PDF in a new tab
                </a>
                .
              </p>
            </>
          ) : (
            <div className="pdf-empty">
              <b>No PDF link for this paper</b>
              <p>Open the paper page to read it on the source site.</p>
              <a className="btn btn-primary btn-sm" href={paper.link} target="_blank" rel="noreferrer">
                Open paper page ↗
              </a>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
