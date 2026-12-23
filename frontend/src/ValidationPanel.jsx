import React from "react";

// The validation matrix of one paper: status, score, checks and basics.
// Plain data from the backend; this component only shows it.
export default function ValidationPanel({ validation, defaultOpen = false }) {
  if (!validation) return null;
  const { status, label, summary, score, passed, total, checks = [], basics = {} } = validation;
  const authorText = basics.first_author
    ? `${basics.first_author}${basics.author_count > 1 ? ` +${basics.author_count - 1}` : ""}`
    : "missing";

  return (
    <details className={`validation v-${status}`} open={defaultOpen || undefined}>
      <summary>
        <span className={`v-badge v-${status}`}>{label}</span>
        <span className="v-score">
          Validation matrix: {passed}/{total} checks ({Math.round((score || 0) * 100)}%)
        </span>
        <span className="v-more">Show checks</span>
      </summary>
      <p className="v-summary">{summary}</p>
      <ul className="v-checks">
        {checks.map((check) => (
          <li
            key={check.id}
            className={check.passed === null ? "na" : check.passed ? "ok" : "fail"}
          >
            <span className="v-mark" aria-hidden="true">
              {check.passed === null ? "–" : check.passed ? "✓" : "✗"}
            </span>
            <span>
              <b>{check.label}:</b> {check.detail}
            </span>
          </li>
        ))}
      </ul>
      <p className="v-basics">
        <span>
          <b>Authors:</b> {authorText}
        </span>
        <span>
          <b>Year:</b> {basics.year || "missing"}
        </span>
        {basics.venue && (
          <span>
            <b>Venue:</b> {basics.venue}
          </span>
        )}
        {basics.doi && (
          <span>
            <b>DOI:</b> <span className="mono">{basics.doi}</span>
          </span>
        )}
        {basics.arxiv_id && (
          <span>
            <b>arXiv ID:</b> <span className="mono">{basics.arxiv_id}</span>
          </span>
        )}
        {basics.cited_by_count !== null && basics.cited_by_count !== undefined && (
          <span>
            <b>Citations:</b> <span className="num">{basics.cited_by_count}</span>
          </span>
        )}
        <span>
          <b>Abstract:</b> {basics.has_abstract ? "yes" : "no"}
        </span>
      </p>
    </details>
  );
}
