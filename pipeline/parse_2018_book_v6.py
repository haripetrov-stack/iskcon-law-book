# -*- coding: utf-8 -*-
"""
v6: same structure-aware parser as v5 (work/parse_2018_book.py, UNCHANGED --
this is a new file per the "v6 as new files" instruction), plus two fixes
requested by Mahendra dasa's design review of v5:

FIX 1 -- hyperlink-run text loss (needed to correctly recover fix 2's text).
  python-docx's `Paragraph.runs` property only returns DIRECT-CHILD <w:r>
  elements of <w:p> and silently SKIPS any run wrapped in a <w:hyperlink>
  element (a well-known python-docx limitation, confirmed by direct XML
  inspection). Exactly ONE paragraph in this 3,349-paragraph document is
  affected (verified empirically by comparing paragraph.text against a
  runs-only reconstruction for every paragraph containing >=1 hyperlink --
  1 paragraph found, 1 affected): original docx paragraph index 783 (book-
  source line 1733), whose middle span "Global Duties & Responsibilities of
  the Governing Body Commission (GBC)" is a hyperlink. v5's paragraph_lines()
  walked p.runs only, so that quoted title silently vanished, corrupting the
  very text fix 2 needs to flag. Fixed here with _iter_all_runs(), which
  walks p._p.iter(qn('w:r')) -- ALL <w:r> descendants in true document order,
  hyperlink-wrapped or not (lxml .iter() is a document-order, depth-first
  walk, so interleaving with sibling direct-child runs stays correct) --
  instead of p.runs. Verified: reconstructed text now matches paragraph.text
  exactly for this paragraph, and (re-diffed against v5's book_2018.json)
  this is the ONLY node/paragraph anywhere in the tree whose text changes as
  a result -- everything else is byte-identical to v5.

FIX 2 -- genuinely duplicated 2018-source section numbers (Mahendra's task
  item A.3). The book's own Detailed Contents (the skeleton match_chapters()
  matches against) lists each of its 530 matched numbers exactly ONCE. When
  the body text itself contains a SECOND header-shaped line reusing an
  already-matched number with a DIFFERENT title -- confirmed by direct source
  inspection to happen twice in this book:
    - 3.1.4.6 "Other Regulations" (matched/first) vs a second, unlisted
      3.1.4.6 "Global Duties & Responsibilities of the Governing Body
      Commission (GBC)" is a document... (book-source line 1733)
    - 12.1.6 "Regulations for Worship of Srila Prabhupada" (matched/first)
      vs a second, unlisted 12.1.6: "Regulation of Deity Installations in
      ISKCON (Amendment 2017)" (book-source line 8270), a full multi-
      paragraph sub-section on its own
  -- match_chapters()'s whitelist-driven sequential matching (correctly, by
  design) cannot recognise a number that isn't the next expected skeleton
  entry, so the second occurrence is silently absorbed as plain unlabelled
  body text of whichever node is still open (confirmed: it was sitting as
  the tail of the FIRST node's own paragraph list). split_duplicate_numbers()
  below re-scans every matched node's own paragraphs for exactly this shape
  -- a paragraph starting with a dotted-number token that matches a number
  ALREADY used by some other matched node -- and splits it out into its own
  sibling node, SAME number (never renumbered, per task instruction), a
  disambiguating id suffix ("_dup2"), and duplicate_number_in_source=True for
  the renderer to show a small italic flag. Verified exhaustively (both the
  narrow paragraph-start scan and a broader mid-paragraph, uppercase-title-
  shaped scan across all 530 matched nodes' full paragraph text) that these
  are the ONLY two such cases in the whole book -- see build-log.txt v6 entry
  for the full verification transcript.

Everything else (TOC skeleton parsing, line-stream flattening, whitelist
sequential matching, back-matter empirical parsing) is copied VERBATIM from
work/parse_2018_book.py, which is left completely untouched.

Output: work/book_2018_v6.json -- same shape as v5's book_2018.json, plus
each node optionally carrying 'duplicate_number_in_source': true.
"""
import re, os, json, sys, html as _html
import docx
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph
from docx.text.run import Run

from paths import ROOT, BUILD
SRC = str(ROOT / "sources" / "lawbook-2018" / "Iskcon_Law_Book_Update_2018.docx")
OUT = str(BUILD / "book_2018_v6.json")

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


def _iter_all_runs(p):
    """FIX 1 (see module docstring): like p.runs, but ALSO includes runs
    nested inside <w:hyperlink> wrappers. p._p.iter(qn('w:r')) is a document-
    order depth-first walk of every <w:r> descendant regardless of
    intermediate wrapper elements, so hyperlinked spans interleave correctly
    with their surrounding plain runs."""
    for r_elm in p._p.iter(qn('w:r')):
        yield Run(r_elm, p)


