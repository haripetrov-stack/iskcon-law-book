"""Tests for tools/update.py, no network. Run: python -m unittest tools/test_update.py"""
import argparse
import hashlib
import json
import re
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

    def test_the_release_block_ends_at_its_own_closing_element(self):
        html = ('<div class="gbc-res"><div class="row"><a href="/2027-agm/">n</a></div><a href="/in-block/">b</a></div>'
                '<footer><a href="/privacy-notice/">f</a><a href="/2010/">r</a></footer>')
        self.assertEqual(update.index_links(html, update.INDEX_URL), [GBC + '/2027-agm/', GBC + '/in-block/', GBC + '/2010/'])

    def test_a_link_after_the_block_is_ignored_but_a_new_one_inside_still_fails(self):
        base = '<a href="/wp-content/uploads/2026/05/GBC-Res-26.pdf">k</a>'
        outside = base + '<div class="gbc-res"><a href="/2010/">o</a></div><footer><a href="/about-us/">f</a></footer>'
        inside = base + '<div class="gbc-res"><a href="/2010/">o</a><a href="/2027-agm/">n</a></div><footer></footer>'
        self.assertEqual(ClassifyLinks()._discover(outside, ClassifyLinks.rows, [GBC + '/2010/']), [])
        with self.assertRaisesRegex(update.Failure, r'new links.*/2027-agm/'):
            ClassifyLinks()._discover(inside, ClassifyLinks.rows, [GBC + '/2010/'])

    def test_an_unclosed_block_runs_to_the_end_of_the_page(self):
        html = '<div class="gbc-res"><a href="/anything-new/">n</a>'
        self.assertEqual(update.index_links(html, update.INDEX_URL), [GBC + '/anything-new/'])


class ClassifyLinks(unittest.TestCase):
    rows = [row('2026-agm', GBC + '/wp-content/uploads/2026/05/GBC-Res-26.pdf'), row('2019-agm', GBC + '/2019-agm/', pdf=False)]

    def test_known_links_are_skipped(self):
        links = [GBC + '/wp-content/uploads/2026/05/GBC-Res-26.pdf', GBC + '/2019-agm/', GBC + '/2010/']
        self.assertEqual(update.classify_links(links, self.rows, {GBC + '/2010/'}), ([], [], [], []))

    def test_the_snapshot_never_waves_a_pdf_through(self):
        url = GBC + '/wp-content/uploads/2027/05/GBC-Res-27.pdf'
        self.assertEqual(update.classify_links([url], self.rows, {url}), ([url], [], [], []))

    def test_new_pdf_on_the_gbc_host_is_taken_in(self):
        url = GBC + '/wp-content/uploads/2027/05/GBC-Res-27.pdf'
        self.assertEqual(update.classify_links([url], self.rows, set()), ([url], [], [], []))

    def test_pdf_on_another_host_or_scheme_is_refused_not_skipped(self):
        bad = ['https://cdn.example/GBC-Res-27.pdf', 'file:///x/GBC-Res-27.pdf', 'http://gbc.iskcon.org/GBC-Res-27.pdf']
        self.assertEqual(update.classify_links(bad, self.rows, set()), ([], bad, [], []))

    def test_new_page_is_reported(self):
        self.assertEqual(update.classify_links([GBC + '/2027-agm/'], self.rows, set()), ([], [], [GBC + '/2027-agm/'], []))

    def test_known_file_name_at_a_new_address_is_moved_not_new_and_not_skipped(self):
        url = GBC + '/wp-content/uploads/2026/09/GBC-Res-26.pdf'
        self.assertEqual(update.classify_links([url], self.rows, set()), ([], [], [], [url]))

    def test_an_address_kept_in_also_at_is_known(self):
        rows = [row('2026-agm', GBC + '/new/GBC-Res-26.pdf', also_at=[GBC + '/old/GBC-Res-26.pdf'])]
        self.assertEqual(update.classify_links([GBC + '/old/GBC-Res-26.pdf', GBC + '/new/GBC-Res-26.pdf'], rows, set()), ([], [], [], []))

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


MEASURED = {  # entries the parser makes from each committed text: measured in WSL with the real chain (see the spec)
    'resolutions-2021.pdftext': 47, 'resolutions-2022.pdftext': 44, 'resolutions-2023.pdftext': 21,
    'resolutions-2024.pdftext': 16, 'resolutions-2025.pdftext': 38, 'resolutions-2026.pdftext': 33}


