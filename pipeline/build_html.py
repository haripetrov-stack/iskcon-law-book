# -*- coding: utf-8 -*-
"""
v6: iskcon-law-v6-2018-2026.html -- same content/scope as v5 (the 2018 book
verbatim, extended with every published post-cutoff resolution through
2026, plus the crosswalk appendix), rebuilt to satisfy Mahendra dasa's two
design-review requirements on v5. v5's own build_html_v5.py is left
completely untouched; this is a new file, reading a new book tree
(book_2018_v6.json, from parse_2018_book_v6.py) but the SAME article/
crosswalk data (v5_articles_final.json, crosswalk.json -- nothing about
article extraction/classification changes here, only how entries render).

REQUIREMENT A -- eliminate all duplicated numbering:
  A.1/A.2: the "ADDED" label used to read "Added -- GBC Resolution <code>,
    <year>" and the heading right below it repeated the code again
    ("<code>: <title>"), and the print heading additionally concatenated
    subcode_title + meta.title verbatim, doubling the title whenever the two
    source fields said the same thing in different words (e.g. 451.01). Now:
    label = "ADDED · <year>" (no code, no title -- year/meeting context
    only); heading = "<code> · <clean title> (<year>)", with the single
    title chosen by v6_title_clean.clean_entry_title() (see that module's
    docstring for the full evidence -- it never concatenates two title
    sources, so the code and the title each appear EXACTLY once per entry).
  A.3: the 2018 book's own two genuinely-duplicated section numbers
    (3.1.4.6 and 12.1.6, each reused by a second, unlisted body header --
    see parse_2018_book_v6.py's module docstring) are now split into their
    own sibling nodes by the parser, flagged here with a small italic note,
    never renumbered.
  A.4: verify_v6.py scans every rendered heading+label pair programmatically
    and reports the result (see that script; also re-verified inline here
    via the same DOM-order construction).

REQUIREMENT B -- compact, expandable table of contents:
  Default view = top-level lines ONLY (23 chapters + 3 back-matter parts +
  New subject areas since 2018 + Crosswalk + What this is + Methodology),
  each showing a total entry count like v4's TOC. Each top-level line is a
  native <details>/<summary> (zero JS needed for the expand/collapse itself
  -- works offline from file://, keyboard-accessible by construction); its
  full existing v5 nested <ol> subtree renders inside, unchanged. "Expand
  all / Collapse all" buttons are a few lines of vanilla JS toggling the
  `open` attribute on every <details>. Search is completely UNTOUCHED --
  it only ever touched <div id="content"> (the BODY), never nav.toc, so this
  TOC restructuring has zero interaction with search; verified by re-running
  the same search-simulation checks v5 used (see verify_v6.py).
"""
import os, sys, html, re, json, datetime
from collections import defaultdict, Counter

from paths import BUILD as WORK_DIR, BUILD as OUT_DIR
from title_clean import clean_entry_title, meeting_citation, citation_str, split_category  # noqa: E402

MODERN_SECTION_TITLE = {
    100: "Srila Prabhupada", 200: "Governing Body Commission",
    300: "International Society for Krishna Consciousness (ISKCON)",
    400: "ISKCON Ministries, Committees, and Offices",
    500: "Deputies, Global Duty Officers, Special Duty Officers and Zonal Supervisors",
    600: "ISKCON Spiritual Leadership", 700: "Gurus and Disciples",
    800: "Appointments", 900: "Financial and Legal", None: "no modern code identified",
}


def esc(s):
    return html.escape(s or '', quote=True)


def body_to_html_from_paragraphs(paragraphs):
    """paragraphs: list of {'kind':'p'|'table','text':...,'html':...}. A 'p'
    entry's text/html may itself contain single '\\n' (soft line breaks
    within one real Word paragraph) -- rendered as <br>, matching the rest of
    this project's body_to_html() convention (blank-line = <p>, single
    newline = <br>)."""
    out = []
    for p in paragraphs:
        if p.get('kind') == 'table':
            out.append(p['html'])
            continue
        h = p['html'].replace('\n', '<br>')
        if h.strip():
            out.append(f'<p>{h}</p>')
    return '\n'.join(out)


def body_to_html(body):
    paras = re.split(r'\n\s*\n', body.strip())
    out = []
    for para in paras:
        para = esc(para.strip())
        para = para.replace('\n', '<br>')
        if para:
            out.append(f"<p>{para}</p>")
    return '\n'.join(out)


def render_addition(a):
    """One ADDED resolution block. See module docstring (REQUIREMENT A.1/
    A.2) for the format change: label carries NO code/title, heading carries
    the code and clean title exactly once each."""
    title, tag, body, em = clean_entry_title(a)
    cat, passed_from_cat = split_category(em.get('category'))
    meeting = meeting_citation(a, em, passed_from_cat)
    p = [f'<div class="article addition" id="add-{a["id"]}">\n']
    p.append(f'  <div class="added-flag">ADDED &middot; {a["year"]}</div>\n')
    p.append(f'  <h4><span class="code">{esc(a["subcode"])}</span> &middot; '
             f'{esc(title)} <span class="add-year">({a["year"]})</span></h4>\n')
    subcode_title = (a.get('subcode_title') or '').strip()
    if subcode_title and subcode_title.lower() not in title.lower():
        # v5 always showed subcode_title (the source's own topic-label
        # header, e.g. "ISKCON members: Individual devotees") in the visible
        # heading; v6 deliberately drops it there per REQUIREMENT A -- one
        # clean title only. That label's words are occasionally the ONLY
        # place a generic search term appears for an entry whose SPECIFIC
        # title doesn't happen to repeat them (confirmed real: V00086,
        # "GBC decision concerning Ananda Caitanya dasa's appeal", is about
        # exactly the kind of GBC-member-discipline matter a reader would
        # search for, but the word "member" only ever appeared via the now-
        # dropped topic label "ISKCON members: Individual devotees" -- v5
        # found it, a naive v6 silently would not have). Kept fully
        # searchable via this display:none span (never rendered, never
        # read by itself, not a second visible title) so search recall is
        # not reduced as a side effect of the visual cleanup -- verified by
        # re-running the exact v5/v6 search-simulation diff, see
        # verify_v6.py / build-log.txt.
        p.append(f'  <span class="search-aid">{esc(subcode_title)}</span>\n')
    if tag:
        p.append(f'  <div class="type-tag">[{esc(tag)}]</div>\n')
    p.append(f'  <div class="body">{body_to_html(body)}</div>\n')
    p.append(f'  <div class="citation">{esc(citation_str(a, meeting))}</div>\n')
    src_bits = [a['source_file'], str(a['year'])]
    if a.get('frontmatter_url'):
        src_bits.append(a['frontmatter_url'])
    p.append(f'  <div class="source-line">Source: {esc(" | ".join(src_bits))}</div>\n')
    p.append('</div>\n')
    return ''.join(p)


