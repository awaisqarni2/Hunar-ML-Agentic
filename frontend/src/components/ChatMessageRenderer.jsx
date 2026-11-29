// ChatMessageRenderer — zero-dependency, XSS-safe structured Markdown renderer
// for ChatView responses. Supports fenced code blocks (via CodeExampleBox with
// #1D2227 syntax highlighting, Wrap & Copy), headings, tables, blockquotes,
// ordered/unordered lists, horizontal rules, inline code, bold/italics/strike,
// and clickable external [Title](https://...) / bare https:// links.

import React from 'react';
import CodeExampleBox from './roadmap/CodeExampleBox.jsx';

function sanitizeExternalUrl(rawUrl) {
  const cleaned = String(rawUrl || '').trim().replace(/[.,;:!?)\]}'">]+$/, '');
  if (!cleaned) return null;
  try {
    const parsed = new URL(cleaned);
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return null;
    return cleaned;
  } catch {
    return null;
  }
}

const INLINE_TOKEN_SOURCE = '(`[^`\\n]+`|\\[[^\\]]+\\]\\(https?:\\/\\/[^\\s)]+\\)|https?:\\/\\/[^\\s<>)"\']+|\\*\\*[^*]+\\*\\*|~~[^~]+~~|\\*[^*\\n]+\\*)';

function renderInlineNodes(text, keyPrefix = 'in', depth = 0) {
  const str = String(text ?? '');
  if (!str) return null;
  if (depth > 6) return str;
  const re = new RegExp(INLINE_TOKEN_SOURCE, 'gi');
  const out = [];
  let lastIndex = 0;
  let tokenIdx = 0;

  let match;
  while ((match = re.exec(str)) !== null) {
    if (match.index > lastIndex) {
      out.push(str.slice(lastIndex, match.index));
    }
    const tok = match[0];
    const key = `${keyPrefix}-${tokenIdx++}`;

    if (tok.startsWith('`') && tok.endsWith('`') && tok.length >= 2) {
      out.push(
        <code key={key} className="hunar-md-inline-code">
          {tok.slice(1, -1)}
        </code>,
      );
    } else if (tok.startsWith('[')) {
      const linkMatch = /^\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)$/i.exec(tok);
      const safeHref = linkMatch ? sanitizeExternalUrl(linkMatch[2]) : null;
      if (linkMatch && safeHref) {
        out.push(
          <a
            key={key}
            href={safeHref}
            target="_blank"
            rel="noopener noreferrer"
            className="hunar-md-link"
          >
            {linkMatch[1]}
            <span aria-hidden="true" className="hunar-md-link-arrow"> ↗</span>
          </a>,
        );
      } else {
        out.push(tok);
      }
    } else if (/^https?:\/\//i.test(tok)) {
      const trimmed = tok.replace(/[.,;:!?)]+$/, '');
      const trailing = tok.slice(trimmed.length);
      const safeHref = sanitizeExternalUrl(trimmed);
      if (safeHref) {
        out.push(
          <React.Fragment key={key}>
            <a
              href={safeHref}
              target="_blank"
              rel="noopener noreferrer"
              className="hunar-md-link"
            >
              {trimmed}
              <span aria-hidden="true" className="hunar-md-link-arrow"> ↗</span>
            </a>
            {trailing}
          </React.Fragment>,
        );
      } else {
        out.push(tok);
      }
    } else if (tok.startsWith('**') && tok.endsWith('**') && tok.length > 4) {
      out.push(
        <strong key={key} className="font-bold text-white">
          {renderInlineNodes(tok.slice(2, -2), `${key}-b`, depth + 1)}
        </strong>,
      );
    } else if (tok.startsWith('~~') && tok.endsWith('~~') && tok.length > 4) {
      out.push(
        <del key={key} className="text-slate-400">
          {renderInlineNodes(tok.slice(2, -2), `${key}-s`, depth + 1)}
        </del>,
      );
    } else if (tok.startsWith('*') && tok.endsWith('*') && tok.length > 2) {
      out.push(
        <em key={key} className="italic text-slate-200">
          {renderInlineNodes(tok.slice(1, -1), `${key}-i`, depth + 1)}
        </em>,
      );
    } else {
      out.push(tok);
    }

    if (re.lastIndex === match.index) {
      re.lastIndex += 1;
    }
    lastIndex = re.lastIndex;
  }

  if (lastIndex < str.length) {
    out.push(str.slice(lastIndex));
  }
  return out;
}

function isTableSeparatorLine(line) {
  return /^\s*\|?(\s*:?-{3,}:?\s*\|)+\s*:?-{3,}:?\s*\|?\s*$/.test(line || '');
}

function splitTableRow(line) {
  const trimmed = String(line || '').trim();
  const inner = trimmed.replace(/^\|/, '').replace(/\|$/, '');
  return inner.split('|').map((cell) => cell.trim());
}

