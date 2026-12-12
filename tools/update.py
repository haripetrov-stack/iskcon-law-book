"""The one entry point that keeps the Law Book site up to date.

  python tools/update.py                     look at the GBC resolutions page, take in any new PDF, rebuild, check, replace the site files
  python tools/update.py --rebuild-only      rebuild from the committed sources only (no network)
  python tools/update.py --index-file F.html read the resolutions page from a local file (for tests)
  python tools/update.py --record-index-links   rewrite sources/index-links.json from the page (after a human has looked at what is new)
  python tools/update.py --record-head          store the HTTP size/ETag/date of every registered PDF in the registry

Exit codes: 0 something changed and every check passed, 10 nothing new (nothing written),
11 only registry facts changed (a known PDF linked at a new address with the same bytes, or new HTTP values for
unchanged bytes; the registry is written, the site is not rebuilt), 1 a check failed or the run broke (the site files,
the registry and the sources stay as they were).
A new release that cannot be taken in by itself (a PDF on another host, a new page, a PDF whose bytes changed, a known
file name linked at a new address with other bytes, a second edition for a year, a release that vanished, a server that
refuses the checks) is exit 1 too: a missed release must open an issue, never pass quietly.

Everything is built in build/ first. The site files in the repo root, the registry and the new source files
change only after every check has passed.
"""
import argparse
import datetime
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
INDEX_LINKS = REPO / 'sources' / 'index-links.json'
INDEX_URL = 'https://gbc.iskcon.org/gbc-resolutions/'
USER_AGENT = 'iskcon-lawbook-updater (+https://lawbook.bhaktiyoga.info)'
CRAWL_DELAY = 10  # seconds between requests to gbc.iskcon.org, from its robots.txt
MAX_PDF_BYTES = 60_000_000
# A new release must yield at least MIN_ENTRIES entries and at least MIN_RATIO of the coded header lines in its text.
# A coded header is every form the 2021-2026 texts use: NNN.NN: / NNN.NN / NNN.N (no colon), NNN:NN: / NNN:NN, bare NNN:
# Measured entries / header lines (specs/001-avtomatichno-obnovyavane): 2021 47/48, 2022 44/44, 2023 21/21,
# 2024 16/16, 2025 38/38, 2026 33/34; ratio 0.97 to 1.00. The old counter saw only NNN.NN: and gave 2022 11 headers.
MIN_ENTRIES = 10
MIN_RATIO = 0.8
HEADER_RE = re.compile(r'^\s*\d{3}(?:[.:]\d{1,2}:?|:)\s', re.M)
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


# Links on the page that can carry a release: everything in the resolutions block (class gbc-res), and anywhere on
# the page any PDF or any address that looks like a release page (/2010/, /2017-mid-term-meeting/, ...resolutions...).
RELEASE_PATH = re.compile(r'resolution|(^|/)\d{4}(-\d+)?/?$|-agm|mid-?term|\.pdf$', re.I)
SKIP_SCHEMES = ('mailto', 'tel', 'javascript', 'data')


def is_pdf(url):
    return urllib.parse.urlparse(url).path.lower().endswith('.pdf')


def release_blocks(html):
    """(start, end) of every element that carries class="gbc-res": from its opening tag to its own closing tag.
    A block that never closes runs to the end of the page, so nothing hides behind a broken page."""
    spans = []
    for m in re.finditer(r'class\s*=\s*["\']gbc-res["\']', html):
        start = html.rfind('<', 0, m.start())
        tag = re.match(r'<([a-zA-Z][a-zA-Z0-9]*)', html[start:]) if start >= 0 else None
        if not tag:
            spans.append((m.start(), len(html)))
            continue
        name, depth, end = tag.group(1).lower(), 0, len(html)
        for t in re.finditer(r'<(/?)' + name + r'\b[^>]*?(/?)>', html[start:], re.I):
            if t.group(2):
                continue
            depth += -1 if t.group(1) else 1
            if depth == 0:
                end = start + t.end()
                break
        spans.append((start, end))
    return spans


