"""Builds book.html from the generated original.
Usage: python tools/build_book.py [path-to-original] [--out OUT.html] [--standalone OUT.html]
The original defaults to build/iskcon-law-original.html, made by the pipeline (tools/update.py --rebuild-only).
--out writes the site page somewhere other than book.html (update.py stages the site this way).
--standalone writes one sendable file without the site top bar (no links to index.html or the PDF)."""
import argparse
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ORIGINAL = ROOT / 'build' / 'iskcon-law-original.html'

FAVICON = ('<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns=\'http://www.w3.org/2000/svg\' viewBox=\'0 0 16 16\'%3E'
           '%3Crect width=\'16\' height=\'16\' rx=\'3\' fill=\'%231E2761\'/%3E'
           '%3Cpath d=\'M4 4.5h8M4 8h8M4 11.5h5\' stroke=\'%23D99A2B\' stroke-width=\'1.8\' stroke-linecap=\'round\'/%3E%3C/svg%3E">')

SITE_STYLE = """<style>
.topbar { font-family: var(--sans); font-size: 0.88em; background: #1E2761; color: #CADCFC; padding: 8px 24px; display: flex; gap: 18px; align-items: center; flex-wrap: wrap; }
.topbar .topbar-title { color: #fff; margin-right: auto; }
.topbar a { color: #D99A2B; text-decoration: none; }
.topbar a:hover { text-decoration: underline; }
.chapter-shell { padding: 26px 24px 10px; border-top: 3px double var(--line); }
[id] { scroll-margin-top: 72px; }
.chapter-shell .law-head { font-size: 1.7em; border-bottom: 2px solid var(--accent); padding-bottom: 6px; }
.chapter-hint { font-family: var(--sans); font-size: 0.85em; color: var(--muted); margin: 8px 0 0; }
@media (max-width: 640px) {
  header.cover { padding: 24px 16px 16px; }
  header.cover h1 { font-size: 1.6em; }
  .wrap { padding: 0 16px 60px; }
  .topbar { padding: 6px 16px; gap: 14px; }
  .searchbar { padding: 8px 16px; }
  .searchbar input[type=search] { flex-basis: 100%; min-width: 0; }
  nav.toc { padding: 16px; }
  .toc-controls { float: none; margin: 0 0 10px; }
  nav.toc ol { padding-left: 14px; }
  .law-container.lvl1, .chapter-shell { padding: 20px 12px 8px; }
  [id] { scroll-margin-top: 118px; }
  .law-container.lvl2, .law-container.lvl3, .law-container.lvl4, .law-container.lvl5, .law-container.lvl6 { padding-left: 10px; }
  .chapter-general-block { margin-left: 0; }
  .article { padding: 12px 12px 14px; }
  .node-body p, .article .body p { text-align: left; }
  body { overflow-wrap: anywhere; }
  table.crosswalk-table, table.book-table { display: block; overflow-x: auto; overflow-wrap: normal; }
  table.crosswalk-table > tbody, table.book-table > tbody { display: table; border-collapse: collapse; }
  table.crosswalk-table > tbody { width: 100%; min-width: 36rem; }
  footer.build { padding: 24px 16px 40px; }
}
mark.hit { background: #FFE58A; color: inherit; padding: 0 1px; border-radius: 2px; }
mark.hit.current { background: #F5A623; box-shadow: 0 0 0 2px #C38A24; }
.hitnav { display: inline-flex; align-items: center; gap: 6px; font-size: 0.88em; color: var(--muted); white-space: nowrap; }
.hitnav[hidden] { display: none; }
.searchbar .hitnav button { padding: 4px 10px; }
@media print { mark.hit, mark.hit.current { background: none; box-shadow: none; } }
</style>"""

TOPBAR = """<div class="topbar no-print">
  <span class="topbar-title">ISKCON Law, working draft</span>
  <a href="index.html">About this draft</a>
  <a href="iskcon-law-draft.pdf">PDF</a>
</div>"""

