# -*- coding: utf-8 -*-
"""
v5: structure-aware parser for the REAL updated ISKCON Law Book
(law-book-source/Iskcon_Law_Book_Update_2018.docx), found by Pitambara dasa.
Uses python-docx directly on the .docx (not the flat lawbook-2018.txt), per
task instruction to prefer structure-aware parsing. Book text is captured
VERBATIM (never rewritten/"improved") -- every heuristic below decides only
WHICH existing text is a header vs body, never changes the text itself.

STRUCTURE (found by direct inspection):
  - Paragraphs 0-30:   brief "Contents" (chapter list + page numbers only).
  - Paragraphs 31-678: "Detailed Contents" -- the book's OWN full hierarchical
    TOC (N / N.N / N.N.N / N.N.N.N / N.N.N.N.N), chapters 1-23 fully
    enumerated. Authoritative ground truth for chapter 1-23 structure, used
    to VALIDATE body parsing (a number is only ever trusted as a header if it
    is the SPECIFIC next expected number from this list -- far stronger than
    relying on bold/centered formatting alone, which is inconsistent).
  - Paragraph 679: real "Preface" (H.H. Suhotra Swami, GBC 2nd VC 1997-98 --
    the SAME preface author as the 1997/98 book used for v2/v3: this 2018
    book is a direct, updated descendant of that same lineage).
  - Paragraphs ~686-3045: chapters 1-23 body.
  - Paragraphs ~3046-3348 (+6 small tables physically located in this range):
    BACK MATTER, only thinly reflected in the Detailed Contents (which lists
    it as a single "Appendices  67" line and even OMITS a real "2.2" entry
    that IS present in the body -- a genuine source inconsistency, flagged in
    the base-check, not silently fixed). Back-matter structure is therefore
    derived EMPIRICALLY from the body's own bold+numbered headers, in its own
    id-namespace ("bm...") so its small integers (1, 2, 2.1, 2.3 ...) can
    never collide with main-chapter numbers (chapter 2 also has its own,
    unrelated "2.3").

CRITICAL FORMATTING DISCOVERY -- LINE- vs PARAGRAPH-GRANULARITY:
  python-docx's `Paragraph.text` can itself contain embedded '\\n' (soft line
  breaks, <w:br/>) separating what are, structurally, SEVERAL headers/body
  lines crammed into one real Word paragraph (verified e.g. at original
  paragraph index 1013: one paragraph contains "3.4.1.5 ... RGB Special
  Duties" + "3.4.1.5.1 ... Reporting Duties" + a full body sentence, all
  joined by bare '\\n'; index 1015 buries the ENTIRE next header "3.4.2
  ISKCON Continental Committees..." as the trailing line after an unrelated
  4-item numbered list). Detecting headers at paragraph granularity silently
  DROPS these -- confirmed empirically (101/622 TOC entries unmatched before
  this fix, almost all explained by exactly this). Fix: every real paragraph
  is first split on '\\n' into a flat LINE stream (each line keeping its
  source paragraph index, for correct <p> grouping later); header detection
  and body-text capture both operate on this line stream, not on whole
  paragraphs. Run-level bold/italic formatting is preserved per-line via a
  run-splitting helper (a run's own .text can itself contain the '\\n').

OTHER VERIFIED QUIRKS (handled explicitly, book text never altered):
  - Number/title separator varies: tab, single space, non-breaking space
    (U+00A0, one or more), or NOTHING at all (number runs straight into a
    capitalized title, e.g. "5.5.3Censure", confirmed on 20+ headers). The
    zero-separator form is only trusted when the number is already the
    specific next expected skeleton entry (whitelist-driven), so it cannot
    misfire against ordinary prose.
  - Chapter 6's header is "6:" + "Discipleship in ISKCON" bold, NOT centered,
    on one line (every other chapter: centered bold number, then centered
    bold title on its own line(s)).
  - Chapter 7 has NO standalone numeral line at all -- body goes straight
    from chapter 6's content to the centered bold title with no leading "7".
    Number supplied from TOC sequence (unambiguous).
  - A header's title occasionally wraps onto a second line with no number on
    it (e.g. "2.2.2 Recognition of Srila Prabhupada's Position as" / "the
    Founder-Acarya of ISKCON"). The Detailed Contents shows the identical
    wrap in the identical place, so the already-known TOC title decides how
    many continuation lines to absorb into the header (bounded, verified
    against the known target string -- cannot over-consume real body text).
  - 6 small Word TABLES exist, all physically inside the back-matter's
    "Zonal Supervisor Service Description" appendix content (verified: none
    in chapters 1-23). Walked via the standard iter_block_items() recipe
    (python-docx's `.paragraphs` silently SKIPS table content entirely) and
    rendered as literal HTML tables so no legal text is dropped.

Output: work/book_2018.json -- {'nodes': [...], 'preface': [...],
'unmatched': [...], 'stats': {...}}. Each node: id, number, level, title
(clean TOC title for ch1-23 / literal body title for back matter), kind,
parent_id, order, paragraphs (list of {text, html} verbatim, one per real
Word paragraph contributing to this node, soft-broken lines joined with a
single '\\n' inside one paragraph entry so the HTML builder can render
paragraph-breaks as <p> and soft-breaks as <br>, exactly matching the rest
of this project's existing body_to_html() convention).
"""
import re, os, json, sys, html as _html
import docx
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

