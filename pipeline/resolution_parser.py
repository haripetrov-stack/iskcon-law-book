# -*- coding: utf-8 -*-
"""
Extract individual GBC resolutions from resolutions-YYYY.md source files.
Three format eras coexist across 1975-2026; this parser handles all of them
in one pass per file:
  - "coded" entries: a line starting with a 3-digit code, optionally with a
    2-digit subcode (100, 100.05, 101, 203.02 ...) followed by ':' or '.'.
    Everything until the next Section/coded header is ONE article (keeps
    internal numbered sub-clauses grouped, e.g. multi-officer elections).
  - "legacy" entries (used when no coded header is active): each top-level
    1-2 digit numbered item ("1)" / "1." / "3.That...") is its OWN article.
    A numbered sub-list is NOT split out separately if it is clearly nested
    (the line introducing it ends in ':' or ';', or its numbering doesn't
    continue the top-level sequence) -- it stays part of the enclosing item.
No text is rewritten; body is captured verbatim from source.
"""
import re

SECTION_RE = re.compile(r'^\**\s*Section\s+(\d{3})\s*[:.]?\s*\**\s*(.*?)\s*\**\s*$', re.IGNORECASE)
ERA3_RE = re.compile(r'^\**\s*(\d{3})(?:[.:](\d{2}))?\s*[:.]\s*\**\s*(.*)$')
META_RE = re.compile(r'^\[?\s*(TITLE|Title|Meeting|MEETING|Category|CATEGORY|Date passed|DATE PASSED|Date Passed)\s*\]?\s*[:\-–—]\s*(.*)$')
TOP_NUM_RE = re.compile(r'^\**\s*(\d{1,2})[.)]\s*(?!\d)(.*)$')
MONTHS = r'(January|February|March|April|May|June|July|August|September|October|November|December)'
DATE_HEAD_RE = re.compile(r'^\**\s*' + MONTHS + r'\.?\s+\d{1,2}[a-z]{0,2},?\s*(?:\d{4}\.?\s*)?\**\s*:?\s*\**\s*$', re.IGNORECASE)
DATE_HEAD_RE2 = re.compile(r'^\**\s*\d{1,2}\s+' + MONTHS + r'\.?,?\s*(?:\d{4}\.?\s*)?\**\s*:?\s*\**\s*$', re.IGNORECASE)
FILLER_DENY = re.compile(r'^(no business was enacted|the meeting (was|is) adjourned|meeting adjourned)', re.IGNORECASE)

def clean(s):
    if s is None:
        return None
    s = s.strip()
    s = re.sub(r'\*+', '', s)
    s = s.strip(' :-–—')
    return s.strip()

def looks_like_heading(line):
    l = line.strip()
    if not l or len(l) > 100:
        return False
    if l.startswith(('•', '-', 'Whereas', 'whereas')):
        return False
    core = l.lstrip('*').strip()
    if not core or not (core[0].isupper() or core[0].isdigit()):
        return False
    words = core.split()
    if len(words) > 14:
        return False
    if core.endswith('.') and (' is ' in core or ' are ' in core or ' shall ' in core or ' was ' in core):
        return False
    return True

def strip_frontmatter(text):
    meta = {}
    if text.startswith('---'):
        m = re.match(r'^---\s*\n(.*?)\n---\s*\n', text, re.DOTALL)
        if m:
            for l in m.group(1).split('\n'):
                if ':' in l:
                    k, v = l.split(':', 1)
                    meta[k.strip()] = v.strip()
            text = text[m.end():]
    return text, meta

def new_article(year, filename, section, code, code_title, mode):
    return {
        'year': year, 'source_file': filename,
        'section_raw_num': section[0] if section else None,
        'section_raw_title': section[1] if section else None,
        'code_raw': code,
        'code_title_raw': clean(code_title) if code_title else None,
        'mode': mode, 'meta': {}, 'body_lines': [],
    }

