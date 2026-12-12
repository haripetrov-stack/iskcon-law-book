"""The one entry point that keeps the Law Book site up to date.

  python tools/update.py                     look at the GBC resolutions page, take in any new PDF, rebuild, check, replace the site files
  python tools/update.py --rebuild-only      rebuild from the committed sources only (no network)
  python tools/update.py --index-file F.html read the resolutions page from a local file (for tests)

Exit codes: 0 something changed and every check passed, 10 nothing new (nothing written),
1 a check failed or the run broke (the site files, the registry and the sources stay as they were).

Everything is built in build/ first. The site files in the repo root, the registry and the new source files
change only after every check has passed.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PIPELINE = REPO / 'pipeline'
BUILD = REPO / 'build'
STAGE = BUILD / 'site'
REGISTRY = REPO / 'sources' / 'releases.json'
STATE = REPO / 'sources' / 'build-state.json'
INDEX_URL = 'https://gbc.iskcon.org/gbc-resolutions/'
USER_AGENT = 'iskcon-lawbook-updater (+https://lawbook.bhaktiyoga.info)'
CRAWL_DELAY = 10  # seconds between requests to gbc.iskcon.org, from its robots.txt
MAX_PDF_BYTES = 60_000_000
# The forms in the 2019-2026 data: 221 entries NNN.NN, 40 NNN.N (2019), 8 bare NNN (e.g. 901 budget).
CODE_RE = re.compile(r'^\d{3}(\.\d{1,2})?$')

# Order matters: each step reads what the one before it wrote into build/.
CHAIN = ['extract', 'classify', 'link_amendments', 'parse_2018_book_v5', 'crosswalk', 'parse_2018_book_v6', 'build_html']
INTERMEDIATE = ['v5_articles_raw.json', 'v5_articles_classified.json', 'v5_articles_final.json', 'book_2018.json',
                'crosswalk.json', 'book_2018_v6.json', 'iskcon-law-original.html', 'print_book.html',
                'iskcon-law-draft.pdf', 'pdf-meta.json']


class Failure(Exception):
    """A check or a step failed; the message names it."""


def log(msg):
    print(msg, flush=True)


# ---------- the registry and discovery ----------

def load_registry():
    return json.loads(REGISTRY.read_text(encoding='utf-8'))


def save_registry(rows):
    REGISTRY.write_text(json.dumps(rows, indent=2, ensure_ascii=False) + '\n', encoding='utf-8', newline='\n')


def pdf_name(url):
    return Path(urllib.parse.unquote(urllib.parse.urlparse(url).path)).name.lower()


def index_pdfs(html, base):
    """Every PDF the page links to, as absolute URLs, in page order, without repeats."""
    seen, out = set(), []
    for href in re.findall(r'href\s*=\s*["\']([^"\']+)["\']', html, re.I):
        if urllib.parse.urlparse(href).path.lower().endswith('.pdf'):
            url = urllib.parse.urljoin(base, href.replace('&#038;', '&'))
            if url not in seen:
                seen.add(url)
                out.append(url)
    return out


def known_names(rows):
    names = set()
    for r in rows:
        names.add(pdf_name(r['url']))
        if r.get('pdf_file'):
            names.add(Path(r['pdf_file']).name.lower())
    return names


def year_and_kind(name, url):
    """Year from the file name (2021GBCRES, GBC-Res-26, GBCRES24-1); a midterm only if the name says so."""
    stem = Path(name).stem
    m = re.search(r'(?<!\d)(20\d{2})(?!\d)', stem) or re.search(r'(?<!\d)(\d{2})(?!\d)', stem)
    if not m:
        raise Failure(f'release year: no year in the file name {name!r} ({url}); register this release by hand')
    year = int(m.group(1))
    year = year if year >= 2000 else 2000 + year
    kind = 'midterm' if re.search(r'mid-?term', stem, re.I) else 'agm'
    return year, kind


ALLOWED_HOST = 'gbc.iskcon.org'


def allowed(url):
    """Only https://gbc.iskcon.org/... may be requested: the index page is outside input, its links are not trusted."""
    parts = urllib.parse.urlparse(url)
    try:
        port = parts.port
    except ValueError:
        return False
    return parts.scheme == 'https' and parts.hostname == ALLOWED_HOST and port in (None, 443) and not parts.username


class SameHostRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not allowed(urllib.parse.urljoin(req.full_url, newurl)):
            raise urllib.error.URLError(f'redirect to {newurl[:100]!r} refused: not https://{ALLOWED_HOST}')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, last_request):
    """One GET with the project's User-Agent, only to gbc.iskcon.org. Waits out the crawl delay between requests."""
    if not allowed(url):
        raise Failure(f'download: {url[:100]!r} is not an https://{ALLOWED_HOST} address; refused')
    if last_request[0] is not None:
        wait = CRAWL_DELAY - (time.monotonic() - last_request[0])
        if wait > 0:
            log(f'  crawl delay: waiting {wait:.0f} s')
            time.sleep(wait)
    req = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    with urllib.request.build_opener(SameHostRedirects).open(req, timeout=60) as resp:
        if not allowed(resp.geturl()):
            raise Failure(f'download: ended up at {resp.geturl()[:100]!r}; refused')
        data = resp.read(MAX_PDF_BYTES + 1)
    last_request[0] = time.monotonic()
    return data


# ---------- taking in a new release ----------

def take_in(url, rows, data, created):
    """Registers one new PDF: sources/pdf, sources/resolutions and a registry row. Returns the new row."""
    name = Path(urllib.parse.unquote(urllib.parse.urlparse(url).path)).name
    if len(data) > MAX_PDF_BYTES:
        raise Failure(f'download {name}: larger than {MAX_PDF_BYTES:,} bytes')
    if not data.startswith(b'%PDF'):
        raise Failure(f'download {name}: not a PDF (starts with {data[:12]!r})')
    sha = hashlib.sha256(data).hexdigest()
    year, kind = year_and_kind(name, url)
    twin = next((r for r in rows if r.get('sha256') == sha), None)
    row = {'id': f'{year}-{kind}', 'year': year, 'kind': kind, 'url': url, 'sha256': sha,
           'pdf_file': f'sources/pdf/{name}', 'text_file': f'sources/resolutions/resolutions-{year}'
           + ('-midterm' if kind == 'midterm' else '') + '.pdftext', 'status': 'included'}
    pdf_path = REPO / row['pdf_file']
    if twin:
        row.update(id=f'{year}-{kind}-copy-of-{twin["id"]}', status='excluded', text_file=None,
                   reason=f'byte-identical to {twin["id"]} (same sha256); registered so it is not downloaded again')
        log(f'  {name}: same bytes as {twin["id"]}, registered as excluded')
    else:
        clash = [r for r in rows if r['year'] == year and r['kind'] == kind and r['status'] == 'included']
        if clash:
            raise Failure(f'release {name}: {year} {kind} is already registered as {clash[0]["id"]} from {clash[0]["url"]}; '
                          'a replacement or correction needs a human decision')
        if shutil.which('pdftotext') is None:
            raise Failure('pdftotext not found (install poppler-utils)')
        text_path = REPO / row['text_file']
        if text_path.exists() or pdf_path.exists():
            raise Failure(f'release {name}: {text_path.name} or {pdf_path.name} already exists but is not in the registry')
        pdf_path.write_bytes(data)
        created.append(pdf_path)
        done = subprocess.run(['pdftotext', '-layout', str(pdf_path), str(text_path)], capture_output=True, text=True)
        created.append(text_path)
        if done.returncode != 0:
            raise Failure(f'pdftotext {name}: exit {done.returncode}: {done.stderr.strip()[:300]}')
        text = text_path.read_text(encoding='utf-8')
        if str(year) not in text:
            raise Failure(f'release {name}: the year {year}, taken from the file name, does not appear in the text')
        if not re.search(r'^\s*\d{3}\.\d{2}\b', text, re.M):
            raise Failure(f'release {name}: no coded resolution (NNN.NN) found in the text; is the PDF a scan or a new layout?')
        log(f'  {name}: {len(text):,} characters of text, registered as {row["id"]}')
    if not pdf_path.exists():
        pdf_path.write_bytes(data)
        created.append(pdf_path)
    rows.append(row)
    return row


