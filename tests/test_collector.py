"""Regression tests for evidence parsing, failed updates, and expiry."""
import importlib.util
from pathlib import Path
from datetime import datetime, timezone
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "update_data.py"
spec = importlib.util.spec_from_file_location("collector", SCRIPT)
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)
NOW = datetime(2026, 11, 30, tzinfo=timezone.utc)


class Dates(unittest.TestCase):
    def test_complete_dates_only(self):
        self.assertEqual(c.parse_dates("31 December 2026; Jan. 11, 2027; 2027-02-01"), ["2026-12-31", "2027-01-11", "2027-02-01"])
        self.assertEqual(c.parse_dates("31 February 2027; January 2027; 12/04/27; February 1"), [])

    def test_ranges(self):
        for text, expected in [("7 - 11 December 2026", ("2026-12-07", "2026-12-11")),
                               ("June 20–23, 2027", ("2027-06-20", "2027-06-23")),
                               ("30 May - 3 June 2027", ("2027-05-30", "2027-06-03")),
                               ("June 27 – July 2, 2027", ("2027-06-27", "2027-07-02"))]:
            self.assertEqual(c.parse_date_range(text), expected)

    def test_aoe_expiry_boundary(self):
        self.assertTrue(c.active_until("2026-11-30", datetime(2026, 12, 1, 11, 59, 59, tzinfo=timezone.utc)))
        self.assertFalse(c.active_until("2026-11-30", datetime(2026, 12, 1, 12, tzinfo=timezone.utc)))


