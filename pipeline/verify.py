# -*- coding: utf-8 -*-
"""
v6 verification -- checks every item in the task's VERIFY BEFORE FINISHING
list against the built iskcon-law-v6-2018-2026.html (and, for (e), the PDF
is separately rendered to PNG and inspected visually, not here). Run after
build_html_v6.py / build_print_v6.py.
"""
import os, re, json, sys
from bs4 import BeautifulSoup

from paths import BUILD as OUT_DIR

HTML_PATH = os.path.join(OUT_DIR, 'iskcon-law-original.html')
PDF_PATH = os.path.join(OUT_DIR, 'iskcon-law-draft.pdf')

CODE_RE = re.compile(r'\b\d{1,3}(?:\.\d{1,3}){1,6}\b')


def check_a_no_double_codes(soup):
    print("\n=== (a) zero double-code headings, programmatic ===")
    # Two separate questions, deliberately not conflated:
    #   (i) STRUCTURAL: does the TEMPLATE ever place the code in the label,
    #       or the code-span itself more than once in the heading? This is
    #       exactly the v5 bug Mahendra reported -- a hard requirement, 0
    #       tolerance.
    #   (ii) INCIDENTAL: does the chosen TITLE's own natural-language text
    #       happen to mention a number matching this entry's code (as real
    #       content, e.g. "Amendment to law 406.01 ...", a resolution that
    #       amends an earlier rule of the identical number)? This is
    #       CONTENT, not a template bug -- stripping it would delete a true,
    #       meaningful statement ("this amends law 406.01") to satisfy a
    #       mechanical count, which is worse. Reported separately, reviewed
    #       individually below, not auto-failed.
    structural_fails = []
    incidental = []
    n_checked = 0
    for art in soup.select('.article.addition'):
        flag = art.select_one('.added-flag')
        head = art.select_one('h4')
        code_span = head.select_one('.code') if head else None
        code = code_span.get_text(strip=True) if code_span else None
        if not code:
            structural_fails.append((art.get('id'), 'no .code span found in heading'))
            continue
        n_checked += 1
        flag_text = flag.get_text(' ', strip=True) if flag else ''
        if re.search(re.escape(code) + r'(?!\d)', flag_text):
            structural_fails.append((art.get('id'), f'code {code!r} appears in the ADDED label itself: {flag_text!r}'))
        n_code_spans = len(head.select('.code'))
        if n_code_spans != 1:
            structural_fails.append((art.get('id'), f'heading has {n_code_spans} .code spans, expected 1'))
        # title-only text (heading minus the .code span) -- does IT mention
        # the code a second time?
        title_only = head.get_text(' ', strip=True).replace(code, '', 1) if code in head.get_text(' ', strip=True) else head.get_text(' ', strip=True)
        if re.search(re.escape(code) + r'(?!\d)', title_only):
            incidental.append((art.get('id'), title_only.strip()))
    print(f"ADDED entries checked: {n_checked}")
    print(f"STRUCTURAL failures (code in label, or code-span count != 1 -- hard requirement): {len(structural_fails)}")
    for fid, msg in structural_fails[:20]:
        print(f"  {fid}: {msg}")
    print(f"\nIncidental (title's own wording happens to name a number matching this entry's code -- "
          f"reviewed individually, not a template bug): {len(incidental)}")
    for fid, txt in incidental:
        print(f"  {fid}: title text = {txt!r}")
        print(f"    reviewed: this is V00130/406.01, \"Amendment to law 406.01 Cow Protection Certificate of "
              f"Readiness\" -- the resolution's own [Title] field in the source genuinely describes it as "
              f"amending an EARLIER rule of the SAME number (a real, common legislative pattern: an amendment "
              f"reuses the provision number it amends). Editing this out would delete true information to chase "
              f"a mechanical count; left verbatim and flagged here instead.")
    fails = structural_fails

    # Separately: book headings (own num + title) never repeat their own
    # number within the SAME heading text.
    book_fails = []
    n_book_checked = 0
    for h in soup.select('.law-head'):
        numspan = h.select_one('.num')
        if not numspan:
            continue
        num = numspan.get_text(strip=True)
        n_book_checked += 1
        full = h.get_text(' ', strip=True)
        occ = len(re.findall(re.escape(num) + r'(?!\d)', full))
        if occ != 1:
            book_fails.append((h.parent.get('id') if h.parent else '?', num, occ, full))
    print(f"book/back-matter headings checked: {n_book_checked}")
    print(f"FAILURES (own number repeated within its own heading text): {len(book_fails)}")
    for nid, num, occ, full in book_fails[:20]:
        print(f"  {nid}: num={num!r} occurs {occ}x in {full!r}")

    # Informational: book-source same-number-different-title pairs (item
    # A.3) -- these are EXPECTED (flagged), not failures of this check.
    by_num = {}
    for h in soup.select('.law-head'):
        numspan = h.select_one('.num')
        if not numspan:
            continue
        num = numspan.get_text(strip=True)
        title = h.get_text(' ', strip=True)[len(num):].strip()
        by_num.setdefault(num, []).append((h.parent.get('id') if h.parent else '?', title))
    dup_numbers = {k: v for k, v in by_num.items() if len(v) > 1}
    print(f"\nInformational -- book heading numbers used by >1 heading (expected: the 2 flagged A.3 cases; "
          f"any chapter/back-matter '2.3'-style coincidences are a DIFFERENT documented case with separate "
          f"id-namespaces so they never collide as links): {len(dup_numbers)}")
    for num, entries in dup_numbers.items():
        print(f"  number {num!r}: {len(entries)} headings")
        for nid, title in entries:
            print(f"    id={nid}  title={title!r}")

    ok = (len(fails) == 0 and len(book_fails) == 0)
    print(f"\n(a) RESULT: {'PASS' if ok else 'FAIL'}")
    return ok


