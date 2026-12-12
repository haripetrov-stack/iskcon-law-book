# -*- coding: utf-8 -*-
"""
v5: build the crosswalk between the GBC's modern Section 100-900 / NNN.NN
coding scheme and the 2018 book's own chapter.section.subsection numbering,
then use it to PLACE every post-cutoff (2019 AGM-2026) resolution under the
matching book node -- or, where no confident placement exists, into a
clearly labelled fallback bucket. Never renumbers the book's own sections.

Three tiers of evidence, highest confidence first:

1. EXPLICIT CITATION (confidence: explicit). A resolution's own text quotes
   or amends a specific book-numbered section by number, e.g. "Whereas the
   ISKCON Law Book presently states: 100.2 Shrines and Memorials..." (found
   in resolutions-2026.md) or "Whereas ISKCON Law 7.3.2 now reads: ... RE-
   SOLVED: ISKCON Law 7.3.2 is amended..." (resolutions-2019.md, resolutions-
   2021.md, resolutions-2024.md -- the SAME book section, 7.3.2, amended
   three separate times under three different modern codes: 701.2, 701.02,
   702.02). Harvested by regex over the full v5 corpus body text, keeping
   only hits whose cited number is an ACTUAL node in book_2018.json (killing
   the one false positive found by inspection: a scripture citation
   "SB1.19.3" -- Srimad-Bhagavatam 1.19.3 -- whose trailing "19.3" happens to
   also be a real book section number by coincidence; excluded by requiring
   the match not be immediately preceded by "SB").
2. CHAPTER-LEVEL (confidence: high/medium, per GBC resolution 429.2). The
   GBC's own resolution 429.2, "Law Book -- Sections -- 2019"
   (resolutions-2019.md), states the modern Section 100-900 scheme was built
   "based on the chapters of the 1996 printed Law Book" -- the same book
   lineage as this 2018 edition (same Suhotra Swami preface, matching
   chapter titles/order). This gives a direct, GBC-authored chapter-level
   table, reused/adapted from the equivalent table already curated for the
   1997-skeleton v2/v3 build (work/common_1997.py MODERN_CROSS_REF) --
   verified applicable unchanged here because the two editions' relevant
   chapter numbers and titles match exactly (Ch2 Prabhupada, Ch3 GBC, Ch1
   ISKCON, Ch4 Ministries, Ch5 Spiritual Leadership, Ch6+7 Discipleship/
   Gurus, Ch11+18 Property/Fund Development).
3. TITLE MATCH WITHIN CANDIDATE CHAPTER (confidence: medium/low). Within the
   chapter(s) tier 2 identifies, match the resolution's own short topic
   label (its 'subcode_title', e.g. "GBC officers and members", "Shrines and
   Memorials") against every book section title in that chapter by word
   overlap. This is far more precise than the word-frequency-over-full-prose
   approach the 1997 skeleton needed (map_1997.py), because modern
   resolutions already carry a clean, short subject label to match against
   equally short book section titles, rather than having to fingerprint
   paragraphs of prose.

Anything not confidently placed by any tier goes into a clearly labelled
"New material since 2018 -- placement to be confirmed" bucket, grouped by
chapter if tier 2 alone was confident, or into a final "New subject areas
since 2018" part if not even the chapter is known (verified case: Section
800 Appointments has no single chapter home in EITHER edition, matching the
existing project's own documented reasoning for the 1997 skeleton).
"""
import json, os, re
from collections import defaultdict, Counter

from paths import BUILD as WORK_DIR