def index_links(html, base):
    """Every resolution-related link on the page, absolute, without fragment, in page order, without repeats.
    Inside a gbc-res block every link counts; outside it only a PDF or a release-looking address does."""
    blocks = release_blocks(html)
    seen, out = set(), []
    for m in re.finditer(r'href\s*=\s*["\']([^"\']+)["\']', html, re.I):
        raw = m.group(1).replace('&#038;', '&').strip()
        url = urllib.parse.urldefrag(urllib.parse.urljoin(base, raw))[0]
        parts = urllib.parse.urlparse(url)
        if not raw or raw.startswith('#') or (parts.scheme in SKIP_SCHEMES and not is_pdf(url)):
            continue
        if (any(a <= m.start() < b for a, b in blocks) or RELEASE_PATH.search(parts.path)) and url not in seen:
            seen.add(url)
            out.append(url)
    return out


def index_pdfs(html, base):
    return [u for u in index_links(html, base) if is_pdf(u)]


def load_snapshot():
    if not INDEX_LINKS.exists():
        raise Failure('sources/index-links.json is missing; record it with: python tools/update.py --record-index-links')
    return set(json.loads(INDEX_LINKS.read_text(encoding='utf-8'))['links'])


def known_urls(rows):
    """Every address a registered release was ever seen at: its url and the addresses in also_at."""
    return {u for r in rows for u in [r['url'], *r.get('also_at', [])]}


def known_pdfs(rows):
    """File name (lower case) -> the registered PDF row that has it, by its address or its stored file."""
    out = {}
    for r in rows:
        if r.get('pdf_file'):
            for name in (pdf_name(r['url']), Path(r['pdf_file']).name.lower()):
                out.setdefault(name, r)
    return out


def classify_links(links, rows, snapshot):
    """Splits the links nobody has seen before: (PDFs to take in, PDFs on another host or scheme, other pages,
    registered file names linked at a new address). A PDF is known only through the registry (the snapshot holds
    pages), so a PDF can never be waved through by it."""
    urls, names = known_urls(rows), known_pdfs(rows)
    new_pdfs, refused, new_pages, moved = [], [], [], []
    for url in links:
        if is_pdf(url):
            if url in urls:
                continue
            if not allowed(url):
                refused.append(url)
            else:
                (moved if pdf_name(url) in names else new_pdfs).append(url)
        elif url not in urls and url not in snapshot:
            new_pages.append(url)
    return new_pdfs, refused, new_pages, moved


def release_year(name, url):
    """Year from the file name (2021GBCRES, GBC-Res-26, GBCRES24-1)."""
    stem = Path(name).stem
    m = re.search(r'(?<!\d)(20\d{2})(?!\d)', stem) or re.search(r'(?<!\d)(\d{2})(?!\d)', stem)
    if not m:
        raise Failure(f'release year: no year in the file name {name!r} ({url}); register this release by hand')
    year = int(m.group(1))
    return year if year >= 2000 else 2000 + year


SKIP_LINE = re.compile(r'^\s*(\[|\d{3}([.:]\d{1,2})?[\s:.]|whereas|resolved)', re.I)


def detect_kind(name, text):
    """A midterm when the file name says so, or a short heading line in the first 3000 characters does.
    Entry metadata ([Meeting] ... Midterm) and coded headers do not count: the 2023 full-year text has them."""
    if re.search(r'mid-?\s?term', Path(name).stem, re.I):
        return 'midterm'
    for line in text[:3000].splitlines():
        if len(line.strip()) <= 120 and not SKIP_LINE.match(line) and re.search(r'mid-?\s?term', line, re.I):
            return 'midterm'
    return 'agm'


def free_id(base, taken):
    """base, or base-2, base-3 ... when a release with that id is already registered (a second release for the year)."""
    n, out = 1, base
    while out in taken:
        n += 1
        out = f'{base}-{n}'
    return out, ('' if n == 1 else f'-{n}')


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


def head_values(headers):
    length = headers.get('Content-Length')
    return {'content_length': int(length) if length and length.isdigit() else None,
            'etag': headers.get('ETag'), 'last_modified': headers.get('Last-Modified')}


def fetch(url, last_request, method='GET'):
    """One request with the project's User-Agent, only to gbc.iskcon.org. Waits out the crawl delay between requests.
    Returns (body, head values); a HEAD has no body."""
    if not allowed(url):
        raise Failure(f'download: {url[:100]!r} is not an https://{ALLOWED_HOST} address; refused')
    if last_request[0] is not None:
        wait = CRAWL_DELAY - (time.monotonic() - last_request[0])
        if wait > 0:
            log(f'  crawl delay: waiting {wait:.0f} s')
            time.sleep(wait)
    req = urllib.request.Request(url, method=method, headers={'User-Agent': USER_AGENT})
    try:
        with urllib.request.build_opener(SameHostRedirects).open(req, timeout=60) as resp:
            if not allowed(resp.geturl()):
                raise Failure(f'download: ended up at {resp.geturl()[:100]!r}; refused')
            data = resp.read(MAX_PDF_BYTES + 1) if method == 'GET' else b''
            head = head_values(resp.headers)
    finally:
        last_request[0] = time.monotonic()
    return data, head


