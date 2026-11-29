// CodeExampleBox — syntax-highlighted dark code editor card matching the
// #1D2227 code background, header bar (</> Language + Wrap toggle + Copy),
// and easy explanation caption below. Uses pure React token spans (zero HTML injection).

import { useState } from 'react';

const KEYWORDS = new Set([
  // Python
  'def', 'class', 'return', 'import', 'from', 'as', 'if', 'elif', 'else',
  'for', 'while', 'in', 'not', 'and', 'or', 'is', 'try', 'except', 'finally',
  'with', 'async', 'await', 'yield', 'lambda', 'pass', 'break', 'continue',
  'raise', 'global', 'nonlocal',
  // JS / TS
  'function', 'const', 'let', 'var', 'export', 'default', 'new', 'typeof',
  'interface', 'type', 'extends', 'implements',
  // SQL
  'select', 'from', 'where', 'join', 'inner', 'left', 'right', 'on', 'group',
  'by', 'order', 'desc', 'asc', 'limit', 'insert', 'into', 'values', 'update',
  'set', 'delete', 'create', 'table', 'having', 'distinct', 'union', 'case',
  'when', 'then', 'end', 'over', 'partition',
]);

const BOOLEANS_NULL = new Set(['True', 'False', 'None', 'true', 'false', 'null', 'undefined']);

const BUILTINS = new Set([
  'print', 'type', 'len', 'range', 'str', 'int', 'float', 'list', 'dict', 'set',
  'tuple', 'bool', 'enumerate', 'zip', 'sum', 'min', 'max', 'sorted', 'isinstance',
  'open', 'asyncio', 'console', 'log', 'fetch', 'useState', 'useEffect', 'useRef',
  'main', 'run', 'sleep', 'greetLearner', 'fetch_topic',
]);

const TOKEN_COLORS = {
  comment: '#9CA3AF',
  string: '#86EFAC',
  number: '#FB923C',
  keyword: '#C084FC',
  builtin: '#A78BFA',
  operator: '#F472B6',
  ident: '#DDD6FE',
  plain: '#E2E8F0',
};

function tokenizeLine(line, language) {
  const lang = String(language || '').toLowerCase();
  const useSqlComment = lang.includes('sql');
  const useSlashComment = !lang.includes('python') && !lang.includes('bash') && !lang.includes('sh');
  const parts = [];
  let i = 0;

  while (i < line.length) {
    // Comments (#, --, or //)
    if (
      line[i] === '#'
      || (useSqlComment && line.slice(i, i + 2) === '--')
      || (useSlashComment && line.slice(i, i + 2) === '//')
    ) {
      parts.push({ type: 'comment', text: line.slice(i) });
      break;
    }

    // Strings ('...', "...", `...`)
    if (line[i] === '"' || line[i] === '\'' || line[i] === '`') {
      const quote = line[i];
      let j = i + 1;
      while (j < line.length) {
        if (line[j] === '\\' && j + 1 < line.length) {
          j += 2;
          continue;
        }
        if (line[j] === quote) {
          j += 1;
          break;
        }
        j += 1;
      }
      parts.push({ type: 'string', text: line.slice(i, j) });
      i = j;
      continue;
    }

    // Numbers
    if (/[0-9]/.test(line[i]) && (i === 0 || !/[A-Za-z_]/.test(line[i - 1]))) {
      let j = i + 1;
      while (j < line.length && /[0-9._]/.test(line[j])) j += 1;
      parts.push({ type: 'number', text: line.slice(i, j) });
      i = j;
      continue;
    }

    // Identifiers & keywords
    if (/[A-Za-z_]/.test(line[i])) {
      let j = i + 1;
      while (j < line.length && /[A-Za-z0-9_]/.test(line[j])) j += 1;
      const word = line.slice(i, j);
      const lowWord = word.toLowerCase();
      let type = 'ident';
      if (BOOLEANS_NULL.has(word)) {
        type = 'number';
      } else if (KEYWORDS.has(word) || (useSqlComment && KEYWORDS.has(lowWord))) {
        type = 'keyword';
      } else if (BUILTINS.has(word) || line[j] === '(') {
        type = 'builtin';
      }
      parts.push({ type, text: word });
      i = j;
      continue;
    }

    // Operators
    if ('=+-*/<>!&|%'.includes(line[i])) {
      let j = i + 1;
      while (j < line.length && '=+-*/<>!&|%'.includes(line[j])) j += 1;
      parts.push({ type: 'operator', text: line.slice(i, j) });
      i = j;
      continue;
    }

    // Punctuation & whitespace
    let j = i + 1;
    while (
      j < line.length
      && line[j] !== '#'
      && line[j] !== '"'
      && line[j] !== '\''
      && line[j] !== '`'
      && !/[A-Za-z0-9_=+\-*/<>!&|%]/.test(line[j])
    ) {
      if (useSqlComment && line.slice(j, j + 2) === '--') break;
      if (useSlashComment && line.slice(j, j + 2) === '//') break;
      j += 1;
    }
    parts.push({ type: 'plain', text: line.slice(i, j) });
    i = j;
  }

  return parts;
}

export default function CodeExampleBox({ title, language = 'Python', code = '', explanation = '' }) {
  const [wrapped, setWrapped] = useState(false);
  const [copied, setCopied] = useState(false);

  const rawCode = String(code || '').replace(/\r\n/g, '\n');
  if (!rawCode.trim()) return null;

  function handleCopy() {
    if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
      navigator.clipboard.writeText(rawCode).catch(() => {});
    }
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  }

  const lines = rawCode.split('\n');

  return (
    <div className="rm-code-section">
      {title && <div className="rm-code-title">{title}</div>}
      <div className="rm-code-card">
        <div className="rm-code-head">
          <span className="rm-code-lang">
            <span aria-hidden="true" style={{ fontWeight: 700, opacity: 0.9 }}>&lt;/&gt;</span>{' '}
            {language || 'Code'}
          </span>
          <div className="rm-code-actions">
            <button
              type="button"
              className={`rm-code-btn${wrapped ? ' is-active' : ''}`}
              onClick={() => setWrapped((v) => !v)}
              title={wrapped ? 'Disable line wrapping' : 'Wrap long lines'}
              aria-label={wrapped ? 'Disable line wrapping' : 'Wrap long lines'}
            >
              ↦ Wrap
            </button>
            <button
              type="button"
              className="rm-code-btn"
              onClick={handleCopy}
              title="Copy code"
              aria-label="Copy code"
            >
              {copied ? '✓ Copied' : '⧉ Copy'}
            </button>
          </div>
        </div>
        <pre className={`rm-code-pre${wrapped ? ' is-wrapped' : ''}`}>
          <code>
            {lines.map((line, li) => (
              <span key={li} style={{ display: 'block', minHeight: '1.5em' }}>
                {line === ''
                  ? ' '
                  : tokenizeLine(line, language).map((tok, ti) => (
                      <span key={ti} style={{ color: TOKEN_COLORS[tok.type] || TOKEN_COLORS.plain }}>
                        {tok.text}
                      </span>
                    ))}
              </span>
            ))}
          </code>
        </pre>
      </div>
      {explanation && <p className="rm-code-caption">{explanation}</p>}
    </div>
  );
}