STOPWORDS = {
    'a', 'an', 'the', 'of', 'and', 'or', 'to', 'in', 'on', 'for', 'with',
    'by', 'is', 'are', 'be', 'as', 'at', 'from', 'that', 'this', 'other',
    'general', 'regulations', 'regulation', 'general.',
}
# Words that recur across MANY unrelated book-section titles in this specific
# domain (nearly every ministry sub-chapter title contains "Ministry", nearly
# every title in the book could contain "ISKCON"/"GBC"), so sharing ONLY
# these is not real evidence of a topic match. CONFIRMED by direct
# inspection: without this guard, "ISKCON Deity Worship Ministry" scored
# 0.67 against book section "4.4.7 ISKCON Youth Ministry" -- a wrong match,
# on the shared words "ISKCON"+"Ministry" alone, nothing about deity worship
# or youth in common. Not merged into STOPWORDS outright because some
# genuinely-correct matches (e.g. "GBC Members" -> book "3.5 GBC Members")
# are made ENTIRELY of these words -- see the meaningful-overlap logic below.
GENERIC_DOMAIN_WORDS = {'iskcon', 'ministry', 'ministries', 'gbc', 'body', 'committee',
                         'office', 'member', 'members', 'department', 'council'}
# Structural sub-heading words that recur under almost EVERY chapter/ministry
# in the book (e.g. a "Guidelines"/"Definition"/"Duties" node exists under
# most of chapter 4's ~20 ministries) -- CONFIRMED by inspection: three
# unrelated queries ("Ministry of Cow Protection and Agriculture: Guidelines",
# "ISKCON Deity Worship Ministry: Guidelines", "Vaisnava Memorial Standing
# Committee: Guidelines") all scored a perfect 1.0 against the SAME generic
# "4.3 Guidelines" node purely because that node's own title is the single
# word "Guidelines" (score = overlap / min(len(query),len(node)), and a
# 1-word node title trivially forces the denominator to 1). Treated the same
# way as GENERIC_DOMAIN_WORDS -- can still contribute to the score, but
# cannot be the ONLY reason a match is accepted when the query has other,
# more specific words available.
STRUCTURAL_SUBHEAD_WORDS = {'guidelines', 'guideline', 'definition', 'definitions', 'duties',
                             'duty', 'powers', 'power', 'principles', 'principle', 'procedure',
                             'procedures', 'standards', 'standard', 'functions', 'function',
                             'purpose', 'purposes', 'role', 'roles', 'scope'}
GENERIC_DOMAIN_WORDS = GENERIC_DOMAIN_WORDS | STRUCTURAL_SUBHEAD_WORDS

# ---- Tier 2: chapter-level table, adapted from common_1997.py's
# MODERN_CROSS_REF / CROSS_REF_BY_CHAPTER (verified to still apply: same
# chapter numbers/titles in this 2018 edition). ----
CHAPTER_FOR_SECTION = {
    100: [2],       # Srila Prabhupada
    200: [3],       # Governing Body Commission
    300: [1],       # International Society for Krishna Consciousness (umbrella)
    400: [4],       # ISKCON Ministries
    500: [3],       # Deputies/GDO/SDO/Zonal Supervisors -> "Categories of GBC Members" under Ch3
    600: [5],       # ISKCON Spiritual Leadership
    700: [6, 7],    # Discipleship in ISKCON + ISKCON Spiritual Masters (Diksa & Siksa-Gurus)
    800: [],        # Appointments -- cross-cutting, no single chapter (confirmed, same as 1997 table)
    900: [11, 18, 19, 24],  # Immovable Properties + Fund Development (+ Health/Welfare's financial-
                             # adjacent material, + Ch24's own "Annual Personal Financial Reporting")
}
SECTION_CONFIDENCE = {
    100: 'high', 200: 'high', 300: 'medium', 400: 'high', 500: 'medium',
    600: 'high', 700: 'high', 800: 'none', 900: 'medium',
}
CHAPTER_NOTE = {
    100: "Modern Section 100 (Srila Prabhupada) corresponds directly to Chapter 2.",
    200: "Modern Section 200 (Governing Body Commission) corresponds directly to Chapter 3 for GBC "
         "structure/procedure.",
    300: "Modern Section 300 (ISKCON) is the book's broad umbrella Chapter 1; most Section 300 "
         "resolutions on a specific subject fit better under that subject's own chapter instead.",
    400: "Modern Section 400 (ISKCON Ministries, Committees, and Offices) corresponds to Chapter 4 for "
         "the ministry system itself.",
    500: "Modern Section 500 (Deputies, GDOs, SDOs, Zonal Supervisors) corresponds to the “Categories "
         "of GBC Members” subsection of Chapter 3 (§3.5.5), not a whole chapter of its own.",
    600: "Modern Section 600 (ISKCON Spiritual Leadership) corresponds directly to Chapter 5.",
    700: "Modern Section 700 (Gurus and Disciples) corresponds to Chapter 6 (Discipleship in ISKCON) and "
         "Chapter 7 (ISKCON Spiritual Masters) together -- confirmed directly by three separate resolutions "
         "(2019 code 701.2, 2021 code 701.02, 2024 code 702.02) that each quote and amend the SAME book "
         "section, 7.3.2, by number.",
    800: "Modern Section 800 (Appointments) is cross-cutting in both schemes -- appointments happen across "
         "many chapters (GBC members in Ch3, gurus in Ch7, temple presidents in Ch10...); there is no "
         "single chapter for “appointments” in general.",
    900: "Modern Section 900 (Financial and Legal) corresponds mainly to Chapter 11 (Immovable Properties) "
         "and Chapter 18 (Fund Development); some modern financial/legal material has no single-chapter "
         "counterpart at all.",
}

