// ResourceList — the resources of one module (or one day), grouped
// by type so a learner can tell videos from docs at a glance.
// Every link opens in a new tab (target _blank, rel noreferrer).
// A resource with no URL is shown as plain text, never as a dead
// link. `is_free` true/false shows a Free/Paid label; when the
// backend does not say, no label is shown (nothing is invented).

// The order the groups appear in — videos first, then reading.
const TYPE_ORDER = ['video', 'course', 'article', 'docs', 'book', 'project'];

// Plain-English label for each resource type from the API contract.
const TYPE_LABELS = {
  video: 'Videos',
  course: 'Courses',
  article: 'Articles',
  docs: 'Docs',
  book: 'Books',
  project: 'Projects',
};

function typeLabel(type) {
  return TYPE_LABELS[type] || 'Resources';
}

export default function ResourceList({ resources }) {
  const list = Array.isArray(resources) ? resources : [];
  if (list.length === 0) {
    return <p className="empty" style={{ margin: 0 }}>No resources listed yet.</p>;
  }

  // Group by type, keeping the fixed order above; any unknown type
  // lands in its own group at the end instead of being dropped.
  const groups = {};
  for (const r of list) {
    const type = (r && typeof r === 'object' && r.type) || 'other';
    if (!groups[type]) groups[type] = [];
    groups[type].push(r);
  }
  const orderedTypes = [
    ...TYPE_ORDER.filter((t) => groups[t]),
    ...Object.keys(groups).filter((t) => !TYPE_ORDER.includes(t)),
  ];

  return (
    <div>
      {orderedTypes.map((type) => (
        <div key={type} style={{ marginTop: 8 }}>
          <p className="sub" style={{ margin: '4px 0' }}><b>{typeLabel(type)}</b></p>
          <ul className="tp-docs" style={{ margin: 0 }}>
            {groups[type].map((r, i) => {
              // A resource may be a plain string (older data) or an
              // object {title, url, type, is_free} (the new shape).
              const title = typeof r === 'string' ? r : (r.title || r.url || '');
              const url = r && typeof r === 'object' ? (r.url || '') : '';
              const isFree = r && typeof r === 'object' ? r.is_free : undefined;
              const isSearch = !!(r && typeof r === 'object' && r.is_search_suggestion);
              const searchQ = (r && typeof r === 'object' && r.search_query) || title;
              return (
                <li key={i}>
                  {url ? (
                    <a href={url} target="_blank" rel="noreferrer">{title} ↗</a>
                  ) : (
                    <span>
                      {title}
                      {isSearch && (
                        <>
                          {' '}
                          <span className="pill pill-b" title={`Search suggestion: ${searchQ}`}>Search suggestion</span>
                        </>
                      )}
                    </span>
                  )}
                  {' '}
                  {isFree === true && <span className="pill pill-g">Free</span>}
                  {isFree === false && <span className="pill pill-a">Paid</span>}
                </li>
              );
            })}
          </ul>
        </div>
      ))}
    </div>
  );
}