RUNTIME_SCRIPT = """<script>
(function() {
  var UNIT = '.article, .own-content';
  var VISIBLE = '.article:not(.hidden), .own-content:not(.hidden)';
  var input = document.getElementById('searchInput');
  var chapters = [], idToChapter = {}, terms = [], articles = 0;
  // Маркирането се пропуска при над MAX_MARKED съвпадащи раздела или думи под 3
  // знака: иначе първата буква в полето би маркирала десетки хиляди места.
  var MAX_MARKED = 500, marked = [], marks = [], cur = -1, highlight = false;
  var nav = document.createElement('span');
  nav.className = 'hitnav';
  nav.hidden = true;
  nav.innerHTML = '<button type="button" id="hitPrev" title="Previous match (Shift+Enter)">&#8593;</button>'
    + '<span id="hitPos"></span>'
    + '<button type="button" id="hitNext" title="Next match (Enter)">&#8595;</button>';
  document.getElementById('resultCount').insertAdjacentElement('afterend', nav);
  var pos = document.getElementById('hitPos');
  var observer = new IntersectionObserver(function(entries) {
    var near = entries.filter(function(e) { return e.isIntersecting; }).sort(function(a, b) {
      return a.boundingClientRect.top - b.boundingClientRect.top;
    });
    if (!near.length) return;
    expand(idToChapter[near[0].target.id], false);
    near.slice(1).forEach(function(e) { observer.unobserve(e.target); observer.observe(e.target); });
  }, { rootMargin: '600px 0px' });

  Array.prototype.forEach.call(document.querySelectorAll('template.chapter-src'), function(t) {
    var ch = {
      id: t.dataset.chapter, template: t, shell: document.getElementById(t.dataset.chapter), live: null, bySearch: false,
      noHide: t.content.querySelector('.law-container.lvl1').classList.contains('no-hide'),
      units: Array.prototype.map.call(t.content.querySelectorAll(UNIT), function(el) {
        return { text: el.textContent.toLowerCase(), match: true };
      })
    };
    Array.prototype.forEach.call(t.content.querySelectorAll('[id]'), function(el) { idToChapter[el.id] = ch; });
    articles += t.content.querySelectorAll('.article').length;
    chapters.push(ch);
    observer.observe(ch.shell);
  });

  function elements(ch, selector) {
    var out = [];
    ch.live.forEach(function(n) {
      if (n.nodeType !== 1) return;
      if (n.matches(selector)) out.push(n);
      out.push.apply(out, n.querySelectorAll(selector));
    });
    return out;
  }
  function filter(ch) {
    var units = elements(ch, UNIT);
    ch.units.forEach(function(u, i) { units[i].classList.toggle('hidden', !u.match); });
    elements(ch, '.law-container').forEach(function(c) {
      c.classList.toggle('hidden', terms.length > 0 && !c.classList.contains('no-hide') && !c.querySelector(VISIBLE));
    });
    elements(ch, '.chapter-general-block').forEach(function(c) {
      c.classList.toggle('hidden', terms.length > 0 && !c.querySelector('.article:not(.hidden)'));
    });
    ch.live.forEach(function(n) { if (n.nodeType === 1) clearMarks(n); });
    if (highlight) ch.units.forEach(function(u, i) { if (u.match) markIn(units[i]); });
  }
  function clearMarks(root) {
    Array.prototype.forEach.call(root.querySelectorAll('mark.hit'), function(m) {
      var parent = m.parentNode;
      parent.replaceChild(document.createTextNode(m.textContent), m);
      parent.normalize();
    });
  }
  function markIn(el) {
    var walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT, null), nodes = [];
    while (walker.nextNode()) nodes.push(walker.currentNode);
    nodes.forEach(function(node) {
      var text = node.nodeValue, low = text.toLowerCase(), ranges = [], merged = [];
      marked.forEach(function(t) {
        for (var i = low.indexOf(t); i !== -1; i = low.indexOf(t, i + t.length)) ranges.push([i, i + t.length]);
      });
      if (!ranges.length) return;
      ranges.sort(function(a, b) { return a[0] - b[0] || b[1] - a[1]; });
      ranges.forEach(function(r) {
        var last = merged[merged.length - 1];
        if (last && r[0] <= last[1]) last[1] = Math.max(last[1], r[1]); else merged.push(r.slice());
      });
      var frag = document.createDocumentFragment(), at = 0;
      merged.forEach(function(r) {
        if (r[0] > at) frag.appendChild(document.createTextNode(text.slice(at, r[0])));
        var m = document.createElement('mark');
        m.className = 'hit';
        m.textContent = text.slice(r[0], r[1]);
        frag.appendChild(m);
        at = r[1];
      });
      if (at < text.length) frag.appendChild(document.createTextNode(text.slice(at)));
      node.parentNode.replaceChild(frag, node);
    });
  }
  function refreshNav() {
    marks = Array.prototype.slice.call(document.querySelectorAll('mark.hit'));
    cur = -1;
    nav.hidden = !terms.length;
    if (!terms.length) pos.textContent = '';
    else if (!highlight) pos.textContent = marked.length ? 'too many to highlight' : 'type 3+ letters to highlight';
    else pos.textContent = marks.length ? ('0 / ' + marks.length) : '';
  }
  function go(step) {
    if (!marks.length) return;
    if (cur >= 0) marks[cur].classList.remove('current');
    cur = (cur + step + marks.length) % marks.length;
    marks[cur].classList.add('current');
    marks[cur].scrollIntoView({ block: 'center' });
    pos.textContent = (cur + 1) + ' / ' + marks.length;
  }
  function expand(ch, bySearch) {
    if (!ch.live) {
      var clone = document.importNode(ch.template.content, true);
      ch.live = Array.prototype.slice.call(clone.childNodes);
      ch.shell.replaceWith(clone);
      ch.bySearch = true;
      if (terms.length) filter(ch);
    }
    ch.bySearch = ch.bySearch && bySearch;
  }
  function collapse(ch) {
    if (!ch.live) return;
    ch.live[0].parentNode.insertBefore(ch.shell, ch.live[0]);
    ch.live.forEach(function(n) { n.parentNode.removeChild(n); });
    ch.live = null;
    ch.bySearch = false;
    observer.observe(ch.shell);
  }
  function search() {
    terms = input.value.trim().toLowerCase().split(/\\s+/).filter(Boolean);
    var shown = 0, total = 0;
    chapters.forEach(function(ch) {
      ch.hits = 0;
      ch.units.forEach(function(u) {
        u.match = terms.every(function(t) { return u.text.indexOf(t) !== -1; });
        if (u.match) ch.hits++;
      });
      shown += ch.hits;
      total += ch.units.length;
    });
    marked = terms.filter(function(t) { return t.length >= 3; });
    highlight = marked.length > 0 && shown <= MAX_MARKED;
    chapters.forEach(function(ch) {
      var wasLive = !!ch.live;
      if (!terms.length) { ch.shell.classList.remove('hidden'); if (ch.bySearch) collapse(ch); }
      else if (ch.hits) expand(ch, true);
      else if (!ch.noHide) { collapse(ch); ch.shell.classList.add('hidden'); }
      if (wasLive && ch.live) filter(ch);
    });
    document.getElementById('resultCount').textContent = terms.length ? (shown + ' of ' + total + ' sections/entries match') : (articles + ' entries total');
    refreshNav();
  }
  function follow() {
    var id = decodeURIComponent(location.hash.slice(1));
    var ch = idToChapter[id];
    if (!ch) return;
    expand(ch, false);
    document.getElementById(id).scrollIntoView();
  }

  input.addEventListener('input', search);
  document.getElementById('clearBtn').addEventListener('click', function() { input.value = ''; search(); });
  document.getElementById('expandAllBtn').addEventListener('click', function() {
    document.querySelectorAll('#tocNav details').forEach(function(d) { d.open = true; });
  });
  document.getElementById('collapseAllBtn').addEventListener('click', function() {
    document.querySelectorAll('#tocNav details').forEach(function(d) { d.open = false; });
  });
  window.addEventListener('hashchange', follow);
  window.addEventListener('beforeprint', function() { chapters.forEach(function(ch) { expand(ch, false); }); });
  document.getElementById('hitNext').addEventListener('click', function() { go(1); });
  document.getElementById('hitPrev').addEventListener('click', function() { go(-1); });
  input.addEventListener('keydown', function(e) {
    if (e.key === 'Enter') { e.preventDefault(); go(e.shiftKey ? -1 : 1); }
  });
  var q = new URLSearchParams(location.search).get('q');
  if (q) input.value = q;
  search();
  follow();
  // дошъл от връзка с дума: веднага към първото маркирано място
  if (q && !location.hash) go(1);
})();
</script>"""