CITE_RE = re.compile(r'\b(\d{1,2}(?:\.\d{1,2}){1,4})\b')
# Scripture verse citations (Srimad-Bhagavatam, Bhagavad-gita, Caitanya-
# caritamrta...) use the SAME dotted-number shape as book-law citations and
# must be scrubbed out FIRST. CONFIRMED real false positive: "[SB1.19.3]"
# (a Srimad-Bhagavatam 1.19.3 citation) was matched as book number "19.3",
# which happens to also be a genuine book section ("Child Protection") --
# wrongly attributing an unrelated resolution about cow protection to it. A
# simple "does the match's own immediate prefix say SB" check MISSED this,
# because the actual adjacent text is "B1." (the "1" and "." of "SB1." sit
# between the "SB" and the captured "19.3") -- fixed by blanking out the
# WHOLE scripture-citation token first, prefix and all, before the citation
# regex ever runs.
SCRIPTURE_CITE_RE = re.compile(
    r'\b(SB|Bg|BG|CC|C\.C\.|Cc|Iso|NoI|NOI)\.?\s*\d{1,3}\.\d{1,3}(\.\d{1,3})?\b')


def norm(s):
    s = (s or '').lower().strip()
    s = s.replace('‘', "'").replace('’', "'")
    s = re.sub(r'\s+', ' ', s)
    return s.strip(' .')


def norm_title_tokens(s):
    if not s:
        return set()
    s = s.lower()
    s = re.sub(r'[^a-z0-9\s]', ' ', s)
    return {w for w in s.split() if w not in STOPWORDS and len(w) > 2}


def harvest_explicit_citations(arts, book_numbers):
    """Tier 1: regex-scan every article's body for a book-style dotted
    number that is a REAL node in book_2018.json. Returns list of dicts."""
    hits = []
    for a in arts:
        text = SCRIPTURE_CITE_RE.sub(' ', a['body'])
        for m in CITE_RE.finditer(text):
            num = m.group(1).rstrip('.')
            norm_num = '.'.join(str(int(p)) for p in num.split('.'))
            target = norm_num if norm_num in book_numbers else (num if num in book_numbers else None)
            if target is None:
                continue
            hits.append({'article_id': a['id'], 'subcode': a['subcode'], 'year': a['year'],
                         'book_number': target, 'source_file': a['source_file'], 'method': 'direct-number'})
    return hits