class WeakParse(unittest.TestCase):
    def test_thresholds(self):
        self.assertEqual(update.weakly_parsed(0, 40), 'fewer than 10 entries')
        self.assertIn('fewer than 10', update.weakly_parsed(9, 0))
        self.assertIn('80%', update.weakly_parsed(30, 40))
        self.assertEqual(update.weakly_parsed(32, 40), '')
        self.assertEqual(update.weakly_parsed(10, 0), '')

    def headers(self, name):
        return len(update.HEADER_RE.findall((REPO / 'sources' / 'resolutions' / name).read_text(encoding='utf-8')))

    def test_the_header_counter_sees_every_coded_form_in_every_committed_text(self):
        self.assertEqual({n: self.headers(n) for n in MEASURED},
                         {'resolutions-2021.pdftext': 48, 'resolutions-2022.pdftext': 44, 'resolutions-2023.pdftext': 21,
                          'resolutions-2024.pdftext': 16, 'resolutions-2025.pdftext': 38, 'resolutions-2026.pdftext': 34})

    def test_measured_releases_pass(self):
        for name, entries in MEASURED.items():
            self.assertEqual(update.weakly_parsed(entries, self.headers(name)), '', name)

    def test_seeded_defect_the_2022_text_with_most_entries_broken_is_rejected(self):
        # the old counter saw 11 headers in this text, so 10 entries out of 44 passed; now it has to fail
        self.assertIn('80%', update.weakly_parsed(10, self.headers('resolutions-2022.pdftext')))
        self.assertIn('80%', update.weakly_parsed(11, self.headers('resolutions-2022.pdftext')))
        self.assertEqual(len(re.findall(r'^\s*\d{3}(\.\d{1,2})?: ', (REPO / 'sources/resolutions/resolutions-2022.pdftext')
                                       .read_text(encoding='utf-8'), re.M)), 11)

    def test_every_year_fails_when_half_the_entries_are_lost(self):
        for name, entries in MEASURED.items():
            if entries // 2 >= update.MIN_ENTRIES:
                self.assertNotEqual(update.weakly_parsed(entries // 2, self.headers(name)), '', name)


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

    def _take_in(self, name, pdf, rows, extra_text=b''):
        with tempfile.TemporaryDirectory() as tmp:
            for sub in ('sources/pdf', 'sources/resolutions'):
                (Path(tmp) / sub).mkdir(parents=True)
            for r in rows:  # the committed texts the new release is compared with
                if r.get('text_file') and (REPO / r['text_file']).exists():
                    shutil.copy2(REPO / r['text_file'], Path(tmp) / r['text_file'])
            created = []
            # pdftotext is mocked with the committed 2026 text: the output differs between poppler and xpdf builds
            text = (REPO / 'sources' / 'resolutions' / 'resolutions-2026.pdftext').read_bytes() + extra_text
            done = mock.Mock(returncode=0, stdout=text, stderr=b'')
            with mock.patch.object(update, 'REPO', Path(tmp)), mock.patch.object(update.shutil, 'which', return_value='pdftotext'), \
                    mock.patch.object(update.subprocess, 'run', return_value=done):
                return update.take_in(GBC + '/wp-content/uploads/2026/09/' + name, rows, pdf, created, {}), created

    def test_a_second_included_edition_for_the_same_year_and_kind_fails(self):
        pdf = (REPO / 'sources' / 'pdf' / 'GBC-Res-26.pdf').read_bytes() + b'\n%% a corrected copy\n'
        rows = json.loads((REPO / 'sources' / 'releases.json').read_text(encoding='utf-8'))
        with self.assertRaisesRegex(update.Failure, r'second edition for 2026 agm.*2026-agm.*a human must decide which supersedes'):
            self._take_in('GBC-Res-26b.pdf', pdf, rows, extra_text=b'\n909.01: A corrected resolution\n')

    def test_a_second_pdf_with_the_same_text_is_registered_as_an_excluded_copy(self):
        pdf = (REPO / 'sources' / 'pdf' / 'GBC-Res-26.pdf').read_bytes() + b'\n%% trailing bytes after EOF\n'
        rows = json.loads((REPO / 'sources' / 'releases.json').read_text(encoding='utf-8'))
        new, created = self._take_in('GBC-Res-26b.pdf', pdf, rows)
        self.assertEqual((new['status'], new['text_file'], new['id']), ('excluded', None, '2026-agm-copy-of-2026-agm'))
        self.assertEqual(len(created), 1)

    def test_a_free_slot_for_the_year_and_kind_is_taken(self):
        pdf = (REPO / 'sources' / 'pdf' / 'GBC-Res-26.pdf').read_bytes() + b'\n%% x\n'
        rows = [r for r in json.loads((REPO / 'sources' / 'releases.json').read_text(encoding='utf-8')) if r['id'] != '2026-agm']
        new, created = self._take_in('GBC-Res-26.pdf', pdf, rows)
        self.assertEqual((new['id'], new['status'], new['text_file']), ('2026-agm', 'included', 'sources/resolutions/resolutions-2026.pdftext'))
        self.assertEqual(len(created), 2)


def sha(data):
    return hashlib.sha256(data).hexdigest()


class PublishedFiles(unittest.TestCase):
    head = {'content_length': 10, 'etag': '"a"', 'last_modified': 'Mon'}
    body = b'%PDF-1 the registered bytes'

    def rows(self, n=1, status='included'):
        return [row(f'{2020 + i}-agm', GBC + f'/{i}.pdf', head=dict(self.head), sha256=sha(self.body), status=status) for i in range(n)]

    def _run(self, effect, rows=None):
        rows = self.rows() if rows is None else rows
        with mock.patch.object(update, 'fetch', side_effect=effect):
            update.check_published_files(rows, [None])
        return rows

    @staticmethod
    def server(head, body):
        """HEAD answers with head, GET with head and body."""
        return lambda url, last, method='GET': (b'' if method == 'HEAD' else body, dict(head))

    def test_same_values_pass_without_a_download(self):
        calls = []
        def effect(url, last, method='GET'):
            calls.append(method)
            return b'', dict(self.head)
        self._run(effect)
        self.assertEqual(calls, ['HEAD'])

    def test_new_etag_date_or_size_with_the_same_bytes_is_no_failure_and_the_new_values_are_stored(self):
        for key, value in (('content_length', 11), ('etag', '"b"'), ('last_modified', 'Tue')):
            new = {**self.head, key: value}
            rows = self._run(self.server(new, self.body))
            self.assertEqual(rows[0]['head'], new, key)

    def test_new_etag_with_other_bytes_fails_and_names_the_file(self):
        for key, value in (('content_length', 11), ('etag', '"b"'), ('last_modified', 'Tue')):
            with self.assertRaisesRegex(update.Failure, r'changed at the same address.*2020-agm.*sha256.*' + key):
                self._run(self.server({**self.head, key: value}, b'%PDF-1 a corrected file'))

    def test_a_value_the_server_stopped_sending_is_not_a_change(self):
        self._run(lambda *a, **k: (b'', {**self.head, 'etag': None}))

    def test_404_and_410_fail_for_an_included_release_and_only_warn_for_an_excluded_one(self):
        for code in (404, 410):
            with self.assertRaisesRegex(update.Failure, f'vanished.*HTTP {code}'):
                self._run(urllib.error.HTTPError('u', code, 'x', {}, None))
            self._run(urllib.error.HTTPError('u', code, 'x', {}, None), self.rows(status='excluded'))

    def test_an_excluded_release_with_new_values_is_not_downloaded(self):
        calls = []
        def effect(url, last, method='GET'):
            calls.append(method)
            return b'', {**self.head, 'etag': '"z"'}
        self._run(effect, self.rows(status='excluded'))
        self.assertEqual(calls, ['HEAD'])

    def test_a_few_refused_heads_only_warn(self):
        answers = [urllib.error.HTTPError('u', 503, 'x', {}, None), (b'', dict(self.head)), (b'', dict(self.head)), (b'', dict(self.head))]
        def effect(*a, **k):
            r = answers.pop(0)
            if isinstance(r, Exception):
                raise r
            return r
        self._run(effect, self.rows(4))

    def test_more_than_half_of_the_heads_without_a_comparison_fails_for_every_kind_of_trouble(self):
        for err in (urllib.error.HTTPError('u', 403, 'x', {}, None), urllib.error.HTTPError('u', 405, 'x', {}, None),
                    urllib.error.HTTPError('u', 429, 'x', {}, None), urllib.error.HTTPError('u', 503, 'x', {}, None),
                    urllib.error.URLError('no network'), TimeoutError('slow')):
            with self.assertRaisesRegex(update.Failure, r'GBC server refuses checks: 3 of 4'):
                self._run_three_of_four(err)

    def _run_three_of_four(self, err):
        answers = [err, err, err, (b'', dict(self.head))]
        def effect(*a, **k):
            r = answers.pop(0)
            if isinstance(r, Exception):
                raise r
            return r
        self._run(effect, self.rows(4))

    def test_exactly_half_without_a_comparison_is_not_enough_to_fail(self):
        err = urllib.error.HTTPError('u', 403, 'x', {}, None)
        answers = [err, err, (b'', dict(self.head)), (b'', dict(self.head))]
        def effect(*a, **k):
            r = answers.pop(0)
            if isinstance(r, Exception):
                raise r
            return r
        self._run(effect, self.rows(4))


class SharedCodes(unittest.TestCase):
    arts = [{'year': 2023, 'subcode': '204.01', 'source_file': 'resolutions-2023.md'},
            {'year': 2023, 'subcode': '204.01', 'source_file': 'resolutions-2023-midterm.md'},
            {'year': 2023, 'subcode': '406.01', 'source_file': 'resolutions-2023.md'},
            {'year': 2023, 'subcode': '406.01', 'source_file': 'resolutions-2023.md'},  # twice in one file is normal (2022 has it)
            {'year': 2019, 'subcode': '701.2', 'source_file': 'resolutions-2019.md'},
            {'year': 2019, 'subcode': '701.2', 'source_file': 'resolutions-2019-midterm.md'}]

    def test_a_new_file_sharing_a_year_and_code_with_another_file_is_reported(self):
        self.assertEqual(update.shared_codes(self.arts, {'resolutions-2023-midterm.md'}),
                         ['2023 204.01 in resolutions-2023-midterm.md, resolutions-2023.md'])

    def test_old_pairs_and_repeats_inside_one_file_are_not_reported(self):  # the 2019 701.2 pair is committed, not new
        self.assertEqual(update.shared_codes(self.arts, {'resolutions-2026.md'}), [])
        self.assertEqual(update.shared_codes(self.arts[2:4], {'resolutions-2023.md'}), [])


class MovedFiles(unittest.TestCase):
    old, new = GBC + '/wp-content/uploads/2026/05/GBC-Res-26.pdf', GBC + '/wp-content/uploads/2026/09/GBC-Res-26.pdf'
    body = b'%PDF-1 same file'

    def rows(self):
        return [row('2026-agm', self.old, sha256=sha(self.body), head={'content_length': 16, 'etag': '"a"', 'last_modified': None})]

    def test_same_bytes_record_the_new_address_and_keep_the_old_one_known(self):
        rows = self.rows()
        update.settle_moved([self.new], rows, lambda url: (self.body, {'content_length': 16, 'etag': '"b"', 'last_modified': None}))
        self.assertEqual((rows[0]['url'], rows[0]['also_at'], rows[0]['head']['etag']), (self.new, [self.old], '"b"'))
        self.assertEqual(update.classify_links([self.old, self.new], rows, set()), ([], [], [], []))

    def test_other_bytes_fail_naming_both_addresses(self):
        with self.assertRaisesRegex(update.Failure, r'2026-agm.*' + re.escape(self.old) + '.*' + re.escape(self.new)):
            update.settle_moved([self.new], self.rows(), lambda url: (b'%PDF-1 corrected', {}))

    def test_discover_ends_with_the_registry_changed_and_no_new_release(self):
        html = f'<a href="{self.new}">k</a>'
        rows = self.rows()
        with tempfile.TemporaryDirectory() as tmp:
            index, snap, pdfs = Path(tmp) / 'index.html', Path(tmp) / 'index-links.json', Path(tmp) / 'pdfs'
            pdfs.mkdir()
            (pdfs / 'GBC-Res-26.pdf').write_bytes(self.body)
            index.write_text(html, encoding='utf-8')
            snap.write_text(json.dumps({'links': []}), encoding='utf-8')
            args = argparse.Namespace(index_file=str(index), skip_head=True, pdf_dir=str(pdfs))
            with mock.patch.object(update, 'INDEX_LINKS', snap):
                self.assertEqual(update.discover(args, rows, [], [None]), [])
        self.assertEqual(rows[0]['url'], self.new)


if __name__ == '__main__':
    unittest.main()