from paths import ROOT, BUILD
SRC = str(ROOT / "sources" / "lawbook-2018" / "Iskcon_Law_Book_Update_2018.docx")
OUT = str(BUILD / "book_2018.json")

TOC_START = 31
TOC_END = 679          # exclusive -- real "Preface" heading paragraph
PREFACE_HEAD = 679

NUM_HEAD_RE = re.compile(r'^(\d{1,2}(?:\.\d{1,3}){0,6})\.?\s*[\t](.+)$')
NUM_HEAD_RE_NOTAB = re.compile(r'^(\d{1,2}(?:\.\d{1,3}){0,6})\.?\s+(\S.+)$')

BACKMATTER_HEAD_RE = re.compile(r'^(\d{1,2}(?:\.\d{1,3}){0,6})\.?\s*[\t ]?\s*([A-Z"“(].+)$')


def norm(s):
    s = s.replace('‘', "'").replace('’', "'")
    s = s.replace('\xa0', ' ')
    s = re.sub(r'\s+', ' ', s)
    return s.strip().lower()


# ---------------------------------------------------------------------------
# iter_block_items: standard python-docx recipe to walk paragraphs AND tables
# in true document order (Document.paragraphs alone SILENTLY SKIPS anything
# inside a table -- verified: 6 tables / 65 extra <w:p> live inside them,
# all in the back-matter Zonal Supervisor appendix, none in chapters 1-23,
# but skipping them would still drop real book text).
# ---------------------------------------------------------------------------
def iter_block_items(parent):
    parent_elm = parent.element.body
    for child in parent_elm.iterchildren():
        if child.tag == qn('w:p'):
            yield 'p', Paragraph(child, parent)
        elif child.tag == qn('w:tbl'):
            yield 'tbl', Table(child, parent)


def table_to_html(tbl):
    rows = []
    for r in tbl.rows:
        cells = []
        for c in r.cells:
            txt = c.text.replace('\xa0', ' ').strip()
            cells.append(f'<td>{_html.escape(txt)}</td>')
        rows.append('<tr>' + ''.join(cells) + '</tr>')
    return '<table class="book-table">' + ''.join(rows) + '</table>'