# "Whereas the ISKCON Law Book presently states: <code> <Title>" -- the
# clearest possible crosswalk signal (this is literally the example the task
# itself names: resolutions-2026.md's 100.05 quotes "100.2 Shrines and
# Memorials", the MODERN scheme's own number for that topic, immediately
# followed by the same title the book uses at 2.3.2). The quoted NUMBER here
# is in the MODERN scheme, not the book's own, so it can never be looked up
# directly in book_numbers (as harvest_explicit_citations() does) -- instead
# the quoted TITLE is matched against book node titles directly (near-exact,
# since this is a literal quotation of the book, not a paraphrase).
LAWBOOK_QUOTE_RE = re.compile(
    r'ISKCON Law\s*(?:Book)?\s*(?:presently\s+)?states?\s*:?\s*\n*\s*'
    r'(\d{1,3}(?:\.\d{1,3}){0,4})\s+([A-Z][A-Za-z ,\'’()&-]{2,60}?)\s*\n',
    re.IGNORECASE)


def harvest_lawbook_quotes(arts, book_nodes):
    by_title_exact = {}
    for n in book_nodes:
        if n.get('title'):
            by_title_exact.setdefault(norm(n['title']), []).append(n)
    hits = []
    for a in arts:
        for m in LAWBOOK_QUOTE_RE.finditer(a['body'] + '\n'):
            quoted_num, quoted_title = m.group(1), m.group(2).strip()
            candidates = by_title_exact.get(norm(quoted_title))
            if not candidates:
                continue
            for node in candidates:
                hits.append({'article_id': a['id'], 'subcode': a['subcode'], 'year': a['year'],
                             'book_number': node['number'], 'source_file': a['source_file'],
                             'method': 'lawbook-quote', 'quoted_modern_number': quoted_num,
                             'quoted_title': quoted_title})
    return hits


def build_book_index(book):
    by_number = {n['number']: n for n in book['nodes'] if n['number']}
    # chapter membership: walk parent_id chain to find the owning top-level chapter number (int)
    by_id = {n['id']: n for n in book['nodes']}

    def chapter_of(node):
        cur = node
        seen = set()
        while cur and cur.get('parent_id') and cur['id'] not in seen:
            seen.add(cur['id'])
            parent = by_id.get(cur['parent_id'])
            if parent is None:
                break
            cur = parent
        # cur is now a top-level node (chapter or backmatter_part)
        if cur and cur['kind'] == 'chapter':
            try:
                return int(cur['number'])
            except (TypeError, ValueError):
                return None
        return None

    node_chapter = {}
    for n in book['nodes']:
        node_chapter[n['id']] = chapter_of(n)
    return by_number, by_id, node_chapter


def title_match_within_chapters(subcode_title, chapters, book_nodes, node_chapter):
    """Tier 3. Returns (best_node_id, score) or (None, 0)."""
    if not subcode_title or not chapters:
        return None, 0
    q_tokens = norm_title_tokens(subcode_title)
    if not q_tokens:
        return None, 0
    best_id, best_score = None, 0.0
    for n in book_nodes:
        if node_chapter.get(n['id']) not in chapters:
            continue
        if not n.get('title'):
            continue
        t_tokens = norm_title_tokens(n['title'])
        if not t_tokens:
            continue
        overlap = q_tokens & t_tokens
        if not overlap:
            continue
        # require the overlap to include at least one DISTINCTIVE (non-
        # generic-domain) word, UNLESS the query itself is made entirely of
        # generic words (e.g. "GBC Members"), in which case there is nothing
        # more distinctive it COULD have matched on.
        meaningful = overlap - GENERIC_DOMAIN_WORDS
        query_has_distinctive_words = bool(q_tokens - GENERIC_DOMAIN_WORDS)
        if query_has_distinctive_words and not meaningful:
            continue
        score = len(overlap) / min(len(q_tokens), len(t_tokens))
        if score > best_score:
            best_score = score
            best_id = n['id']
    return best_id, best_score


