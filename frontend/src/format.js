export const SOURCE_LABELS = {
  arxiv: "arXiv",
  openalex: "OpenAlex",
  huggingface: "Hugging Face",
  semantic_scholar: "Semantic Scholar",
  pmc: "PubMed Central",
};

export const SOURCE_CLASS = {
  arxiv: "arxiv",
  openalex: "openalex",
  huggingface: "hf",
  semantic_scholar: "s2",
  pmc: "pmc",
};

export const STATUS_LABELS = {
  authorised: "Authorised",
  partial: "Partial",
  not_authorised: "Not authorised",
};

export function sourceLabel(source) {
  return SOURCE_LABELS[source] || source;
}

export function sourceClass(source) {
  return SOURCE_CLASS[source] || "other";
}

export function formatAuthors(authors, limit = 4) {
  if (!authors || authors.length === 0) return "";
  if (authors.length <= limit) return authors.join(", ");
  return `${authors.slice(0, limit).join(", ")} et al.`;
}

export function timeAgo(iso) {
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return "";
  const seconds = Math.max(0, Math.floor((Date.now() - then) / 1000));
  if (seconds < 60) return "just now";
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  if (days < 7) return `${days}d ago`;
  return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short" });
}

export function formatDate(iso) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleString(undefined, {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

// arXiv PDFs can be embedded in a frame. Other hosts may refuse, so the
// reader always shows an "open in a new tab" link next to the frame.
export function pdfUrlFor(paper) {
  if (paper.pdf_url) return paper.pdf_url;
  if (paper.arxiv_id) return `https://arxiv.org/pdf/${paper.arxiv_id}`;
  return "";
}

export function hostOf(url) {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return "the source site";
  }
}

function apaAuthor(name) {
  const parts = String(name || "").trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "";
  if (parts.length === 1) return parts[0];
  const last = parts[parts.length - 1];
  const initials = parts
    .slice(0, -1)
    .map((part) => `${part[0].toUpperCase()}.`)
    .join(" ");
  return `${last}, ${initials}`;
}

// Simple APA-style citation built from the paper record. Plain text, easy to
// paste into a reference manager or a notes file.
export function citationText(paper) {
  const authors = (paper.authors || []).filter(Boolean);
  let authorText = "Unknown author";
  if (authors.length === 1) {
    authorText = apaAuthor(authors[0]);
  } else if (authors.length > 1 && authors.length <= 3) {
    authorText =
      authors
        .slice(0, -1)
        .map(apaAuthor)
        .join(", ") + `, & ${apaAuthor(authors[authors.length - 1])}`;
  } else if (authors.length > 3) {
    authorText = `${apaAuthor(authors[0])}, et al.`;
  }
  const year = paper.year || "n.d.";
  const title = (paper.title || "").trim().replace(/\.$/, "");
  const venue = paper.venue ? `${paper.venue}.` : `${sourceLabel(paper.source)}.`;
  const doi = paper.doi ? `https://doi.org/${paper.doi}` : "";
  const idPart =
    doi || (paper.arxiv_id ? `https://arxiv.org/abs/${paper.arxiv_id}` : paper.link || "");
  return `${authorText} (${year}). ${title}. ${venue}${idPart ? ` ${idPart}` : ""}`;
}

export function validationCountsFor(papers) {
  const counts = { authorised: 0, partial: 0, not_authorised: 0 };
  for (const paper of papers || []) {
    const status = paper.validation?.status;
    if (status && counts[status] !== undefined) counts[status] += 1;
  }
  return counts;
}

export function validationPillText(counts) {
  const parts = [`${counts.authorised} authorised`];
  if (counts.partial) parts.push(`${counts.partial} partial`);
  if (counts.not_authorised) parts.push(`${counts.not_authorised} not authorised`);
  return parts.join(" · ");
}

export function validationPillClass(counts) {
  if (counts.not_authorised) return "v-not_authorised";
  if (counts.partial) return "v-partial";
  return "v-authorised";
}

// ---------- Export helpers ----------

export function fileSlug(text) {
  const slug = String(text || "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 60);
  return slug || "researchmate";
}

function bibtexClean(value) {
  return String(value || "")
    .replace(/[\\{}]/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

function titleWord(title) {
  const words = String(title || "").toLowerCase().match(/[a-z0-9]+/g) || [];
  return words.find((word) => word.length > 3) || words[0] || "paper";
}

function bibtexKey(paper, used) {
  const first = (paper.authors || [])[0] || "unknown";
  const parts = String(first)
    .replace(/[^A-Za-z\s-]/g, " ")
    .trim()
    .split(/\s+/)
    .filter(Boolean);
  const last = (parts[parts.length - 1] || "unknown").toLowerCase().replace(/[^a-z0-9]/g, "") || "unknown";
  const base = `${last}${paper.year || "nd"}${titleWord(paper.title)}`;
  let key = base;
  let suffix = 0;
  while (used.has(key)) {
    suffix += 1;
    key = `${base}${String.fromCharCode(96 + suffix)}`;
  }
  used.add(key);
  return key;
}

// BibTeX file with one @article entry per paper.
export function toBibTeX(record) {
  const used = new Set();
  const entries = (record.papers || []).map((paper) => {
    const fields = [];
    const push = (name, value) => {
      const text = bibtexClean(value);
      if (text) fields.push(`  ${name} = {${text}}`);
    };
    push("title", paper.title);
    push(
      "author",
      (paper.authors || [])
        .map(bibtexClean)
        .filter(Boolean)
        .join(" and ")
    );
    push("year", paper.year || "");
    push("journal", paper.venue || sourceLabel(paper.source));
    push("doi", paper.doi || "");
    if (paper.arxiv_id) {
      push("eprint", paper.arxiv_id);
      push("archiveprefix", "arXiv");
    }
    push("url", paper.link || "");
    return `@article{${bibtexKey(paper, used)},\n${fields.join(",\n")}\n}`;
  });
  const header = `% ResearchMate export: ${bibtexClean(record.topic)}\n`;
  return header + (entries.join("\n\n") || "% No papers.") + "\n";
}

// RIS file that reference managers such as Zotero and EndNote can import.
export function toRIS(record) {
  const flat = (text) => String(text || "").replace(/\s+/g, " ").trim();
  const lines = [];
  for (const paper of record.papers || []) {
    lines.push("TY  - JOUR");
    if (flat(paper.title)) lines.push(`TI  - ${flat(paper.title)}`);
    for (const author of paper.authors || []) {
      if (flat(author)) lines.push(`AU  - ${flat(author)}`);
    }
    if (paper.year) lines.push(`PY  - ${paper.year}`);
    lines.push(`JO  - ${flat(paper.venue || sourceLabel(paper.source))}`);
    if (paper.doi) lines.push(`DO  - ${flat(paper.doi)}`);
    if (paper.arxiv_id) lines.push(`AN  - arXiv:${flat(paper.arxiv_id)}`);
    if (paper.link) lines.push(`UR  - ${flat(paper.link)}`);
    if (paper.abstract) lines.push(`AB  - ${flat(paper.abstract)}`);
    lines.push("ER  - ", "");
  }
  return lines.join("\r\n");
}

// One Markdown file with the brief and a numbered reference list.
export function toMarkdown(record) {
  const papers = record.papers || [];
  const counts = validationCountsFor(papers);
  const lines = [`# ${record.topic}`, ""];
  lines.push(`Saved: ${formatDate(record.created_at) || "unknown"}`);
  const meta = [`${papers.length} ${papers.length === 1 ? "paper" : "papers"}`];
  if (papers.length > 0) meta.push(validationPillText(counts));
  if (record.llm_used) meta.push(`AI brief · ${record.llm_model || "model"}`);
  lines.push(meta.join(" · "), "");
  if (record.report) lines.push(record.report.trim(), "");
  if (papers.length > 0) {
    lines.push("## References", "");
    papers.forEach((paper, index) => {
      lines.push(`${index + 1}. ${citationText(paper)}`);
    });
    lines.push("");
  }
  return lines.join("\n");
}

export function downloadText(filename, text, mime = "text/plain;charset=utf-8") {
  const blob = new Blob([text], { type: mime });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.rel = "noopener";
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