HINT = 'Opens when you scroll here, search, or follow a link.'
CONTENT_OPEN = re.compile(r'<div\b[^>]*\bid="content"[^>]*>')
CHAPTER_OPEN = re.compile(r'<(?:div|section) class="law-container lvl1[^"]*" id="([^"]+)">')
TOC_COUNT = re.compile(r'<a href="#([^"]+)">[^<]*</a> <span class="count">\(([^)]*)\)</span>')
H2 = re.compile(r'<h2 class="law-head">.*?</h2>', re.S)


def insert_after_line(data, marker, block, eol):
    if data.count(marker) != 1:
        raise SystemExit(f'expected exactly one {marker!r} in the original, found {data.count(marker)}')
    line_end = data.index(eol, data.index(marker)) + len(eol)
    return data[:line_end] + block.replace('\n', eol) + eol + data[line_end:]


def content_bounds(data):
    start = CONTENT_OPEN.search(data)
    depth = 0
    for tag in re.finditer(r'<div\b|</div\s*>', data[start.start():]):
        depth += 1 if tag.group().startswith('<div') else -1
        if depth == 0:
            return start.end(), start.start() + tag.start()
    raise SystemExit('#content is not closed')


def chapter_chunks(inner):
    """Splits the inner HTML of #content at every top-level chapter start. Concatenated, the chunks equal the input."""
    depth, starts = 0, []
    for tag in re.finditer(r'<(/?)(div|section)\b[^>]*>', inner):
        if tag.group(1):
            depth -= 1
        else:
            if depth == 0 and CHAPTER_OPEN.match(tag.group()):
                starts.append(tag.start())
            depth += 1
    return [inner[a:b] for a, b in zip([0] + starts[1:], starts[1:] + [len(inner)])]