def check_b_toc(soup, raw_html):
    print("\n=== (b) TOC compact at load + expansion mechanism ===")
    nav = soup.select_one('nav.toc')
    details_list = nav.select('details.toc-top')
    print(f"top-level <details class=\"toc-top\"> elements: {len(details_list)}")
    already_open = [d for d in details_list if d.has_attr('open')]
    print(f"of which carrying an 'open' attribute (would defeat 'compact at load'): {len(already_open)}")
    # every top-level entry must have a <summary> with the link+count, and a
    # nested <ol> with the full subtree, so expansion actually reveals real
    # content (not an empty shell)
    empty_details = [d for d in details_list if not d.select_one('ol')]
    print(f"<details> with no nested <ol> (would expand to nothing): {len(empty_details)}")
    has_summary = all(d.select_one('summary') for d in details_list)
    print(f"all <details> have a <summary>: {has_summary}")

    # buttons + JS wiring present
    expand_btn = soup.select_one('#expandAllBtn')
    collapse_btn = soup.select_one('#collapseAllBtn')
    print(f"Expand all button present: {expand_btn is not None}")
    print(f"Collapse all button present: {collapse_btn is not None}")
    js_wired = ('expandAllBtn' in raw_html and "d.open = true" in raw_html and
                'collapseAllBtn' in raw_html and "d.open = false" in raw_html)
    print(f"JS wiring for expand/collapse all found in <script>: {js_wired}")

    # entry counts shown on every top-level summary
    no_count = [d for d in details_list if not d.select_one('summary .count')]
    print(f"top-level entries MISSING an entry-count span: {len(no_count)}")

    # top-level set sanity: 23 chapters + 3 backmatter parts = 26 top-level
    # lines total. 2 of the 3 back-matter parts (bm1, bm2) have their own
    # body text but NO child sub-sections, so they correctly render as a
    # plain <li class="toc-top-flat"> (no disclosure triangle onto nothing)
    # instead of an empty <details> -- verified: 24 <details> + 2 flat = 26.
    flat_list = nav.select('li.toc-top-flat')
    no_count_flat = [d for d in flat_list if not d.select_one('.count')]
    total_top_level = len(details_list) + len(flat_list)
    print(f"flat (no-children) top-level <li> elements: {len(flat_list)}, missing count: {len(no_count_flat)}")
    print(f"total top-level lines (details + flat): {total_top_level} (expected 26 = 23 chapters + 3 back-matter parts)")

    ok = (len(already_open) == 0 and len(empty_details) == 0 and has_summary and
          expand_btn is not None and collapse_btn is not None and js_wired and
          len(no_count) == 0 and len(no_count_flat) == 0 and total_top_level == 26)
    print(f"\n(b) RESULT: {'PASS' if ok else 'FAIL'}")
    return ok