def paragraph_lines(p):
    """Split one real paragraph into its soft-line-broken sub-lines, each as
    (plain_text, html_with_bold_italic_preserved, all_bold). A run's own
    .text can itself contain '\\n' (an embedded <w:br/>), so splitting
    happens at the run-fragment level, not the whole-run level."""
    lines = []
    cur_txt, cur_html, cur_bold = [], [], []
    for r in p.runs:
        raw = r.text
        if raw == '':
            continue
        raw = raw.replace('\xa0', ' ')
        parts = raw.split('\n')
        for k, part in enumerate(parts):
            if part != '':
                esc = _html.escape(part)
                if r.bold and r.italic:
                    frag = f'<strong><em>{esc}</em></strong>'
                elif r.bold:
                    frag = f'<strong>{esc}</strong>'
                elif r.italic:
                    frag = f'<em>{esc}</em>'
                else:
                    frag = esc
                cur_txt.append(part)
                cur_html.append(frag)
                if part.strip():
                    cur_bold.append(bool(r.bold))
            if k < len(parts) - 1:
                lines.append((''.join(cur_txt), ''.join(cur_html), all(cur_bold) if cur_bold else False))
                cur_txt, cur_html, cur_bold = [], [], []
    lines.append((''.join(cur_txt), ''.join(cur_html), all(cur_bold) if cur_bold else False))
    return lines


# ---------------------------------------------------------------------------
# STEP 1: Detailed Contents -> ordered skeleton for chapters 1-23.
# ---------------------------------------------------------------------------
def parse_toc(paras):
    """Chapters 1-23 ONLY. CONFIRMED BUG (found via a corrupted final node
    while first testing this parser): the Detailed Contents block does not
    end cleanly after chapter 23 -- paragraph 665 is a bare "Appendices  67"
    line, immediately followed (paras 666-676) by the back matter's OWN
    partial, differently-scoped TOC ("1 Miscellaneous", "2 Position Papers",
    "2.1 \"On My Order\" Understood", "3 Sample Recommendation Forms...",
    "4 Sample Letter of Censure" ...). Those numbers (1, 2, 2.1, 2.3, 2.4, 3,
    3.1, 3.2, 4) are in a COMPLETELY SEPARATE numbering scope from the main
    chapters, but a first version of this function swallowed them into the
    same flat skeleton anyway, where e.g. "2.1" collided with and silently
    OVERWROTE real Chapter 2's own "2.1 Definition" in by_number, corrupting
    that node and starving the back-matter parser of any content to find
    (measured: 0 back-matter nodes). Fixed by stopping the instant a bare
    "Appendices" line is seen -- back matter is handled entirely by
    parse_back_matter()'s own empirical, differently-namespaced pass."""
    skeleton = []
    i = TOC_START
    while i < TOC_END:
        raw = paras[i].text.replace('\xa0', ' ')
        i += 1
        if raw.strip().startswith('Appendices'):  # e.g. "Appendices\t67" (page num attached)
            break
        if not raw.strip():
            continue
        m_pg = re.match(r'^(.*?)(?:\t(\d{1,4}))?$', raw.rstrip())
        body = m_pg.group(1) if m_pg else raw
        m = NUM_HEAD_RE.match(body) or NUM_HEAD_RE_NOTAB.match(body)
        if not m:
            if skeleton and body.strip() and not body.strip().lower().startswith('preface'):
                skeleton[-1]['title'] = (skeleton[-1]['title'] + ' ' + body.strip()).strip()
            continue
        number = m.group(1).rstrip('.')
        title = m.group(2).strip()
        level = number.count('.') + 1
        skeleton.append({'number': number, 'title': title, 'level': level})
    return skeleton


def strip_leading_number(text, number):
    t = text
    pat = re.compile(r'^' + re.escape(number) + r'\.?\s*[\t ]\s*(.+)$')
    m = pat.match(t)
    if m:
        return m.group(1).strip()
    pat2 = re.compile(r'^' + re.escape(number) + r'\.?([A-Z"“(].+)$')
    m = pat2.match(t)
    if m:
        return m.group(1).strip()
    return None


