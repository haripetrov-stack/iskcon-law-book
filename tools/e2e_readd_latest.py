"""End-to-end proof that a new release is taken in correctly (no network, about 3-4 minutes: it builds the PDF).

Copies the repo to a temporary folder, removes the latest included release (registry row, PDF, text), then runs
tools/update.py there against a saved copy of the GBC page (tests/fixtures/) with the PDF served from a folder, as if
it had just appeared. The run must exit 0, give the same entry count, the same registry row and text, and a
book.html and index.html that are byte-identical to the committed ones (the build time is pinned to the recorded one).
Usage: python tools/e2e_readd_latest.py
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
FIXTURE = REPO / 'tests' / 'fixtures' / 'index-2026-12-12.html'
# index.html states the size and page count of the PDF. The committed PDF was built with WeasyPrint 69 (422 pages),
# CI builds it with the pinned 70 (420 pages), so those two values are masked; everything else must be identical.
PDF_FACTS = re.compile(rb'(<span data-gen="(?:pages|pdf-size)">)[^<]*')
KEYS = ('id', 'year', 'kind', 'url', 'sha256', 'pdf_file', 'text_file', 'status')


def main():
    rows = json.loads((REPO / 'sources' / 'releases.json').read_text(encoding='utf-8'))
    state = json.loads((REPO / 'sources' / 'build-state.json').read_text(encoding='utf-8'))
    latest = max((r for r in rows if r['status'] == 'included' and r['pdf_file']), key=lambda r: (r['year'], r['kind'] == 'agm'))
    problems = []
    with tempfile.TemporaryDirectory() as tmp:
        work, pdfs = Path(tmp) / 'repo', Path(tmp) / 'pdfs'
        shutil.copytree(REPO, work, ignore=shutil.ignore_patterns('.git', 'build', '__pycache__', '_site'))
        pdfs.mkdir()
        shutil.copy2(work / latest['pdf_file'], pdfs / Path(latest['pdf_file']).name)
        (work / latest['pdf_file']).unlink()
        (work / latest['text_file']).unlink()
        (work / 'sources' / 'releases.json').write_text(
            json.dumps([r for r in rows if r['id'] != latest['id']], indent=2, ensure_ascii=False) + '\n', encoding='utf-8', newline='\n')
        (work / 'sources' / 'build-state.json').write_text(json.dumps({**state, 'entries': state['entries'] - 1}, indent=2) + '\n',
                                                          encoding='utf-8', newline='\n')
        page = FIXTURE.read_text(encoding='utf-8')
        if latest['url'] not in page:  # the fixture is older than the latest release: add a link to its PDF
            page = page.replace('<a ', f'<a href="{latest["url"]}">new</a><a ', 1)
        index = Path(tmp) / 'index.html'
        index.write_text(page, encoding='utf-8')
        env = {**os.environ, 'LAWBOOK_GENERATED_AT': state['generated_at'], 'PYTHONUTF8': '1'}
        done = subprocess.run([sys.executable, str(work / 'tools' / 'update.py'), '--index-file', str(index), '--pdf-dir', str(pdfs),
                               '--skip-head'], cwd=work, env=env, capture_output=True, text=True, encoding='utf-8')
        print(done.stdout[-1500:], done.stderr[-500:])
        if done.returncode != 0:
            problems.append(f'exit code {done.returncode}, expected 0')
        else:
            new_state = json.loads((work / 'sources' / 'build-state.json').read_text(encoding='utf-8'))
            if new_state['entries'] != state['entries']:
                problems.append(f'entry count {new_state["entries"]}, expected {state["entries"]}')
            new_row = next((r for r in json.loads((work / 'sources' / 'releases.json').read_text(encoding='utf-8')) if r['id'] == latest['id']), None)
            if new_row is None or [new_row.get(k) for k in KEYS] != [latest.get(k) for k in KEYS]:
                problems.append(f'registry row differs: {new_row}')
            if (work / latest['text_file']).read_bytes() != (REPO / latest['text_file']).read_bytes():
                problems.append('extracted text differs from the committed text')
            if (work / 'book.html').read_bytes() != (REPO / 'book.html').read_bytes():
                problems.append('book.html differs from the committed file')
            if PDF_FACTS.sub(rb'\1', (work / 'index.html').read_bytes()) != PDF_FACTS.sub(rb'\1', (REPO / 'index.html').read_bytes()):
                problems.append('index.html differs from the committed file beyond the PDF size and page count')
    for p in problems:
        print('FAIL e2e:', p)
    if not problems:
        print(f'PASS e2e: {latest["id"]} re-added from {Path(latest["pdf_file"]).name}: exit 0, {state["entries"]} entries, row, text, book.html and index.html identical (PDF facts masked)')
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
