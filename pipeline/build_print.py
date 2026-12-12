# -*- coding: utf-8 -*-
"""
v6.1 print PDF: iskcon-law-v6.1-2018-2026.pdf. Byte-for-byte the same
pipeline as build_print_v6.py (title page, page-numbered TOC via
target-counter(), serif justified body, no boxes/search-chrome), EXCEPT
for the one bug this version fixes, reported by Mahendra dasa from a
screenshot of the PDF bookmarks/outline panel: heading numbers were
GLUED to their titles there, e.g. "3.1.5ISKCON Mission Statements",
"3.2Executive Committee of the GBC Body".

Root cause (confirmed empirically, not guessed): render_book_node_print()
built every heading as <span class="num">NUMBER</span>TITLE with NO space
character in the HTML text between the closing </span> and the title --
the visual gap on the printed page came ONLY from CSS margin-right on
.num. WeasyPrint's PDF outline is generated straight from heading TEXT
CONTENT (html5_ua.css sets bookmark-level on h1-h6 with the default
bookmark-label: content(), confirmed by reading the installed
weasyprint package's own UA stylesheet) -- so the outline concatenated
number and title with nothing in between, while the printed page looked
fine because of the CSS margin. Fix: both heading call sites now emit a
literal " " text character right after the number span, so the outline
text reads "3.1.5 ISKCON Mission Statements" -- CSS margin-right on .num
is left exactly as-is (kept intentionally, per task instruction), so
the printed page gets a hair more breathing room between number and
title, never less.

Checked and NOT changed, because they were never affected: (1) ADDED
entries (render_addition_print()) are rendered as <p class="art-title">,
never a heading tag -- confirmed WeasyPrint's outline only ever picks up
h1-h6, so ADDED entries never appeared in the PDF outline at all, before
or after this fix (269 .art-title paragraphs vs. an outline node count
that matches the raw heading count exactly, both counted directly
against the v6 PDF and its source HTML). (2) Appendix/back-matter
headings (h1.newarea "New Subject Areas Since 2018", h2.bucket "Section
N: label (count)", h1.crosswalk) are built from plain literal f-string
text with no separate number span -- already naturally spaced, verified
clean in the v6 outline already. (3) The printed on-page Table of
Contents (toc_entry()) uses sibling flex spans (.toc-entry .num / .ttl),
not a heading tag, so it was never part of the PDF outline/bookmarks
bug Mahendra reported -- left untouched (toc_walk() unchanged from v6).

Per task instruction, the print TOC stays FULL (paper can't collapse) --
toc_walk() is unchanged from v5/v6 -- but now shows clean single numbers
throughout, and the two duplicate-flagged nodes get a short inline "(dup.
no.)" marker (the fuller italic sentence used in the HTML edition doesn't
fit a single dotted TOC line).
"""
import os, sys, datetime, re
sys.path.insert(0, os.path.dirname(__file__))
import json
from collections import defaultdict
from title_clean import clean_entry_title, meeting_citation, citation_str, split_category

from paths import BUILD as WORK_DIR, BUILD as OUT_DIR

import html as _html


def refuse_fetch(url, *args, **kwargs):
    """The PDF is built from text that came off the web: it may not make WeasyPrint read a file or call a server."""
    if url.startswith('data:'):
        from weasyprint.urls import default_url_fetcher
        return default_url_fetcher(url, *args, **kwargs)
    raise ValueError(f'fetching {url[:80]!r} is not allowed while building the PDF')


def esc(s):
    return _html.escape(s or '', quote=True)


MODERN_SECTION_TITLE = {
    100: "Srila Prabhupada", 200: "Governing Body Commission",
    300: "International Society for Krishna Consciousness (ISKCON)",
    400: "ISKCON Ministries, Committees, and Offices",
    500: "Deputies, Global Duty Officers, Special Duty Officers and Zonal Supervisors",
    600: "ISKCON Spiritual Leadership", 700: "Gurus and Disciples",
    800: "Appointments", 900: "Financial and Legal", None: "no modern code identified",
}

