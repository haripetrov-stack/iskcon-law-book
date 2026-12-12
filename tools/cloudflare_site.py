"""Assembles the Cloudflare Pages copy (lawbook.bhaktiyoga.info) in one folder.

There the book itself is the front page: index.html is book.html, and the landing page moves to
about.html. The GitHub Pages copy keeps the original layout.
Usage: python tools/cloudflare_site.py OUT_DIR
"""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ABOUT_LINK = '<a href="index.html">About this draft</a>'


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=False)
    book = (ROOT / 'book.html').read_text(encoding='utf-8')
    if book.count(ABOUT_LINK) != 1:
        sys.exit(f'FAIL book.html must hold the link {ABOUT_LINK!r} exactly once, it holds it {book.count(ABOUT_LINK)} times')
    front = book.replace(ABOUT_LINK, '<a href="about.html">About this draft</a>')
    (out / 'index.html').write_text(front, encoding='utf-8', newline='')
    (out / 'book.html').write_text(front, encoding='utf-8', newline='')
    shutil.copyfile(ROOT / 'index.html', out / 'about.html')
    for pdf in ('iskcon-law-draft.pdf', 'iskcon-law-draft-2018-2026.pdf'):
        shutil.copyfile(ROOT / pdf, out / pdf)
    print(f'site for Cloudflare in {out}: index.html and book.html = the book, about.html = the landing page')


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(Path(sys.argv[1]))