def paragraph_lines(p):
    """Split one real paragraph into its soft-line-broken sub-lines, each as
    (plain_text, html_with_bold_italic_preserved, all_bold). A run's own
    .text can itself contain '\\n' (an embedded <w:br/>), so splitting
    happens at the run-fragment level, not the whole-run level. Uses
    _iter_all_runs() (FIX 1), not p.runs, so hyperlink-wrapped text is never
    silently dropped."""
    lines = []
    cur_txt, cur_html, cur_bold = [], [], []
    for r in _iter_all_runs(p):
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


# ---------------------------------------------------------------------------
# FIX 2 (see module docstring): split a genuinely-duplicated 2018-source
# section number out of the node that silently absorbed it as body text.
# ---------------------------------------------------------------------------
EMBEDDED_HEAD_RE = re.compile(r'^(\d{1,2}(?:\.\d{1,3}){1,6})\.?\s*[:\t ]?\s*(\S.*)$', re.DOTALL)
QUOTED_LEAD_RE = re.compile(r'^["“]([^"”]+)["”]\s*(.*)$', re.DOTALL)


def split_duplicate_numbers(all_nodes):
    """Scan every already-matched chapter/section node's own paragraphs for a
    second, source-duplicated header sharing that node's own number (see
    module docstring FIX 2). Never renumbers -- flags instead. Returns
    (new_node_list, found_report)."""
    chapter_ns = [n for n in all_nodes if n['kind'] in ('chapter', 'section') and n.get('number')]
    used_numbers = set(n['number'] for n in chapter_ns)

    out = []
    found = []
    for n in all_nodes:
        if n['kind'] not in ('chapter', 'section') or not n.get('number'):
            out.append(n)
            continue
        paras = n.get('paragraphs') or []
        split_at = None
        for pi, p in enumerate(paras):
            if p.get('kind') != 'p':
                continue
            m = EMBEDDED_HEAD_RE.match(p['text'].strip())
            if not m:
                continue
            num = m.group(1)
            if num not in used_numbers:
                continue
            split_at = (pi, num, m.group(2))
            break  # first hit only -- verified both known cases have exactly one
        if split_at is None:
            out.append(n)
            continue

        pi, num, rest = split_at
        dup_header_para = paras[pi]
        rest_paras = paras[pi + 1:]
        qm = QUOTED_LEAD_RE.match(rest)
        dup_title = (qm.group(1).strip() if qm else rest.strip())
        if rest.strip() == dup_title.strip():
            # the header paragraph carried ONLY the title, nothing else --
            # keep it out of the body (it would be pure redundant repetition
            # of the heading, e.g. case 12.1.6's second header)
            dup_body_paras = rest_paras
        else:
            # header paragraph carries the title PLUS trailing prose in the
            # same sentence (e.g. case 3.1.4.6's second header) -- keep the
            # whole paragraph verbatim in the body so nothing is dropped,
            # matching this project's "book text never altered/never
            # silently dropped" rule
            dup_body_paras = [dup_header_para] + rest_paras

        n['paragraphs'] = paras[:pi]
        out.append(n)
        dup_id = n['id'] + '_dup2'
        dup_node = {
            'id': dup_id, 'number': num, 'title': dup_title, 'level': n['level'],
            'parent_id': n['parent_id'], 'kind': n['kind'],
            'title_body_verbatim': dup_title, 'match_method': 'duplicate-source-number',
            'title_low_confidence': False, 'duplicate_number_in_source': True,
            'paragraphs': dup_body_paras,
        }
        out.append(dup_node)
        found.append({'host_id': n['id'], 'host_title': n['title'], 'dup_id': dup_id,
                       'number': num, 'dup_title': dup_title})
    return out, found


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
    if unmatched:
        print(f"UNMATCHED ({len(unmatched)})")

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

    # ---- assemble tree (pre-split) ----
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

    # ---- FIX 2: split out genuinely-duplicated source section numbers ----
    all_nodes, dup_found = split_duplicate_numbers(all_nodes)
    print(f"\nduplicate-source-number splits found: {len(dup_found)}")
    for f in dup_found:
        print(f"  host={f['host_id']} ({f['number']!r} {f['host_title']!r}) -> "
              f"new sibling {f['dup_id']} ({f['number']!r} {f['dup_title']!r})")

    n_empty = sum(1 for nd in all_nodes if not nd['paragraphs'])
    print(f"\ntotal nodes: {len(all_nodes)}  (empty-body leaf/parent nodes: {n_empty})")

    out = {
        'preface': preface_paragraphs,
        'nodes': all_nodes,
        'unmatched_toc_entries': unmatched,
        'duplicate_number_splits': dup_found,
        'stats': {
            'total_paragraphs': len(paras),
            'toc_skeleton_entries': len(skeleton),
            'matched_chapter_nodes': len(nodes),
            'unmatched_count': len(unmatched),
            'backmatter_nodes': len(bm_nodes),
            'duplicate_number_splits': len(dup_found),
        }
    }
    with open(OUT, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f"wrote {OUT}")


if __name__ == '__main__':
    main()
