# -*- coding: utf-8 -*-
"""
v4: amendment/supersession detection + linking, restricted to the 239
2019-2026 articles (task: "Where later resolutions amend earlier ones
(2019-2026 only), note it as before"). Because the input set here IS already
just the 2019-2026 corpus, all candidate targets found are automatically
within that same window -- no extra filtering needed. A reference to a
pre-2019 resolution (e.g. "abeyance ... stated in resolution 310 of 2015")
uses the OLD plain-number scheme, does not match RES_CODE_RE's NNN.NN
pattern, and is correctly left as unresolved prose rather than a fabricated
link to a document outside this book's scope.
Same matching logic as link_amendments.py (unchanged), scoped input/output.
"""
import json, re, os
from collections import defaultdict

from paths import BUILD as WORK_DIR

AMEND_SIGNAL_RE = re.compile(
    r'\b(amend(?:ed|s|ment)?|supersed(?:e|es|ed|ing)|rescind(?:ed|s)?|repeal(?:ed|s)?|'
    r'hereby replaces?|revok(?:e|ed|es)|is (?:hereby )?deleted|shall be deleted|'
    r'no longer in effect|hereby revised|replaces? (?:the )?resolution|'
    r'amended and restated|shall be amended|in place of the previous)\b',
    re.IGNORECASE)

LAW_CITE_RE = re.compile(r'ISKCON Law(?:\s*Book)?\s*[:\-]?\s*(\d{1,3}(?:\.\d{1,3}){1,4})', re.IGNORECASE)
RES_CODE_RE = re.compile(r'\b(\d{3}\.\d{2})\b')
RES_QUOTE_TITLE_RE = re.compile(r'[“"]([^”"]{6,120})[”"]')

def norm_title(t):
    if not t:
        return ''
    t = t.lower()
    t = re.sub(r'—\s*\d{4}\s*$', '', t)
    t = re.sub(r'[^a-z0-9\s]', ' ', t)
    t = re.sub(r'\s+', ' ', t).strip()
    return t

def main():
    arts = json.load(open(os.path.join(WORK_DIR, 'v5_articles_classified.json'), encoding='utf-8'))
    for a in arts:
        a['amendment_signal'] = False
        a['amendment_refs_raw'] = []
        a['amendment_targets'] = []
        a['amendment_unresolved'] = False
        a['amended_by'] = []
        a['same_code_siblings'] = []

    by_id = {a['id']: a for a in arts}
    by_code_year = defaultdict(list)
    by_title_norm = defaultdict(list)
    for a in arts:
        if a.get('subcode'):
            by_code_year[a['subcode']].append((a['year'], a['id']))
        t = norm_title(a['meta'].get('title'))
        if t:
            by_title_norm[t].append((a['year'], a['id']))

    n_signal = n_linked = n_unresolved = 0
    for a in arts:
        m = AMEND_SIGNAL_RE.search(a['body'])
        if not m:
            continue
        a['amendment_signal'] = True
        n_signal += 1
        refs_found = []
        targets = set()

        for cite in LAW_CITE_RE.findall(a['body']):
            refs_found.append(f"ISKCON Law {cite}")
        for code in set(RES_CODE_RE.findall(a['body'])):
            if code == a.get('subcode'):
                continue
            refs_found.append(f"Resolution {code}")
            candidates = [(y, i) for (y, i) in by_code_year.get(code, []) if y < a['year']]
            if candidates:
                candidates.sort()
                targets.add(candidates[-1][1])
        for qm in RES_QUOTE_TITLE_RE.findall(a['body']):
            nt = norm_title(qm)
            if len(nt) < 6:
                continue
            cands = [(y, i) for (y, i) in by_title_norm.get(nt, []) if i != a['id'] and y <= a['year']]
            if cands:
                refs_found.append(f'quoted title match: "{qm.strip()}"')
                cands.sort()
                targets.add(cands[-1][1])

        a['amendment_refs_raw'] = sorted(set(refs_found))
        targets.discard(a['id'])
        a['amendment_targets'] = sorted(targets)

        if a['amendment_targets']:
            n_linked += 1
            for tid in a['amendment_targets']:
                by_id[tid]['amended_by'].append(a['id'])
        else:
            a['amendment_unresolved'] = True
            n_unresolved += 1

    for code, lst in by_code_year.items():
        if len(lst) < 2:
            continue
        ids = [i for (_, i) in sorted(lst)]
        for i in ids:
            by_id[i]['same_code_siblings'] = [x for x in ids if x != i]

    with open(os.path.join(WORK_DIR, 'v5_articles_final.json'), 'w', encoding='utf-8', newline='\n') as f:
        json.dump(arts, f, ensure_ascii=False, indent=1)

    print(f"Articles with amendment/supersession language: {n_signal}")
    print(f"  -> linked to a specific earlier (2019-2026) article: {n_linked}")
    print(f"  -> unresolved (signal present, no confident in-scope link): {n_unresolved}")
    print(f"Total articles: {len(arts)}")

if __name__ == '__main__':
    main()