def main():
    book = json.load(open(os.path.join(WORK_DIR, 'book_2018.json'), encoding='utf-8'))
    arts = json.load(open(os.path.join(WORK_DIR, 'v5_articles_final.json'), encoding='utf-8'))
    by_number, by_id, node_chapter = build_book_index(book)
    book_numbers = set(by_number.keys())

    explicit_hits = harvest_explicit_citations(arts, book_numbers)
    quote_hits = harvest_lawbook_quotes(arts, book['nodes'])
    print(f"explicit direct-number citation hits: {len(explicit_hits)}")
    print(f"explicit 'ISKCON Law Book states: <modern-code> <title>' quote hits: {len(quote_hits)}")
    for h in quote_hits:
        print(f"    {h['subcode']} ({h['year']}) quotes modern {h['quoted_modern_number']} "
              f"{h['quoted_title']!r} == book {h['book_number']}")
    # quote hits are the single strongest evidence tier available (a literal
    # quotation of the book's own title, not a paraphrase) -- placed first so
    # they take priority as "explicit_by_article"'s primary target.
    explicit_hits = quote_hits + explicit_hits
    # article_id -> best explicit target (first hit; if multiple distinct
    # numbers cited, keep all, but the FIRST is used as primary placement --
    # article bodies typically name the section they amend before any
    # secondary cross-reference)
    explicit_by_article = defaultdict(list)
    for h in explicit_hits:
        explicit_by_article[h['article_id']].append(h['book_number'])

    placements = []  # one row per article: how/where it was placed
    for a in arts:
        aid = a['id']
        sec = a.get('section_num')
        chapters = CHAPTER_FOR_SECTION.get(sec, [])
        entry = {'article_id': aid, 'subcode': a.get('subcode'), 'year': a['year'],
                 'section_num': sec, 'subcode_title': a.get('subcode_title')}

        if aid in explicit_by_article:
            target_num = explicit_by_article[aid][0]
            node = by_number.get(target_num)
            if node is not None:
                entry['placement'] = 'node'
                entry['node_id'] = node['id']
                entry['confidence'] = 'explicit'
                entry['evidence'] = f"resolution text explicitly cites/amends book section {target_num}"
                placements.append(entry)
                continue

        if chapters:
            node_id, score = title_match_within_chapters(a.get('subcode_title'), chapters,
                                                           book['nodes'], node_chapter)
            # Threshold calibrated by direct inspection: scores in [0.3,0.6)
            # were checked by hand and are systematically WRONG (e.g. "Ministry
            # of Cow Protection and Agriculture" matching "Ministry of
            # Emergencies" purely on the shared word "Ministry"; "ISKCON
            # Members" matching "Principles: The Seven Purposes of ISKCON" on
            # "ISKCON") -- misleading if shown as a specific-section match, so
            # they are downgraded to the honest chapter_general bucket rather
            # than kept as a low-confidence node placement.
            if node_id and score >= 0.6:
                entry['placement'] = 'node'
                entry['node_id'] = node_id
                entry['confidence'] = 'high' if score >= 0.85 else 'medium'
                entry['evidence'] = f"title match (score {score:.2f}) within chapter(s) {chapters}"
                placements.append(entry)
                continue
            else:
                entry['placement'] = 'chapter_general'
                entry['chapter'] = chapters[0]
                entry['confidence'] = 'chapter-only'
                entry['evidence'] = f"no specific section title match; placed under chapter {chapters[0]} generally"
                placements.append(entry)
                continue

        entry['placement'] = 'new_subject_area'
        entry['confidence'] = 'none'
        entry['evidence'] = 'no chapter identified for this modern Section (cross-cutting or genuinely new)'
        placements.append(entry)

    by_placement = Counter(p['placement'] for p in placements)
    by_confidence = Counter(p['confidence'] for p in placements)
    print("placements by type:", dict(by_placement))
    print("placements by confidence:", dict(by_confidence))

    out = {
        'chapter_for_section': CHAPTER_FOR_SECTION,
        'section_confidence': SECTION_CONFIDENCE,
        'chapter_note': CHAPTER_NOTE,
        'explicit_hits': explicit_hits,
        'placements': placements,
    }
    with open(os.path.join(WORK_DIR, 'crosswalk.json'), 'w', encoding='utf-8', newline='\n') as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f"wrote {os.path.join(WORK_DIR, 'crosswalk.json')}")


if __name__ == '__main__':
    main()