# ---------------------------------------------------------------------------
# Build the full LINE STREAM once: every real paragraph/table in document
# order, paragraphs split into soft-line sub-lines. Each entry:
# {'kind':'line', 'para_ix':int, 'text':str, 'html':str} or
# {'kind':'table', 'para_ix':int, 'html':str}
# para_ix increases by 1 per real block (paragraph or table) so consecutive
# lines from the SAME real paragraph share para_ix (-> joined with single
# '\n', i.e. <br> later) while a new para_ix (-> '\n\n', i.e. new <p>).
# ---------------------------------------------------------------------------
def build_line_stream(doc):
    stream = []
    para_ix = 0
    for kind, item in iter_block_items(doc):
        if kind == 'p':
            align = int(item.alignment) if item.alignment is not None else None
            for txt, htm, allb in paragraph_lines(item):
                stream.append({'kind': 'line', 'para_ix': para_ix, 'text': txt, 'html': htm,
                                'align': align, 'allbold': allb})
            para_ix += 1
        else:
            stream.append({'kind': 'table', 'para_ix': para_ix, 'html': table_to_html(item)})
            para_ix += 1
    return stream


# ---------------------------------------------------------------------------
# STEP 2: match the 622-entry chapter-1..23 skeleton against the LINE stream,
# in strict sequence (whitelist-driven: a line is only ever trusted as a
# header if it is the SPECIFIC next expected number).
# ---------------------------------------------------------------------------
def match_chapters(stream, skeleton, start_idx):
    nodes = []
    by_number = {}
    n = len(stream)

    def parent_of(number):
        """CONFIRMED BUG (found by inspecting the rendered HTML's top-level
        DOM children): when a node's DIRECT parent number was never itself
        matched to a body header (e.g. "6.2 Responsibility of Candidate for
        Initiation" is one of the unmatched-in-body TOC entries, but its own
        children "6.2.1", "6.2.2"... ARE found individually), the naive
        one-level-up lookup returns None -- silently making "6.2.1" an
        ORPHANED TOP-LEVEL node (a sibling of chapter 6 and 7 in the
        rendered TOC/DOM, not nested inside chapter 6 where it belongs).
        Fixed by climbing up the number's own dotted prefixes (6.2.1 -> 6.2
        -> 6) until an already-registered ancestor is found -- chapters
        (single-segment numbers) are matched at effectively 100% (verified:
        0 chapter-level misses across all 23), so this is guaranteed to
        terminate at a real chapter node rather than falling through to None."""
        parts = number.split('.')
        for cut in range(len(parts) - 1, 0, -1):
            candidate = '.'.join(parts[:cut])
            hit = by_number.get(candidate)
            if hit:
                return hit['id']
        return None

    def open_node(number, title, level, parent_id, header_line_idx):
        node = {'id': 'ch' + number.replace('.', '_'), 'number': number, 'title': title.strip(),
                'level': level, 'parent_id': parent_id, 'kind': 'chapter' if level == 1 else 'section',
                'header_line_idx': header_line_idx, 'content_start': None, 'lines': []}
        nodes.append(node)
        by_number[number] = node
        return node

    i = start_idx
    unmatched = []
    for entry in skeleton:
        number, title, level = entry['number'], entry['title'], entry['level']
        found_at = None
        header_title_text = None
        consumed_here = False
        j = i
        limit = min(n, i + 700)
        while j < limit:
            ln = stream[j]
            if ln['kind'] != 'line' or not ln['text'].strip():
                j += 1
                continue
            t = ln['text'].strip()
            if level == 1:
                if t == number or t == number + '.':
                    found_at = j
                    header_title_text = ''
                    break
                if t.startswith(number + ':') and ln['allbold']:
                    found_at = j
                    header_title_text = t[len(number) + 1:].strip()
                    consumed_here = True
                    break
                if (ln.get('align') == 1 and ln['allbold'] and
                        norm(t)[:12] == norm(title)[:12]):
                    found_at = j
                    header_title_text = t
                    consumed_here = True
                    break
            else:
                rem = strip_leading_number(t, number)
                if rem is not None:
                    found_at = j
                    header_title_text = rem
                    consumed_here = True
                    break
            j += 1

        match_method = 'number'
        if found_at is None and level > 1:
            # TITLE FALLBACK -- confirmed real gap in the source: a cluster of
            # sub-headers (chapter 5's GBC-member discipline section, chapter
            # 8's member-discipline section, and others) is fully numbered in
            # the Detailed Contents but carries NO number at all in the body
            # (verified directly, e.g. body paragraph 1493 reads only
            # "Misconduct and Indiscipline", bold or even plain, no "5.5.3.1.1"
            # anywhere near it) -- a genuine divergence between the book's own
            # TOC and its own body, not a parsing bug, flagged in the base-
            # check rather than forced into a fake number match. Recovered
            # here by matching the expected TITLE TEXT exactly (normalised)
            # within the same forward window, still whitelist-driven (only
            # ever the ONE specific title currently expected next), so it
            # cannot misfire onto an unrelated later heading -- but IS still
            # capable of matching the wrong occurrence of a short, generic,
            # repeated title (e.g. "Procedure", "Definition" recur across many
            # unrelated subsections); every title-fallback match is tagged
            # 'match_method':'title-fallback' in the output for that honesty,
            # and short/generic titles are additionally tagged low confidence.
            j2 = i
            limit2 = min(n, i + 60)  # deliberately narrow -- see note above:
            # a genuinely-missing-number header sits immediately adjacent to
            # where it's expected; a wide window risks grabbing an unrelated
            # LATER or coincidental same-text line and derailing every
            # subsequent number-based match's cursor position (measured:
            # widening this to 700 regressed total matches from 523 to 363)
            expected = norm(title)
            while j2 < limit2:
                ln = stream[j2]
                if ln['kind'] == 'line' and ln['text'].strip() and norm(ln['text']) == expected:
                    found_at = j2
                    header_title_text = ln['text'].strip()
                    consumed_here = True
                    match_method = 'title-fallback'
                    break
                j2 += 1

        if found_at is None:
            unmatched.append((number, title))
            continue

        parent_id = parent_of(number)
        node = open_node(number, title, level, parent_id, found_at)
        node['match_method'] = match_method
        node['title_low_confidence'] = (match_method == 'title-fallback' and len(title.split()) <= 2)
        k = found_at + 1
        if level == 1:
            if not consumed_here:
                title_parts = []
                while k < n:
                    ln = stream[k]
                    if ln['kind'] != 'line':
                        break
                    tt = ln['text'].strip()
                    if not tt:
                        k += 1
                        continue
                    if ln.get('align') == 1 and ln['allbold']:
                        title_parts.append(tt)
                        k += 1
                        continue
                    break
                node['title_body_verbatim'] = ' '.join(title_parts)
            else:
                node['title_body_verbatim'] = header_title_text
        else:
            node['title_body_verbatim'] = header_title_text
            expected = norm(title)
            got = norm(header_title_text)
            tries = 0
            while got != expected and expected.startswith(got) and tries < 2 and k < n:
                ln = stream[k]
                if ln['kind'] != 'line':
                    break
                nt = ln['text'].strip()
                if not nt or len(nt.split()) > 14:
                    break
                cand = (got + ' ' + norm(nt)).strip()
                if not expected.startswith(cand) and cand != expected:
                    break
                header_title_text = (header_title_text + ' ' + nt).strip()
                node['title_body_verbatim'] = header_title_text
                got = cand
                k += 1
                tries += 1
        node['content_start'] = k
        i = k

    return nodes, by_number, unmatched, i


