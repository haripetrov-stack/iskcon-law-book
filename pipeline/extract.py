# -*- coding: utf-8 -*-
"""
v5 scope: everything AFTER the 2018 book's own cutoff -- 2019 AGM through
2026. This EXTENDS v4's file list with resolutions-2019.md at the front.

v4 excluded resolutions-2019.md, on the stated assumption it was "the
pre-Midterm 2019 AGM, still old uncoded scheme". CONFIRMED WRONG (see
work/2018-base-check.md "Correction to a prior (v4) assumption"): direct
inspection shows resolutions-2019.md is coded throughout (Section 200/300/
400/600/700/800/900 headers, NNN.NN entries, 30 coded-header lines, zero
legacy/uncoded blocks) -- the modern coding scheme was introduced BY a
resolution passed AT that same 2019 AGM (429.2 "Law Book -- Sections --
2019") and applied to the meeting's own resolutions immediately. Since the
book's own cutoff is end of 2018 (see base-check), resolutions-2019.md is
squarely in scope for v5's extension and is included here for the first
time in this pipeline.

Still reuses extract.py's battle-tested parse_file()/strip_frontmatter()
unchanged, and still excludes resolutions-2023-midterm.md for the same
documented reason as v4 (see work/2019-base-check.md / build-log.txt): all
3 of its entries are earlier/partial-PDF duplicates of resolutions already
present, fully coded (501.01, 604.01, one under Section 200), in
resolutions-2023.md's "full" release -- confirmed by direct text
comparison. Including both would silently double-publish the same 3
resolutions. Does NOT include 1975-2018 material (that is the BOOK's own
job in v5, not this extraction).
"""
import re, os, json

from paths import BUILD as WORK_DIR, ROOT, load_registry
from resolution_parser import parse_file, strip_frontmatter

RELAXED_META_RE = re.compile(r'^\[\s*(TITLE|Title|Meeting|MEETING|Category|CATEGORY|Date passed|DATE PASSED|Date Passed)\s*\]?\s*[:\-–—]?\s*(.*)$')

def _clean(s):
    if s is None:
        return None
    s = s.strip()
    s = re.sub(r'\*+', '', s)
    s = s.strip(' :-–—')
    return s.strip()

def rescrub_missed_metadata(a):
    """
    extract.py's own scrub_stray_metadata already pulls [Title]/[Meeting]/
    [Category]/[Date passed] lines out of the body into a['meta'], but its
    META_RE requires a literal ':'/'-'/en-dash/em-dash separator after the
    bracket. Three 2022 entries write e.g. "[Meeting] Online AGM, (passed
    via GEM on June 19, 2022)" with NO separator at all (confirmed against
    raw source: resolutions-2022.md lines 540, 1775, 1785 -- Sarasvata
    Gaudiya Vaisnava Association, Sesa dasa's resignation, BB Govinda
    Swami's resignation), so that strict pass misses them and the raw tag
    line is left sitting in the middle of the rendered body text. Fixed
    here with a separate, deliberately narrower pass: it requires the
    literal leading '[' (body prose never starts a line with "[Meeting" or
    "[Title" unless it genuinely is this tag, so -- unlike dropping the
    bracket requirement too -- this cannot false-positive against ordinary
    prose) but does not require the separator character.
    """
    if not a.get('body'):
        return
    lines = a['body'].split('\n')
    out = []
    changed = False
    for line in lines:
        s = line.strip()
        m = RELAXED_META_RE.match(s)
        if m:
            key = m.group(1).strip().lower().replace(' ', '_')
            val = _clean(m.group(2))
            if key not in a['meta'] or not a['meta'][key]:
                a['meta'][key] = val
            changed = True
            continue
        out.append(line)
    if changed:
        body = '\n'.join(out)
        body = re.sub(r'\n{3,}', '\n\n', body).strip()
        a['body'] = body

