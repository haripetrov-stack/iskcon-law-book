"""Writes the build-dependent facts into index.html: build date, first and last year, PDF size and page count.
Usage: python tools/stamp_index.py [--pdf-meta build/pdf-meta.json] [--years 2019 2026] [--date YYYY-MM-DD] [--root DIR]
The values live in <span data-gen="..."> elements, plus the years in the meta description."""
import argparse
import datetime
import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']
META_YEARS = re.compile(r'(extended with every published GBC resolution from )\d{4} to \d{4}')


def set_span(text, key, value):
    pattern = re.compile(r'(<span data-gen="%s">)[^<]*(</span>)' % re.escape(key))
    if not pattern.search(text):
        raise SystemExit(f'index.html has no <span data-gen="{key}">')
    return pattern.sub(lambda m: m.group(1) + str(value) + m.group(2), text)


def stamp(text, first_year, last_year, date, pdf_bytes=None, pdf_pages=None):
    years = f'{first_year} to {last_year}'
    text = set_span(text, 'years', years)
    text = set_span(text, 'date', f'{date.day} {MONTHS[date.month - 1]} {date.year}')
    if not META_YEARS.search(text):
        raise SystemExit('index.html meta description has no "extended with every published GBC resolution from YYYY to YYYY"')
    text = META_YEARS.sub(lambda m: m.group(1) + years, text)
    if pdf_bytes is not None:
        text = set_span(text, 'pdf-size', max(1, round(pdf_bytes / 1_000_000)))
        text = set_span(text, 'pages', pdf_pages)
    return text


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--root', type=Path, default=REPO)
    ap.add_argument('--pdf-meta', type=Path, help='JSON with bytes and pages; without it the PDF facts stay as they are')
    ap.add_argument('--years', type=int, nargs=2, required=True, metavar=('FIRST', 'LAST'))
    ap.add_argument('--date', type=datetime.date.fromisoformat, default=datetime.datetime.now(datetime.timezone.utc).date())
    args = ap.parse_args()
    page = args.root / 'index.html'
    meta = json.loads(args.pdf_meta.read_text(encoding='utf-8')) if args.pdf_meta else {}
    out = stamp(page.read_bytes().decode('utf-8'), *args.years, args.date, meta.get('bytes'), meta.get('pages'))
    page.write_text(out, encoding='utf-8', newline='')
    print(f'index.html stamped: {args.years[0]} to {args.years[1]}, {args.date}, pdf {meta or "unchanged"}')


if __name__ == '__main__':
    main()