CSS = """
@page {
  size: A4;
  margin: 2.3cm 2.4cm 2.6cm 2.4cm;
  @bottom-center { content: counter(page); font-family: Georgia, 'Times New Roman', serif; font-size: 9.5pt; color: #333; }
}
@page :first {
  margin: 0;
  @bottom-center { content: none; }
}
@page toc {
  @bottom-center { content: counter(page, lower-roman); font-family: Georgia, serif; font-size: 9.5pt; color: #333; }
}
* { box-sizing: border-box; }
html { hyphens: auto; }
body { margin:0; font-family: Georgia, 'Times New Roman', Times, serif; color:#1a1a1a; font-size: 10.3pt; line-height: 1.4; }

.titlepage { page: first; break-after: page; padding: 5cm 3cm 0; text-align:center; }
.titlepage .kicker { font-family: Georgia, serif; font-size: 11pt; letter-spacing: .12em; text-transform: uppercase; color:#555; margin-bottom: 1.2cm; }
.titlepage h1 { font-size: 27pt; margin: 0 0 .3cm; line-height:1.25; }
.titlepage .subtitle { font-size: 13pt; color:#444; font-style: italic; margin-bottom: 1.6cm; }
.titlepage .notice { font-family: Georgia, serif; font-size: 10.5pt; border-top: 0.75pt solid #999; border-bottom: 0.75pt solid #999; padding: 0.55cm 0; margin: 0 1.5cm 1.4cm; line-height:1.5; }
.titlepage .notice strong { display:block; font-size: 11.5pt; margin-bottom: .25cm; }
.titlepage dl { font-size: 10pt; color:#333; text-align:left; max-width: 12cm; margin: 1.2cm auto 0; }
.titlepage dl div { display:flex; padding: 2pt 0; border-bottom: 0.5pt dotted #ccc; }
.titlepage dl dt { width: 4.6cm; color:#666; flex-shrink:0; }
.titlepage dl dd { margin:0; }

.toc { page: toc; break-after: page; padding-top: 0.4cm; }
.toc h1 { font-size: 15pt; letter-spacing:.05em; text-transform:uppercase; border-bottom: 1pt solid #333; padding-bottom: 6pt; margin-bottom: 14pt; }
.toc-entry { display:flex; align-items:baseline; font-size: 9.3pt; margin: 2pt 0; }
.toc-entry.l1 { font-weight:bold; margin-top: 8pt; font-size: 10.4pt; }
.toc-entry.l2 { margin-left: 0.5cm; }
.toc-entry.l3 { margin-left: 1.0cm; font-size: 8.8pt; }
.toc-entry .num { width: 1.6cm; flex-shrink:0; color:#555; }
.toc-entry.l1 .num { color:#000; }
.toc-entry .ttl { flex-shrink:1; }
.toc-entry .dup { color:#a83232; font-size:0.85em; margin-left:4pt; }
.toc-entry .fill { flex:1; border-bottom: 0.5pt dotted #aaa; margin: 0 4pt 2pt; }
.toc-entry .pg { flex-shrink:0; text-align:right; min-width: 1cm; }
.toc-entry .pg::after { content: target-counter(attr(data-target), page); }
.toc-note { font-size: 9pt; color:#555; font-style:italic; margin: 10pt 0 0; }

h1.chapter { break-before: page; font-size: 16.5pt; margin: 0 0 3pt; border-bottom: 1.25pt solid #333; padding-bottom: 7pt; }
h1.chapter .num { font-family: Georgia, serif; color:#555; margin-right: 10pt; }
h2.lvl2 { font-size: 12.2pt; margin: 18pt 0 4pt; padding-top: 4pt; border-top: 0.5pt solid #ccc; }
h2.lvl2 .num { color:#7a2e2e; margin-right: 8pt; font-family: Georgia, serif; }
h3.lvl3 { font-size: 11.2pt; margin: 12pt 0 3pt; }
h3.lvl3 .num { color:#7a2e2e; margin-right: 7pt; }
h4.lvl4, h5.lvl5, h6.lvl6 { font-size: 10.3pt; font-style: italic; margin: 9pt 0 2pt; }
h4.lvl4 .num, h5.lvl5 .num, h6.lvl6 .num { color:#7a2e2e; margin-right: 6pt; font-style: normal; }
.node-body p { margin: 0 0 6pt; text-align: justify; orphans:3; widows:3; }
.parse-note { font-size: 8.3pt; color:#7a5a10; font-style: italic; margin: 1pt 0 4pt; }
.parse-note.dup-note { color:#a83232; }
table.book-table { border-collapse: collapse; margin: 6pt 0; font-size: 8.7pt; }
table.book-table td { border: 0.5pt solid #999; padding: 3pt 6pt; vertical-align: top; }

.article-print { margin: 6pt 0 10pt; break-inside: avoid-page; padding: 5pt 8pt; }
.article-print.addition { border-left: 2pt solid #4a7a4a; background: #f5f8f4; }
.article-print .added-flag { font-size: 7.6pt; font-weight:bold; letter-spacing:.03em; text-transform:uppercase; color:#3a5a3a; margin-bottom:2pt; }
.article-print .art-title { font-weight: bold; font-size: 10.1pt; margin: 0 0 2pt; }
.article-print .art-title .code { font-family: Georgia, serif; }
.article-print .art-title .yr { font-weight: normal; color:#555; }
.article-print .art-body p { margin: 0 0 5pt; text-align: justify; orphans:3; widows:3; }
.article-print .art-cite { font-style: italic; font-size: 8.2pt; color:#555; margin: 2pt 0 0; }

.chapter-general { margin: 12pt 0 4pt 0.6cm; padding: 6pt 8pt; background:#f6f2e6; border: 0.5pt dashed #ccc2a8; }
.chapter-general .block-label { font-family: Georgia, serif; font-weight:bold; font-size: 9pt; margin-bottom:4pt; }

h1.newarea { break-before: page; font-size: 16.5pt; margin: 0 0 3pt; border-bottom: 1.25pt solid #333; padding-bottom: 7pt; }
.newarea-intro { font-size: 9.6pt; margin: 8pt 0 12pt; line-height:1.5; }
h2.bucket { font-size: 11pt; margin: 14pt 0 4pt; padding-top:4pt; border-top: 0.5pt solid #ccc; color:#333; }

h1.crosswalk { break-before: page; font-size: 16.5pt; margin: 0 0 3pt; border-bottom: 1.25pt solid #333; padding-bottom: 7pt; }
table.cw { border-collapse: collapse; width: 100%; font-size: 8.4pt; margin: 8pt 0 14pt; }
table.cw th, table.cw td { border: 0.5pt solid #999; padding: 4pt 6pt; text-align:left; vertical-align:top; }
table.cw th { background: #f1ead9; }

.colophon { break-before: page; font-size: 9pt; color:#555; padding-top: 2cm; text-align:center; font-style:italic; }
"""


