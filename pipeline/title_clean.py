# -*- coding: utf-8 -*-
"""
v6: shared "one clean title" + citation logic for ADDED resolution entries,
imported by BOTH build_html_v6.py and build_print_v6.py (DRY -- v5 had this
whole title/tag/body/citation-splitting logic independently DUPLICATED in
build_html_v5.py and build_print_v5.py; v6 consolidates it to one module
instead of adding a third copy).

MAHENDRA'S ITEMS A.1/A.2 (see build-log.txt v6 entry for the full analysis
transcript): v5's added-flag label read "Added -- GBC Resolution <code>,
<year>" and the heading read "<code>: <subcode_title>" -- the code appeared
twice per entry. v5's PRINT heading additionally concatenated
subcode_title + " -- " + meta.title, producing doubled titles whenever the
two source fields said essentially the same thing in different word order,
e.g. 451.01: "...IGCRT): Establishing -- Establishing the ISKCON global
crisis response team (IGCRT) -- 2025".

Direct inspection of all 269 entries (v5_articles_final.json, unchanged by
v6) found:
  - subcode_title (code_title_raw) is the TOPIC LABEL taken from the source's
    own "<code> <label>" header line. For codes that recur across several
    different resolutions filed under one broad topic slot (e.g. 203.02/
    203.03 "GBC members", 301.03/301.06 "ISKCON members"), this label is a
    generic CATEGORY, not this specific resolution's own title -- 42/269
    entries have NO other title at all (subcode_title is all there is); the
    other 227 also carry meta.title.
  - meta.title (from the source's own [Title] tag, or the body's own first
    line(s) when there is no bracket tag) is the specific, human-written,
    sentence-form title for THIS resolution, almost always suffixed
    "... -- YYYY" (the year it was passed; usually equal to this entry's own
    a['year'], but genuinely different in 24/269 confirmed cases -- e.g. a
    resolution filed in the 2025 compilation whose title still reads
    "...-- 2024" because it records when the underlying event actually
    happened -- confirmed non-redundant, not touched).
Given this, "one clean title" = prefer meta.title (redundant year-suffix
stripped) whenever present and not corrupted; fall back to subcode_title
only when no title text is recoverable at all. This is NEVER a
concatenation of subcode_title + meta.title, so item A.2's "repeated
phrase" failure mode cannot occur by construction.

TWO DATA BUGS found and fixed while implementing this (both verified against
raw source, same evidentiary bar as extract_v5.py's WRAP_TAIL_FIXES):

BUG 1 -- placeholder title/meeting/category leak. Article V00024 (429.2,
  "Law Book -- Content Layout -- 2019", 2019 AGM) is itself a meta-
  resolution that DEFINES the GBC's own citation field format -- its body
  literally contains the explanatory lines "Title -- Clear title that gives
  the reader a clear understanding of the content of the resolution.",
  "Meeting -- AGM, MGM or other", "Category -- must be defined according
  to..." as part of a data-schema description, not real values for THIS
  entry. extract_v5.py's metadata scrubber pattern-matched all three as if
  they were real [Title]/[Meeting]/[Category] tags. Confirmed via direct
  grep of resolutions-2019.md: "429.2 Law Book Committee" recurs 5 times in
  that file (V00020-V00024), each a separate resolution under the same
  generic topic slot; the other 4 have EMPTY meta blocks (no tags in source
  at all) and already render correctly via the body-first-line fallback --
  V00024's real title/tag are likewise its own body's own text.
  effective_meta() below detects this generically and treats the ENTIRE
  meta block as absent (not just 'title'), so the citation line is ALSO
  spared the leaked "AGM, MGM or other" / "must be defined according to..."
  text, reproducing exactly how the 4 unaffected siblings already behave.

BUG 2 -- runaway body-first-line fallback. entry_title_tag_body()'s
  fallback (used when there is no [Title] tag at all) accumulates
  consecutive non-blank lines into the title until a blank line or a
  "[tag]" line appears. Article V00007 (301.7, "Letter of Appreciation to
  Guru Gauranga Das", 2019) has NO blank lines anywhere in its body (a
  continuous letter, "Dear Guru Gauranga Prabhu, Please accept..."), so the
  ORIGINAL loop consumed the entire 244-word letter as the "title". Fixed
  with a stopping rule confirmed against every other multi-line title in
  the corpus: once the ACCUMULATED title-so-far already ends in the
  corpus's own "... -- YYYY" convention (the same TRAILING_YEAR_RE pattern
  used to clean already-good titles below), the title is complete and no
  further lines are consumed. Verified against all 4 real multi-line cases:
  V00013/V00018/V00036 (legitimate titles that word-wrap "... -- YYYY" onto
  a second physical line) still correctly accumulate exactly 2 lines and
  stop; V00007 (whose FIRST line alone already reads "Letter of
  Appreciation to Guru Gauranga Das -- 2019") now correctly stops after
  that line instead of continuing into the greeting. This rule only ever
  stops EARLIER than the pre-existing blank-line/bracket-tag rule (never
  later), so it cannot regress any of the 41 other single-line titles.
"""
import re