class Extraction(unittest.TestCase):
    def test_unknown_timezone_is_omitted(self):
        html = "<p>Paper Submission Deadline: 1 February 2027</p>"
        result = c.extract_deadlines(c.soup_for(html), "https://example.org")
        self.assertNotIn("timezone", result[0])

    def test_struck_out_old_deadline_and_final_manuscript(self):
        html = """<main><p>Manuscript Submission Deadline: <del>1 January 2027</del> 15 January 2027 (extended)</p>
        <p>Revised manuscript due: 15 March 2027</p><p>Final Manuscript Submission: 1 May 2027</p></main>"""
        found = c.extract_deadlines(c.soup_for(html), "https://example.org/cfp")
        self.assertEqual([(d["label"], d["date"]) for d in found], [("Paper submission", "2027-01-15")])

    def test_multiple_tracks_kept_distinct(self):
        html = """<main><p>Paper Submission Deadline: 1 February 2027 AoE</p>
        <p>Workshop Proposal Deadline: 25 January 2027</p><p>Tutorial Proposal Deadline: 3 March 2027</p></main>"""
        found = c.extract_deadlines(c.soup_for(html), "https://example.org")
        self.assertEqual({d["label"] for d in found}, {"Paper submission", "Workshop proposal", "Tutorial proposal"})
        self.assertEqual(next(d for d in found if d["label"] == "Paper submission")["timezone"], "AoE")

    def test_submission_line_separated_from_publication(self):
        html = "<main><div>Manuscript Submission Deadline: 31 January 2027<br>Publication Date: Second Quarter 2027</div><p>Final submission deadline: 1 March 2027</p></main>"
        result = c.extract_deadlines(c.soup_for(html), "https://example.org")
        self.assertEqual([(d["label"], d["date"]) for d in result], [("Paper submission", "2027-01-31")])

    def test_date_before_label_card_never_uses_next_card_date(self):
        html = """<div class='items'><div class='item'><div class='date'>10 Jan 2027</div><div class='title'>Full/Short Paper Submission Deadline</div></div>
        <div class='item'><div class='date'>28 Feb 2027</div><div class='title'>Poster/Demo Submission Deadline</div></div>
        <div class='item'><div class='date'>10 Mar 2027</div><div class='title'>Acceptance Notification</div></div></div>"""
        result = c.extract_deadlines(c.soup_for(html), "https://example.org")
        self.assertEqual([(d["label"], d["date"]) for d in result], [("Paper submission", "2027-01-10"), ("Poster / Demo", "2027-02-28")])

    def test_wordpress_cards_do_not_share_dates(self):
        html = """<div><header><h2>Workshop Proposal Submission</h2><h4>25 January 2027</h4></header>
        <header><h2>Regular Paper Submission</h2><h4>1 February 2027</h4></header>
        <header><h2>Tutorial Proposal Submission</h2><h4>3 March 2027</h4></header></div>"""
        result = c.extract_deadlines(c.soup_for(html), "https://example.org")
        self.assertEqual([(d["label"], d["date"]) for d in result], [("Workshop proposal", "2027-01-25"), ("Paper submission", "2027-02-01"), ("Tutorial proposal", "2027-03-03")])

    def test_recent_results_does_not_replace_regular_paper(self):
        html = """<p>Paper Submission: 1 February 2027</p><p>Recent Results Paper Submission: 1 February 2027</p>
        <p>Regular Paper Submission: 14 October 2026</p>"""
        result = c.extract_deadlines(c.soup_for(html), "https://example.org")
        self.assertEqual([(d["label"], d["date"]) for d in result], [("Paper submission", "2026-10-14"), ("Recent results paper", "2027-02-01")])

    def test_recent_results_page_context_preserved(self):
        html = "<h1>Recent Results</h1><p>Paper Submission: 1 February 2027</p>"
        result = c.extract_deadlines(c.soup_for(html), "https://example.org/recent-results/")
        self.assertEqual(result[0]["label"], "Recent results paper")

    def test_regular_paper_can_share_workshop_deadline(self):
        html = "<p>Paper Submission: 1 February 2027</p><p>Workshop Proposal Submission: 1 February 2027</p>"
        result = c.extract_deadlines(c.soup_for(html), "https://example.org/")
        self.assertEqual({d["label"] for d in result}, {"Paper submission", "Workshop proposal"})

    def test_firm_deadline_note_is_not_another_milestone(self):
        html = "<div class='paragraph--type--cfp-date'><div>Paper Submission Deadline</div><div><time>30 October 2026</time></div><div>Firm Deadline</div></div>"
        result = c.extract_deadlines(c.soup_for(html), "https://example.org")
        self.assertEqual(result[0]["date"], "2026-10-30")

    def test_wiopt_main_submission_and_workshop_proposal(self):
        html = "<ul><li>Workshop Proposal Submission: 30 November 2026 AoE</li><li>Paper registration/submission: 11 January 2027 AoE</li></ul>"
        result = c.extract_deadlines(c.soup_for(html), "https://example.org")
        self.assertEqual([(d["label"], d["date"]) for d in result], [("Workshop proposal", "2026-11-30"), ("Paper submission", "2027-01-11")])

    def test_shortened_expired_issue_deadline_is_preserved_for_removal(self):
        html = "<h1>Wi-Fi</h1><p>Manuscript Submission Deadline: 1 October 2026</p>"
        result = c.parse_issue(html, {"url": "https://example.org/one"}, {"journal": "Test", "publisher": "Test"}, NOW)
        self.assertEqual(result["deadline"], "2026-10-01")
        self.assertFalse(c.active_until(result["deadline"], NOW))

    def test_keyword_boundaries(self):
        self.assertEqual(c.matches_wlan("wireless communication and LPWAN"), [])
        self.assertEqual(set(c.matches_wlan("IEEE 802.11bn WLAN wireless local area networks and Wi‑Fi 8")),
                         {"IEEE 802.11", "WLAN", "Wireless LAN", "Wi-Fi"})

    def test_editor_bio_not_a_topic(self):
        html = """<main><h1>Quantum satellite networking</h1><article><h2>Scope</h2><p>Quantum channels and satellites.</p>
        <h2>Guest Editors</h2><p>Dr. Example studies Wi-Fi and IEEE 802.11.</p>
        <p>Manuscript Submission Deadline: 1 January 2027</p></article></main>"""
        self.assertIsNone(c.parse_issue(html, {"url": "https://example.org/cfp"}, {"journal": "Test", "publisher": "Test"}, NOW))

    def test_issue_scope_and_deadline(self):
        html = """<main><h1>Next generation Wi-Fi</h1><h2>Important Dates</h2>
        <p>Manuscript Submission Deadline: 31 December 2026</p><p>Final Manuscript Due: 1 May 2027</p>
        <h2>Scope</h2><p>IEEE 802.11bn and wireless LANs.</p><h2>Guest Editors</h2></main>"""
        result = c.parse_issue(html, {"url": "https://example.org/cfp"}, {"journal": "Test", "publisher": "Test"}, NOW)
        self.assertEqual(result["deadline"], "2026-12-31")
        self.assertIn("IEEE 802.11", result["matchedKeywords"])

    def test_comsoc_directory_closed_entries_not_fetched(self):
        html = """<table><tbody><tr><td><a href='/cfp/open'>Open Wi-Fi</a></td><td>2027</td><td>31 December 2026</td></tr>
        <tr><td><a href='/cfp/closed'>Old Wi-Fi</a></td><td>2026</td><td>Closed</td></tr></tbody></table>"""
        items, closed = c.issue_candidates(html, {"kind": "comsoc", "url": "https://www.comsoc.org/cfp"}, NOW)
        self.assertEqual(len(items), 1)
        self.assertEqual(closed, ["comsoc.org/cfp/closed"])

    def test_missing_directory_table_reports_layout_failure(self):
        with self.assertRaises(ValueError):
            c.issue_candidates("<html><h1>Maintenance</h1></html>", {"kind": "comsoc", "url": "https://example.org"}, NOW)

    def test_event_year_mismatch_is_rejected(self):
        html = """<h1>IEEE NetSoft 2027</h1><div class='event-detail-wrapper'><span class='smart-date--date'>
        <time datetime='2026-06-28'>28 June 2026</time><time datetime='2026-07-02'>2 July 2026</time></span></div>"""
        self.assertIsNone(c.parse_comsoc_event(html, "https://www.comsoc.org/event", NOW))

    def test_new_editions_discovered_from_directory_links(self):
        html = """<article class='node--type-event'><h6><a href='/conferences-events/ieee-icc-2028'>ICC 2028</a></h6></article>
        <nav><a href='/publications'>Other</a></nav>"""
        self.assertEqual(c.conference_links(html, "https://www.comsoc.org/conferences-events/search"),
                         ["https://www.comsoc.org/conferences-events/ieee-icc-2028"])

    def test_wordpress_conference_semantic_date(self):
        html = "<p>The 2027 IEEE 106th Vehicular Technology Conference: VTC2027-Fall will be held in Osaka, Japan 27-30 September 2027.</p>"
        item = c.parse_generic_event(html, "https://example.org/vtc2027-fall", "IEEE VTC Fall", 2027, NOW)
        self.assertEqual(item["endDate"], "2027-09-30")
        self.assertEqual(item["location"], "Osaka, Japan")

    def test_acm_named_header_date(self):
        html = "<div id='header'><h1>ACM MobiCom 2027</h1><p>October 18-22, 2027, Athens, Greece</p></div>"
        item = c.parse_generic_event(html, "https://example.org/2027", "ACM MobiCom", 2027, NOW)
        self.assertEqual(item["startDate"], "2027-10-18")