def toc_entry(level, number, title, target_id, dup=False):
    cls = {1: 'l1', 2: 'l2'}.get(level, 'l3')
    num_html = esc(number) if number else ''
    dup_html = ' <span class="dup">(dup. no.)</span>' if dup else ''
    return (f'<div class="toc-entry {cls}"><span class="num">{num_html}</span>'
            f'<span class="ttl">{esc(title)}{dup_html}</span><span class="fill"></span>'
            f'<span class="pg" data-target="#{target_id}"></span></div>\n')


def body_html_from_paragraphs(paragraphs):
    out = []
    for p in paragraphs:
        if p.get('kind') == 'table':
            out.append(p['html'])
            continue
        h = p['html'].replace('\n', '<br>')
        if h.strip():
            out.append(f'<p>{h}</p>')
    return '\n'.join(out)


def para_html_escaped(body):
    parts = re.split(r'\n\s*\n', body.strip())
    out = []
    for para in parts:
        para = esc(para.strip()).replace('\n', '<br>')
        if para:
            out.append(f'<p>{para}</p>')
    return '\n'.join(out)


def render_addition_print(a, aid_html):
    """REQUIREMENT A.1/A.2 fix (see module docstring): this is the exact
    function that produced Mahendra dasa's quoted double-title example in
    v5 (subcode_title + ' -- ' + meta.title concatenated straight into
    art-title). Now uses the shared clean_entry_title() -- exactly one
    title, code shown once in the same line, year shown once."""
    title, tag, body, em = clean_entry_title(a)
    cat, passed_from_cat = split_category(em.get('category'))
    meeting = meeting_citation(a, em, passed_from_cat)
    p = [f'<div class="article-print addition" id="{aid_html}">\n']
    p.append(f'  <div class="added-flag">ADDED &middot; {a["year"]}</div>\n')
    p.append(f'  <p class="art-title"><span class="code">{esc(a["subcode"])}</span> &middot; '
             f'{esc(title)} <span class="yr">({a["year"]})</span></p>\n')
    if tag:
        p.append(f'  <p class="art-cite" style="margin-top:0">[{esc(tag)}]</p>\n')
    p.append(f'  <div class="art-body">{para_html_escaped(body)}</div>\n')
    cite = ' &middot; '.join(esc(bit) for bit in citation_str(a, meeting, sep='\x00').split('\x00'))
    p.append(f'  <p class="art-cite">{cite}</p>\n')
    p.append('</div>\n')
    return ''.join(p)