function parseBlocks(markdown) {
  const lines = String(markdown ?? '').replace(/\r\n/g, '\n').split('\n');
  const blocks = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    if (!trimmed) {
      i += 1;
      continue;
    }

    // Fenced code block ```lang
    const fenceMatch = /^```([^\n]*)$/.exec(trimmed);
    if (fenceMatch) {
      const lang = (fenceMatch[1] || '').trim().split(/\s+/)[0] || 'Code';
      const codeLines = [];
      i += 1;
      while (i < lines.length && !/^```\s*$/.test(lines[i].trim())) {
        codeLines.push(lines[i]);
        i += 1;
      }
      if (i < lines.length) i += 1; // consume closing ```
      blocks.push({ type: 'code', language: lang, code: codeLines.join('\n') });
      continue;
    }

    // Horizontal rule
    if (/^(-{3,}|\*{3,}|_{3,})$/.test(trimmed)) {
      blocks.push({ type: 'hr' });
      i += 1;
      continue;
    }

    // Heading (# to ####)
    const headingMatch = /^(#{1,4})\s+(.+)$/.exec(trimmed);
    if (headingMatch) {
      blocks.push({
        type: 'heading',
        level: headingMatch[1].length,
        text: headingMatch[2],
      });
      i += 1;
      continue;
    }

    // Table (header row + separator row)
    if (
      trimmed.includes('|')
      && i + 1 < lines.length
      && isTableSeparatorLine(lines[i + 1])
    ) {
      const headers = splitTableRow(trimmed);
      i += 2;
      const rows = [];
      while (i < lines.length && lines[i].trim() && lines[i].includes('|')) {
        rows.push(splitTableRow(lines[i]));
        i += 1;
      }
      blocks.push({ type: 'table', headers, rows });
      continue;
    }

    // Blockquote (> ...)
    if (/^>\s?/.test(trimmed)) {
      const quoteLines = [];
      while (i < lines.length && /^>\s?/.test(lines[i].trim())) {
        quoteLines.push(lines[i].trim().replace(/^>\s?/, ''));
        i += 1;
      }
      blocks.push({ type: 'quote', text: quoteLines.join('\n') });
      continue;
    }

    // Unordered list (- , * , • )
    if (/^[-*•]\s+/.test(trimmed)) {
      const items = [];
      while (i < lines.length && /^[-*•]\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^[-*•]\s+/, ''));
        i += 1;
      }
      blocks.push({ type: 'ul', items });
      continue;
    }

    // Ordered list (1. , 2. )
    if (/^\d+[.)]\s+/.test(trimmed)) {
      const items = [];
      while (i < lines.length && /^\d+[.)]\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^\d+[.)]\s+/, ''));
        i += 1;
      }
      blocks.push({ type: 'ol', items });
      continue;
    }

    // Paragraph (collect consecutive plain text lines until blank/block boundary)
    const paraLines = [];
    while (i < lines.length) {
      const cur = lines[i];
      const curTrim = cur.trim();
      if (!curTrim) break;
      if (
        /^```/.test(curTrim)
        || /^#{1,4}\s+/.test(curTrim)
        || /^(-{3,}|\*{3,}|_{3,})$/.test(curTrim)
        || /^>\s?/.test(curTrim)
        || /^[-*•]\s+/.test(curTrim)
        || /^\d+[.)]\s+/.test(curTrim)
        || (curTrim.includes('|') && i + 1 < lines.length && isTableSeparatorLine(lines[i + 1]))
      ) {
        break;
      }
      paraLines.push(cur);
      i += 1;
    }
    if (paraLines.length === 0) {
      paraLines.push(line);
      i += 1;
    }
    blocks.push({ type: 'p', lines: paraLines });
  }

  return blocks;
}

export default function ChatMessageRenderer({ text }) {
  const blocks = parseBlocks(text);
  if (blocks.length === 0) return null;

  return (
    <div className="hunar-md-root text-[15px] leading-relaxed text-slate-100">
      {blocks.map((block, idx) => {
        if (block.type === 'code') {
          return (
            <div key={idx} className="my-3">
              <CodeExampleBox
                language={block.language || 'Code'}
                code={block.code}
              />
            </div>
          );
        }

        if (block.type === 'hr') {
          return <hr key={idx} className="hunar-md-hr" />;
        }

        if (block.type === 'heading') {
          const cls = block.level === 1
            ? 'hunar-md-h1'
            : block.level === 2
              ? 'hunar-md-h2'
              : 'hunar-md-h3';
          const Tag = block.level === 1 ? 'h2' : block.level === 2 ? 'h3' : 'h4';
          return (
            <Tag key={idx} className={cls}>
              {renderInlineNodes(block.text, `h-${idx}`)}
            </Tag>
          );
        }

        if (block.type === 'quote') {
          return (
            <blockquote key={idx} className="hunar-md-quote">
              {block.text.split('\n').map((qLine, qi) => (
                <p key={qi} className={qi > 0 ? 'mt-1.5' : ''}>
                  {renderInlineNodes(qLine, `q-${idx}-${qi}`)}
                </p>
              ))}
            </blockquote>
          );
        }

        if (block.type === 'ul') {
          return (
            <ul key={idx} className="hunar-md-ul">
              {block.items.map((item, li) => (
                <li key={li}>{renderInlineNodes(item, `ul-${idx}-${li}`)}</li>
              ))}
            </ul>
          );
        }

        if (block.type === 'ol') {
          return (
            <ol key={idx} className="hunar-md-ol">
              {block.items.map((item, li) => (
                <li key={li}>{renderInlineNodes(item, `ol-${idx}-${li}`)}</li>
              ))}
            </ol>
          );
        }

        if (block.type === 'table') {
          return (
            <div key={idx} className="hunar-md-table-wrap">
              <table className="hunar-md-table">
                <thead>
                  <tr>
                    {block.headers.map((h, hi) => (
                      <th key={hi}>{renderInlineNodes(h, `th-${idx}-${hi}`)}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {block.rows.map((row, ri) => (
                    <tr key={ri}>
                      {block.headers.map((_, ci) => (
                        <td key={ci}>{renderInlineNodes(row[ci] || '', `td-${idx}-${ri}-${ci}`)}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          );
        }

        return (
          <p key={idx} className="hunar-md-p">
            {block.lines.map((pLine, pi) => (
              <React.Fragment key={pi}>
                {pi > 0 && <br />}
                {renderInlineNodes(pLine, `p-${idx}-${pi}`)}
              </React.Fragment>
            ))}
          </p>
        );
      })}
    </div>
  );
}