HEAD_TAG = {1: 'h2', 2: 'h3', 3: 'h4', 4: 'h5'}


def head_tag_for(level):
    return HEAD_TAG.get(level, 'h6')


def render_book_node(node, children_by_parent, node_additions, art_by_id, depth_class_prefix):
    """Recursively render one book node (chapter/section/backmatter_*) and
    its subtree, plus any node-level additions attached to it."""
    # NOTE: heading + this node's OWN direct body text are wrapped together
    # in one .own-content div so the search JS can index them as a single
    # leaf unit (same role .article plays for additions) WITHOUT also
    # pulling in nested child sections' text -- unchanged from v5.
    tag = head_tag_for(node['level'])
    num_html = f'<span class="num">{esc(node["number"])}</span> ' if node.get('number') else ''
    out = [f'<div class="law-container lvl{min(node["level"],6)}" id="{node["id"]}">\n']
    out.append('  <div class="own-content">\n')
    out.append(f'  <{tag} class="law-head">{num_html}{esc(node["title"])}</{tag}>\n')
    if node.get('title_low_confidence'):
        out.append('  <div class="parse-note">Heading text located by title match; the book\'s own '
                    'Detailed Contents numbers this section but the body text itself carries no visible '
                    'number here (see work/2018-base-check.md).</div>\n')
    if node.get('duplicate_number_in_source'):
        # REQUIREMENT A.3: flagged, never silently renumbered -- see
        # parse_2018_book_v6.py's split_duplicate_numbers().
        out.append('  <div class="parse-note dup-note"><em>(duplicate number in the 2018 source)</em></div>\n')
    body_html = body_to_html_from_paragraphs(node.get('paragraphs') or [])
    if body_html:
        out.append(f'  <div class="node-body">{body_html}</div>\n')
    out.append('  </div>\n')
    for child in children_by_parent.get(node['id'], []):
        out.append(render_book_node(child, children_by_parent, node_additions, art_by_id, depth_class_prefix))
    adds = node_additions.get(node['id'], [])
    if adds:
        for a in sorted(adds, key=lambda x: (x['year'], x.get('subcode') or '')):
            out.append(render_addition(art_by_id[a['article_id']]))
    out.append('</div>\n')
    return ''.join(out)


def render_toc_node(node, children_by_parent, counts):
    """Unchanged from v5 -- full recursive nested <ol>, used INSIDE a
    top-level <details> now (see render_toc_top()) instead of being always
    visible at every level."""
    n_entries, n_adds = counts.get(node['id'], (0, 0))
    label = f'{esc(node["number"])} ' if node.get('number') else ''
    extra = ''
    if n_adds:
        extra = f' <span class="count">({n_adds} addition{"s" if n_adds != 1 else ""})</span>'
    dupflag = ''
    if node.get('duplicate_number_in_source'):
        dupflag = ' <span class="dupflag" title="duplicate number in the 2018 source">&#9888; dup. no.</span>'
    out = [f'<li><a href="#{node["id"]}">{label}{esc(node["title"])}</a>{extra}{dupflag}\n']
    kids = children_by_parent.get(node['id'], [])
    if kids:
        out.append('  <ol>\n')
        for k in kids:
            out.append(render_toc_node(k, children_by_parent, counts))
        out.append('  </ol>\n')
    out.append('</li>\n')
    return ''.join(out)


