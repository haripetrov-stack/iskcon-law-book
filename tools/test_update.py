"""Tests for tools/update.py, no network. Run: python -m unittest tools/test_update.py"""
import argparse
import json
import shutil
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import update  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
FIXTURE_INDEX = REPO / 'tests' / 'fixtures' / 'index-2026-12-12.html'
GBC = 'https://gbc.iskcon.org'


def row(rid, url, pdf=True, **extra):
    r = {'id': rid, 'year': int(rid[:4]), 'kind': 'agm', 'url': url, 'sha256': 'x' if pdf else None,
         'pdf_file': f'sources/pdf/{Path(url).name}' if pdf else None, 'text_file': None, 'status': 'included'}
    r.update(extra)
    return r


class AddressRules(unittest.TestCase):
    def test_only_https_on_the_gbc_host_is_allowed(self):
        ok = [GBC + '/wp-content/uploads/2027/05/GBC-Res-27.pdf']
        bad = ['file:///etc/passwd.pdf', 'file:///D:/x/GBC-Res-27.pdf', 'http://gbc.iskcon.org/a.pdf',
               'https://evil.example/a.pdf', 'https://gbc.iskcon.org.evil.example/a.pdf',
               'https://gbc.iskcon.org@evil.example/a.pdf', 'https://gbc.iskcon.org:8443/a.pdf', 'ftp://gbc.iskcon.org/a.pdf']
        self.assertTrue(all(update.allowed(u) for u in ok))
        self.assertFalse(any(update.allowed(u) for u in bad))

    def test_fetch_refuses_before_any_request(self):
        for url in ('file:///etc/passwd', 'https://evil.example/a.pdf'):
            with self.assertRaises(update.Failure):
                update.fetch(url, [None])

    def test_index_links_are_made_absolute_and_deduplicated(self):
        html = '<a href="/x/a.pdf">1</a><a href="/x/a.pdf">2</a><a href="https://other.example/b.pdf">3</a><a href="/c.html">4</a>'
        self.assertEqual(update.index_pdfs(html, update.INDEX_URL), [GBC + '/x/a.pdf', 'https://other.example/b.pdf'])


class IndexLinks(unittest.TestCase):
    def test_selection_keeps_the_release_block_and_release_looking_links_only(self):
        html = ('<a href="/about/">menu</a><a href="/gbc-resolutions/">all</a><a href="/2010/#top">x</a><a href="mailto:a@b.c">m</a>'
                '<div class="gbc-res"><a href="/anything-new/">n</a><a href="#x">h</a></div>')
        self.assertEqual(update.index_links(html, update.INDEX_URL),
                         [GBC + '/gbc-resolutions/', GBC + '/2010/', GBC + '/anything-new/'])

    def test_live_page_selection_is_what_the_snapshot_holds(self):
        links = [u for u in update.index_links(FIXTURE_INDEX.read_text(encoding='utf-8'), update.INDEX_URL) if not update.is_pdf(u)]
        snapshot = json.loads((REPO / 'sources' / 'index-links.json').read_text(encoding='utf-8'))['links']
        self.assertEqual(links, snapshot)
        self.assertGreater(len(snapshot), 50)


class ClassifyLinks(unittest.TestCase):
    rows = [row('2026-agm', GBC + '/wp-content/uploads/2026/05/GBC-Res-26.pdf'), row('2019-agm', GBC + '/2019-agm/', pdf=False)]

    def test_known_links_are_skipped(self):
        links = [GBC + '/wp-content/uploads/2026/05/GBC-Res-26.pdf', GBC + '/2019-agm/', GBC + '/2010/']
        self.assertEqual(update.classify_links(links, self.rows, {GBC + '/2010/'}), ([], [], []))

    def test_the_snapshot_never_waves_a_pdf_through(self):
        url = GBC + '/wp-content/uploads/2027/05/GBC-Res-27.pdf'
        self.assertEqual(update.classify_links([url], self.rows, {url}), ([url], [], []))

    def test_new_pdf_on_the_gbc_host_is_taken_in(self):
        url = GBC + '/wp-content/uploads/2027/05/GBC-Res-27.pdf'
        self.assertEqual(update.classify_links([url], self.rows, set()), ([url], [], []))

    def test_pdf_on_another_host_or_scheme_is_refused_not_skipped(self):
        bad = ['https://cdn.example/GBC-Res-27.pdf', 'file:///x/GBC-Res-27.pdf', 'http://gbc.iskcon.org/GBC-Res-27.pdf']
        self.assertEqual(update.classify_links(bad, self.rows, set()), ([], bad, []))

    def test_new_page_is_reported(self):
        self.assertEqual(update.classify_links([GBC + '/2027-agm/'], self.rows, set()), ([], [], [GBC + '/2027-agm/']))

    def _discover(self, html, rows, snapshot):
        with tempfile.TemporaryDirectory() as tmp:
            index, snap = Path(tmp) / 'index.html', Path(tmp) / 'index-links.json'
            index.write_text(html, encoding='utf-8')
            snap.write_text(json.dumps({'links': snapshot}), encoding='utf-8')
            args = argparse.Namespace(index_file=str(index), skip_head=True, pdf_dir=None)
            with mock.patch.object(update, 'INDEX_LINKS', snap):
                return update.discover(args, rows, [], [None])

    def test_refused_pdf_fails_the_run(self):
        html = '<a href="/wp-content/uploads/2026/05/GBC-Res-26.pdf">k</a><a href="https://cdn.example/GBC-Res-27.pdf">n</a>'
        with self.assertRaisesRegex(update.Failure, 'not on https://gbc.iskcon.org.*cdn.example/GBC-Res-27.pdf'):
            self._discover(html, self.rows, [])

    def test_new_html_release_page_fails_the_run_and_names_the_link(self):
        html = '<a href="/wp-content/uploads/2026/05/GBC-Res-26.pdf">k</a><div class="gbc-res"><a href="/2027-agm/">n</a></div>'
        with self.assertRaisesRegex(update.Failure, r'new links.*/2027-agm/'):
            self._discover(html, self.rows, [])

    def test_the_same_page_passes_once_the_link_is_in_the_snapshot(self):
        html = '<a href="/wp-content/uploads/2026/05/GBC-Res-26.pdf">k</a><div class="gbc-res"><a href="/2027-agm/">n</a></div>'
        self.assertEqual(self._discover(html, self.rows, [GBC + '/2027-agm/']), [])