# Confirmed-by-source special cases: the entry's own "NNN.NN Topic label"
# header wraps onto a SECOND physical source line with no blank line before
# it (a PDF-extraction line-wrap artifact, same family as the ones already
# documented in classify.py's SECTION_TITLE_FIX). Because there is no blank
# line to signal "this is body content, not more header", the continuation
# word/phrase is captured as if it were the start of the body -- an orphan
# fragment ("Association", "absence") ahead of the real Whereas/Resolved
# text, or (V00050) part of the entry's own specific title. Each is verified
# directly against raw source (grep line numbers in the comments below) and
# cross-checked where possible against an analogous entry in another year
# that used the identical topic label without a wrap.
WRAP_TAIL_FIXES = {
    # resolutions-2021.md:246-248 -- "204.03 GBC Meetings: Annual General
    # Meeting: Dates for 2022 GBC" / "Annual General Meeting — 2021". Cross-
    # checked against resolutions-2023.md's own 204.03 entry, topic label
    # "GBC Meetings: Annual General Meeting" with [Title] "Dates for 2024
    # GBC Annual General Meeting — 2023" -- identical pattern, confirming
    # where the topic label ends and the specific title begins.
    'V00050': {
        'code_title_raw': 'GBC Meetings: Annual General Meeting',
        'title': 'Dates for 2022 GBC Annual General Meeting — 2021',
    },
    # resolutions-2021.md:1497-1498 -- "802.04 GBC officers and members:
    # Individual members leave of" / "absence", directly followed by
    # [Meeting]/[Category] tags with no distinct [Title] anywhere -- the
    # wrapped word completes the TOPIC label only; this entry genuinely has
    # no separate specific title in source.
    'V00078': {
        'code_title_raw': 'GBC officers and members: Individual members leave of absence',
        'title': None,
    },
    # resolutions-2022.md:536-537 -- "305:06: ISKCON related organizations:
    # Sarasvata Gaudiya Vaisnava" / "Association" (its [Title] on line 539
    # already reads "Sarasvata Gaudiya Vaisnava Association — 2022", i.e.
    # the full topic label including "Association" -- confirms the wrap).
    'V00098': {
        'code_title_raw': 'ISKCON related organizations: Sarasvata Gaudiya Vaisnava Association',
        'title': None,  # meta['title'] is already correctly set; do not touch it
    },
}

def fix_wrap_tail(a):
    fix = WRAP_TAIL_FIXES.get(a['id'])
    if not fix:
        return
    a['code_title_raw'] = fix['code_title_raw']
    if fix['title'] is not None:
        a['meta']['title'] = fix['title']
    # Drop the orphan first body line (the wrapped continuation word/phrase)
    # plus the blank line that follows it, if present.
    lines = a['body'].split('\n')
    lines = lines[1:]
    while lines and lines[0].strip() == '':
        lines = lines[1:]
    a['body'] = '\n'.join(lines).strip()

LEAK_RE = re.compile(r'^(\d{1,2})[:\s]\s*(.*)$')

def fix_leaked_subcode(a):
    """
    ERA3_RE (in extract.py) requires a literal ':' or '.' as the separator
    between the code/subcode and the title text. That is correct and safely
    conservative for HEADER DETECTION (it is what keeps ordinary body prose
    from being misread as a new article header, e.g. a stray '100 devotees
    attended...' line), so it is intentionally left untouched here.
    But the regex's OPTIONAL subcode group requires exactly 2 digits
    ((\\d{2})), and when the actual source header has a 1-digit subcode
    (e.g. "205.3 GBC areas...") or a 2-digit subcode with no colon before
    the title (e.g. "802.04 GBC officers..."), that optional group fails to
    match, the engine backtracks, and the '.'/':' right after the BARE
    3-digit code gets consumed as the separator instead -- silently
    dropping the subcode from code_raw and leaking its digits onto the
    front of code_title_raw (e.g. code_raw='205', code_title_raw='3 GBC
    areas...' instead of code_raw='205.3', code_title_raw='GBC areas...').
    Confirmed empirically: 31/239 v4 articles hit this, spanning 2019-2026.
    This would have shown a WRONG CODE for ~13% of entries -- exactly the
    error class task item 1 asks to guard against -- so it is fixed here
    as a targeted, low-risk POST-PROCESSING correction applied only to
    already-detected coded headers (it cannot introduce new false-positive
    header detections, since it never changes what counts as a header).
    """
    if a['mode'] != 'coded' or not a.get('code_raw') or not a.get('code_title_raw'):
        return
    if '.' in a['code_raw']:
        return  # already has a subcode -- not the bug pattern
    m = LEAK_RE.match(a['code_title_raw'])
    if not m:
        return
    a['code_raw'] = a['code_raw'] + '.' + m.group(1)
    a['code_title_raw'] = m.group(2).strip(' :-')