def render_toc_top(node, children_by_parent, counts):
    """REQUIREMENT B: top-level TOC entry as a native <details>/<summary> --
    collapsed by default (no `open` attribute), so the default view shows
    only the summary line (number + title + total entry count, matching
    v4's compact "(N entries)" convention). Clicking anywhere in the summary
    (native browser behaviour, zero JS, works offline from file://, keyboard
    -accessible via Tab+Enter/Space) reveals the FULL existing nested <ol>
    subtree unchanged from v5's render_toc_node(). The chapter/part title
    itself is still a real <a href="#..."> so a reader who wants to jump
    straight to the chapter (without caring about its sub-list) still can --
    browsers both navigate the link AND toggle the <details> open on that
    click, which is harmless (if anything, mildly helpful: you land on the
    chapter with its own TOC sub-list now visibly expanded too)."""
    n_entries, n_adds = counts.get(node['id'], (0, 0))
    label = f'{esc(node["number"])} ' if node.get('number') else ''
    count_txt = f'{n_entries} entr{"y" if n_entries == 1 else "ies"}'
    if n_adds:
        count_txt += f', {n_adds} added'
    kids = children_by_parent.get(node['id'], [])
    link_line = f'<a href="#{node["id"]}">{label}{esc(node["title"])}</a> <span class="count">({count_txt})</span>'
    if not kids:
        # No sub-sections to expand into (e.g. back-matter parts bm1/bm2,
        # which carry their own body text directly but no children) --
        # a <details> here would show a disclosure triangle that opens onto
        # nothing, which is worse than no triangle at all. Plain line,
        # matching how New subject areas/Crosswalk/etc. already render.
        return f'<li class="toc-top-flat">{link_line}</li>\n'
    out = [f'<li><details class="toc-top">\n']
    out.append(f'  <summary>{link_line}</summary>\n')
    out.append('  <ol>\n')
    for k in kids:
        out.append(render_toc_node(k, children_by_parent, counts))
    out.append('  </ol>\n')
    out.append('</details></li>\n')
    return ''.join(out)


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
    # preserve document order (nodes list is already in that order from the parser)

    # ---- crosswalk placements -> per-node additions, per-chapter-general, new-subject-area ----
    node_additions = defaultdict(list)      # node_id -> [placement dict]
    chapter_general = defaultdict(list)     # chapter_number(int) -> [placement dict]
    new_subject_area = defaultdict(list)    # section_num(100..900) -> [placement dict]
    for p in cw['placements']:
        if p['placement'] == 'node':
            node_additions[p['node_id']].append(p)
        elif p['placement'] == 'chapter_general':
            chapter_general[p['chapter']].append(p)
        else:
            new_subject_area[p['section_num']].append(p)

    n_book_nodes = len(nodes)
    n_additions_placed = sum(len(v) for v in node_additions.values())
    n_chapter_general = sum(len(v) for v in chapter_general.values())
    n_new_subject = sum(len(v) for v in new_subject_area.values())
    n_total_additions = n_additions_placed + n_chapter_general + n_new_subject
    print(f"book nodes: {n_book_nodes}; additions placed at a specific section: {n_additions_placed}; "
          f"chapter-general: {n_chapter_general}; new subject areas: {n_new_subject}; "
          f"TOTAL additions: {n_total_additions} (should equal {len(arts)})")
    n_dup_splits = sum(1 for n in nodes if n.get('duplicate_number_in_source'))
    print(f"duplicate-source-number nodes flagged: {n_dup_splits}")

    # ---- counts for TOC (entries = 1 self if it has body text, + additions; rolled up to ancestors) ----
    direct_counts = {}
    for n in nodes:
        has_text = bool(n.get('paragraphs'))
        adds = len(node_additions.get(n['id'], []))
        if n['kind'] in ('chapter',) or (n['kind'] == 'backmatter_part'):
            adds += len(chapter_general.get(int(n['number']), [])) if n.get('number') and n['number'].isdigit() else 0
        direct_counts[n['id']] = [1 if has_text else 0, adds]

    def rollup(node_id):
        e, a = direct_counts[node_id]
        for child in children_by_parent.get(node_id, []):
            ce, ca = rollup(child['id'])
            e += ce
            a += ca
        direct_counts[node_id] = [e, a]
        return e, a

    for t in top_level:
        rollup(t['id'])
    counts = {k: tuple(v) for k, v in direct_counts.items()}

    generated_at = os.environ.get('LAWBOOK_GENERATED_AT') or datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
    years_present = sorted(set(a['year'] for a in arts))
    n_amend_signal = sum(1 for a in arts if a['amendment_signal'])
    n_amend_linked = sum(1 for a in arts if a['amendment_targets'])
    n_amend_unresolved = sum(1 for a in arts if a['amendment_unresolved'])

    parts = []
    parts.append(f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ISKCON Law &mdash; Consolidated Working Draft (2018 Book + {years_present[0]}&ndash;{years_present[-1]})</title>
<style>
:root {{
  --serif: Georgia, 'Times New Roman', Times, serif;
  --sans: -apple-system, Segoe UI, Helvetica, Arial, sans-serif;
  --mono: 'Courier New', Courier, monospace;
  --ink: #1b1b1b; --muted: #5b5b5b; --line: #ccc2a8; --paper: #fdfbf5;
  --accent: #7a2e2e; --tag-bg: #f1ead9; --warn-bg: #fbeaea; --warn-line:#c77;
  --add-bg: #eef4ea; --add-line: #4a7a4a;
}}
* {{ box-sizing: border-box; }}
body {{ margin:0; background:var(--paper); color:var(--ink); font-family:var(--serif); line-height:1.5; }}
.wrap {{ max-width: 920px; margin: 0 auto; padding: 0 24px 80px; }}
header.cover {{ padding: 40px 24px 24px; border-bottom: 3px double var(--line); max-width:920px; margin:0 auto; }}
header.cover h1 {{ font-size: 2.1em; margin: 0 0 6px; }}
header.cover .subtitle {{ color: var(--muted); font-family: var(--sans); margin-bottom: 10px; }}
table.meta-table {{ font-family: var(--sans); font-size:0.92em; border-collapse: collapse; margin: 16px 0; }}
.meta-table td {{ padding: 3px 10px 3px 0; vertical-align: top; }}
.meta-table td:first-child {{ color: var(--muted); white-space: nowrap; }}
.notice {{ background: var(--warn-bg); border: 1px solid var(--warn-line); border-radius: 6px; padding: 16px 20px; margin: 18px 0; font-family: var(--sans); font-size: 0.96em; }}
.notice h2 {{ margin-top:0; font-size:1.05em; }}
.methodology {{ font-family: var(--sans); font-size: 0.92em; background:#f6f2e6; border:1px solid var(--line); border-radius:6px; padding:14px 18px; margin:16px 0; }}
.methodology h3 {{ margin-top:0; font-size:1em; }}
.methodology ul {{ margin: 6px 0; padding-left: 20px; }}
nav.toc {{ font-family: var(--sans); padding: 24px; border-bottom: 1px solid var(--line); font-size: 0.92em; }}
nav.toc h2 {{ font-size:1.3em; margin-top:0; margin-bottom:6px; font-family: var(--serif); display:inline-block; }}
.toc-controls {{ float:right; margin-top:4px; }}
.toc-controls button {{ font-family:var(--sans); font-size:0.82em; border:1px solid #999; background:#fff; border-radius:5px; padding:5px 10px; margin-left:6px; cursor:pointer; }}
.toc-controls button:hover {{ background:#f1ead9; }}
nav.toc > ol {{ padding-left: 0; clear:both; }}
nav.toc > ol > li {{ margin: 2px 0; list-style: none; }}
nav.toc ol {{ padding-left: 20px; margin: 4px 0; }}
nav.toc li {{ margin: 2px 0; font-weight:normal; }}
nav.toc .count {{ color:#8a6d3b; font-weight:normal; font-size:0.85em; }}
nav.toc .dupflag {{ color:#a83232; font-weight:normal; font-size:0.82em; }}
nav.toc a {{ color: var(--accent); text-decoration:none; }}
nav.toc a:hover {{ text-decoration:underline; }}
details.toc-top {{ border-bottom: 1px dotted var(--line); padding: 7px 0; }}
details.toc-top summary {{ cursor: pointer; font-weight:bold; font-size:1.05em; padding: 2px 0; list-style-position: outside; }}
details.toc-top summary:hover {{ background: #f6f2e6; }}
details.toc-top summary::-webkit-details-marker {{ color: var(--accent); }}
details.toc-top[open] summary {{ margin-bottom: 6px; }}
li.toc-top-flat {{ list-style:none; border-bottom: 1px dotted var(--line); padding: 7px 0; font-weight:bold; font-size:1.05em; }}
.searchbar {{ position: sticky; top:0; background: var(--paper); border-bottom:2px solid var(--line); padding: 10px 24px; font-family: var(--sans); z-index: 10; display:flex; gap:10px; align-items:center; flex-wrap:wrap;}}
.searchbar input[type=search] {{ flex:1; min-width:220px; padding:9px 12px; font-size:1em; border:1px solid #999; border-radius:5px; font-family:var(--sans); }}
.searchbar .count {{ font-size:0.88em; color:var(--muted); white-space:nowrap; }}
.searchbar button {{ font-family:var(--sans); border:1px solid #999; background:#fff; border-radius:5px; padding:8px 12px; cursor:pointer; }}
.law-container {{ padding: 6px 0 6px 0; }}
.law-container.lvl1 {{ padding: 26px 24px 10px; border-top: 3px double var(--line); }}
.law-container.lvl1 .law-head {{ font-size:1.7em; border-bottom: 2px solid var(--accent); padding-bottom:6px; }}
.law-container.lvl2 {{ margin-left: 0; padding-left: 24px; }}
.law-container.lvl2 .law-head {{ font-size:1.28em; margin-top:22px; }}
.law-container.lvl3 {{ margin-left: 0; padding-left: 24px; }}
.law-container.lvl3 .law-head {{ font-size:1.1em; }}
.law-container.lvl4 {{ margin-left: 0; padding-left: 24px; }}
.law-container.lvl4 .law-head {{ font-size:1.0em; }}
.law-container.lvl5, .law-container.lvl6 {{ margin-left: 0; padding-left: 24px; }}
.law-container.lvl5 .law-head, .law-container.lvl6 .law-head {{ font-size:0.94em; font-style:italic; }}
.law-head .num {{ font-family: var(--mono); color: var(--accent); margin-right:8px; }}
.node-body p {{ margin: 4px 0 8px; text-align: justify; }}
.parse-note {{ font-family: var(--sans); font-size:0.78em; color:#8a6d3b; font-style:italic; margin: 2px 0 6px; }}
.parse-note.dup-note {{ color:#a83232; }}
table.book-table {{ border-collapse:collapse; margin: 10px 0; font-size:0.88em; font-family: var(--sans); }}
table.book-table td {{ border:1px solid var(--line); padding:5px 9px; vertical-align:top; }}
.article {{ border:1px solid var(--line); border-radius:6px; padding:14px 18px 16px; margin:14px 0; background:#fffef9; }}
.article.addition {{ background: var(--add-bg); border-color: var(--add-line); }}
.added-flag {{ font-family: var(--sans); font-size:0.78em; font-weight:bold; letter-spacing:.03em; text-transform:uppercase; color: var(--add-line); margin-bottom:6px; }}
.article h4 {{ margin:0 0 4px; font-size:1.05em; }}
.article h4 .code {{ font-family: var(--mono); color: var(--accent); }}
.article h4 .add-year {{ font-family: var(--sans); font-weight:normal; color: var(--muted); font-size:0.9em; }}
.search-aid {{ display:none; }}
.article .type-tag {{ font-family: var(--mono); font-size:0.85em; color: var(--accent); margin: 2px 0 10px; }}
.article .body p {{ margin: 0 0 10px; text-align: justify; }}
.citation {{ font-family: var(--sans); font-size:0.82em; font-style: italic; color: var(--muted); margin:10px 0 6px; }}
.source-line {{ font-family: var(--mono); font-size:0.74em; color:#8a8a8a; margin-top:10px; }}
.chapter-general-block {{ margin: 18px 0 6px 24px; padding: 12px 16px; background:#f6f2e6; border:1px dashed var(--line); border-radius:6px; }}
.chapter-general-block > .block-label {{ font-family: var(--sans); font-weight:bold; font-size:0.92em; margin-bottom:8px; }}
.crosswalk-table {{ border-collapse:collapse; width:100%; font-family:var(--sans); font-size:0.88em; margin:14px 0; }}
.crosswalk-table th, .crosswalk-table td {{ border:1px solid var(--line); padding:6px 10px; text-align:left; vertical-align:top; }}
.crosswalk-table th {{ background:#f1ead9; }}
.conf-explicit {{ color:#2a6b2a; font-weight:bold; }}
.conf-high {{ color:#2a6b2a; }}
.conf-medium {{ color:#8a6d3b; }}
.conf-chapter-only, .conf-none {{ color:#999; }}
footer.build {{ font-family: var(--sans); font-size:0.8em; color:var(--muted); padding: 30px 24px 60px; border-top:1px solid var(--line); margin-top:40px;}}
.hidden {{ display:none !important; }}
@media print {{ .no-print {{ display:none !important; }} }}
</style>
</head>
<body>
<header class="cover">
  <h1>ISKCON Law &mdash; Consolidated Working Draft</h1>
  <div class="subtitle">The 2018 ISKCON Law Book Update, extended with every published GBC resolution from the 2019 Annual General Meeting through {years_present[-1]}</div>
  <table class="meta-table">
    <tr><td>Generated</td><td>{generated_at} (automatically, by an AI agent)</td></tr>
    <tr><td>Base document</td><td>Iskcon_Law_Book_Update_2018.docx (24 chapters + Appendices, preface by H.H. Suhotra Swami)</td></tr>
    <tr><td>Extension years</td><td>{years_present[0]}&ndash;{years_present[-1]} ({len(years_present)} meetings/years), {len(arts)} resolutions</td></tr>
    <tr><td>Status</td><td><strong>Working draft &mdash; not reviewed or authorised by the GBC</strong></td></tr>
  </table>
</header>

<div class="searchbar no-print">
  <input type="search" id="searchInput" placeholder="Search the whole book and all additions (e.g. succession, GBC member disciplinary, Shrines)&hellip;" autocomplete="off">
  <span class="count" id="resultCount">ready</span>
  <button id="clearBtn" type="button">Clear</button>
  <button id="printBtn" type="button" onclick="window.print()">Print / Save PDF</button>
</div>

<nav class="toc no-print" id="tocNav">
  <h2>Table of Contents</h2>
  <div class="toc-controls">
    <button id="expandAllBtn" type="button">Expand all</button>
    <button id="collapseAllBtn" type="button">Collapse all</button>
  </div>
  <ol>
""")
    for t in top_level:
        parts.append(render_toc_top(t, children_by_parent, counts))
    parts.append('    <li><a href="#new-subject-areas">New subject areas since 2018</a>'
                 f' <span class="count">({n_new_subject} entries)</span></li>\n')
    parts.append('    <li><a href="#crosswalk">Appendix &mdash; Modern Section/code &harr; Book chapter/section crosswalk</a></li>\n')
    parts.append('    <li><a href="#what-this-is">What this is</a></li>\n')
    parts.append('    <li><a href="#methodology">Methodology</a></li>\n')
    parts.append('  </ol>\n</nav>\n\n<div class="wrap" id="content">\n')

    # ---- Preface ----
    parts.append('<div class="law-container lvl1" id="preface"><h2 class="law-head">Preface</h2><div class="node-body">')
    parts.append(body_to_html_from_paragraphs(book['preface']))
    parts.append('</div></div>\n')

    # ---- body: chapters + back matter, in document order ----
    for t in top_level:
        parts.append(render_book_node(t, children_by_parent, node_additions, art_by_id, ''))
        if t['kind'] == 'chapter' and t.get('number') and t['number'].isdigit():
            gens = chapter_general.get(int(t['number']), [])
            if gens:
                parts.append(f'<div class="chapter-general-block" id="{t["id"]}-general">\n')
                parts.append(f'  <div class="block-label">New material since 2018 &mdash; placement to be confirmed '
                              f'(filed by the GBC under this chapter\'s modern Section, no specific book section '
                              f'title matched confidently)</div>\n')
                for p in sorted(gens, key=lambda x: (x['year'], x.get('subcode') or '')):
                    parts.append(render_addition(art_by_id[p['article_id']]))
                parts.append('</div>\n')

    # ---- New subject areas since 2018 ----
    parts.append('<section class="law-container lvl1" id="new-subject-areas">\n  <h2 class="law-head">New subject areas since 2018</h2>\n')
    parts.append(f'  <p class="node-body">The {n_new_subject} resolutions below could not be confidently placed in any '
                 f'2018 book chapter &mdash; either because their modern Section is genuinely cross-cutting (Section '
                 f'800, Appointments, has no single chapter home in this book either, the same conclusion already '
                 f'reached for the 1997-skeleton build), or because they concern subject matter the book does not '
                 f'address at all. Grouped by the GBC\'s own modern Section 100&ndash;900 category.</p>\n')
    for sec in sorted(new_subject_area.keys(), key=lambda s: (s is None, s)):
        items = new_subject_area[sec]
        label = MODERN_SECTION_TITLE.get(sec, 'no modern code identified')
        parts.append(f'  <div class="law-container lvl2" id="nsa-{sec}"><h3 class="law-head">Section {sec}: {esc(label)} '
                     f'<span class="count">({len(items)})</span></h3>\n')
        for p in sorted(items, key=lambda x: (x['year'], x.get('subcode') or '')):
            parts.append(render_addition(art_by_id[p['article_id']]))
        parts.append('  </div>\n')
    parts.append('</section>\n\n')

    # ---- Crosswalk appendix ----
    parts.append('<section class="law-container lvl1 no-hide" id="crosswalk">\n  <h2 class="law-head">Appendix &mdash; Modern Section/code &harr; Book chapter/section crosswalk</h2>\n')
    parts.append("""  <div class="node-body">
  <p>The GBC's modern Section 100&ndash;900 / <span style="font-family:var(--mono)">NNN.NN</span> resolution-coding
  scheme (introduced by GBC Resolution 429.2, &ldquo;Law Book &mdash; Sections &mdash; 2019&rdquo;) states it was
  built &ldquo;based on the chapters of the 1996 printed Law Book&rdquo; &mdash; the same book lineage as this 2018
  edition. The table below maps the two numbering schemes at chapter level (GBC-stated correspondence) and, where
  directly evidenced, at specific-section level.</p>
  <table class="crosswalk-table">
    <tr><th>Modern Section</th><th>Book chapter(s)</th><th>Confidence</th><th>Basis</th></tr>
""")
    for sec in [100, 200, 300, 400, 500, 600, 700, 800, 900]:
        chs = cw['chapter_for_section'].get(str(sec)) or cw['chapter_for_section'].get(sec) or []
        conf = cw['section_confidence'].get(str(sec)) or cw['section_confidence'].get(sec) or 'none'
        note = cw['chapter_note'].get(str(sec)) or cw['chapter_note'].get(sec) or ''
        ch_label = ', '.join(f'Chapter {c}' for c in chs) if chs else '(none &mdash; cross-cutting)'
        parts.append(f'    <tr><td>Section {sec}<br><span style="color:var(--muted)">{esc(MODERN_SECTION_TITLE.get(sec,""))}</span></td>'
                     f'<td>{ch_label}</td><td class="conf-{conf}">{conf}</td><td>{note}</td></tr>\n')
    parts.append('  </table>\n')

    parts.append('  <h3>Specific-section crosswalk pairs with direct textual evidence</h3>\n')
    parts.append('  <table class="crosswalk-table">\n    <tr><th>Modern code (year)</th><th>Book section</th>'
                 '<th>Confidence</th><th>Evidence</th></tr>\n')
    seen_pairs = set()
    strong = [p for p in cw['placements'] if p['placement'] == 'node' and p['confidence'] in ('explicit', 'high')]
    for p in sorted(strong, key=lambda x: (x['confidence'] != 'explicit', x.get('subcode') or '', x['year'])):
        node = by_id.get(p['node_id'])
        key = (p['subcode'], node['number'])
        if key in seen_pairs:
            continue
        seen_pairs.add(key)
        # Use the SAME clean-title logic as the rendered addition itself, so
        # this table never shows a raw/generic subcode_title that diverges
        # from what the reader sees when they follow the link.
        art = art_by_id.get(p['article_id'])
        cw_title = ''
        if art:
            cw_title, _tag, _body, _em = clean_entry_title(art)
        parts.append(f'    <tr><td>{esc(p["subcode"])} ({p["year"]})<br>'
                     f'<span style="color:var(--muted)">{esc(cw_title)}</span></td>'
                     f'<td>{esc(node["number"])} {esc(node["title"])}</td>'
                     f'<td class="conf-{p["confidence"]}">{p["confidence"]}</td>'
                     f'<td>{esc(p["evidence"])}</td></tr>\n')
    parts.append('  </table>\n')
    n_explicit = sum(1 for p in cw['placements'] if p['confidence'] == 'explicit')
    n_high = sum(1 for p in cw['placements'] if p['confidence'] == 'high')
    n_medium = sum(1 for p in cw['placements'] if p['confidence'] == 'medium')
    parts.append(f'  <p class="node-body">Coverage: {n_explicit} resolutions placed on direct textual citation '
                 f'evidence (the resolution itself names and quotes/amends the book section), {n_high} on a strong '
                 f'section-title match, {n_medium} on a moderate title match, {n_chapter_general} placed at chapter '
                 f'level only, {n_new_subject} in no chapter at all (see &ldquo;New subject areas since 2018&rdquo; '
                 f'above). Full machine-readable detail: <span style="font-family:var(--mono)">work/crosswalk.json</span>.</p>\n')
    parts.append('  </div>\n</section>\n\n')

    # ---- What this is / Methodology (VERY END) ----
    parts.append(f"""
<section class="law-container lvl1 no-hide" id="what-this-is">
  <h2 class="law-head">What this is</h2>
  <div class="notice">
    <p><strong>This is an automatically generated working draft, not an authoritative ISKCON Law Book.</strong>
    It has <strong>not been reviewed, edited, or authorised by the Governing Body Commission (GBC)</strong> or by
    ISKCON's Law Department. It was assembled by an AI agent from a real 2018 ISKCON Law Book update document
    (found by Pitambara dasa) plus every published GBC resolution from the 2019 Annual General Meeting through
    {years_present[-1]}, to demonstrate consolidating the book's own chapter structure with the modern era's resolutions in one
    searchable reference. Nothing here should be relied on as a statement of current ISKCON law.</p>
    <p><strong>Base text.</strong> Chapters 1&ndash;24 and the Preface are the 2018 book's own words, captured
    verbatim from <span style="font-family:var(--mono)">Iskcon_Law_Book_Update_2018.docx</span> &mdash; never
    rewritten. Every passage marked <span class="added-flag" style="display:inline">ADDED &middot; &lt;year&gt;</span>
    is a resolution published AFTER the book's own cutoff (established as end of 2018 &mdash; see Methodology),
    placed under the book's matching chapter/section by the crosswalk appendix above; its own heading shows the
    code, one clean title, and the year exactly once each. The book's own section numbers are never renumbered or
    altered &mdash; including the two places (flagged inline, see Methodology) where the book itself reuses a
    section number for two different passages.</p>
    <p><strong>Companion editions:</strong> <span style="font-family:var(--mono)">iskcon-law-v3-full-1975-2026.html/.pdf</span>
    (full 1975&ndash;2026 corpus, organised on the 1997/98 Law Book's chapter structure),
    <span style="font-family:var(--mono)">iskcon-law-v4-2019-2026.html</span> (2019 Midterm&ndash;2026 only, organised
    on the GBC's own modern Section 100&ndash;900 scheme, no book structure), and
    <span style="font-family:var(--mono)">iskcon-law-v5-2018-2026.html/.pdf</span> (this same 2018-book structure,
    superseded by this v6 edition's cleaner numbering and collapsible table of contents).</p>
  </div>
</section>

<section class="law-container lvl1 no-hide" id="methodology">
  <h2 class="law-head">Methodology &amp; honest limitations</h2>
  <div class="methodology">
    <ul>
      <li><strong>Cutoff.</strong> Established empirically as <strong>end of 2018</strong>: zero mentions of 2019 or
      any later year anywhere in the book's ~68,000 words; the latest inline "as of" markers found are all 2018 or
      earlier (&sect;7.5.1.4 "(2018)", an unlabelled "Amendment (2018)", &sect;12.1.6 "Amendment 2017"); GBC
      Resolution 429.2 (2019 AGM) independently confirms the modern coding scheme itself did not exist before 2019.
      Full evidence: <span style="font-family:var(--mono)">work/2018-base-check.md</span>.</li>
      <li><strong>Base-document error-check.</strong> Six passages where the book cites a specific numbered
      resolution were word-diffed against the published corpus: three clean verbatim matches, two same-content-but-
      abridged-excerpt cases (not wording errors), and one real substantive discrepancy ("the Acarya" in the book vs
      "the founder-acarya" in the matching 2000-era resolution text) &mdash; flagged, not corrected, per instruction
      to never silently edit the book's own text. Full report: <span style="font-family:var(--mono)">
      work/2018-base-check.md</span>.</li>
      <li><strong>Structural parsing.</strong> The book's own "Detailed Contents" (622 numbered entries, chapters
      1&ndash;23) drives header detection in the body; back matter (chapter 24, "Miscellaneous / Appendices") is
      derived empirically from the body's own bold/centered formatting since the front-matter TOC only thinly covers
      it. {book['stats']['matched_chapter_nodes']} of {book['stats']['toc_skeleton_entries']} Detailed-Contents
      entries were matched to body text by number (some by title text alone, where a confirmed real gap in the
      source left a subsection numbered in the TOC but unnumbered in the body &mdash; e.g. the whole of chapter 8's
      member-discipline "Offenses" list); the remaining {book['stats']['unmatched_count']} could not be confidently
      located as their OWN heading, so their text is captured under the nearest ancestor heading that IS
      numbered/located, at coarser granularity, rather than guessed. Nothing is dropped &mdash; see
      <span style="font-family:var(--mono)">work/book_2018_v6.json</span>'s <span style="font-family:var(--mono)">
      unmatched_toc_entries</span> for the full list.</li>
      <li><strong>Duplicated section numbers in the 2018 source (new in v6).</strong> The book's own body text
      reuses a section number for a second, different passage in exactly
      {book['stats']['duplicate_number_splits']} confirmed places &mdash; <span style="font-family:var(--mono)">
      3.1.4.6</span> ("Other Regulations" and, a few paragraphs later, an unrelated one-line pointer to the
      separate "Global Duties &amp; Responsibilities of the Governing Body Commission (GBC)" document) and
      <span style="font-family:var(--mono)">12.1.6</span> ("Regulations for Worship of Srila Prabhupada" and,
      immediately after, a full "Regulation of Deity Installations in ISKCON (Amendment 2017)" sub-section).
      Neither second occurrence is listed in the book's own Detailed Contents, which is why the original parser
      silently absorbed each as trailing body text of the first occurrence; both are now split into their own
      entries, SAME number (never renumbered), flagged inline with a small italic
      <em>(duplicate number in the 2018 source)</em> note on the second. All other same-number occurrences in the
      tree (e.g. a main chapter and a back-matter appendix both having their own "2.3") are a DIFFERENT, already-
      documented case &mdash; separate id-namespaces (<span style="font-family:var(--mono)">ch...</span> vs
      <span style="font-family:var(--mono)">bm...</span>), never colliding, not a source duplication. Full detail:
      <span style="font-family:var(--mono)">work/book_2018_v6.json</span>'s
      <span style="font-family:var(--mono)">duplicate_number_splits</span>, and <span style="font-family:var(--mono)">
      work/verify_v6.py</span>'s programmatic scan output.</li>
      <li><strong>Extension corpus.</strong> {len(arts)} resolutions, {years_present[0]}&ndash;{years_present[-1]}
      ({len(cw['placements'])} placements total). resolutions-2019.md (the 2019 AGM) is included here for the first
      time in this pipeline &mdash; a prior version (v4) wrongly assumed it predated the modern coding scheme;
      direct inspection shows it is fully coded (the scheme launched at that very meeting). resolutions-2023-midterm.md
      remains excluded (documented duplicate of resolutions-2023.md content, see build-log.txt v4 entry).</li>
      <li><strong>One clean title per entry (new in v6).</strong> Each "ADDED" entry's heading now shows the code and
      exactly one title, chosen from the source's two candidate title fields (a generic topic label vs. this specific
      resolution's own descriptive title) rather than showing both concatenated. A trailing "&ndash; YYYY" is dropped
      from the title only when that year duplicates the year already shown in the heading; when it names a genuinely
      different year (24 confirmed cases &mdash; e.g. an event recorded a year before the compilation it was
      published in), it is kept, since that is real information, not repetition. One source data-quality bug (a
      placeholder title/category leaked from a resolution that itself defines the citation field format) and one
      parsing bug (a title-extraction fallback that could run on into an untagged letter's body when no blank line
      ever appeared) were also found and fixed while verifying this &mdash; both documented with full evidence in
      <span style="font-family:var(--mono)">work/v6_title_clean.py</span>.</li>
      <li><strong>Crosswalk confidence tiers.</strong> {n_explicit} resolutions placed on direct textual citation
      evidence (the resolution's own text names and quotes/amends a specific book section by number &mdash; the
      strongest possible signal); {n_high} on a strong book-section-title match within the GBC-confirmed candidate
      chapter; {n_medium} on a moderate title match; {n_chapter_general} could not be matched to a specific section
      confidently and are shown at the end of their chapter as "New material since 2018 &mdash; placement to be
      confirmed"; {n_new_subject} have no confident chapter at all (mostly Section 800 Appointments, which is
      cross-cutting in both numbering schemes) and appear in the "New subject areas since 2018" part instead of
      being forced into a chapter. See the crosswalk appendix above and <span style="font-family:var(--mono)">
      work/crosswalk.json</span> for full detail.</li>
      <li><strong>Amendment / supersession detection (within the {years_present[0]}-{years_present[-1]} extension corpus).</strong>
      {n_amend_signal} entries contain explicit amendment/repeal/supersession language; {n_amend_linked} were linked
      to a specific earlier entry in this same corpus, {n_amend_unresolved} flagged unresolved with the raw reference
      text shown rather than guessed.</li>
      <li><strong>Table of contents.</strong> Programmatically verified to have zero duplicate section identifiers:
      the book's own chapters/sections and the back matter's separately-numbered appendices share overlapping literal
      numbers in places (e.g. both a book chapter and a back-matter appendix have their own, unrelated "2.3") but are
      kept in strictly separate id-namespaces (<span style="font-family:var(--mono)">ch...</span> vs
      <span style="font-family:var(--mono)">bm...</span>) so no two entries ever link to the same anchor. New in v6:
      the default view shows only the top-level chapters/parts (each with its own total entry count); each expands
      on click via a native, keyboard-accessible &lt;details&gt;/&lt;summary&gt; element (no JavaScript required for
      the expand/collapse itself, so it works fully offline from a local file), with "Expand all" / "Collapse all"
      buttons for convenience. This is purely a table-of-contents presentation change &mdash; the search box below
      still searches the complete body text exactly as before.</li>
      <li><strong>Search.</strong> Same algorithm as the approved v3/v4/v5 builds &mdash; lowercase substring, AND of
      all typed terms, no stemming, entirely client-side, no network requests &mdash; unaffected by the v6 table-of-
      contents change above, since it only ever reads/hides elements inside the body (<span style="font-family:var(--mono)">#content</span>), never the navigation.</li>
    </ul>
  </div>
</section>

<footer class="build">
  <p><strong>ISKCON Law &mdash; Consolidated Working Draft, 2018 Book + {years_present[0]}&ndash;{years_present[-1]} (v6).</strong> Auto-generated
  {generated_at}. Not reviewed or authorised by the GBC. Base: Iskcon_Law_Book_Update_2018.docx. Extension:
  {len(arts)} GBC resolutions, {years_present[0]}&ndash;{years_present[-1]}. This file is fully self-contained (no
  external network requests) and searches entirely in your browser.</p>
</footer>
</div>

<script>
(function() {{
  var items = null;
  // Searchable LEAF units: .article (an "Added" resolution block) PLUS
  // .own-content (one book node's own heading+text, EXCLUDING any nested
  // child sections). Together these cover the WHOLE document, book text
  // and additions alike. UNCHANGED from v5 -- the v6 TOC restructuring
  // below never touches #content or this indexing.
  function build() {{
    items = Array.prototype.map.call(document.querySelectorAll('.article, .own-content'), function(el) {{
      return {{ el: el, text: el.textContent.toLowerCase() }};
    }});
  }}
  function doSearch() {{
    if (!items) build();
    var q = document.getElementById('searchInput').value.trim().toLowerCase();
    var terms = q.split(/\\s+/).filter(Boolean);
    var shown = 0;
    items.forEach(function(it) {{
      var match = terms.length === 0 || terms.every(function(t) {{ return it.text.indexOf(t) !== -1; }});
      it.el.classList.toggle('hidden', !match);
      if (match) shown++;
    }});
    document.querySelectorAll('.law-container').forEach(function(c) {{
      if (terms.length === 0 || c.classList.contains('no-hide')) {{ c.classList.remove('hidden'); return; }}
      var hasVisible = c.querySelector('.article:not(.hidden), .own-content:not(.hidden)') !== null;
      c.classList.toggle('hidden', !hasVisible);
    }});
    document.querySelectorAll('.chapter-general-block').forEach(function(c) {{
      if (terms.length === 0) {{ c.classList.remove('hidden'); return; }}
      var hasVisible = c.querySelector('.article:not(.hidden)') !== null;
      c.classList.toggle('hidden', !hasVisible);
    }});
    var total = document.querySelectorAll('.article').length;
    document.getElementById('resultCount').textContent = terms.length ? (shown + ' of ' + items.length + ' sections/entries match') : (total + ' entries total');
  }}
  document.getElementById('searchInput').addEventListener('input', doSearch);
  document.getElementById('clearBtn').addEventListener('click', function() {{
    document.getElementById('searchInput').value = '';
    doSearch();
  }});

  // REQUIREMENT B: Expand all / Collapse all -- toggles the native `open`
  // attribute on every top-level TOC <details>. No effect on search (the
  // TOC is entirely outside #content).
  document.getElementById('expandAllBtn').addEventListener('click', function() {{
    document.querySelectorAll('#tocNav details').forEach(function(d) {{ d.open = true; }});
  }});
  document.getElementById('collapseAllBtn').addEventListener('click', function() {{
    document.querySelectorAll('#tocNav details').forEach(function(d) {{ d.open = false; }});
  }});

  document.addEventListener('DOMContentLoaded', function() {{ build(); doSearch(); }});
}})();
</script>
</body>
</html>
""")

    html_out = ''.join(parts)
    out_path = os.path.join(OUT_DIR, 'iskcon-law-original.html')
    with open(out_path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(html_out)
    print(f"Wrote {out_path} ({len(html_out):,} bytes)")


if __name__ == '__main__':
    main()