def head_changes(stored, seen):
    """What differs between the stored HTTP values and a new response; a value missing on either side is not compared."""
    return [f'{k} {stored[k]} -> {seen[k]}' for k in ('content_length', 'etag', 'last_modified')
            if stored.get(k) is not None and seen.get(k) is not None and stored[k] != seen[k]]


def same_bytes_or_changed(r, last_request, seen_head):
    """The HTTP values of a registered PDF differ from the stored ones. A new ETag or date can come from a server move,
    so the file itself decides: download it and compare sha256. Returns '' when the bytes are the same (the row then
    keeps the new values), or what changed. None when the file could not be fetched, so nothing was compared."""
    try:
        data, got = fetch(r['url'], last_request)
    except (urllib.error.URLError, OSError) as err:
        log(f'  warning: GET {r["id"]}: {err}, not compared')
        return None
    sha = hashlib.sha256(data).hexdigest()
    if sha == r.get('sha256'):
        r['head'] = got
        return ''
    return f'sha256 {str(r.get("sha256"))[:12]} -> {sha[:12]}, {len(data):,} bytes'


def check_published_files(rows, last_request, record=False):
    """A HEAD for every registered PDF. When its size, ETag or date differ from the stored ones the file is downloaded
    and compared by sha256: the same bytes only refresh the stored values, other bytes fail the run (a corrected
    release needs a human; ids are sequential and hand fixes depend on them). A 404/410 for an included release fails,
    for an excluded one it is a warning. If more than half of the HEADs give no comparison at all (network, 403, 405,
    429, 5xx) the run fails too: a server that refuses the checks must not switch them off quietly.
    With record=True the values are stored in the rows instead."""
    changed, gone, silent = [], [], []
    todo = [r for r in rows if r.get('pdf_file')]
    for r in todo:
        included = r['status'] == 'included'
        try:
            _, seen = fetch(r['url'], last_request, method='HEAD')
        except urllib.error.HTTPError as err:
            if err.code in (404, 410):
                if included:
                    gone.append(f'{r["id"]} ({r["url"]}): HTTP {err.code}')
                else:
                    log(f'  warning: excluded release {r["id"]} is gone from {r["url"]}: HTTP {err.code}')
            else:
                log(f'  warning: HEAD {r["id"]}: HTTP {err.code}, not compared')
                silent.append(r['id'])
            continue
        except (urllib.error.URLError, OSError) as err:
            log(f'  warning: HEAD {r["id"]}: {err}, not compared')
            silent.append(r['id'])
            continue
        if record:
            r['head'] = seen
        elif r.get('head'):
            diff = head_changes(r['head'], seen)
            if diff and included:
                what = same_bytes_or_changed(r, last_request, seen)
                if what is None:
                    silent.append(r['id'])
                elif what:
                    changed.append(f'{r["id"]} ({r["url"]}): {what} ({", ".join(diff)})')
                else:
                    log(f'  {r["id"]}: HTTP values changed ({", ".join(diff)}), same bytes (sha256 equal); new values stored')
            elif diff:
                log(f'  excluded release {r["id"]}: HTTP values changed, not compared')
        else:
            log(f'  warning: {r["id"]} has no stored HEAD values (python tools/update.py --record-head)')
    log(f'published files: {len(todo)} HEAD requests, {len(changed)} changed, {len(gone)} gone, {len(silent)} without comparison')
    problems = []
    if not record and silent and 2 * len(silent) > len(todo):
        problems.append(f'GBC server refuses checks: {len(silent)} of {len(todo)} HEAD requests gave no comparison ({", ".join(silent)}); '
                        'the corrected-release check is blind until this is understood')
    if gone:
        problems.append('a registered release vanished from its address: ' + '; '.join(gone))
    if changed:
        problems.append('a registered PDF changed at the same address (a corrected release?): ' + '; '.join(changed)
                        + '. Check the new file by hand; after re-registering it run: python tools/update.py --record-head')
    if problems:
        raise Failure(' | '.join(problems))


