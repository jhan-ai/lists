"""Publisher markup which previously hid or misdated open journal calls."""
from datetime import datetime, timezone
import unittest

from scripts.update_data import issue_candidates, parse_issue


NOW = datetime(2027, 1, 1, tzinfo=timezone.utc)


class CallDirectories(unittest.TestCase):
    def test_nature_screens_summary_follows_only_collection_and_respects_explicit_closure(self):
        source = {"kind": "nature-calls", "url": "https://www.nature.com/srep/calls-for-papers?page=4",
                  "screenSummary": True}
        def card(path, summary, status="Open"):
            return f"""<article><a data-test="link-title" href="{path}">Modelling and sensing</a>
            <div data-test="description">{summary}</div>
            <span data-test="status">Submission status: {status}</span>
            <span data-test="end-date">Deadline: 21 September 2027</span></article>"""
        rows = [card("/collections/one", "Digital twins for emerging technologies"),
                card("/collections/two", "Gene regulatory networks"),
                card("/collections/three", "Optical communication", "Closed"),
                card("https://unrelated.test/collections/four", "Wireless spectrum"),
                card("/collections/one/guest-editors", "5G and 6G")]
        results, closed = issue_candidates('<ul data-test="collection-list">' + "".join(rows) + "</ul>", source, NOW)
        self.assertEqual([item["url"] for item in results], ["https://www.nature.com/collections/one"])
        self.assertEqual(results[0]["deadline"], "2027-09-21")
        self.assertEqual(closed, ["nature.com/collections/three"])

    def test_keai_checks_detail_for_changed_initial_deadline_and_rejects_final_copy(self):
        source = {"kind": "keai-calls", "journal": "Digital Communications and Networks",
                  "publisher": "KeAi", "url": "https://www.keaipublishing.com/en/journals/dcn/call-for-papers/"}
        directory = """<div class="panel p-4"><div><h3 class="article-title">
        <a href="/en/journals/dcn/call-for-papers/semantic/">Semantic communications</a></h3>
        <p class="article-date">1 January 2026</p>
        <p class="article-abstract">Submission deadline: 20 December 2026</p></div></div>"""
        candidates, _ = issue_candidates(directory, source, NOW)
        self.assertEqual(len(candidates), 1)
        html = """<main><h1>Semantic Communications for 6G</h1>
        <ul><li>First submission deadline: February 1, 2027</li>
        <li>First revision submission deadline: May 15, 2027</li>
        <li>Final manuscript (camera ready) submission deadline: July 1, 2027</li></ul></main>"""
        call = parse_issue(html, candidates[0], source, NOW, topic_mode="research")
        self.assertEqual(call["deadline"], "2027-02-01")
        self.assertEqual(call["areas"], ["communications"])

    def test_empty_structure_is_not_a_successful_zero_match(self):
        with self.assertRaises(ValueError):
            issue_candidates("<main>Unknown page layout</main>",
                             {"kind":"nature-calls", "url":"https://www.nature.com/srep/calls-for-papers"}, NOW)