HEAD_TAG = {1: None, 2: 'h2', 3: 'h3', 4: 'h4', 5: 'h5', 6: 'h6'}
HEAD_CLASS = {2: 'lvl2', 3: 'lvl3', 4: 'lvl4', 5: 'lvl5', 6: 'lvl6'}


def render_book_node_print(node, children_by_parent, node_additions, art_by_id):
    """OUTLINE-GLUING FIX (see module docstring): a plain " " text
    character is inserted right after the number span, ONLY when a
    number is actually present -- so the heading's TEXT CONTENT (what
    WeasyPrint reads for the PDF outline/bookmark label) is "3.1.5
    ISKCON Mission Statements", not "3.1.5ISKCON Mission Statements".
    The empty-number case (a few unnumbered top-level parts, e.g. "24.
    ISKCON Global Excellence Awards", where "24." is baked into the
    title text itself, not a separate number) is left byte-identical to
    v6 -- nothing to glue there, so nothing to change."""
    out = []
    lvl = min(node['level'], 6)
    if lvl == 1:
        num = node["number"] or ""
        sep = ' ' if num else ''
        out.append(f'<h1 class="chapter" id="{node["id"]}"><span class="num">{esc(num)}</span>{sep}{esc(node["title"])}</h1>\n')
    else:
        tag = HEAD_TAG[lvl]
        cls = HEAD_CLASS[lvl]
        num_html = f'<span class="num">{esc(node["number"])}</span> ' if node.get('number') else ''
        out.append(f'<{tag} class="{cls}" id="{node["id"]}">{num_html}{esc(node["title"])}</{tag}>\n')
    if node.get('title_low_confidence'):
        out.append('<p class="parse-note">Heading text located by title match; the book\'s own Detailed '
                    'Contents numbers this section but the body text carries no visible number here.</p>\n')
    if node.get('duplicate_number_in_source'):
        out.append('<p class="parse-note dup-note"><em>(duplicate number in the 2018 source)</em></p>\n')
    body_html = body_html_from_paragraphs(node.get('paragraphs') or [])
    if body_html:
        out.append(f'<div class="node-body">{body_html}</div>\n')
    for child in children_by_parent.get(node['id'], []):
        out.append(render_book_node_print(child, children_by_parent, node_additions, art_by_id))
    adds = node_additions.get(node['id'], [])
    for p in sorted(adds, key=lambda x: (x['year'], x.get('subcode') or '')):
        out.append(render_addition_print(art_by_id[p['article_id']], f'p-add-{p["article_id"]}'))
    return ''.join(out)


def toc_walk(node, children_by_parent, out):
    lvl = min(node['level'], 3)
    title = node['title']
    out.append(toc_entry(lvl, node.get('number') or '', title, node['id'],
                          dup=bool(node.get('duplicate_number_in_source'))))
    for child in children_by_parent.get(node['id'], []):
        toc_walk(child, children_by_parent, out)