def discover(args, rows, created):
    """Returns the rows that were added (empty when nothing is new)."""
    last_request = [None]
    if args.index_file:
        html = Path(args.index_file).read_text(encoding='utf-8')
        base = INDEX_URL
    else:
        log(f'fetching {INDEX_URL}')
        html = fetch(INDEX_URL, last_request).decode('utf-8', 'replace')
        base = INDEX_URL
    links = index_pdfs(html, base)
    if not links:
        raise Failure('index page: no PDF links found; the page layout may have changed')
    known = known_names(rows)
    new = []
    for url in links:
        if pdf_name(url) in known:
            continue
        if allowed(url):
            new.append(url)
        else:
            log(f'refused: {url[:100]!r} is not an https://{ALLOWED_HOST} address')
    log(f'index page: {len(links)} PDF links, {len(new)} not in the registry')
    added = []
    for url in new:
        log(f'new release: {url}')
        data = (Path(args.pdf_dir) / Path(urllib.parse.urlparse(url).path).name).read_bytes() if args.pdf_dir \
            else fetch(url, last_request)
        added.append(take_in(url, rows, data, created))
    return added


# ---------- the chain, the staged site and the checks ----------

def run(cmd, what, env=None):
    done = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, encoding='utf-8', errors='replace',
                          env={**os.environ, 'PYTHONUTF8': '1', **(env or {})})
    if done.returncode != 0:
        tail = (done.stdout + done.stderr).strip().splitlines()[-8:]
        raise Failure(f'{what}: exit {done.returncode}\n    ' + '\n    '.join(tail))
    return done.stdout


def weasyprint_available():
    return subprocess.run([sys.executable, '-c', 'import weasyprint'], capture_output=True).returncode == 0


def build_chain(skip_pdf):
    for name in INTERMEDIATE:
        (BUILD / name).unlink(missing_ok=True)
    BUILD.mkdir(exist_ok=True)
    for step in CHAIN:
        log(f'chain: {step}')
        run([sys.executable, str(PIPELINE / f'{step}.py')], f'chain step {step}')
    if skip_pdf:
        log('chain: build_print skipped (--skip-pdf); the site keeps its current PDF')
    else:
        log('chain: build_print (WeasyPrint, takes a few minutes)')
        run([sys.executable, str(PIPELINE / 'build_print.py')], 'chain step build_print')


def stage_site(skip_pdf):
    shutil.rmtree(STAGE, ignore_errors=True)
    STAGE.mkdir(parents=True)
    shutil.copy2(REPO / 'index.html', STAGE / 'index.html')
    shutil.copy2(REPO / '.nojekyll', STAGE / '.nojekyll')
    pdf_src = REPO / 'iskcon-law-draft.pdf' if skip_pdf else BUILD / 'iskcon-law-draft.pdf'
    shutil.copy2(pdf_src, STAGE / 'iskcon-law-draft.pdf')
    run([sys.executable, str(REPO / 'tools' / 'build_book.py'), '--out', str(STAGE / 'book.html')], 'tools/build_book.py')
    arts = json.loads((BUILD / 'v5_articles_final.json').read_text(encoding='utf-8'))
    years = sorted({a['year'] for a in arts})
    cmd = [sys.executable, str(REPO / 'tools' / 'stamp_index.py'), '--root', str(STAGE), '--years', str(years[0]), str(years[-1])]
    if os.environ.get('LAWBOOK_GENERATED_AT'):  # a pinned build date (tests) pins the stamp too
        cmd += ['--date', os.environ['LAWBOOK_GENERATED_AT'][:10]]
    if not skip_pdf:
        cmd += ['--pdf-meta', str(BUILD / 'pdf-meta.json')]
    run(cmd, 'tools/stamp_index.py')
    return arts


