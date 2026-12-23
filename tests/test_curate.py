import datetime as dt
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

spec = importlib.util.spec_from_file_location("fc", Path(__file__).parent.parent / "scripts/fetch_and_curate.py")
fc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fc)


def item(title, desc="", code="TH", n=1, section="National"):
    host = "www.thehindu.com/x/article%d.ece" % n if code == "TH" else "indianexpress.com/article/x-%d/" % (1000000 + n)
    return {"title": title, "desc": desc, "section": section, "section_boost": 3, "source_code": code,
            "source_label": code, "url": "https://" + host, "pub": dt.datetime.now(fc.IST)}


class Tests(unittest.TestCase):
    def test_syllabus_news_survives_noise_filter(self):
        for t in ["Online Gaming Act challenged", "US open to trade talks with India",
                  "Non-state actor threat in Red Sea", "Data theft under DPDP Act",
                  "Supreme Court ruling on murder", "Section 377 was also read down"]:
            self.assertIsNone(fc.NOISE_PATTERNS.search(t), t)
        for t in ["Winter Session LIVE updates", "Sensex falls 300 points"]:
            self.assertIsNotNone(fc.NOISE_PATTERNS.search(t), t)
        self.assertIn("read down", fc.clean_text("Section 377 was also read down."))

    def test_keywords(self):
        self.assertIsNone(fc.score_article(item("Man who climbed tower rescued after hours")))
        for t in ["Floods and cyclones ravage the coast", "Archaeology survey finds ancient site"]:
            self.assertGreater(fc.score_article(item(t, section="Editorial"))["raw_kw_score"], 0, t)

    def test_dedup_by_article_id(self):
        a = fc.score_article(item("Trump meets Israel PM on Iran military action", code="IE", n=5, section="World", desc="Iran sanctions and nuclear talks"))
        b = dict(a, url=a["url"] + "2", title="A wholly different headline", tokens=fc.tokenize("wholly different headline"))
        self.assertEqual(len(fc.deduplicate_and_merge([a, b])), 1)

    def test_ids_stable_across_retitle(self):
        old = [{"id": "keepme", "sources": [{"url": "https://www.thehindu.com/a/article9.ece"}]}]
        new = [{"id": "new", "sources": [{"url": "https://www.thehindu.com/b/article9.ece"}]}]
        self.assertEqual(fc.carry_forward(new, old)[0]["id"], "keepme")

    def brief(self, desc):
        art = fc.score_article(item("Parliament passes banking Bill", desc, section="Editorial"))
        return fc.build_brief(fc.deduplicate_and_merge([art])[0])

    def test_headline_only_gets_no_invented_takeaways(self):
        b = self.brief("")
        out = fc.apply_ai(b, {"topic": "Parliament & Legislatures", "bullets": ["Invented."], "hook": "Invented."})
        self.assertEqual((out["bullets"], out["hook"]), ([], ""))

    def test_unsupported_numbers_rejected(self):
        b = self.brief("The Lok Sabha passed the banking Bill after 4 hours of debate.")
        out = fc.apply_ai(b, {"topic": "Economy & Budget", "bullets": ["Debate took 4 hours.", "It cost 900 crore."]})
        self.assertEqual(out["bullets"], ["Debate took 4 hours."])
        self.assertEqual(out["paper"], "GS-3")

    def test_outage_keeps_previous_edition(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "edition.json"
            out.write_text("previous")
            with mock.patch.object(fc, "OUT_PATH", out), mock.patch.object(fc, "fetch_xml", side_effect=OSError), mock.patch("sys.argv", ["x", "--no-ai"]):
                self.assertEqual(fc.main(), 1)
            self.assertEqual(out.read_text(), "previous")

    def test_full_run_and_evening_merge(self):
        words = ["Parliament", "Supreme Court", "RBI inflation", "Climate emissions", "ISRO satellite",
                 "Election Commission", "Finance Commission", "Aravalli wetland", "Nuclear treaty", "Delimitation Bill"]
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            patches = [mock.patch.object(fc, "OUT_PATH", d / "edition.json"),
                       mock.patch.object(fc, "ARCHIVE_DIR", d / "archive"),
                       mock.patch.object(fc, "ARCHIVE_INDEX_PATH", d / "archive/index.json"),
                       mock.patch.object(fc, "fetch_ie_items", return_value=[]),
                       mock.patch("sys.argv", ["x", "--no-ai"])]
            for p in patches:
                p.start()
                self.addCleanup(p.stop)
            for start in (0, 100):
                rows = [item(f"{w} ruling number{start + i} update{i * 7 + start}", n=start + i) for i, w in enumerate(words)]
                with mock.patch.object(fc, "fetch_th_items", return_value=rows):
                    self.assertEqual(fc.main(), 0)
            now = json.loads((d / "edition.json").read_text())
            snap = json.loads(next((d / "archive").glob("2*.json")).read_text())
            self.assertGreater(len(snap["briefs"]), len(now["briefs"]))
            self.assertNotIn("_snippet", json.dumps(now))
            self.assertIn("Indian Express", now["sourceWarning"])

    def test_gemini_retry_duplicates_and_low_relevance(self):
        def brief(i):
            return fc.build_brief(fc.deduplicate_and_merge([fc.score_article(
                item("Parliament passes banking Bill", "Passed in the Lok Sabha today.", n=i, section="Editorial"))])[0])
        a, b, c = brief(1), brief(2), brief(3)
        b["sources"][0]["code"] = "IE"
        rows = [{"id": a["id"], "topic": "Economy & Budget", "relevance": 4},
                {"id": b["id"], "duplicateOf": a["id"], "relevance": 4},
                {"id": c["id"], "relevance": 1}]
        reply = mock.MagicMock()
        reply.__enter__.return_value.read.return_value = json.dumps({"output_text": json.dumps({"items": rows})}).encode()
        limited = fc.urllib.error.HTTPError("u", 429, "slow down", {}, None)
        with mock.patch.object(fc.urllib.request, "urlopen", side_effect=[limited, reply]), mock.patch.object(fc.time, "sleep"):
            out, count = fc.enrich_with_gemini([a, b, c], "key")
        self.assertEqual((count, [x["id"] for x in out]), (3, [a["id"]]))
        self.assertEqual([s["code"] for s in out[0]["sources"]], ["TH", "IE"])

    def test_gemini_skipped_items_are_requested_again(self):
        briefs = []
        for i in range(12):
            art = fc.score_article(item("Parliament passes banking Bill", n=i + 1, section="Editorial"))
            briefs.append(fc.build_brief(fc.deduplicate_and_merge([art])[0]))
        sizes = []

        def fake(body, key):
            rows = json.loads(body["input"])
            sizes.append(len(rows))
            answered = rows[:2] if len(rows) == 12 else rows
            return {"output_text": json.dumps({"items": [{"id": r["id"], "relevance": 3} for r in answered]})}

        with mock.patch.object(fc, "call_gemini", side_effect=fake):
            out, count = fc.enrich_with_gemini(briefs, "key")
        self.assertEqual((count, len(out), sizes), (12, 12, [12, 5, 5]))

    def test_repealed_law_and_reworded_duplicates(self):
        card = {"prelims": [{"k": "Statute", "v": "Foreigners Act, 1946"}, {"k": "Article", "v": "Article 14"}],
                "prelimsHook": "Set up under the Foreigners (Tribunals) Order, 1964."}
        out = fc.scrub_repealed(card)
        self.assertEqual(([x["k"] for x in out["prelims"]], out["prelimsHook"]), (["Article"], ""))
        cards = [{"id": "a", "title": "Government agrees to debate tribal protests", "sources": [{"code": "TH"}]},
                 {"id": "b", "title": "Government to discuss tribal issues Monday", "sources": [{"code": "IE"}]},
                 {"id": "c", "title": "ISRO tests parachute", "sources": [{"code": "IE"}]}]
        out = fc.merge_cards(cards, {"b": "a", "c": "a"})
        self.assertEqual([x["id"] for x in out], ["a", "c"])
        self.assertEqual(len(out[0]["sources"]), 2)


if __name__ == "__main__":
    unittest.main()