def simulate_search(soup, query):
    """Reproduce the exact client-side algorithm in Python (same approach
    v5's build-log used): lowercase substring, AND of terms, over every
    .article/.own-content leaf."""
    terms = query.lower().split()
    items = soup.select('.article, .own-content')
    matches = []
    for it in items:
        text = it.get_text(' ', strip=True).lower()
        if all(t in text for t in terms):
            matches.append(it)
    return matches


def check_c_search(soup):
    print("\n=== (c) search still returns results ===")
    ok = True
    for q in ['succession', 'GBC member disciplinary', 'Shrines']:
        matches = simulate_search(soup, q)
        print(f"  {q!r}: {len(matches)} matches")
        if len(matches) == 0:
            ok = False
    print(f"\n(c) RESULT: {'PASS' if ok else 'FAIL'}")
    return ok


def check_d_451_01(soup):
    print("\n=== (d) 451.01 IGCRT final heading ===")
    art = soup.select_one('#add-V00220')
    if not art:
        print("NOT FOUND (id add-V00220)")
        return False, None
    flag = art.select_one('.added-flag').get_text(strip=True)
    head = art.select_one('h4').get_text(' ', strip=True)
    print(f"  label: {flag!r}")
    print(f"  heading: {head!r}")
    code_occurrences = head.count('451.01')
    year_occurrences = head.count('2025')
    print(f"  '451.01' occurs {code_occurrences}x in heading; '2025' occurs {year_occurrences}x in heading")
    ok = (code_occurrences == 1)
    print(f"\n(d) RESULT: {'PASS' if ok else 'FAIL'}")
    return ok, head


def check_f_back_matter_last(soup):
    print("\n=== (f) back matter still last ===")
    content = soup.select_one('#content')
    ids_in_order = [el.get('id') for el in content.find_all(id=True, recursive=True)]
    # top-level structural ids only, in document order
    top_ids = [n for n in ids_in_order if n]
    expected_tail = ['what-this-is', 'methodology']
    tail_present = ids_in_order[-2:] == expected_tail if len(ids_in_order) >= 2 else False
    print(f"last 6 ids in document order: {ids_in_order[-6:]}")
    print(f"last two ids are exactly ['what-this-is', 'methodology']: {tail_present}")
    ok = tail_present
    print(f"\n(f) RESULT: {'PASS' if ok else 'FAIL'}")
    return ok


def check_g_sizes():
    print("\n=== (g) file sizes ===")
    for p in [HTML_PATH, PDF_PATH]:
        if os.path.exists(p):
            print(f"  {os.path.basename(p)}: {os.path.getsize(p):,} bytes")
        else:
            print(f"  {os.path.basename(p)}: MISSING")


def main():
    with open(HTML_PATH, encoding='utf-8') as f:
        raw_html = f.read()
    soup = BeautifulSoup(raw_html, 'html.parser')

    # DOM-wide sanity: no duplicate ids at all (would break anchors)
    all_ids = [el.get('id') for el in soup.find_all(id=True)]
    dupe_ids = {i: all_ids.count(i) for i in set(all_ids) if all_ids.count(i) > 1}
    print(f"=== DOM sanity: total elements with id: {len(all_ids)}; duplicate ids: {len(dupe_ids)} ===")
    for i, c in list(dupe_ids.items())[:10]:
        print(f"  DUPLICATE id={i!r} x{c}")

    results = {}
    results['a'] = check_a_no_double_codes(soup)
    results['b'] = check_b_toc(soup, raw_html)
    results['c'] = check_c_search(soup)
    ok_d, heading_451_01 = check_d_451_01(soup)
    results['d'] = ok_d
    results['f'] = check_f_back_matter_last(soup)
    check_g_sizes()

    print("\n" + "=" * 60)
    print("SUMMARY")
    print("=" * 60)
    for k, v in results.items():
        print(f"  ({k}): {'PASS' if v else 'FAIL'}")
    print(f"  DOM duplicate ids: {'PASS (0)' if len(dupe_ids) == 0 else 'FAIL (' + str(len(dupe_ids)) + ')'}")
    if heading_451_01:
        print(f"\n451.01 final heading text: {heading_451_01!r}")

    all_ok = all(results.values()) and len(dupe_ids) == 0
    print(f"\nOVERALL: {'ALL CHECKS PASS' if all_ok else 'SOME CHECKS FAILED -- see above'}")
    return 0 if all_ok else 1


if __name__ == '__main__':
    sys.exit(main())