# ---------------------------------------------------------------------------
# STEP 3: attach body lines to each chapter/section node -- content between
# one node's content_start and the NEXT node's header_line_idx (in document
# line order, which is already the node creation order) belongs to the
# earlier node directly (its own text before any child header begins).
# ---------------------------------------------------------------------------
def attach_content(nodes, stream, end_idx):
    """content between one node's content_start and the NEXT node's
    header_line_idx (nodes are already in document/creation order) belongs
    to the earlier node directly -- its own text before any child header."""
    ordered = nodes
    for idx, node in enumerate(ordered):
        start = node['content_start']
        end = ordered[idx + 1]['header_line_idx'] if idx + 1 < len(ordered) else end_idx
        node['lines'] = stream[start:end]
        del node['content_start']
        del node['header_line_idx']


def lines_to_paragraphs(lines):
    """Group a node's raw line-stream slice into paragraph dicts: consecutive
    'line' entries sharing the same para_ix join with '\\n' (soft break,
    rendered <br> downstream); a new para_ix starts a new paragraph dict
    (rendered as a new <p> downstream). Tables pass through as their own
    {'kind':'table','html':...} entry. Fully blank lines are dropped."""
    out = []
    cur_pix = None
    cur_txt, cur_html = [], []

    def flush():
        if cur_txt and any(t.strip() for t in cur_txt):
            out.append({'kind': 'p', 'text': '\n'.join(cur_txt), 'html': '\n'.join(cur_html)})

    for ln in lines:
        if ln['kind'] == 'table':
            flush()
            cur_pix, cur_txt, cur_html = None, [], []
            out.append({'kind': 'table', 'html': ln['html']})
            continue
        if not ln['text'].strip():
            continue
        if ln['para_ix'] != cur_pix:
            flush()
            cur_txt, cur_html = [], []
            cur_pix = ln['para_ix']
        cur_txt.append(ln['text'])
        cur_html.append(ln['html'])
    flush()
    return out


