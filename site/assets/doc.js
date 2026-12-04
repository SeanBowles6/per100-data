// Render one docs/*.md file. Links to other docs stay on the site; links to code go to GitHub.
{
  const DOCS = ['findings', 'methodology', 'fatigue_index', 'json_format', 'automation', 'data_dictionary', 'known_issues'];
  const REPO = 'https://github.com/SeanBowles6/per100-data/blob/main/';
  const name = new URLSearchParams(location.search).get('d');
  const d = DOCS.includes(name) ? name : 'findings';
  const el = document.getElementById('doc');
  document.querySelectorAll('nav a[data-doc]').forEach(a => { if (a.dataset.doc === d) a.setAttribute('aria-current', 'page'); });

  fetch(`docs/${d}.md`, { cache: 'no-cache' }).then(r => {
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    return r.text();
  }).then(md => {
    el.innerHTML = marked.parse(md);  // our own repository's Markdown, not user input
    el.querySelectorAll('img').forEach(img => {
      img.src = img.getAttribute('src').replace(/^(\.\.\/)?analysis\/figures\//, 'figures/');
      img.loading = 'lazy';
    });
    el.querySelectorAll('a[href]').forEach(a => {
      const h = a.getAttribute('href');
      if (/^https?:|^#|^mailto:/.test(h)) return;
      const m = h.match(/^(?:\.\/)?([a-z_]+)\.md(#.*)?$/);
      if (m && DOCS.includes(m[1])) { a.href = `doc.html?d=${m[1]}${m[2] ?? ''}`; return; }
      a.href = REPO + h.replace(/^\.\.\//, '').replace(/^\.\//, 'docs/');
    });
    el.querySelectorAll('table').forEach(t => { const w = document.createElement('div'); w.className = 'tbl'; t.before(w); w.append(t); });
    const h1 = el.querySelector('h1');
    if (h1) document.title = `${h1.textContent} · Per100`;
    if (location.hash) document.getElementById(location.hash.slice(1))?.scrollIntoView();
  }).catch(e => { el.textContent = `Could not load this page (${e.message}).`; });
}