class Merge(unittest.TestCase):
    def conference(self, **kwargs):
        return {"id": "icc-2027", "acronym": "IEEE ICC 2027", "name": "IEEE International Conference on Communications", "startDate": "2027-05-30", "endDate": "2027-06-03", "location": "Washington, DC", "url": "https://icc2027.ieee-icc.org/", "sourceUrl": "https://www.comsoc.org/icc-2027", "deadlines": [{"label": "논문 제출", "date": "2026-10-02"}], **kwargs}

    def test_seed_cannot_overwrite_previous_correction(self):
        seed = {"conferences": [self.conference()]}
        previous = {"conferences": [self.conference(deadlines=[{"label": "Paper submission", "date": "2026-10-30"}])]}
        result = c.merge_records(seed, previous, [], "conferences", NOW)
        self.assertEqual(result[0]["deadlines"][0]["date"], "2026-10-30")
        self.assertTrue(result[0]["stale"])

    def test_discovered_and_seeded_edition_merge(self):
        seed = {"conferences": [self.conference()]}
        fresh = [self.conference(id="conf-ieee-icc-2027", acronym="IEEE ICC", location="To be announced", deadlines=[{"label": "Paper submission", "date": "2026-10-30"}])]
        result = c.merge_records(seed, {}, fresh, "conferences", NOW)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["id"], "icc-2027")
        self.assertEqual(result[0]["location"], "Washington, DC")
        self.assertEqual(len(result[0]["deadlines"]), 1)
        self.assertEqual(result[0]["deadlines"][0]["date"], "2026-10-30")

    def test_closed_issue_removed_even_with_future_saved_deadline(self):
        record = {"id": "one", "title": "Wi-Fi", "url": "https://www.example.org/one/", "deadline": "2027-01-01"}
        result = c.merge_records({"specialIssues": [record]}, {}, [], "specialIssues", NOW, ["example.org/one"])
        self.assertEqual(result, [])

    def test_final_manuscript_does_not_replace_initial_submission_in_merge(self):
        seed = {"conferences": [self.conference(deadlines=[{"label": "논문 제출", "date": "2027-01-10"}, {"label": "최종 원고", "date": "2027-04-17"}])]}
        result = c.merge_records(seed, {}, [self.conference(deadlines=[])], "conferences", NOW)
        self.assertEqual([d["date"] for d in result[0]["deadlines"]], ["2027-01-10", "2027-04-17"])

    def test_expired_conference_and_issue_removed(self):
        self.assertEqual(c.merge_records({"conferences": [self.conference(endDate="2026-01-01")]}, {}, [], "conferences", NOW), [])
        self.assertEqual(c.merge_records({"specialIssues": [{"url": "https://example.org", "deadline": "2026-01-01"}]}, {}, [], "specialIssues", NOW), [])

    def test_corrected_expired_conference_cannot_resurrect_from_seed(self):
        result = c.merge_records({"conferences": [self.conference()]}, {}, [], "conferences", NOW, ["icc|2027"])
        self.assertEqual(result, [])

    def test_legacy_unknown_deadline_timezone_is_removed_from_all_inputs(self):
        for input_kind in ("seed", "previous", "fresh"):
            with self.subTest(input_kind=input_kind):
                record = self.conference(deadlines=[
                    {"label": "Paper submission", "date": "2027-01-10", "timezone": " Unspecified "},
                    {"label": "Workshop proposal", "date": "2027-01-20", "timezone": "AoE"},
                ])
                seed = {"conferences": [record]} if input_kind == "seed" else {}
                previous = {"conferences": [record]} if input_kind == "previous" else {}
                fresh = [record] if input_kind == "fresh" else []
                result = c.merge_records(seed, previous, fresh, "conferences", NOW)
                self.assertNotIn("timezone", result[0]["deadlines"][0])
                self.assertEqual(result[0]["deadlines"][1]["timezone"], "AoE")
                self.assertEqual(record["deadlines"][0]["timezone"], " Unspecified ")

    def test_special_issue_legacy_timezone_placeholder_is_removed(self):
        issue = {"id": "one", "title": "Wi-Fi", "url": "https://example.org/one", "deadline": "2027-01-01",
                 "timezone": "Unspecified", "deadlineTimezone": "unspecified"}
        result = c.merge_records({}, {"specialIssues": [issue]}, [], "specialIssues", NOW)
        self.assertNotIn("timezone", result[0])
        self.assertNotIn("deadlineTimezone", result[0])
        self.assertEqual(issue["timezone"], "Unspecified")
        issue["timezone"] = "AoE"
        result = c.merge_records({}, {}, [issue], "specialIssues", NOW)
        self.assertEqual(result[0]["timezone"], "AoE")


if __name__ == "__main__":
    unittest.main()