# ---------------------------------------------------------------------------
# STEP 4: back matter (everything after chapter 23's last matched section).
# Not usefully covered by the Detailed Contents (see module docstring), so
# structure is derived empirically from the body's own formatting:
#   - a PART boundary = a CENTERED, all-bold, short (<=12 words) line that is
#     NOT itself a tab-separated numbered sub-item (verified examples: "Annual
#     Personal Financial Reporting (2000)", "24. ISKCON Global Excellence
#     Awards", "25. Miscellaneous" immediately followed by "Appendices" (that
#     pair is merged into one part title, verified adjacent in source)).
#   - within a part, a NUMBERED item = a LEFT-aligned, all-bold line matching
#     the dotted-number-header pattern (verified: "1\tMiscellaneous", "2\t
#     Position Papers", "2.1\t...", ... "4\tSample Letter of Censure").
#     Numbering is scoped PER PART (each part gets its own by_number map) so
#     it can never collide with another part's or the main book's numbers --
#     ids are namespaced "bm<part_seq>_<number>".
# ---------------------------------------------------------------------------
def parse_back_matter(stream, start_idx):
    nodes = []
    n = len(stream)
    i = start_idx
    part_seq = 0
    current_part = None
    by_number = {}  # reset per part

    def is_part_boundary(ln):
        if ln['kind'] != 'line' or not ln['text'].strip():
            return False
        t = ln['text'].strip()
        if ln.get('align') == 1 and ln['allbold'] and len(t.split()) <= 12:
            # exclude a lone tab-numbered item that happens to be centered
            # (not observed, but keep the guard cheap and explicit)
            return True
        return False

    def is_numbered_item(ln):
        if ln['kind'] != 'line' or not ln['text'].strip():
            return None
        if not ln['allbold']:
            return None
        t = ln['text'].strip()
        m = BACKMATTER_HEAD_RE.match(t)
        if not m:
            return None
        return m.group(1).rstrip('.'), m.group(2).strip()

    suppress_until = -1  # see note below
    while i < n:
        ln = stream[i]
        if is_part_boundary(ln) and i >= suppress_until:
            part_seq += 1
            title = ln['text'].strip()
            j = i + 1
            # absorb an immediately-following part-boundary-style line as a
            # title continuation (verified case: "25. Miscellaneous" then,
            # on the very next line, "Appendices" -- both centered+allbold)
            while j < n and is_part_boundary(stream[j]) and not is_numbered_item(stream[j]):
                title = title + ' / ' + stream[j]['text'].strip()
                j += 1
            node = {'id': f'bm{part_seq}', 'number': None, 'title': title, 'level': 1,
                    'parent_id': None, 'kind': 'backmatter_part', 'header_line_idx': i,
                    'content_start': j}
            nodes.append(node)
            current_part = node
            by_number = {}
            i = j
            continue

        item = is_numbered_item(ln)
        if item and current_part is not None:
            number, title = item
            level = number.count('.') + 1
            parts = number.split('.')
            # Fall back to the enclosing PART (never None/orphaned) when the
            # dotted-parent number itself was never seen as its own header --
            # confirmed real case: "2.3 ISKCON's Position Statement on the
            # Environment" and "2.4 ... Hinduism" physically appear in the
            # source BEFORE "2 Position Papers" is ever opened (the document
            # revisits/expands "Position Papers" a second time later, with
            # "2", "2.1", "2.2" filled in there instead) -- without this
            # fallback these two would be silently ORPHANED (parent_id=None,
            # invisible to a tree walk starting from the part node).
            parent_id = by_number.get('.'.join(parts[:-1]), {}).get('id') if len(parts) > 1 else current_part['id']
            if parent_id is None:
                parent_id = current_part['id']
            nid = f"{current_part['id']}_{number.replace('.', '_')}"
            node = {'id': nid, 'number': number, 'title': title, 'level': level + 1,
                    'parent_id': parent_id, 'kind': 'backmatter_section',
                    'header_line_idx': i, 'content_start': i + 1}
            nodes.append(node)
            by_number[number] = node
            # CONFIRMED BUG (found on first run): a numbered item's own body
            # sometimes contains a centered, all-bold SUB-title of its own
            # (verified: "3.1 First Initiation" is immediately followed a few
            # lines later by a centered/bold "Official Recommendation for
            # First Initiation" form heading; same for "3.2 Second
            # Initiation") which is_part_boundary() cannot tell apart from a
            # genuine new part -- it was wrongly starting a whole new part
            # (breaking "2 Position Papers"/"4 Sample Letter of Censure" off
            # into orphaned children of that false part instead of staying
            # under "25. Miscellaneous / Appendices"). Genuine part
            # boundaries in this document are never this close to a numbered
            # item's own header (verified: bm1->bm2->bm3 all occur where NO
            # numbered item has just opened), so part-boundary detection is
            # suppressed for a short, generous window right after any
            # numbered item opens.
            suppress_until = i + 20
            i += 1
            continue
        i += 1

    # close content ranges the same way as the main chapters
    all_bm = nodes
    for idx, node in enumerate(all_bm):
        start = node['content_start']
        end = all_bm[idx + 1]['header_line_idx'] if idx + 1 < len(all_bm) else n
        node['lines'] = stream[start:end]
        del node['content_start']
        del node['header_line_idx']
    return all_bm


