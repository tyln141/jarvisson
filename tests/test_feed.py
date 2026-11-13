"""External feed (Phase 8): approved sources only, hostile XML refused, content stays untrusted."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.feed import FeedError, FeedReader, FeedSources, parse_feed

RSS = """<?xml version="1.0"?><rss version="2.0"><channel><title>Haber</title>
<item><title>Birinci</title><link>https://example.com/1</link><description>Özet bir</description>
<pubDate>Mon, 02 Nov 2026 10:00:00 GMT</pubDate></item>
<item><title>İkinci</title><link>javascript:alert(1)</link><description>Özet iki</description></item>
</channel></rss>"""
ATOM = """<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><title>A</title>
<entry><title>Giriş</title><link href="https://example.org/a"/><summary>Atom özeti</summary>
<updated>2026-11-02T10:00:00Z</updated></entry></feed>"""
BOMB = """<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;&a;">]>
<rss><channel><item><title>&b;</title></item></channel></rss>"""


class ParseTests(unittest.TestCase):
    def test_rss_items(self):
        items = parse_feed(RSS)
        self.assertEqual([i.title for i in items], ["Birinci", "İkinci"])
        self.assertEqual(items[0].link, "https://example.com/1")
        self.assertEqual(items[0].summary, "Özet bir")

    def test_unsafe_link_schemes_are_dropped(self):
        self.assertEqual(parse_feed(RSS)[1].link, "")

    def test_atom_entries(self):
        item = parse_feed(ATOM)[0]
        self.assertEqual((item.title, item.link, item.summary), ("Giriş", "https://example.org/a", "Atom özeti"))

    def test_entity_declarations_are_refused(self):
        with self.assertRaises(FeedError):
            parse_feed(BOMB)

    def test_garbage_and_unknown_formats(self):
        with self.assertRaises(FeedError):
            parse_feed("<html><body>x</body></html>")
        with self.assertRaises(FeedError):
            parse_feed("kırık <xml")

    def test_limits_and_cleaning(self):
        many = "<rss><channel>" + "".join(
            f"<item><title>t{i}\x07</title><description>{'x' * 2000}</description></item>" for i in range(80)
        ) + "</channel></rss>"
        items = parse_feed(many)
        self.assertEqual(len(items), 30)
        self.assertLessEqual(len(items[0].summary), 400)
        self.assertNotIn("\x07", items[0].title)

    def test_html_in_summaries_is_stripped(self):
        feed = "<rss><channel><item><title>x</title><description>&lt;b&gt;kalın&lt;/b&gt; &lt;script&gt;x&lt;/script&gt;metin" \
               "</description></item></channel></rss>"
        summary = parse_feed(feed)[0].summary
        self.assertNotIn("<", summary)
        self.assertIn("kalın", summary)


class SourcesTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "feeds.json"
        self.sources = FeedSources(self.path)

    def test_proposals_are_pending_until_approved(self):
        self.sources.propose("https://example.com/rss.xml")
        self.assertEqual(self.sources.approved(), [])
        self.assertTrue(self.sources.approve("https://example.com/rss.xml"))
        self.assertEqual(self.sources.approved(), ["https://example.com/rss.xml"])
        self.assertEqual(FeedSources(self.path).approved(), ["https://example.com/rss.xml"])

    def test_only_https_urls_without_credentials(self):
        for bad in ("http://example.com/x", "file:///c:/x", "https://user:pw@example.com/x", "ftp://x", "", "https://"):
            with self.assertRaises(FeedError, msg=bad):
                self.sources.propose(bad)

    def test_local_and_private_hosts_are_refused(self):
        for bad in ("https://localhost/x", "https://127.0.0.1/x", "https://192.168.1.5/x", "https://10.0.0.2/x",
                    "https://169.254.169.254/x", "https://[::1]/x"):
            with self.assertRaises(FeedError, msg=bad):
                self.sources.propose(bad)

    def test_remove(self):
        self.sources.propose("https://example.com/a")
        self.sources.approve("https://example.com/a")
        self.assertTrue(self.sources.remove("https://example.com/a"))
        self.assertEqual(self.sources.approved(), [])


class ReaderTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self._tmp.cleanup)
        self.sources = FeedSources(Path(self._tmp.name) / "feeds.json")
        self.url = "https://example.com/rss.xml"
        self.sources.propose(self.url)
        self.fetched = []

    def fetch(self, url):
        self.fetched.append(url)
        return RSS.encode("utf-8")

    def test_unapproved_source_is_never_fetched(self):
        reader = FeedReader(self.sources, self.fetch)
        with self.assertRaises(FeedError):
            reader.read(self.url)
        self.assertEqual(self.fetched, [])

    def test_approved_source_is_fetched_and_parsed(self):
        self.sources.approve(self.url)
        items = FeedReader(self.sources, self.fetch).read(self.url)
        self.assertEqual(len(items), 2)
        self.assertEqual(self.fetched, [self.url])

    def test_no_network_backend_means_no_reading(self):
        self.sources.approve(self.url)
        with self.assertRaises(FeedError) as ctx:
            FeedReader(self.sources, None).read(self.url)
        self.assertIn("ağ", str(ctx.exception).lower())

    def test_oversized_response_is_refused(self):
        self.sources.approve(self.url)
        reader = FeedReader(self.sources, lambda url: b"x" * 600_000)
        with self.assertRaises(FeedError):
            reader.read(self.url)

    def test_fetch_errors_do_not_leak_details(self):
        self.sources.approve(self.url)

        def boom(url):
            raise OSError("secret path C:/x")

        with self.assertRaises(FeedError) as ctx:
            FeedReader(self.sources, boom).read(self.url)
        self.assertNotIn("secret", str(ctx.exception))

    def test_render_marks_content_untrusted(self):
        self.sources.approve(self.url)
        text = FeedReader(self.sources, self.fetch).render(self.url)
        self.assertIn("güvenilmeyen", text.lower())
        self.assertIn("Birinci", text)


class ToolTests(unittest.TestCase):
    def test_tools(self):
        from core.dynamic_tools import discover
        tools = {t.name: t for t in discover("tools").tools}
        self.assertEqual(tools["feed_read"].risk, "read")
        self.assertTrue(tools["feed_read"].taints)
        self.assertEqual(tools["feed_source_propose"].risk, "write")
        self.assertFalse([n for n in tools if n.startswith("feed_") and "approve" in n])


if __name__ == "__main__":
    unittest.main()