def parse_file(year, filename, text):
    lines = text.split('\n')
    n = len(lines)
    articles = []
    current_section = None
    current_heading = None
    current_heading_line = -100
    current_date = None
    cur = None
    last_top_num = None

    PAGE_NUM_RE = re.compile(r'^\d{1,4}$')

    def scrub_stray_metadata(body_lines, meta):
        # PDF-derived files (2020-2021) occasionally interleave a bare page
        # number and/or a [Title]/[Meeting]/[Category]/[Date passed] block
        # into what the boundary-detector treated as body text (usually
        # because the true header line was consumed by the previous article).
        # Pull genuine standalone metadata lines out into `meta` (never
        # overwriting an already-captured value) and drop bare page-number
        # lines, instead of leaving raw "[Title] -- ..." text sitting in a
        # displayed paragraph. This does not change which article the text
        # belongs to, only how it is labelled/displayed.
        out = []
        i = 0
        n = len(body_lines)
        while i < n:
            raw = body_lines[i]
            s = raw.strip()
            mm = META_RE.match(s)
            if mm:
                key = mm.group(1).strip().lower().replace(' ', '_')
                raw_val = mm.group(2).strip()
                j = i
                while j + 1 < n and raw_val.endswith(('-', '–', '—')):
                    cont = body_lines[j + 1].strip()
                    if cont == '' or META_RE.match(cont):
                        break
                    raw_val = raw_val + ' ' + cont
                    j += 1
                if key not in meta or not meta[key]:
                    meta[key] = clean(raw_val)
                i = j + 1
                continue
            if PAGE_NUM_RE.match(s) and not out:
                # bare page-number artifact at the very start of the block
                i += 1
                continue
            out.append(raw)
            i += 1
        return out

    def close_current():
        nonlocal cur
        if cur is not None:
            cur['body_lines'] = scrub_stray_metadata(cur['body_lines'], cur['meta'])
            body = '\n'.join(cur['body_lines']).strip()
            body = re.sub(r'\n{3,}', '\n\n', body)
            del cur['body_lines']
            cur['body'] = body
            if body:
                articles.append(cur)
        cur = None

    BARE_LABEL_RE = re.compile(r'^\(?[A-Za-z]{1,3}[.)]\s*$')

    def last_body_line_ends_list_intro():
        if cur is None:
            return False
        for bl in reversed(cur['body_lines']):
            s = bl.strip()
            if s == '':
                continue
            if s.endswith(':') or s.endswith(';'):
                return True
            # Bare lettered/roman sub-group label on its own line ("A.", "B.",
            # "C.", "(a)", "II." ...) introduces a nested numbered list just
            # like a colon does, but carries no trailing punctuation to catch
            # above. Missing this is what caused the worst boundary failures
            # in practice: e.g. the 1995 source groups a proposal's several
            # GBC-appointment clauses under "A.", "B.", "C." sub-headers, each
            # restarting its own "1. / 2. / 3." list. Without recognizing "B."
            # as an intro, that inner "1." reads as an unrelated top-level
            # restart, desyncs last_top_num, and every genuine top-level item
            # for the rest of the file then silently merges into one article.
            return bool(BARE_LABEL_RE.match(s))
        return False

    i = 0
    while i < n:
        raw = lines[i]
        line = raw.strip()
        indent = len(raw) - len(raw.lstrip(' '))
        # Real Section/code headers sit flush-left. Resolutions frequently quote
        # older, indented block text ("Whereas the ISKCON Law Book presently
        # states: <indented> 100.2 Shrines and Memorials ...") -- without this
        # guard those indented quotes get misread as new article headers and
        # truncate the real, enclosing article.
        not_indented = indent <= 3

        m = SECTION_RE.match(line) if not_indented else None
        if m and len(line) < 140:
            close_current()
            current_section = (int(m.group(1)), clean(m.group(2)))
            last_top_num = None
            i += 1
            continue

        m = ERA3_RE.match(line) if not_indented else None
        if m and len(line) < 140 and m.group(3) is not None and m.group(3).strip() != '':
            close_current()
            code = m.group(1) + ('.' + m.group(2) if m.group(2) else '')
            cur = new_article(year, filename, current_section, code, m.group(3), mode='coded')
            last_top_num = None
            j = i + 1
            while j < n:
                l2 = lines[j].strip()
                if l2 == '':
                    j += 1
                    continue
                mm = META_RE.match(l2)
                if mm:
                    key = mm.group(1).strip().lower().replace(' ', '_')
                    raw_val = mm.group(2).strip()
                    # metadata values sometimes wrap onto the next physical
                    # line, e.g. "[Title] -- Some Title --\n2021" (the "-- YYYY"
                    # suffix got split). If the value trails off with a dash,
                    # pull the next bare line in rather than losing the rest
                    # of the metadata block to a false "body" boundary.
                    while j + 1 < n and raw_val.endswith(('-', '–', '—')):
                        cont = lines[j + 1].strip()
                        if cont == '' or META_RE.match(cont):
                            break
                        raw_val = raw_val + ' ' + cont
                        j += 1
                    cur['meta'][key] = clean(raw_val)
                    j += 1
                    continue
                break
            i = j
            continue

        if DATE_HEAD_RE.match(line) or DATE_HEAD_RE2.match(line):
            close_current()
            current_date = clean(line)
            last_top_num = None
            i += 1
            continue

        # legacy top-level numbering only considered when not inside a coded entry
        if cur is None or cur.get('mode') != 'coded':
            m = TOP_NUM_RE.match(line) if not_indented else None
            if m:
                k = int(m.group(1))
                nested = last_body_line_ends_list_intro()
                nonblank_body_lines = sum(1 for bl in cur['body_lines'] if bl.strip()) if cur else 0
                # Once we are already inside a numbered top-level sequence
                # (last_top_num is not None), "k == 1" alone is an AMBIGUOUS
                # signal: it means either (a) a genuine new day/session restart
                # whose header this parser did not recognize as such (56 source
                # files across 50 years use wildly inconsistent, often
                # time-stamped day-header formats -- enumerating every variant
                # is impractical), or (b) a proposal's own nested clause list,
                # which overwhelmingly restarts at 1 with no colon, semicolon,
                # or lettered label anywhere before it -- sometimes a bare
                # title-style header line is immediately followed (after just
                # a blank line) by "1. ... / 2. ... / 3. ..." with literally no
                # textual intro to detect at all (confirmed in practice: 1995
                # proposal 28's officer list). The two are told apart by how
                # much the CURRENTLY OPEN article already contains: a genuine
                # prior resolution has accumulated real body text beyond its
                # own header line by the time the next day rolls around; a
                # proposal about to list its own nested clauses has not --
                # `cur` is still just its own header (+ the blank line after
                # it) when "1." shows up. Requiring that extra content before
                # trusting k == 1 fixes the false-restart case without losing
                # real day restarts. The one signal worth trusting UNCONDITIONALLY
                # mid-sequence is FORWARD PROGRESS: k == last_top_num + 1 always
                # wins (a resolution's own last sentence coincidentally ending in
                # ':' must not veto an otherwise-clean sequential match, or the
                # counter never advances and every following item silently merges
                # into one article for the rest of the file); a larger forward
                # jump (a skipped number in the source) is accepted too, but only
                # when not nested, since it is a weaker signal.
                is_new = (cur is None) or (last_top_num is None) or (k == last_top_num + 1) or \
                         (not nested and k > last_top_num) or \
                         (not nested and k == 1 and nonblank_body_lines >= 2)
                if is_new:
                    close_current()
                    heading_to_use = current_heading if (i - current_heading_line) <= 2 else None
                    cur = new_article(year, filename, current_section, None, heading_to_use, mode='legacy')
                    if current_date:
                        cur['meta']['date_passed'] = current_date
                    cur['body_lines'].append(raw)
                    last_top_num = k
                    i += 1
                    continue
            if looks_like_heading(line):
                current_heading = clean(line)
                current_heading_line = i

        if cur is not None:
            cur['body_lines'].append(raw)
        i += 1
    close_current()
    return articles