def hint(counts):
    if not counts:
        return HINT
    counts = re.sub(r'\bentries\b', 'sections', re.sub(r'\bentry\b', 'section', counts))
    return f'{counts}. {HINT}'


def lazy_chapters(data, eol):
    begin, end = content_bounds(data)
    inner = data[begin:end]
    if '<script' in inner or '</template>' in inner:
        raise SystemExit('#content contains a script or template tag; the transform would break it')
    toc_counts = dict(TOC_COUNT.findall(data[data.index('<nav class="toc'):data.index('</nav>')]))
    parts = []
    for chunk in chapter_chunks(inner):
        cid = CHAPTER_OPEN.search(chunk).group(1)
        parts.append(f'<div class="chapter-shell" id="{cid}" data-chapter="{cid}">{H2.search(chunk).group()}'
                     f'<p class="chapter-hint">{hint(toc_counts.get(cid))}</p></div>{eol}'
                     f'<template class="chapter-src" data-chapter="{cid}">{chunk}</template>{eol}')
    return data[:begin] + eol + ''.join(parts) + data[end:], len(parts)


def build(data, standalone=False):
    eol = '\r\n' if '\r\n' in data[:2000] else '\n'
    data = insert_after_line(data, '<title>', FAVICON, eol)
    data = insert_after_line(data, '</style>', SITE_STYLE, eol)
    if not standalone:
        data = insert_after_line(data, '<body>', TOPBAR, eol)
    if data.count('<script') != 1:
        raise SystemExit(f'expected exactly one script in the original, found {data.count("<script")}')
    data = data[:data.index('<script>')] + RUNTIME_SCRIPT.replace('\n', eol) + data[data.index('</script>') + len('</script>'):]
    return lazy_chapters(data, eol)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('original', nargs='?', type=Path, default=DEFAULT_ORIGINAL)
    ap.add_argument('--out', type=Path, default=ROOT / 'book.html')
    ap.add_argument('--standalone', type=Path, metavar='OUT.html')
    args = ap.parse_args()
    target = args.standalone or args.out
    out, count = build(args.original.read_bytes().decode('utf-8'), bool(args.standalone))
    target.write_text(out, encoding='utf-8', newline='')
    print(f'{target.name}: {len(out.encode("utf-8")):,} bytes, {count} lazy chapters, from {args.original}')


if __name__ == '__main__':
    main()