def main():
    book = json.load(open(os.path.join(WORK_DIR, 'book_2018_v6.json'), encoding='utf-8'))
    arts = json.load(open(os.path.join(WORK_DIR, 'v5_articles_final.json'), encoding='utf-8'))
    cw = json.load(open(os.path.join(WORK_DIR, 'crosswalk.json'), encoding='utf-8'))
    art_by_id = {a['id']: a for a in arts}
    nodes = book['nodes']
    by_id = {n['id']: n for n in nodes}
    children_by_parent = defaultdict(list)
    top_level = []
    for n in nodes:
        if n.get('parent_id'):
            children_by_parent[n['parent_id']].append(n)
        else:
            top_level.append(n)

    node_additions = defaultdict(list)
    chapter_general = defaultdict(list)
    new_subject_area = defaultdict(list)
    for p in cw['placements']:
        if p['placement'] == 'node':
            node_additions[p['node_id']].append(p)
        elif p['placement'] == 'chapter_general':
            chapter_general[p['chapter']].append(p)
        else:
            new_subject_area[p['section_num']].append(p)

    generated_at = os.environ.get('LAWBOOK_GENERATED_AT') or datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
    years = sorted(set(a['year'] for a in arts))
    n_new_subject = sum(len(v) for v in new_subject_area.values())
    n_dup_splits = sum(1 for n in nodes if n.get('duplicate_number_in_source'))

    parts = [f"<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\">"
             f"<title>ISKCON Law v6.1</title><style>{CSS}</style></head><body>"]

    parts.append(f"""
<div class="titlepage">
  <div class="kicker">Working Draft &middot; Automatically Generated</div>
  <h1>ISKCON Law</h1>
  <div class="subtitle">The 2018 ISKCON Law Book Update, Extended with GBC Resolutions Through {years[-1]}</div>
  <div class="notice">
    <strong>Working draft, generated automatically. Not reviewed or authorised by the GBC.</strong>
    This document reproduces the 2018 <em>ISKCON Law Book</em> update (found by Pitambara dasa) verbatim,
    chapters 1&ndash;24 plus Appendices, and adds every published GBC resolution from the 2019 Annual General
    Meeting through {years[-1]} under the book's own matching chapter/section, clearly marked "ADDED". It has not been
    reviewed, edited, or authorised by the Governing Body Commission or ISKCON's Law Department. Nothing here
    should be relied on as a statement of current ISKCON law.
  </div>
  <dl>
    <div><dt>Generated</dt><dd>{generated_at}, automatically, by an AI agent</dd></div>
    <div><dt>Base document</dt><dd>Iskcon_Law_Book_Update_2018.docx (cutoff: end of 2018)</dd></div>
    <div><dt>Extension</dt><dd>{years[0]}&ndash;{years[-1]} ({len(arts)} GBC resolutions)</dd></div>
    <div><dt>Structural model</dt><dd>the book's own 24 chapters + Appendices (not renumbered)</dd></div>
  </dl>
</div>
""")

    parts.append('<div class="toc"><h1>Contents</h1>\n')
    for t in top_level:
        toc_walk(t, children_by_parent, parts)
    parts.append(toc_entry(1, '', 'New subject areas since 2018', 'newarea'))
    parts.append(toc_entry(1, '', 'Appendix — Crosswalk', 'crosswalk'))
    parts.append('<p class="toc-note">Chapter/section numbers follow the 2018 book\'s own numbering exactly '
                  '(never renumbered). Back-matter appendix numbers (Appendices 1-4) are a separate numbering '
                  'scope from the main chapters and may repeat small numbers already used by a chapter '
                  '(e.g. both a chapter and an appendix have their own, unrelated "2.3") -- always distinguished '
                  'by context/heading in the text. Two entries marked "(dup. no.)" are places where the 2018 '
                  'source ITSELF reuses a section number for a second, different passage -- flagged, never '
                  'renumbered; see Methodology in the companion HTML edition for the full explanation.</p>\n')
    parts.append('</div>\n')

    parts.append('<div class="node-body" style="padding:0 0 12pt;"><h1 class="chapter" id="preface" style="break-before:page;">Preface</h1>')
    parts.append(body_html_from_paragraphs(book['preface']))
    parts.append('</div>\n')

    for t in top_level:
        parts.append(render_book_node_print(t, children_by_parent, node_additions, art_by_id))
        if t['kind'] == 'chapter' and t.get('number') and t['number'].isdigit():
            gens = chapter_general.get(int(t['number']), [])
            if gens:
                parts.append('<div class="chapter-general">\n')
                parts.append('<div class="block-label">New material since 2018 &mdash; placement to be confirmed</div>\n')
                for p in sorted(gens, key=lambda x: (x['year'], x.get('subcode') or '')):
                    parts.append(render_addition_print(art_by_id[p['article_id']], f'p-add-{p["article_id"]}'))
                parts.append('</div>\n')

    parts.append('<h1 class="newarea" id="newarea">New Subject Areas Since 2018</h1>\n')
    parts.append(f'<p class="newarea-intro">The {n_new_subject} resolutions below have no confident chapter home '
                 f'in the 2018 book (mostly Section 800 Appointments, cross-cutting in both numbering schemes, '
                 f'plus a few genuinely new subject areas). Grouped by the GBC\'s own modern Section.</p>\n')
    for sec in sorted(new_subject_area.keys(), key=lambda s: (s is None, s)):
        items = new_subject_area[sec]
        label = MODERN_SECTION_TITLE.get(sec, 'no modern code identified')
        parts.append(f'<h2 class="bucket" id="newarea-{sec}">Section {sec}: {esc(label)} ({len(items)})</h2>\n')
        for p in sorted(items, key=lambda x: (x['year'], x.get('subcode') or '')):
            parts.append(render_addition_print(art_by_id[p['article_id']], f'p-add-{p["article_id"]}'))

    parts.append('<h1 class="crosswalk" id="crosswalk">Appendix &mdash; Modern Section/code &harr; Book Chapter/Section Crosswalk</h1>\n')
    parts.append('<table class="cw"><tr><th>Modern Section</th><th>Book chapter(s)</th><th>Confidence</th><th>Basis</th></tr>\n')
    for sec in [100, 200, 300, 400, 500, 600, 700, 800, 900]:
        chs = cw['chapter_for_section'].get(str(sec)) or []
        conf = cw['section_confidence'].get(str(sec)) or 'none'
        note = cw['chapter_note'].get(str(sec)) or ''
        ch_label = ', '.join(f'Ch.{c}' for c in chs) if chs else '(none, cross-cutting)'
        parts.append(f'<tr><td>{sec} {esc(MODERN_SECTION_TITLE.get(sec,""))}</td><td>{ch_label}</td>'
                     f'<td>{conf}</td><td style="font-size:7.8pt">{note}</td></tr>\n')
    parts.append('</table>\n')
    parts.append('<p style="font-size:9pt">Specific-section pairs with direct textual citation evidence:</p>\n')
    parts.append('<table class="cw"><tr><th>Modern code (year)</th><th>Book section</th><th>Confidence</th></tr>\n')
    seen = set()
    strong = [p for p in cw['placements'] if p['placement'] == 'node' and p['confidence'] in ('explicit', 'high')]
    for p in sorted(strong, key=lambda x: (x['confidence'] != 'explicit', x.get('subcode') or '')):
        node = by_id.get(p['node_id'])
        key = (p['subcode'], node['number'])
        if key in seen:
            continue
        seen.add(key)
        parts.append(f'<tr><td>{esc(p["subcode"])} ({p["year"]})</td><td>{esc(node["number"])} {esc(node["title"])}</td>'
                     f'<td>{p["confidence"]}</td></tr>\n')
    parts.append('</table>\n')

    parts.append(f'<div class="colophon">ISKCON Law &mdash; Consolidated Working Draft (v6.1). Generated {generated_at} '
                 f'by an AI agent. Not reviewed or authorised by the GBC. Base: the 2018 ISKCON Law Book update. '
                 f'Extension: {len(arts)} GBC resolutions, {years[0]}&ndash;{years[-1]}. {n_dup_splits} genuinely '
                 f'duplicated 2018-source section numbers flagged, never renumbered. v6.1 fixes a PDF '
                 f'outline/bookmarks bug only (heading number glued to title in the bookmarks panel); content is '
                 f'otherwise identical to v6. The companion HTML edition '
                 f'(iskcon-law-v6-2018-2026.html) has the same content plus a live full-text search and a '
                 f'compact, expandable table of contents.</div>\n')

    parts.append('</body></html>')
    html_out = ''.join(parts)
    html_path = os.path.join(WORK_DIR, 'print_book.html')
    with open(html_path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(html_out)
    print(f"Wrote {html_path} ({len(html_out):,} bytes)")

    import weasyprint
    pdf_path = os.path.join(OUT_DIR, 'iskcon-law-draft.pdf')
    t0 = datetime.datetime.now()
    doc = weasyprint.HTML(string=html_out, url_fetcher=refuse_fetch).render()
    doc.write_pdf(pdf_path)
    dt = (datetime.datetime.now() - t0).total_seconds()
    size = os.path.getsize(pdf_path)
    print(f"Wrote {pdf_path} ({size:,} bytes) in {dt:.1f}s")
    with open(os.path.join(OUT_DIR, 'pdf-meta.json'), 'w', encoding='utf-8', newline='\n') as f:
        json.dump({'bytes': size, 'pages': len(doc.pages)}, f)
    print(f"{len(doc.pages)} pages")


if __name__ == '__main__':
    main()