def settle_moved(moved, rows, get_pdf):
    """A registered file name now linked at a new address. Same bytes: the new address becomes the row's url (the old
    one stays in also_at so it is not 'moved' again). Other bytes: the run fails naming both addresses."""
    names = known_pdfs(rows)
    for url in moved:
        r = names[pdf_name(url)]
        log(f'known file name at a new address: {r["id"]} {r["url"]} -> {url}')
        data, head = get_pdf(url)
        sha = hashlib.sha256(data).hexdigest()
        if sha != r['sha256']:
            raise Failure(f'{r["id"]} was registered from {r["url"]} and its file name is now linked at {url} '
                          f'with other content (sha256 {r["sha256"][:12]} -> {sha[:12]}); a corrected release needs a human')
        r['also_at'] = [*r.get('also_at', []), r['url']]
        r['url'], r['head'] = url, head
        log(f'  same bytes: the new address is recorded on {r["id"]}')


# ---------- taking in a new release ----------

def take_in(url, rows, data, created, head):
    """Registers one new PDF: sources/pdf, sources/resolutions and a registry row. Returns the new row."""
    name = Path(urllib.parse.unquote(urllib.parse.urlparse(url).path)).name
    if len(data) > MAX_PDF_BYTES:
        raise Failure(f'download {name}: larger than {MAX_PDF_BYTES:,} bytes')
    if not data.startswith(b'%PDF'):
        raise Failure(f'download {name}: not a PDF (starts with {data[:12]!r})')
    sha = hashlib.sha256(data).hexdigest()
    year = release_year(name, url)
    taken = {r['id'] for r in rows}
    pdf_path = REPO / f'sources/pdf/{name}'
    twin = next((r for r in rows if r.get('sha256') == sha), None)
    row = {'url': url, 'sha256': sha, 'pdf_file': f'sources/pdf/{name}', 'head': head, 'year': year}

    def as_copy(of, kind, why):
        row.update(id=free_id(f'{year}-{kind}-copy-of-{of["id"]}', taken)[0], kind=kind, status='excluded', text_file=None,
                   reason=f'{why} {of["id"]}; registered so it is not downloaded again')
        log(f'  {name}: {why} {of["id"]}, registered as excluded')

    if twin:
        as_copy(twin, detect_kind(name, ''), 'byte-identical (same sha256) to')
    else:
        if shutil.which('pdftotext') is None:
            raise Failure('pdftotext not found (install poppler-utils)')
        if pdf_path.exists():
            raise Failure(f'release {name}: {pdf_path.name} already exists but is not in the registry')
        pdf_path.write_bytes(data)
        created.append(pdf_path)
        done = subprocess.run(['pdftotext', '-layout', '-enc', 'UTF-8', str(pdf_path), '-'], capture_output=True)
        if done.returncode != 0:
            raise Failure(f'pdftotext {name}: exit {done.returncode}: {done.stderr.decode("utf-8", "replace").strip()[:300]}')
        text = done.stdout.decode('utf-8')
        if str(year) not in text:
            raise Failure(f'release {name}: the year {year}, taken from the file name, does not appear in the text')
        if not HEADER_RE.search(text):
            raise Failure(f'release {name}: no coded resolution header (NNN.NN, NNN:NN, NNN) found in the text; is the PDF a scan or a new layout?')
        kind = detect_kind(name, text)
        same_text = next((r for r in rows if r['status'] == 'included' and r.get('text_file') and (REPO / r['text_file']).exists()
                          and (REPO / r['text_file']).read_bytes() == done.stdout), None)
        earlier = next((r for r in rows if r['status'] == 'included' and (r['year'], r['kind']) == (year, kind)), None)
        if same_text:
            as_copy(same_text, kind, 'the same extracted text as')
        elif earlier:
            raise Failure(f'second edition for {year} {kind}: {name} ({url}) while {earlier["id"]} ({earlier["url"]}) is already included; '
                          'a human must decide which supersedes')
        else:
            row.update(id=f'{year}-{kind}', kind=kind, status='included',
                       text_file=f'sources/resolutions/resolutions-{year}' + ('-midterm' if kind == 'midterm' else '') + '.pdftext')
            if row['id'] in taken:
                raise Failure(f'release {name}: id {row["id"]} is already in the registry')
            text_path = REPO / row['text_file']
            if text_path.exists():
                raise Failure(f'release {name}: {text_path.name} already exists but is not in the registry')
            text_path.write_bytes(done.stdout)
            created.append(text_path)
            log(f'  {name}: {len(text):,} characters of text, registered as {row["id"]}')
    if not pdf_path.exists():
        pdf_path.write_bytes(data)
        created.append(pdf_path)
    rows.append({k: row[k] for k in ('id', 'year', 'kind', 'url', 'sha256', 'pdf_file', 'text_file', 'status', 'head', 'reason') if k in row})
    return rows[-1]


