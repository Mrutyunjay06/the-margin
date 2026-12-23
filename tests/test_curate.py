import datetime as dt
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

spec = importlib.util.spec_from_file_location("fc", Path(__file__).parent.parent / "scripts" / "fetch_and_curate.py")
fc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fc)


def make_item(title, deck=None, code="TH", n=1, section="National"):
    url = (
        f"https://www.thehindu.com/news/article{n}.ece"
        if code == "TH"
        else f"https://indianexpress.com/article/india/story-{1000000 + n}/"
    )
    return {
        "source_code": code,
        "source_name": "The Hindu" if code == "TH" else "The Indian Express",
        "section": section,
        "section_boost": 3,
        "title": title,
        "deck": deck,
        "url": url,
        "pub": dt.datetime.now(fc.IST),
    }


class NewspaperOnlyTests(unittest.TestCase):
    def test_clean_headline_strips_entities_and_source_suffix(self):
        self.assertEqual(
            fc.clean_headline("Parliament &amp; Federalism &amp;#8212; Key Debate - The Indian Express"),
            "Parliament & Federalism — Key Debate",
        )
        self.assertEqual(
            fc.clean_headline("RBI holds repo rate steady | The Hindu"),
            "RBI holds repo rate steady",
        )

    def test_clean_verbatim_deck_drops_boilerplate_and_duplicates(self):
        h = "Supreme Court examines Article 200 assent timelines"
        self.assertIsNone(fc.clean_verbatim_deck("", h))
        self.assertIsNone(fc.clean_verbatim_deck(h, h))
        self.assertIsNone(fc.clean_verbatim_deck(f"<a href='https://x'>{h}</a>&nbsp;&nbsp;<font>The Indian Express</font>", h))
        self.assertIsNone(fc.clean_verbatim_deck("Follow us on X for live updates and alerts.", h))
        real = "A Constitution Bench hears submissions from four States on gubernatorial delay in clearing Bills."
        self.assertEqual(fc.clean_verbatim_deck(real, h), real)

    def test_noise_filter_and_policy_exception(self):
        for noisy in [
            "Sensex falls 300 points amid IT selloff",
            "Rupee slips 12 paise against US dollar",
            "IPL 2026: RCB beats CSK by 6 wickets",
            "BJP slams Congress over election rally remarks",
            "Water supply disrupted due to pipeline leak in South Delhi",
        ]:
            self.assertIsNone(fc.score_article(make_item(noisy)), noisy)
        self.assertIsNotNone(
            fc.score_article(make_item("National Sports Awards 2026: Ministry revises sports governance norms"))
        )

    def test_dedup_merges_th_and_ie_and_borrows_verbatim_deck(self):
        th = fc.score_article(make_item("Parliament agrees to debate tribal protests in Lok Sabha", deck="Lok Sabha to take up debate next week after Opposition notice.", code="TH", n=1))
        ie = fc.score_article(make_item("Parliament agrees to debate tribal protests amid Lok Sabha stalemate", deck=None, code="IE", n=2))
        clusters = fc.deduplicate_and_merge([ie, th])
        self.assertEqual(len(clusters), 1)
        story = fc.build_story(clusters[0], is_must_read=True)
        self.assertEqual({s["code"] for s in story["sources"]}, {"TH", "IE"})
        self.assertEqual(story["deck"], "Lok Sabha to take up debate next week after Opposition notice.")
        for forbidden in ("bullets", "why", "prelimsHook", "prelims", "mainsQ", "keywords", "hook", "readMins"):
            self.assertNotIn(forbidden, story)

    def test_ai_triage_metadata_only_never_rewrites_prose(self):
        a = fc.score_article(make_item("Parliament passes banking reform Bill", "Passed in the Lok Sabha after debate.", code="TH", n=1, section="Editorial"))
        b = fc.score_article(make_item("House clears key banking reform Bill", None, code="IE", n=2, section="Editorial"))
        c = fc.score_article(make_item("Local civic body holds routine meeting", None, code="TH", n=3, section="Editorial"))
        clusters = fc.deduplicate_and_merge([a, b, c])
        by_url = {cl["primary"]["sources"][0]["url"] if "sources" in cl["primary"] else cl["primary"]["url"]: cl["primary"]["id"] for cl in clusters}
        id_a = next(cl["primary"]["id"] for cl in clusters if cl["primary"]["url"].endswith("article1.ece"))
        id_b = next(cl["primary"]["id"] for cl in clusters if "story-1000002" in cl["primary"]["url"])
        id_c = next(cl["primary"]["id"] for cl in clusters if cl["primary"]["url"].endswith("article3.ece"))

        reply = mock.MagicMock()
        payload = {
            "items": [
                {"id": id_a, "keep": True, "mustRead": True, "paper": "GS-3", "topic": "Economy & Banking", "tags": ["Editorial", "Prelims"], "title": "SHOULD BE IGNORED"},
                {"id": id_b, "keep": True, "mustRead": False, "paper": "GS-3", "topic": "Economy & Banking", "duplicateOf": id_a},
                {"id": id_c, "keep": False, "mustRead": False, "paper": "GS-2", "topic": "Local"},
            ]
        }
        reply.__enter__.return_value.read.return_value = json.dumps({"output_text": json.dumps(payload)}).encode()
        with mock.patch.object(fc.urllib.request, "urlopen", return_value=reply):
            kept, dropped, merged = fc.ai_triage_clusters(clusters, "test-key")
        self.assertEqual((len(kept), dropped, merged), (1, 1, 1))
        self.assertEqual(kept[0]["primary"]["title"], "Parliament passes banking reform Bill")
        self.assertEqual(kept[0]["primary"]["paper"], "GS-3")
        self.assertEqual(kept[0]["primary"]["topic"], "Economy & Banking")
        self.assertEqual(kept[0]["source_codes"], {"TH", "IE"})

    def test_outage_keeps_previous_edition(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "edition.json"
            out.write_text("previous", encoding="utf-8")
            with (
                mock.patch.object(fc, "OUT_PATH", out),
                mock.patch.object(fc, "fetch_th_items", return_value=[]),
                mock.patch.object(fc, "fetch_ie_items", return_value=[]),
                mock.patch("sys.argv", ["x", "--no-ai"]),
            ):
                self.assertEqual(fc.main(), 1)
            self.assertEqual(out.read_text(encoding="utf-8"), "previous")

    def test_archive_pruning_14_days(self):
        with tempfile.TemporaryDirectory() as d:
            d_path = Path(d)
            now = dt.datetime(2026, 12, 23, 6, 0, tzinfo=fc.IST)
            for delta in (0, 5, 13, 14, 20):
                day = (now.date() - dt.timedelta(days=delta)).isoformat()
                (d_path / f"{day}.json").write_text(
                    json.dumps({"stories": [], "stats": {"total": 10, "mustRead": 5}, "editionLabel": day}),
                    encoding="utf-8",
                )
            with (
                mock.patch.object(fc, "ARCHIVE_DIR", d_path),
                mock.patch.object(fc, "ARCHIVE_INDEX_PATH", d_path / "index.json"),
            ):
                _, pruned = fc.update_archive(now, {"stories": [], "stats": {"total": 30, "mustRead": 12}, "editionLabel": "today"})
                idx = json.loads((d_path / "index.json").read_text(encoding="utf-8"))
            self.assertEqual(pruned, 2)
            self.assertEqual([x["date"] for x in idx["dates"]], ["2026-12-23", "2026-12-18", "2026-12-10"])


if __name__ == "__main__":
    unittest.main()
