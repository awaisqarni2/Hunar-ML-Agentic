// Markdown utilities for chat replies — zero external dependency, XSS-safe.
//
// `renderMarkdown` stays available for compact surfaces (AssistantWidget)
// and safely renders links, inline code, bold, italics, and bullets after
// full HTML-escaping.
// `mergeMessageSources` merges backend-provided verified web sources with any
// Markdown or bare http(s) URLs present in the reply, deduplicated and capped.

function cleanSafeUrl(rawUrl) {
  const cleaned = String(rawUrl || '').trim().replace(/[.,;:!?)\]}'">]+$/, '');
  if (!cleaned) return null;
  try {
    const parsed = new URL(cleaned);
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
      return null;
    }
    const domain = parsed.hostname.toLowerCase().replace(/^www\./, '');
    if (!domain) return null;
    const normPath = (parsed.pathname || '').replace(/\/+$/, '').toLowerCase();
    const key = `${domain}${normPath}${parsed.search || ''}`;
    return { url: cleaned, domain, key };
  } catch {
    return null;
  }
}

export function mergeMessageSources(text, apiSources = [], maxItems = 6) {
  const merged = [];
  const seen = new Set();

  function addSource(title, rawUrl) {
    if (merged.length >= maxItems) return;
    const info = cleanSafeUrl(rawUrl);
    if (!info || seen.has(info.key)) return;
    seen.add(info.key);
    const cleanTitle = String(title || '').trim() || info.domain;
    merged.push({
      title: cleanTitle.slice(0, 120),
      url: info.url,
      domain: info.domain,
    });
  }

  if (Array.isArray(apiSources)) {
    for (const item of apiSources) {
      if (item && typeof item === 'object') {
        addSource(item.title, item.url);
      }
    }
  }

  const rawText = String(text || '');
  const mdRe = /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/gi;
  let match;
  while ((match = mdRe.exec(rawText)) !== null) {
    addSource(match[1], match[2]);
  }

  const urlRe = /https?:\/\/[^\s<>"')\]]+/gi;
  while ((match = urlRe.exec(rawText)) !== null) {
    addSource('', match[0]);
  }

  return merged;
}

export function renderMarkdown(text) {
  let safe = String(text ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');

  const codePlaceholders = [];
  safe = safe.replace(/`([^`\n]+)`/g, (_, inner) => {
    const idx = codePlaceholders.length;
    codePlaceholders.push(`<code>${inner}</code>`);
    return `@@CODE_${idx}@@`;
  });

  const linkPlaceholders = [];
  safe = safe.replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/gi, (full, label, rawUrl) => {
    const info = cleanSafeUrl(rawUrl);
    if (!info) return full;
    const idx = linkPlaceholders.length;
    const escapedUrl = info.url
      .replace(/&/g, '&amp;')
      .replace(/"/g, '&quot;');
    linkPlaceholders.push(
      `<a href="${escapedUrl}" target="_blank" rel="noopener noreferrer" class="hunar-md-link">${label} ↗</a>`,
    );
    return `@@LINK_${idx}@@`;
  });

  safe = safe.replace(/(https?:\/\/[^\s<>"')\]]+)/gi, (rawUrl) => {
    const info = cleanSafeUrl(rawUrl);
    if (!info) return rawUrl;
    const idx = linkPlaceholders.length;
    const escapedUrl = info.url
      .replace(/&/g, '&amp;')
      .replace(/"/g, '&quot;');
    linkPlaceholders.push(
      `<a href="${escapedUrl}" target="_blank" rel="noopener noreferrer" class="hunar-md-link">${info.domain} ↗</a>`,
    );
    return `@@LINK_${idx}@@`;
  });

  safe = safe
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/\*([^*\n]+)\*/g, '<em>$1</em>')
    .replace(/^[-*] /gm, '• ');

  safe = safe.replace(/@@LINK_(\d+)@@/g, (_, idx) => linkPlaceholders[Number(idx)] || '');
  safe = safe.replace(/@@CODE_(\d+)@@/g, (_, idx) => codePlaceholders[Number(idx)] || '');
  return safe;
}