def read_index(args, last_request):
    if args.index_file:
        return Path(args.index_file).read_text(encoding='utf-8')
    log(f'fetching {INDEX_URL}')
    return fetch(INDEX_URL, last_request)[0].decode('utf-8', 'replace')


def discover(args, rows, created, last_request):
    """Returns the rows that were added (empty when nothing is new). Anything new that cannot be taken in raises."""
    links = index_links(read_index(args, last_request), INDEX_URL)
    if not any(is_pdf(u) for u in links):
        raise Failure('index page: no PDF links found; the page layout may have changed')
    new_pdfs, refused, new_pages, moved = classify_links(links, rows, load_snapshot())
    log(f'index page: {len(links)} release links, {len(new_pdfs)} new PDF, {len(moved)} known PDF at a new address, '
        f'{len(refused)} refused PDF, {len(new_pages)} new pages')
    if refused or new_pages:
        parts = []
        if refused:
            parts.append(f'PDF links not on https://{ALLOWED_HOST} (not downloaded): {refused[:10]}')
        if new_pages:
            parts.append(f'new links not in the registry or sources/index-links.json: {new_pages[:20]}')
        if new_pdfs:
            parts.append(f'new PDF links also seen: {new_pdfs[:10]}')
        raise Failure('index page: a new release appeared that the updater cannot take in by itself. ' + '; '.join(parts)
                      + '. Register it by hand, or accept the link with: python tools/update.py --record-index-links')
    def get_pdf(url):
        if args.pdf_dir:
            data = (Path(args.pdf_dir) / Path(urllib.parse.urlparse(url).path).name).read_bytes()
            return data, {'content_length': len(data), 'etag': None, 'last_modified': None}
        return fetch(url, last_request)

    settle_moved(moved, rows, get_pdf)
    if not args.skip_head:
        check_published_files(rows, last_request)
    added = []
    for url in new_pdfs:
        log(f'new release: {url}')
        data, head = get_pdf(url)
        added.append(take_in(url, rows, data, created, head))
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
    cmd = [sys.executable, str(REPO / 'tools' / 'stamp_index.py'), '--root', str(STAGE), '--years', str(years[0]), str(years[-1]),
           '--date', os.environ['LAWBOOK_GENERATED_AT'][:10]]  # main() sets it once, so the chain and the stamp agree
    if not skip_pdf:
        cmd += ['--pdf-meta', str(BUILD / 'pdf-meta.json')]
    run(cmd, 'tools/stamp_index.py')
    return arts


def weakly_parsed(entries, header_lines):
    """Why a new release's parse is too thin to publish, or '' when it is fine."""
    if entries < MIN_ENTRIES:
        return f'fewer than {MIN_ENTRIES} entries'
    if entries < MIN_RATIO * header_lines:
        return f'fewer than {MIN_RATIO:.0%} of the {header_lines} coded header lines became entries'
    return ''


def entry_counts(arts, new_rows):
    """For every new included release: (id, entries, coded header lines in its text)."""
    out = []
    for r in new_rows:
        if r['status'] != 'included':
            continue
        fname = Path(r['text_file']).stem + '.md'
        text = (REPO / r['text_file']).read_text(encoding='utf-8')
        out.append((r['id'], sum(1 for a in arts if a['source_file'] == fname), len(HEADER_RE.findall(text))))
    return out


def shared_codes(arts, new_files):
    """The (year, code) pairs that a new release's entries share with an entry of another release file."""
    files = {}
    for a in arts:
        if a.get('subcode'):
            files.setdefault((a['year'], a['subcode']), set()).add(a['source_file'])
    return sorted(f'{y} {c} in {", ".join(sorted(fs))}' for (y, c), fs in files.items() if len(fs) > 1 and fs & new_files)