PLACEHOLDER_TITLE_MARKERS = (
    'clear title that gives the reader',
    'insert title here',
    'title tbd',
    'title to be determined',
    'lorem ipsum',
)

# Zero-or-more whitespace, then an em/en dash OR one-or-two ASCII hyphens
# (treated as ONE separator unit -- a naive single-char class here was the
# first-draft bug: it matched only the SECOND of two hyphens in "Areas --
# 2019", stripping to a dangling "Areas -" instead of "Areas"), then
# zero-or-more whitespace (some entries have NO space before the dash at
# all, e.g. "leave of absence-- 2026" -- confirmed real, not a typo worth
# over-fitting around), then the year, optional trailing period, end of
# string.
TRAILING_YEAR_RE = re.compile(r'\s*(?:[—–]|-{1,2})\s*(\d{4})\.?\s*$')


def looks_like_placeholder_title(s):
    if not s:
        return False
    low = s.strip().lower()
    return any(marker in low for marker in PLACEHOLDER_TITLE_MARKERS)


def effective_meta(a):
    """The meta dict to use for EVERYTHING -- title, tag/category, meeting,
    date_passed -- for this entry. {} for the single confirmed V00024-class
    placeholder-leak entry (BUG 1 above; the whole meta block is corrupted,
    not just 'title'), else a['meta'] unchanged."""
    meta_title = (a['meta'].get('title') or '').strip()
    if looks_like_placeholder_title(meta_title):
        return {}
    return a['meta']


def strip_redundant_trailing_year(title, entry_year):
    """Drop a trailing '<dash> YYYY' from a title ONLY when YYYY equals this
    entry's own year (i.e. it would be pure repetition of the year the
    heading already shows in its own "(<year>)" suffix -- task instruction:
    "drop a trailing '-- YYYY' when the year is already shown"). When the
    trailing year is DIFFERENT (confirmed real in 24/269 entries), it is NOT
    dropped: that is non-redundant information (the year is NOT "already
    shown" anywhere else on this heading), not the duplication Mahendra
    flagged, and this project's standing rule is never to silently drop
    information that isn't proven redundant. Returns (title, was_dropped)."""
    if not title:
        return title, False
    m = TRAILING_YEAR_RE.search(title)
    if not m:
        return title, False
    if int(m.group(1)) == entry_year:
        return title[:m.start()].rstrip(), True
    return title, False


def split_category(cat):
    """Unchanged from v5 (build_html_v5.py / build_print_v5.py, identical in
    both)."""
    if not cat:
        return None, None
    m = re.match(r'^(.*?)\s*\((passed[^)]*)\)\s*$', cat, re.IGNORECASE)
    if m:
        label = m.group(1).strip()
        passed = re.sub(r'^passed\s*(on|via[^0-9]*on)?\s*', '', m.group(2).strip(), flags=re.IGNORECASE)
        return label, passed
    return cat.strip(), None


