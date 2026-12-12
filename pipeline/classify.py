# -*- coding: utf-8 -*-
"""
v4: classify each v4 article into Section 100..900 + NNN.NN subcode.
Every v4 article is 'coded' mode with year in 2019-2026, i.e. exactly the
"source-explicit" ground-truth case classify.py already handles -- the
source's own code IS the classification. Reuses classify.py's section-title
canonicalization (incl. its verified SECTION_TITLE_FIX for headers that wrap
onto a second physical line in source) unchanged. No keyword-inference branch
is needed since v4 has zero legacy/uncoded articles (verified in extract_v4).
"""
import json, os
from collections import defaultdict, Counter

from paths import BUILD as WORK_DIR

SECTION_TITLE_FIX = {
    300: "International Society for Krishna Consciousness (ISKCON)",
    400: "ISKCON Ministries, Committees, and Offices",
    500: "Deputies, Global Duty Officers, Special Duty Officers and Zonal Supervisors",
    600: "ISKCON Spiritual Leadership",
    900: "Financial and Legal",
}

def main():
    arts = json.load(open(os.path.join(WORK_DIR, 'v5_articles_raw.json'), encoding='utf-8'))

    section_title_variants = defaultdict(Counter)
    for a in arts:
        assert a['mode'] == 'coded' and a['code_raw'], f"unexpected non-coded article in v4: {a['id']}"
        sec_num = (int(a['code_raw'].split('.')[0]) // 100) * 100
        if a['section_raw_title']:
            section_title_variants[sec_num][a['section_raw_title']] += 1

    section_canonical = {s: max(c.keys(), key=len) for s, c in section_title_variants.items()}
    for s, fixed in SECTION_TITLE_FIX.items():
        if s in section_canonical:
            section_canonical[s] = fixed

    for a in arts:
        code = a['code_raw']
        sec_num = (int(code.split('.')[0]) // 100) * 100
        a['section_num'] = sec_num
        a['section_title'] = section_canonical.get(sec_num, a.get('section_raw_title'))
        a['subcode'] = code
        a['subcode_title'] = a.get('code_title_raw')
        a['classification_method'] = 'source-explicit'
        a['classification_confidence'] = 'high'

    with open(os.path.join(WORK_DIR, 'v5_articles_classified.json'), 'w', encoding='utf-8', newline='\n') as f:
        json.dump(arts, f, ensure_ascii=False, indent=1)

    by_sec = Counter(a['section_num'] for a in arts)
    print("Known modern sections in v4:", sorted((s, section_canonical[s]) for s in section_canonical))
    print("By section:", dict(sorted(by_sec.items())))
    print("Total:", len(arts))

if __name__ == '__main__':
    main()
