"""Small tests for the address rules of tools/update.py. Run: python -m unittest tools/test_update.py"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import update  # noqa: E402


class AddressRules(unittest.TestCase):
    def test_only_https_on_the_gbc_host_is_allowed(self):
        ok = ['https://gbc.iskcon.org/wp-content/uploads/2027/05/GBC-Res-27.pdf']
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
        self.assertEqual(update.index_pdfs(html, update.INDEX_URL),
                         ['https://gbc.iskcon.org/x/a.pdf', 'https://other.example/b.pdf'])


if __name__ == '__main__':
    unittest.main()