def run_checks(arts, new_rows, skip_pdf):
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
    included = [r for r in new_rows if r['status'] == 'included']
    if included:
        report('entry count grows with a new release', len(arts) > previous, f'{len(arts)} entries now, {previous} recorded')
    else:
        report('entry count does not drop', len(arts) >= previous, f'{len(arts)} entries now, {previous} recorded')

    for rid, n, headers in entry_counts(arts, new_rows):
        weak = weakly_parsed(n, headers)
        report(f'new release {rid} is parsed well enough', not weak,
               f'{n} entries, {headers} coded header lines, ratio {n / headers if headers else 0:.2f}' + (f'; {weak}' if weak else ''))

    new_files = {Path(r['text_file']).stem + '.md' for r in included}
    fresh = [a for a in arts if a['source_file'] in new_files]
    bad = [a['id'] for a in fresh if not (CODE_RE.match(a.get('subcode') or '') and a.get('section_num') and a.get('section_title'))]
    report('every new entry has a code (NNN, NNN.N or NNN.NN) and a section', not bad,
           f'{len(fresh)} entries checked' + (f', without code or section: {bad[:10]}' if bad else ''))

    shared = shared_codes(arts, new_files)
    report('no new entry shares its (year, code) with another release', not shared,
           f'shared: {shared[:5]}; two releases of one year with the same code: a human decides' if shared else '')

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
    state = json.loads(STATE.read_text(encoding='utf-8')) if STATE.exists() else {}
    state.update(entries=len(arts), first_year=years[0], last_year=years[-1], generated_at=os.environ['LAWBOOK_GENERATED_AT'])
    STATE.write_text(json.dumps(state, indent=2) + '\n', encoding='utf-8', newline='\n')


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--rebuild-only', action='store_true', help='rebuild from the committed sources, no network')
    ap.add_argument('--index-file', help='read the resolutions page from this local file instead of the web')
    ap.add_argument('--pdf-dir', help='take new PDFs from this folder (by file name) instead of the web (tests)')
    ap.add_argument('--skip-head', action='store_true', help='do not send a HEAD to every registered PDF (tests)')
    ap.add_argument('--skip-pdf', action='store_true', help='do not rebuild the PDF (only with --rebuild-only; for machines without WeasyPrint)')
    ap.add_argument('--record-index-links', action='store_true', help='write sources/index-links.json from the page and stop')
    ap.add_argument('--record-head', action='store_true', help='store the HTTP size/ETag/date of every registered PDF in the registry and stop')
    args = ap.parse_args()
    if args.skip_pdf and not args.rebuild_only:
        log('FAIL options: --skip-pdf is allowed only with --rebuild-only, a new release must rebuild the PDF')
        return 1

    # One build time for the whole run: the chain, the stamp and sources/build-state.json all use it.
    os.environ['LAWBOOK_GENERATED_AT'] = os.environ.get('LAWBOOK_GENERATED_AT') or \
        datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
    registry_before = REGISTRY.read_bytes()
    rows = load_registry()
    created, added, last_request = [], [], [None]
    try:
        if args.record_index_links:
            links = [u for u in index_links(read_index(args, last_request), INDEX_URL) if not is_pdf(u)]
            INDEX_LINKS.write_text(json.dumps({'source': INDEX_URL, 'links': links}, indent=2) + '\n', encoding='utf-8', newline='\n')
            log(f'sources/index-links.json: {len(links)} links recorded')
            return 0
        if args.record_head:
            check_published_files(rows, last_request, record=True)
            save_registry(rows)
            return 0
        if not args.rebuild_only:
            added = discover(args, rows, created, last_request)
            if not added:
                if rows != json.loads(registry_before.decode('utf-8')):
                    save_registry(rows)
                    log('registry facts updated (addresses or HTTP values of known PDFs, same bytes); the site is unchanged')
                    return 11
                log('nothing new')
                return 10
            save_registry(rows)
        if not args.skip_pdf and not weasyprint_available():
            raise Failure('environment: WeasyPrint is not installed (pip install -r requirements.txt); '
                          'with --rebuild-only, --skip-pdf rebuilds without the PDF')
        build_chain(args.skip_pdf)
        arts = stage_site(args.skip_pdf)
        failed = run_checks(arts, added, args.skip_pdf)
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