def main():
    stats = []
    flat = []
    aid = 1
    n_fixed = 0
    releases = load_registry()
    in_scope = [r for r in releases if r['status'] == 'included']
    excluded = [r for r in releases if r['status'] == 'excluded']
    for rel in in_scope:
        fp = ROOT / rel['text_file']
        # The draft has always labelled a source resolutions-YYYY.md (it is printed under each entry), whatever the
        # file on disk is called; keep the label so the text of the draft does not change.
        fname = fp.stem + '.md'
        year = rel['year']; is_midterm = rel['kind'] == 'midterm'
        with open(fp, encoding='utf-8') as f:
            raw = f.read()
        body, fm = strip_frontmatter(raw)
        arts = parse_file(year, fname, body)
        genuine = 0
        for a in arts:
            a['is_midterm_file'] = is_midterm
            a['frontmatter_url'] = fm.get('url')
            a['id'] = f"V{aid:05d}"; aid += 1
            before = a.get('code_raw')
            fix_leaked_subcode(a)
            if a.get('code_raw') != before:
                n_fixed += 1
            rescrub_missed_metadata(a)
            fix_wrap_tail(a)
            # Scope note: every in-scope article is 'coded' mode (0 legacy
            # blocks found across all 8 files -- verified). A coded header
            # IS the GBC's own citation for that entry; unlike legacy/pre-
            # 2019 numbered narrative items (which needed a 'resolv' keyword
            # heuristic to separate real resolutions from meeting-log prose)
            # a coded entry is genuine by construction. That heuristic was
            # verified to produce 8 false negatives here -- including the
            # 701.6 Statement on Vaisnavi diksa-gurus, which the base
            # document itself treats as a first-class entry -- so it is not
            # applied in v4; every coded article is kept.
            a['is_resolution'] = (a['mode'] == 'coded')
            if a['is_resolution']:
                genuine += 1
            flat.append(a)
        stats.append((fname, len(arts), genuine))
    print(f"Leaked-subcode fix applied to: {n_fixed} articles")

    with open(os.path.join(WORK_DIR, 'v5_articles_raw.json'), 'w', encoding='utf-8', newline='\n') as f:
        json.dump(flat, f, ensure_ascii=False, indent=1)

    print(f"TOTAL files: {len(in_scope)} (excluded: {[r['id'] for r in excluded]})")
    for r in excluded:
        print(f"  excluded {r['id']}: {r['reason']}")
    print(f"TOTAL extracted blocks: {len(flat)}")
    print(f"TOTAL genuine-resolution blocks: {sum(1 for a in flat if a['is_resolution'])}")
    print("\nfile | blocks | genuine | coded | legacy(uncoded)")
    for fname, cnt, res in stats:
        coded = sum(1 for a in flat if a['source_file'] == fname and a['mode'] == 'coded')
        legacy = sum(1 for a in flat if a['source_file'] == fname and a['mode'] == 'legacy')
        print(f"  {fname:32s} {cnt:4d}  {res:4d}   {coded:4d}   {legacy:4d}")

if __name__ == '__main__':
    main()