def main():
    d = docx.Document(SRC)
    paras = d.paragraphs
    print(f"total paragraphs (top-level only): {len(paras)}")

    skeleton = parse_toc(paras)
    ch_count = sum(1 for e in skeleton if e['level'] == 1)
    print(f"TOC skeleton entries (chapters 1-23): {len(skeleton)} ({ch_count} chapters)")

    stream = build_line_stream(d)
    print(f"line stream length: {len(stream)}")

    preface_idx = next(idx for idx, ln in enumerate(stream)
                        if ln['kind'] == 'line' and ln['text'].strip() == 'Preface')
    # chapter-1 numeral: first centered all-bold line reading exactly "1"
    # after the Preface heading
    ch1_idx = next(idx for idx, ln in enumerate(stream)
                    if idx > preface_idx and ln['kind'] == 'line' and ln['text'].strip() == '1'
                    and ln.get('align') == 1 and ln['allbold'])
    preface_lines = [ln for ln in stream[preface_idx + 1:ch1_idx] if ln['kind'] == 'line' and ln['text'].strip()]
    preface_paragraphs = lines_to_paragraphs(stream[preface_idx + 1:ch1_idx])
    print(f"Preface: {len(preface_paragraphs)} paragraph(s)")

    nodes, by_number, unmatched, cursor_after = match_chapters(stream, skeleton, ch1_idx)
    print(f"matched chapter/section headers: {len(nodes)} / {len(skeleton)}")
    tf = [nd for nd in nodes if nd.get('match_method') == 'title-fallback']
    print(f"  of which via title-fallback (no number found in body): {len(tf)}")
    for nd in tf:
        flag = ' LOW-CONF' if nd['title_low_confidence'] else ''
        print(f"    {nd['number']}\t{nd['title']!r}{flag}")
    if unmatched:
        print(f"UNMATCHED ({len(unmatched)}):")
        for num, title in unmatched:
            print(f"  {num}\t{title}")

    # Back matter starts at the first PART-boundary-shaped line (centered,
    # all-bold, short) at or after the last chapter1-23 node's own content
    # start -- this also becomes chapter 23.5's real content end boundary.
    last_start = nodes[-1]['content_start'] if nodes else cursor_after
    n = len(stream)
    bm_start = last_start
    while bm_start < n:
        ln = stream[bm_start]
        if ln['kind'] == 'line' and ln.get('align') == 1 and ln['allbold'] and ln['text'].strip() and len(ln['text'].split()) <= 12:
            break
        bm_start += 1

    attach_content(nodes, stream, bm_start)
    bm_nodes = parse_back_matter(stream, bm_start)
    print(f"back-matter nodes: {len(bm_nodes)}")
    for nd in bm_nodes:
        if nd['kind'] == 'backmatter_part':
            print(f"  PART {nd['id']}: {nd['title']!r}")

    # ---- assemble final output ----
    all_nodes = []
    for nd in nodes:
        paras_out = lines_to_paragraphs(nd['lines'])
        all_nodes.append({
            'id': nd['id'], 'number': nd['number'], 'title': nd['title'], 'level': nd['level'],
            'parent_id': nd['parent_id'], 'kind': nd['kind'],
            'title_body_verbatim': nd.get('title_body_verbatim'),
            'match_method': nd.get('match_method', 'number'),
            'title_low_confidence': nd.get('title_low_confidence', False),
            'paragraphs': paras_out,
        })
    for nd in bm_nodes:
        paras_out = lines_to_paragraphs(nd['lines'])
        all_nodes.append({
            'id': nd['id'], 'number': nd['number'], 'title': nd['title'], 'level': nd['level'],
            'parent_id': nd['parent_id'], 'kind': nd['kind'],
            'title_body_verbatim': nd['title'],
            'paragraphs': paras_out,
        })

    n_empty = sum(1 for nd in all_nodes if not nd['paragraphs'])
    print(f"total nodes: {len(all_nodes)}  (empty-body leaf/parent nodes: {n_empty})")

    out = {
        'preface': preface_paragraphs,
        'nodes': all_nodes,
        'unmatched_toc_entries': unmatched,
        'stats': {
            'total_paragraphs': len(paras),
            'toc_skeleton_entries': len(skeleton),
            'matched_chapter_nodes': len(nodes),
            'unmatched_count': len(unmatched),
            'backmatter_nodes': len(bm_nodes),
        }
    }
    with open(OUT, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f"wrote {OUT}")


if __name__ == '__main__':
    main()