class WeakParse(unittest.TestCase):
    def test_thresholds(self):
        self.assertEqual(update.weakly_parsed(0, 40), 'fewer than 10 entries')
        self.assertIn('fewer than 10', update.weakly_parsed(9, 0))
        self.assertIn('80%', update.weakly_parsed(30, 40))
        self.assertEqual(update.weakly_parsed(32, 40), '')
        self.assertEqual(update.weakly_parsed(10, 0), '')

    def test_measured_releases_pass(self):  # entries and header lines measured on the committed 2021-2026 texts
        for entries, headers in ((47, 40), (44, 11), (21, 15), (16, 14), (38, 36), (33, 28)):
            self.assertEqual(update.weakly_parsed(entries, headers), '', (entries, headers))


class KindAndIds(unittest.TestCase):
    def test_file_name_decides(self):
        self.assertEqual(update.detect_kind('GBC-Midterm-27.pdf', ''), 'midterm')
        self.assertEqual(update.detect_kind('GBCRES2027.pdf', 'MINUTES OF THE ANNUAL GENERAL MEETING 2027'), 'agm')

    def test_heading_in_the_text_decides_but_entry_metadata_does_not(self):
        self.assertEqual(update.detect_kind('GBCRES27.pdf', '\n  MINUTES OF THE MID-TERM GENERAL MEETING 2027\n'), 'midterm')
        meta = '204.01 GBC meetings\n[Title] - x\n[Meeting] - GBC Midterm General Meeting\nResolved that the Midterm General Meeting'
        self.assertEqual(update.detect_kind('GBCRES27.pdf', meta), 'agm')

    def test_every_committed_included_text_keeps_its_registered_kind(self):
        for r in json.loads((REPO / 'sources' / 'releases.json').read_text(encoding='utf-8')):
            if r['status'] == 'included' and r['text_file'].endswith('.pdftext'):
                text = (REPO / r['text_file']).read_text(encoding='utf-8')
                self.assertEqual(update.detect_kind(Path(r['pdf_file']).name, text), r['kind'], r['id'])

    def test_second_release_for_a_year_gets_its_own_id(self):
        self.assertEqual(update.free_id('2027-agm', {'2026-agm'}), ('2027-agm', ''))
        self.assertEqual(update.free_id('2027-agm', {'2027-agm'}), ('2027-agm-2', '-2'))
        self.assertEqual(update.free_id('2027-agm', {'2027-agm', '2027-agm-2'}), ('2027-agm-3', '-3'))

    @unittest.skipUnless(shutil.which('pdftotext'), 'needs poppler-utils')
    def test_take_in_registers_a_corrected_second_pdf_of_the_same_year(self):
        pdf = (REPO / 'sources' / 'pdf' / 'GBC-Res-26.pdf').read_bytes() + b'\n%% a corrected copy\n'
        rows = json.loads((REPO / 'sources' / 'releases.json').read_text(encoding='utf-8'))
        with tempfile.TemporaryDirectory() as tmp:
            for sub in ('sources/pdf', 'sources/resolutions'):
                (Path(tmp) / sub).mkdir(parents=True)
            created = []
            with mock.patch.object(update, 'REPO', Path(tmp)):
                new = update.take_in(GBC + '/wp-content/uploads/2026/09/GBC-Res-26b.pdf', rows, pdf, created, {})
            self.assertEqual((new['id'], new['kind'], new['status']), ('2026-agm-2', 'agm', 'included'))
            self.assertEqual(new['text_file'], 'sources/resolutions/resolutions-2026-2.pdftext')
            self.assertEqual(len(created), 2)


class PublishedFiles(unittest.TestCase):
    head = {'content_length': 10, 'etag': '"a"', 'last_modified': 'Mon'}
    rows = [row('2026-agm', GBC + '/a.pdf', head=head)]

    def _run(self, effect):
        with mock.patch.object(update, 'fetch', side_effect=effect):
            update.check_published_files(self.rows, [None])

    def test_same_values_pass(self):
        self._run(lambda *a, **k: (b'', dict(self.head)))

    def test_changed_size_etag_or_date_fails_and_names_the_file(self):
        for key, value in (('content_length', 11), ('etag', '"b"'), ('last_modified', 'Tue')):
            with self.assertRaisesRegex(update.Failure, r'2026-agm.*' + key):
                self._run(lambda *a, **k: (b'', {**self.head, key: value}))

    def test_a_value_the_server_stopped_sending_is_not_a_change(self):
        self._run(lambda *a, **k: (b'', {**self.head, 'etag': None}))

    def test_404_and_410_fail_other_trouble_only_warns(self):
        for code in (404, 410):
            with self.assertRaisesRegex(update.Failure, f'vanished.*HTTP {code}'):
                self._run(urllib.error.HTTPError('u', code, 'x', {}, None))
        self._run(urllib.error.HTTPError('u', 503, 'x', {}, None))
        self._run(urllib.error.URLError('no network'))
        self._run(TimeoutError('slow'))


if __name__ == '__main__':
    unittest.main()
