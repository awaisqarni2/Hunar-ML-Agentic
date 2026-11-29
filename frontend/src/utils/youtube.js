// Helpers for parsing & normalizing any YouTube URL (watch?v=, /live/, youtu.be/, /embed/, /shorts/).

const YT_ID_RE = /^[A-Za-z0-9_-]{11}$/;
const YT_URL_RE = /(?:[?&]v=|youtu\.be\/|youtube\.com\/(?:embed|live|shorts|v)\/)([A-Za-z0-9_-]{11})/;

export function extractYouTubeId(url) {
  const raw = String(url || '').trim();
  if (!raw) return '';
  if (YT_ID_RE.test(raw)) return raw;
  const m = raw.match(YT_URL_RE);
  return m ? m[1] : '';
}

export function normalizeYouTubeUrl(url) {
  const id = extractYouTubeId(url);
  return id ? `https://www.youtube.com/watch?v=${id}` : '';
}

export function toYouTubeEmbedUrl(url) {
  const id = extractYouTubeId(url);
  return id ? `https://www.youtube.com/embed/${id}?rel=0` : '';
}