def entry_title_tag_body(a, meta):
    """Same shape as v5's entry_title_tag_body(a), except the meta dict to
    read from is passed explicitly (so callers can supply effective_meta(a)
    instead of a['meta'] directly), and BUG 2's early-stop fix (see module
    docstring) is added to the body-first-line fallback branch. Returns
    (title, tag, body, passed_from_cat)."""
    meta_title = meta.get('title')
    cat, passed_from_cat = split_category(meta.get('category'))
    if meta_title or meta.get('category'):
        return meta_title, cat, a['body'], passed_from_cat
    lines = a['body'].split('\n')
    title_parts, idx = [], 0
    if lines and lines[0].strip():
        title_parts.append(lines[0].strip())
        idx = 1
        # BUG 2 fix: stop as soon as the accumulated title already completes
        # the corpus's own "... -- YYYY" convention -- see module docstring.
        if not TRAILING_YEAR_RE.search(' '.join(title_parts)):
            while idx < len(lines) and lines[idx].strip() and not lines[idx].strip().startswith('['):
                title_parts.append(lines[idx].strip())
                idx += 1
                if TRAILING_YEAR_RE.search(' '.join(title_parts)):
                    break
    title = ' '.join(title_parts) if title_parts else None
    tag = None
    if idx < len(lines) and lines[idx].strip().startswith('['):
        tag = lines[idx].strip().strip('[]').strip() or None
        idx += 1
    while idx < len(lines) and not lines[idx].strip():
        idx += 1
    body = '\n'.join(lines[idx:]).strip()
    return title, tag, body, None


def clean_entry_title(a):
    """Return (clean_title, tag, body, em) for one ADDED entry -- em is this
    entry's effective_meta(a), handed back so the caller can build the
    citation line (meeting/date passed) from the SAME de-leaked meta block
    rather than re-deriving it and risking the two going out of sync.
    Exactly ONE title source is ever used (never a concatenation of
    subcode_title + meta.title -- see module docstring), so item A.2's
    "repeated phrase" failure mode cannot occur by construction."""
    em = effective_meta(a)
    meta_title = (em.get('title') or '').strip()
    title, tag, body, _ = entry_title_tag_body(a, em)
    candidate = (meta_title or title or a.get('subcode_title') or '').strip()
    clean, _dropped = strip_redundant_trailing_year(candidate, a['year'])
    return clean.strip(), tag, body, em


FILE_MEETING_DEFAULT = {
    'resolutions-2019.md': 'Annual General Meeting (Sri Mayapur Dham, March 3-12, 2019)',
    'resolutions-2019-midterm.md': 'Midterm General Meeting (Tirupati, AP, October 11-17, 2019)',
    'resolutions-2020.md': 'Annual General Meeting (Sri Mayapur Dham, February 11-22, 2020)',
}


def meeting_citation(a, em, passed_from_cat):
    """Same as v5's meeting_citation(a, passed_from_cat), except reading the
    meeting/date_passed fields from the explicit (de-leaked) `em` dict
    instead of a['meta'] directly."""
    meeting = em.get('meeting') or FILE_MEETING_DEFAULT.get(a['source_file']) or ''
    passed = em.get('date_passed') or passed_from_cat
    if passed and passed.lower() not in meeting.lower():
        meeting = f"{meeting}, passed {passed}" if meeting else f"passed {passed}"
    return meeting or 'meeting not specified in source'


def citation_str(a, meeting, sep=' · '):
    bits = [f"GBC Resolution {a['subcode']}" if a.get('subcode') else "GBC Resolution (uncoded)",
            str(a['year']), meeting]
    return sep.join(b for b in bits if b)
