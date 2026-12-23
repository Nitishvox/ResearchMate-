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
