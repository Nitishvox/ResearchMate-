import React from "react";

const INLINE_RE =
  /(\*\*[^*]+\*\*|\*[^*\n]+\*|`[^`]+`|\[[^\]]+\]\(https?:\/\/[^)\s]+\)|\[\d+\])/g;

function renderInline(text, onCitation) {
  const parts = text.split(INLINE_RE).filter((part) => part !== undefined && part !== "");
  return parts.map((part, index) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return <strong key={index}>{part.slice(2, -2)}</strong>;
    }
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
      return <code key={index}>{part.slice(1, -1)}</code>;
    }
    if (part.startsWith("*") && part.endsWith("*") && part.length > 2) {
      return <em key={index}>{part.slice(1, -1)}</em>;
    }
    const link = part.match(/^\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)$/);
    if (link) {
      return (
        <a key={index} href={link[2]} target="_blank" rel="noreferrer">
          {link[1]}
        </a>
      );
    }
    const citation = part.match(/^\[(\d+)\]$/);
    if (citation && onCitation) {
      const number = Number(citation[1]);
      return (
        <button
          key={index}
          type="button"
          className="cite-link"
          onClick={() => onCitation(number)}
          aria-label={`Open paper ${number} in the reader`}
          title={`Open paper ${number} in the reader`}
        >
          [{number}]
        </button>
      );
    }
    return <React.Fragment key={index}>{part}</React.Fragment>;
  });
}

// Small Markdown renderer for headings, lists, paragraphs and inline styles.
// Citation marks like [1] become buttons when onCitation is given.
// Every heading gets a stable id (md-sec-N) so the report can link to sections.
function Markdown({ text, onCitation }) {
  const lines = (text || "").replace(/\r\n/g, "\n").split("\n");
  const blocks = [];
  let list = null;

  const flushList = () => {
    if (list) {
      blocks.push(list);
      list = null;
    }
  };

  for (const raw of lines) {
    const line = raw.trimEnd();
    if (!line.trim()) {
      flushList();
      continue;
    }

    const heading = line.match(/^(#{1,6})\s+(.*)$/);
    if (heading) {
      flushList();
      blocks.push({ type: "heading", level: Math.min(heading[1].length, 5), text: heading[2] });
      continue;
    }

    const bullet = line.match(/^\s*[-*•]\s+(.*)$/);
    if (bullet) {
      if (!list || list.type !== "ul") {
        flushList();
        list = { type: "ul", items: [] };
      }
      list.items.push(bullet[1]);
      continue;
    }

    const numbered = line.match(/^\s*\d+[.)]\s+(.*)$/);
    if (numbered) {
      if (!list || list.type !== "ol") {
        flushList();
        list = { type: "ol", items: [] };
      }
      list.items.push(numbered[1]);
      continue;
    }

    flushList();
    blocks.push({ type: "p", text: line });
  }
  flushList();

  let headingIndex = -1;
  return (
    <div className="md">
      {blocks.map((block, index) => {
        if (block.type === "heading") {
          headingIndex += 1;
          const Tag = `h${Math.max(block.level, 2)}`;
          return (
            <Tag key={index} id={`md-sec-${headingIndex}`}>
              {renderInline(block.text, onCitation)}
            </Tag>
          );
        }
        if (block.type === "ul" || block.type === "ol") {
          const Tag = block.type;
          return (
            <Tag key={index}>
              {block.items.map((item, itemIndex) => (
                <li key={itemIndex}>{renderInline(item, onCitation)}</li>
              ))}
            </Tag>
          );
        }
        return <p key={index}>{renderInline(block.text, onCitation)}</p>;
      })}
    </div>
  );
}

export default React.memo(Markdown);