def run_checks(arts, new_files, skip_pdf):
    """Every check prints PASS or FAIL with its name. Returns the failed names."""
    failed = []

    def report(name, ok, detail=''):
        log(f'{"PASS" if ok else "FAIL"} {name}{": " + detail if detail else ""}')
        if not ok:
            failed.append(name)

    for name, cmd in (('tools/check.py', [sys.executable, str(REPO / 'tools' / 'check.py'), '--root', str(STAGE)]),
                      ('pipeline/verify.py', [sys.executable, str(PIPELINE / 'verify.py')])):
        done = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, encoding='utf-8', errors='replace',
                              env={**os.environ, 'PYTHONUTF8': '1'})
        lines = (done.stdout + done.stderr).strip().splitlines()
        report(name, done.returncode == 0, lines[-1] if lines else '')
        if done.returncode != 0:
            for line in [l for l in lines if l.startswith('FAIL') or 'FAIL' in l][:10]:
                log('    ' + line)

    previous = json.loads(STATE.read_text(encoding='utf-8'))['entries'] if STATE.exists() else 0
    report('entry count does not drop', len(arts) >= previous, f'{len(arts)} entries now, {previous} recorded')

    fresh = [a for a in arts if a['source_file'] in new_files]
    bad = [a['id'] for a in fresh if not (CODE_RE.match(a.get('subcode') or '') and a.get('section_num') and a.get('section_title'))]
    report('every new entry has a code (NNN, NNN.N or NNN.NN) and a section', not bad,
           f'{len(fresh)} entries checked' + (f', without code or section: {bad[:10]}' if bad else ''))

    bodies = {}
    for a in arts:
        bodies.setdefault(a['body'], []).append(a['id'])
    dup = [ids for body, ids in bodies.items() if len(ids) > 1 and any(a['source_file'] in new_files for a in arts if a['id'] in ids)]
    report('no new entry repeats an earlier body text', not dup, f'repeats: {dup[:5]}' if dup else '')

    if not skip_pdf:
        meta = json.loads((BUILD / 'pdf-meta.json').read_text(encoding='utf-8'))
        report('PDF built', meta['pages'] > 100 and meta['bytes'] > 1_000_000, f'{meta["pages"]} pages, {meta["bytes"]:,} bytes')
    return failed


def publish(arts, skip_pdf):
    for name in ('index.html', 'book.html') + (() if skip_pdf else ('iskcon-law-draft.pdf',)):
        shutil.copy2(STAGE / name, REPO / name)
    years = sorted({a['year'] for a in arts})
    STATE.write_text(json.dumps({'entries': len(arts), 'first_year': years[0], 'last_year': years[-1]}, indent=2) + '\n',
                     encoding='utf-8', newline='\n')


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--rebuild-only', action='store_true', help='rebuild from the committed sources, no network')
    ap.add_argument('--index-file', help='read the resolutions page from this local file instead of the web')
    ap.add_argument('--pdf-dir', help='take new PDFs from this folder (by file name) instead of the web (tests)')
    ap.add_argument('--skip-pdf', action='store_true', help='do not rebuild the PDF (only with --rebuild-only; for machines without WeasyPrint)')
    args = ap.parse_args()
    if args.skip_pdf and not args.rebuild_only:
        log('FAIL options: --skip-pdf is allowed only with --rebuild-only, a new release must rebuild the PDF')
        return 1

    registry_before = REGISTRY.read_bytes()
    rows = load_registry()
    created, added = [], []
    try:
        if not args.rebuild_only:
            added = discover(args, rows, created)
            if not added:
                log('nothing new')
                return 10
            save_registry(rows)
        if not args.skip_pdf and not weasyprint_available():
            raise Failure('environment: WeasyPrint is not installed (pip install -r requirements.txt); '
                          'with --rebuild-only, --skip-pdf rebuilds without the PDF')
        build_chain(args.skip_pdf)
        arts = stage_site(args.skip_pdf)
        new_files = {Path(r['text_file']).stem + '.md' for r in added if r['status'] == 'included'}
        failed = run_checks(arts, new_files, args.skip_pdf)
        if failed:
            raise Failure('checks failed: ' + '; '.join(failed))
        publish(arts, args.skip_pdf)
        log(f'done: {len(arts)} entries, {len(added)} new release(s) registered, site files replaced')
        return 0
    except (Failure, OSError, ValueError) as err:
        REGISTRY.write_bytes(registry_before)
        for path in created:
            path.unlink(missing_ok=True)
        log(f'FAIL {err}')
        log('the site files, the registry and the sources are as they were')
        return 1


if __name__ == '__main__':
    sys.exit(main())
