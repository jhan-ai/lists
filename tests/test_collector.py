"""Regression tests for evidence parsing, failed updates, and expiry."""
import importlib.util
from pathlib import Path
from datetime import datetime, timezone
import unittest
import json
import tempfile
from unittest.mock import patch
from urllib.error import HTTPError

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "update_data.py"
spec = importlib.util.spec_from_file_location("collector", SCRIPT)
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)
NOW = datetime(2026, 11, 30, tzinfo=timezone.utc)


class Dates(unittest.TestCase):
    def test_complete_dates_only(self):
        self.assertEqual(c.parse_dates("31 December 2026; Jan. 11, 2027; 2027-02-01"), ["2026-12-31", "2027-01-11", "2027-02-01"])
        self.assertEqual(c.parse_dates("31 February 2027; January 2027; 12/04/27; February 1"), [])
        self.assertEqual(c.parse_dates("Paper Submission Deadline: 2027 March 12"), ["2027-03-12"])

    def test_ranges(self):
        for text, expected in [("7 - 11 December 2026", ("2026-12-07", "2026-12-11")),
                               ("June 20–23, 2027", ("2027-06-20", "2027-06-23")),
                               ("30 May - 3 June 2027", ("2027-05-30", "2027-06-03")),
                               ("June 27 – July 2, 2027", ("2027-06-27", "2027-07-02"))]:
            self.assertEqual(c.parse_date_range(text), expected)

    def test_aoe_expiry_boundary(self):
        self.assertTrue(c.active_until("2026-11-30", datetime(2026, 12, 1, 11, 59, 59, tzinfo=timezone.utc)))
        self.assertFalse(c.active_until("2026-11-30", datetime(2026, 12, 1, 12, tzinfo=timezone.utc)))

    def test_explicit_timestamp_expires_at_its_published_instant(self):
        value = "2026-12-08T17:59:00-05:00"
        self.assertTrue(c.active_until(value, datetime(2026, 12, 8, 22, 58, 59, tzinfo=timezone.utc)))
        self.assertFalse(c.active_until(value, datetime(2026, 12, 8, 22, 59, tzinfo=timezone.utc)))
        self.assertFalse(c.active_until("2026-12-08T17:59:00", NOW))


class Extraction(unittest.TestCase):
    def test_usenix_security_cycles_and_section_aoe(self):
        html = '''<h2>Important Information (AoE)</h2><h3>Cycle 1</h3>
        <ul><li>Mandatory registration (fixed title and authors) due: August 18, 2026</li>
        <li>Paper submissions due: August 25, 2026</li></ul><h3>Cycle 2</h3>
        <ul><li>Mandatory registration due: January 19, 2027</li><li>Paper submissions due: January 26, 2027</li>
        <li>Final papers due: April 20, 2027</li></ul>'''
        found = c.extract_deadlines(c.soup_for(html), 'https://www.usenix.org/conference/usenixsecurity27/call-for-papers')
        self.assertEqual([(d['label'], d['date']) for d in found], [
            ('Abstract registration (Cycle 1)', '2026-08-18'), ('Paper submission (Cycle 1)', '2026-08-25'),
            ('Abstract registration (Cycle 2)', '2027-01-19'), ('Paper submission (Cycle 2)', '2027-01-26')])
        self.assertTrue(all(d['timezone'] == 'AoE' for d in found))

    def test_nsdi_rounds_and_osdi_est_timestamp(self):
        nsdi = '''<p><strong>Spring deadline:</strong></p><ul>
        <li>Paper titles and abstracts due: Thursday, April 16, 2026, 11:59 pm US EDT</li>
        <li>Full paper submissions due: Thursday, April 23, 2026, 11:59 pm US EDT</li></ul>
        <p><strong>Fall deadline:</strong></p><ul><li>Full paper submissions due: September 17, 2026, 11:59 pm US EDT</li></ul>'''
        found = c.extract_deadlines(c.soup_for(nsdi), 'https://www.usenix.org/conference/nsdi27/call-for-papers')
        self.assertEqual([(d['label'], d['date']) for d in found], [
            ('Abstract (Spring round)', '2026-04-16T23:59:00-04:00'), ('Paper submission (Spring round)', '2026-04-23T23:59:00-04:00'),
            ('Paper submission (Fall round)', '2026-09-17T23:59:00-04:00')])
        osdi = '<li>Complete paper submissions due: Tuesday, December 8, 2026, 5:59 pm EST (10:59 pm UTC)</li>'
        self.assertEqual(c.extract_deadlines(c.soup_for(osdi), 'https://www.usenix.org/conference/osdi27/call-for-papers')[0]['date'], '2026-12-08T17:59:00-05:00')

    def test_apwcs_symposium_main_paper_does_not_promote_subordinate_workshop(self):
        html = '<h1>IEEE VTS Asia Pacific Wireless Communications Symposium (APWCS)</h1><p>Paper submission due: 15 June 2026</p><p>Workshop Paper Submission: 20 June 2026</p>'
        found = c.extract_deadlines(c.soup_for(html), 'https://www.apwcs2026.org/cfp')
        self.assertEqual([item['label'] for item in found], ['Paper submission', 'Workshop paper'])

    def test_icufn_banner_with_weekdays(self):
        html = '<div class="location">Obsolete header text</div><h1>ICUFN 2027</h1><div class="m1-date">July 6 (Tue.) - 9 (Fri.), 2027</div><div class="m1-locate">Madrid, Spain</div>'
        found = c.parse_generic_event(html, 'https://icufn.org/', 'IEEE ICUFN', 2027, NOW)
        self.assertEqual((found['startDate'], found['endDate'], found['location']), ('2027-07-06', '2027-07-09', 'Madrid, Spain'))

    def test_apwcs_pdf_duplicated_layers_preserve_event_and_main_submission(self):
        html = c.pdf_html('IEEE VTS APWCS 2026\n2026 IEEE VTS Asia Pacific Wireless Communications Symposium2026 IEEE VTS Asia Pacific Wireless Communications Symposium\nAug. 12(Wed.)-14(Fri.), 2026Aug. 12(Wed.)-14(Fri.), 2026\nSoongsil University, Seoul, KoreaSoongsil University, Seoul, Korea\nPaper submission due: 15 June, 2026')
        event = c.parse_pdf_event(html, 'https://www.apwcs2026.org/assets/apwcs2026_cfp.pdf', {'name': 'IEEE APWCS', 'url': 'https://www.apwcs{year}.org/'}, 2026, NOW)
        self.assertEqual((event['startDate'], event['endDate'], event['location']), ('2026-08-12', '2026-08-14', 'Soongsil University, Seoul, Korea'))
        self.assertEqual([(d['label'], d['date']) for d in event['deadlines']], [('Paper submission', '2026-06-15')])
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

    def test_vtc_fall_wrapped_tutorial_preserves_track_context(self):
        html = '''<p>Regular Paper Submission<br><strong>1 February 2027</strong></p>
        <p style="text-align:center;">Tutorial Proposal<br/>Submission<strong><br/></strong><strong>3 March 2027</strong></p>'''
        found = c.extract_deadlines(c.soup_for(html), "https://events.vtsociety.org/vtc2027-fall/call-for-papers/")
        self.assertEqual([(d["label"], d["date"]) for d in found], [("Paper submission", "2027-02-01"), ("Tutorial proposal", "2027-03-03")])

    def test_tentative_program_requested_in_proposal_is_not_tentative_deadline(self):
        html = '''<h1>Call for Workshop Proposals</h1><h2>Important Dates</h2>
        <p>Workshop Paper Submission: 17 January 2027</p><h2>Proposal Format</h2>
        <ul><li>Planned format: Half-day, Full-day and tentative schedule, including preferred day.</li></ul>'''
        found = c.extract_deadlines(c.soup_for(html), "https://icc2027.ieee-icc.org/authors/call-workshop-proposals")
        self.assertEqual(found[0]["date"], "2027-01-17")
        self.assertNotIn("status", found[0])

    def test_actual_tentative_dates_heading_and_reference_timeline(self):
        for heading in ("Important Dates (tentative)", "Proposed timeline",
                        "The following reference timeline will be confirmed after the workshop proposal decision."):
            with self.subTest(heading=heading):
                html = '<h2>' + heading + '</h2><p>Paper Submission: 1 March 2027</p>'
                self.assertEqual(c.extract_deadlines(c.soup_for(html), "https://example.org/cfp")[0]["status"], "tentative")

    def test_hpsr_reference_paper_timeline_confirmation_in_next_paragraph(self):
        html = '''<h1>Call for Workshop Proposals</h1><p>Workshop Proposal Deadline: 23 November 2026 AoE</p>
        <p>The reference timeline for the workshop paper submission deadlines is as follows:</p>
        <div><p>Workshop Paper Submission: 15 March 2027</p><p>Notification: 12 April 2027</p></div>
        <p>It will be confirmed by the chairs after workshop proposal decision.</p>'''
        found = c.extract_deadlines(c.soup_for(html), "https://hpsr2027.ieee-hpsr.org/authors/call-workshop-proposals")
        self.assertEqual(next(d for d in found if d['label'] == 'Workshop paper')['status'], 'tentative')
        self.assertNotIn('status', next(d for d in found if d['label'] == 'Workshop proposal'))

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

    def test_refreshed_page_replaces_wrong_old_track_label_and_keeps_explicit_zone(self):
        url = "https://example.org/recent-results/"
        previous = {"conferences": [self.conference(deadlines=[
            {"label": "Paper submission", "date": "2027-02-01", "sourceUrl": url},
            {"label": "Recent results paper", "date": "2027-01-01", "sourceUrl": url, "timezone": "AoE"},
        ])]}
        fresh = self.conference(deadlines=[{"label": "Recent results paper", "date": "2027-02-01", "sourceUrl": url}], refreshedDeadlineSources=[url])
        result = c.merge_records({}, previous, [fresh], "conferences", NOW)
        self.assertEqual(len(result[0]["deadlines"]), 1)
        self.assertEqual(result[0]["deadlines"][0]["label"], "Recent results paper")
        self.assertEqual(result[0]["deadlines"][0]["timezone"], "AoE")

    def test_published_shared_workshop_clones_are_removed_even_on_failed_refresh(self):
        common = {"label": "Workshop paper", "date": "2026-12-20", "sourceUrl": "https://example.org/current-workshops/"}
        original = self.conference(deadlines=[common,
            {**common, "label": "Workshop paper (Conference Policies)", "track": "Conference Policies", "sharedDeadline": True},
            {**common, "label": "Workshop paper (AI Networks)", "track": "AI Networks", "sharedDeadline": True},
            {"label": "Workshop paper (Actual CFP)", "track": "Actual CFP", "date": "2026-12-20", "sourceUrl": "https://example.org/cfp.pdf"},
        ])
        for fresh in ([], [original]):
            with self.subTest(refresh=bool(fresh)):
                found = c.merge_records({"conferences": [original]}, {"conferences": [original]}, fresh, "conferences", NOW)
                self.assertEqual([d["label"] for d in found[0]["deadlines"]], ["Workshop paper", "Workshop paper (Actual CFP)"])
                self.assertEqual(len(original["deadlines"]), 4)

    def test_reparsed_published_wrong_date_and_tentative_flag_do_not_survive(self):
        url = "https://example.org/call-for-papers/"
        old = self.conference(deadlines=[{"label": "Paper submission", "date": "2027-03-03", "sourceUrl": url},
                                        {"label": "Workshop paper", "date": "2027-01-17", "status": "tentative", "sourceUrl": url}])
        fresh = self.conference(deadlines=[{"label": "Paper submission", "date": "2027-02-01", "sourceUrl": url},
                                          {"label": "Workshop paper", "date": "2027-01-17", "sourceUrl": url},
                                          {"label": "Tutorial proposal", "date": "2027-03-03", "sourceUrl": url}], refreshedDeadlineSources=[url])
        found = c.merge_records({}, {"conferences": [old]}, [fresh], "conferences", NOW)[0]["deadlines"]
        self.assertEqual(next(d["date"] for d in found if d["label"] == "Paper submission"), "2027-02-01")
        self.assertTrue(all("status" not in d for d in found))


class FakeFetcher:
    def __init__(self, pages, known=None):
        self.now = NOW
        self.pages = pages
        self.called = []
        self.final_urls = {}
        self.known_events = known or {}

    def get(self, url):
        self.called.append(url)
        value = self.pages.get(url, HTTPError(url, 404, "Not Found", {}, None))
        if isinstance(value, Exception):
            raise value
        self.final_urls[url] = url
        return value


class OfficialNavigation(unittest.TestCase):
    def page(self, content):
        return "<main><p>Official conference information for authors and the communications research community.</p>" + content + "</main>"

    def test_rolling_current_edition_is_checked_once(self):
        url = 'https://example.org/'
        html = self.page('<h1>ICUFN 2027</h1><div class="m1-date">July 6 (Tue.) - 9 (Fri.), 2027</div><p>Paper Submission: February 12, 2027</p>')
        fetcher = FakeFetcher({url: html})
        records, report = c.collect_series({'name': 'IEEE ICUFN', 'url': url}, fetcher)
        self.assertEqual(len(records), 1)
        self.assertEqual(report['status'], 'ok')
        self.assertEqual(fetcher.called.count(url), 2)  # discovery and enrichment; real Fetcher caches the response
        self.assertFalse(any(page['status'] == 'unparsed' for page in report['pages']))

    def test_unpublished_next_edition_pdf_is_an_optional_probe(self):
        source = {'name': 'IEEE APWCS', 'url': 'https://apwcs{year}.example.org/', 'metadataUrl': 'https://apwcs{year}.example.org/cfp.pdf'}
        fetcher = FakeFetcher({'https://apwcs2026.example.org/': '<h1>APWCS 2026</h1><header>August 12-14, 2026</header>',
                               'https://apwcs2027.example.org/': '<h1>APWCS 2027 coming soon</h1>'})
        _, report = c.collect_series(source, fetcher)
        pdf = next(page for page in report['pages'] if page['url'] == 'https://apwcs2027.example.org/cfp.pdf')
        self.assertTrue(pdf['optional'])
        self.assertEqual(pdf['status'], 'unannounced')
        self.assertEqual(report['status'], 'ok')

    def test_osdi_prerequisite_and_paper_time_are_preserved(self):
        url = 'https://www.usenix.org/conference/osdi27'
        html = self.page('<li>Abstract registrations due: December 1, 2026, 5:59 pm EST</li><li>Complete paper submissions due: December 8, 2026, 5:59 pm EST</li>')
        fetcher = FakeFetcher({url: html})
        fetcher.now = datetime(2026, 12, 6, tzinfo=timezone.utc)
        event, _ = c.enrich_event({'url': url, 'startDate': '2027-07-07', 'requiresAbstractRegistration': True}, fetcher)
        self.assertIn('기존 등록자만', event['note'])
        self.assertEqual(next(d['date'] for d in event['deadlines'] if d['label'] == 'Paper submission'), '2026-12-08T17:59:00-05:00')

    def test_usenix_year_template_and_old_cfp_links(self):
        self.assertEqual(c.series_url({'url': 'https://www.usenix.org/conference/nsdi{year2}'}, 2028), 'https://www.usenix.org/conference/nsdi28')
        url = 'https://www.usenix.org/conference/nsdi27'
        fetcher = FakeFetcher({url: self.page('<p>Paper Submission: 17 September 2026</p><a href="/conference/nsdi26/call-for-papers">Call for Papers</a>')})
        c.enrich_event({'url': url, 'startDate': '2027-05-11'}, fetcher)
        self.assertNotIn('https://www.usenix.org/conference/nsdi26/call-for-papers', fetcher.called)
        self.assertEqual(c.cfp_links('<a href="/user/login?destination=conference/nsdi27/call-for-papers">Sign In</a>', url), [])

    def test_excluded_workshop_and_special_session_cfps_are_not_requested(self):
        url = 'https://example.org/'
        fetcher = FakeFetcher({url: self.page('<p>Paper Submission: 1 January 2027</p><nav><a href="/call-papers">Call for Papers</a><a href="/call-workshop-papers">Workshop Papers</a><a href="/call-special-sessions">Special Sessions</a></nav>'),
                               url + 'call-papers': self.page('<p>Paper Submission: 1 January 2027</p>')})
        fetcher.conference_cfp_exclusions = ['workshop', 'special-session']
        _, checks = c.enrich_event({'url': url, 'startDate': '2027-05-01'}, fetcher)
        self.assertEqual(fetcher.called, [url, url + 'call-papers'])
        self.assertTrue(all(check['status'] == 'ok' for check in checks))

    def test_original_navigation_and_two_level_authors_hub_are_followed(self):
        home = "https://example.org/"
        pages = {home: self.page("<nav><a href='/authors'>Authors</a></nav>"),
                 home + "authors": self.page("<a href='/call-papers'>Technical Papers</a>"),
                 home + "call-papers": self.page("<p>Paper Submission Deadline: 22 December 2026</p>")}
        fetcher = FakeFetcher(pages)
        event = {"url": home, "startDate": "2027-05-01"}
        result, checks = c.enrich_event(event, fetcher)
        self.assertEqual(result["deadlines"][0]["date"], "2026-12-22")
        self.assertIn(home + "call-papers", fetcher.called)
        self.assertTrue(all("finalUrl" in check for check in checks))

    def test_working_navigation_replaces_only_equivalent_broken_news_alias(self):
        home = "https://example.org/"
        pages = {home: self.page("<nav><a href='/call-papers'>Technical Papers</a></nav><a href='/authors/call-papers'>Call for Papers</a>"),
                 home + "call-papers": self.page("<p>Paper Submission Deadline: 18 December 2026</p>")}
        fetcher = FakeFetcher(pages)
        event, checks = c.enrich_event({"url": home, "startDate": "2027-05-01"}, fetcher)
        self.assertNotIn(home + "authors/call-papers", fetcher.called)
        self.assertEqual(c.source_report({"name": "Test", "url": home}, NOW, 1, pages=checks)["status"], "ok")

    def test_extra_failed_workshop_remains_partial(self):
        home = "https://example.org/"
        pages = {home: self.page("<nav><a href='/call-papers'>Technical Papers</a><a href='/workshop-new'>New workshop</a></nav>"),
                 home + "call-papers": self.page("<p>Paper Submission Deadline: 18 December 2026</p>")}
        fetcher = FakeFetcher(pages)
        event, checks = c.enrich_event({"url": home, "startDate": "2027-05-01"}, fetcher)
        self.assertEqual(c.source_report({"name": "Test", "url": home}, NOW, 1, pages=checks)["status"], "partial")

    def test_optional_unannounced_editions_do_not_fail_working_series(self):
        url = "https://example.org/2027/"
        html = self.page('<script type="application/ld+json">{"@type":"Event","startDate":"2027-05-01","endDate":"2027-05-03","location":{"address":{"addressLocality":"Paris"}}}</script><p>Paper Submission Deadline: 1 January 2027</p>')
        fetcher = FakeFetcher({url: html})
        results, report = c.collect_series({"name": "Test", "url": "https://example.org/{year}/"}, fetcher)
        self.assertEqual(report["status"], "ok")
        self.assertEqual(report["url"], url)
        self.assertTrue(any(page["status"] == "unannounced" and page["optional"] for page in report["pages"]))

    def test_genuine_publisher_403_is_blocked(self):
        url = "https://example.org/cfp"
        fetcher = FakeFetcher({})
        check = c.failed_page(url, fetcher, HTTPError(url, 403, "Forbidden", {}, None))
        report = c.source_report({"name": "Journal", "url": url}, NOW, pages=[check])
        self.assertEqual(report["status"], "blocked")

    def test_www_equivalence_and_vetted_workshop_links(self):
        self.assertTrue(c.official_link("https://www.example.org/cfp", "https://example.org/"))
        self.assertTrue(c.official_link("https://silverbullet9.github.io/infocom-2027-cnc/", "https://infocom2027.ieee-infocom.org/"))
        self.assertFalse(c.official_link("https://silverbullet9.github.io/unrelated/", "https://infocom2027.ieee-infocom.org/"))
        self.assertFalse(c.official_link("https://untrusted.example/cfp", "https://example.org/"))

    def test_real_next_page_is_discovered(self):
        self.assertEqual(c.next_directory_page("<a rel='next' href='?page=2'>Next</a>", "https://example.org/collections"), "https://example.org/collections?page=2")

    def test_conext_public_literals_and_distinct_rounds(self):
        base = "https://conferences.sigcomm.org/co-next/2027/"
        home = '<script src="js/variables.js?updated=20240802"></script><script src="js/app.js?updated=20240802"></script>'
        variables = 'var conference_year = 2027; var conference_location = "Rio de Janeiro, Brazil"; var conference_dates = "December 6-9, 2027 (To be confirmed)";'
        app = 'templateUrl: "partials/cfp.html";'
        fetcher = FakeFetcher({base + "js/variables.js?updated=20240802": variables, base + "js/app.js?updated=20240802": app})
        event, pages = c.conext_event(home, base, 2027, fetcher)
        self.assertEqual(event["dateStatus"], "tentative")
        self.assertEqual(event["startDate"], "2027-12-06")
        self.assertEqual(event["cfpUrls"], [base + "partials/cfp.html"])
        cfp = """<h3>Important Dates</h3><p><b><i>December</i> submission:</b></p><ul>
        <li>Paper Registration: November 27, 2026</li><li>Paper Submission: December 4, 2026</li></ul>
        <p>For papers given the one-shot major revision option:</p><ul><li>Major revision due May 28, 2027</li></ul>
        <p><b><i>June</i> submission:</b></p><ul><li>Paper Registration: May 28, 2027</li><li>Paper Submission: June 4, 2027</li></ul>
        <p>All deadline times are at 23:59 Anywhere on Earth (AoE).</p>"""
        deadlines = c.extract_deadlines(c.soup_for(cfp), base + "partials/cfp.html")
        self.assertEqual([(item["label"], item["date"]) for item in deadlines], [
            ("Abstract registration (December round)", "2026-11-27"), ("Paper submission (December round)", "2026-12-04"),
            ("Abstract registration (June round)", "2027-05-28"), ("Paper submission (June round)", "2027-06-04")])
        self.assertTrue(all(item.get("timezone") == "AoE" for item in deadlines))

    def test_text_pdf_preserves_submission_label_and_date(self):
        html = c.pdf_html("Call for Papers\nPaper submission deadline:\nDecember 29, 2026\nNotification: February 1, 2027")
        result = c.extract_deadlines(c.soup_for(html), "https://example.org/cfp.pdf")
        self.assertEqual(result[0]["date"], "2026-12-29")

    def test_pdf_abbreviated_month_and_wrapped_year(self):
        self.assertEqual(c.parse_dates("20 Dec. 2026"), ["2026-12-20"])
        self.assertEqual(c.parse_dates("20 Dec.2026"), ["2026-12-20"])
        html = c.pdf_html("Workshop CFP\nPaper Submission Deadline: 20 Dec.\n2026\nFinal Paper Submission: TBD")
        result = c.extract_deadlines(c.soup_for(html), "https://example.org/workshop-cfp.pdf")
        self.assertEqual(result[0]["date"], "2026-12-20")
        html = c.pdf_html("IEEE VTC Workshop 7\nSubmit through the website for paper submission. Paper Submission Deadline: 20 Dec. 2026\nFinal Paper Submission: TBD")
        result = c.extract_deadlines(c.soup_for(html), "https://example.org/workshop-cfp.pdf")
        self.assertEqual(result[0]["date"], "2026-12-20")

    def test_empty_main_does_not_hide_real_page_content(self):
        html = '<main></main><section><h1>Official Conference</h1><p>Important Dates: Paper Submission: October 10, 2026.</p></section>'
        self.assertIn("October 10, 2026", c.body_for(c.soup_for(html)).get_text())

    def test_commnet_label_and_date_split_by_br(self):
        html = '<div class="content"><p><span class="datedescr">Paper Submission:</span><br><span class="datedate"><font color="red">October 10, 2026 <!-- October 10, 2025 --></font></span></p></div>'
        result = c.extract_deadlines(c.soup_for(html), "http://www.commnet-conf.org/")
        self.assertEqual(result[0]["date"], "2026-10-10")

    def test_ieee_header_iso_interval(self):
        html = '<h4 class="fw-normal my-4"><time datetime="2027-05-30T08:00:00-04:00/2027-06-03T08:00:00-04:00">30 May - 3 June 2027</time></h4>'
        event = c.parse_generic_event(html, "https://icc2027.ieee-icc.org/", "IEEE ICC", 2027, NOW)
        self.assertEqual((event["startDate"], event["endDate"]), ("2027-05-30", "2027-06-03"))

    def test_ieee_updated_heading_level_keeps_dates_and_official_city(self):
        html = '<div class="intro"><h1>IEEE ICC 2027</h1><h2 class="h3 fw-normal">Washington, DC, USA</h2><h3 class="h4"><time datetime="2027-05-30T08:00:00-04:00/2027-06-03T08:00:00-04:00">30 May - 3 June 2027</time></h3></div>'
        event = c.parse_generic_event(html, 'https://icc2027.ieee-icc.org/', 'IEEE ICC', 2027, NOW)
        self.assertEqual((event['startDate'], event['endDate'], event['location']), ('2027-05-30', '2027-06-03', 'Washington, DC, USA'))

    def test_aside_dates_and_provisional_deadline_are_preserved(self):
        html = '<main>Workshop scope</main><aside class="date-box"><p>Author deadlines are provisional.</p><dl><div><dt>Paper submission</dt><dd><time datetime="2026-12-29">December 29, 2026</time></dd></div></dl></aside>'
        result = c.extract_deadlines(c.soup_for(html), "https://example.org/cfp")
        self.assertEqual(result[0]["date"], "2026-12-29")
        self.assertEqual(result[0]["status"], "tentative")

    def test_final_information_and_slides_are_not_paper_deadlines(self):
        html = '<div><h4>Submission of Final Information</h4><time>2 April 2027</time></div><p>Slides Submission: 22 March 2027</p><p>Paper Submission Deadline: 30 October 2026</p>'
        result = c.extract_deadlines(c.soup_for(html), "https://example.org/authors")
        self.assertEqual([(item["label"], item["date"]) for item in result], [("Paper submission", "2026-10-30")])

    def test_special_session_actual_title_overrides_misleading_tutorial_url(self):
        html = '<h1>Call for Special Sessions</h1><p>Paper submission deadline: 31 January 2027</p>'
        result = c.extract_deadlines(c.soup_for(html), "https://example.org/call-tutorial-proposals")
        self.assertEqual(result[0]["label"], "Special session paper")

    def test_combined_tutorial_page_retains_explicit_workshop_paper(self):
        html = '<h1>Call for Workshops and Tutorials</h1><p>Workshop and Tutorial Paper Submission Deadline: 14 February 2027</p>'
        result = c.extract_deadlines(c.soup_for(html), "https://example.org/authors/call-workshops-and-tutorials")
        self.assertEqual(result[0]["label"], "Workshop paper")

    def test_workshop_pdf_is_not_the_main_conference_track(self):
        html = c.pdf_html('IEEE 105th Vehicular Technology Conference\n20-23 June 2027\nResilience FOR and THROUGH Integrated Networks\nThis workshop focuses on resilience.\nPaper Submission: 20 December 2026')
        result = c.extract_deadlines(c.soup_for(html), "https://example.org/VTC-27-CFP.pdf")
        self.assertTrue(result[0]["label"].startswith("Workshop paper"))

    def test_infocom_abstract_due_and_anywhere_on_earth_zone(self):
        html = '<p>Abstract Due: Friday, 24 July 2026 (11:59 p.m. AOE)</p><p>Full Paper Due: Friday, 31 July 2026 (11:59 p.m. AOE)</p>'
        result = c.extract_deadlines(c.soup_for(html), "https://example.org/call-papers")
        self.assertEqual([(item["label"], item["date"], item["timezone"]) for item in result], [('Abstract', '2026-07-24', 'AoE'), ('Paper submission', '2026-07-31', 'AoE')])

    def test_equal_date_keeps_detail_page_explicit_timezone(self):
        home = "https://example.org/"
        pages = {home: self.page("<p>Paper Submission: 1 January 2027</p><nav><a href='/call-papers'>Call for Papers</a></nav>"),
                 home + "call-papers": self.page("<p>Paper Submission: 1 January 2027 AoE</p>")}
        event, _ = c.enrich_event({"url": home, "startDate": "2027-05-01"}, FakeFetcher(pages))
        self.assertEqual(event["deadlines"][0]["timezone"], "AoE")

    def test_equal_date_keeps_detail_page_tentative_status(self):
        home = "https://example.org/"
        pages = {home: self.page("<p>Workshop Paper Submission: 7 March 2027</p><nav><a href='/call-workshop-papers'>Workshop papers</a></nav>"),
                 home + "call-workshop-papers": self.page("<h1>Call for Workshop Papers</h1><p>Proposed timeline</p><p>Paper Submission: 7 March 2027</p>")}
        event, _ = c.enrich_event({"url": home, "startDate": "2027-05-01"}, FakeFetcher(pages))
        self.assertEqual(event["deadlines"][0]["status"], "tentative")

    def test_unparsed_same_page_warning_is_not_a_superseded_alias(self):
        url = "https://example.org/"
        fetcher = FakeFetcher({})
        pages = [c.page_check(url, fetcher, count=1), c.page_check(url, fetcher, "unparsed", message="Scan limit reached")]
        self.assertEqual(c.source_report({"name": "Test", "url": url}, NOW, pages=pages)["status"], "partial")

    def test_optional_401_preserves_access_restriction_status(self):
        url = "https://example.org/2028/"
        page = c.failed_page(url, FakeFetcher({}), HTTPError(url, 401, "Unauthorized", {}, None), optional=True)
        self.assertEqual(page["status"], "blocked")
        self.assertTrue(page["optional"])

    def test_official_workshop_hub_keeps_allowlisted_nonkeyword_labels(self):
        html = '<a href="https://silverbullet9.github.io/infocom-2027-cnc/">Cloud-Network Convergence (CNC)</a><a href="https://indsocws-pixel.github.io/doict-indsoc/">DOICT-IndSoc: Fusion of Technologies</a>'
        links = c.cfp_links(html, "https://infocom2027.ieee-infocom.org/call-workshop-papers")
        self.assertEqual(len(links), 2)
        self.assertTrue(all(link["family"] == "workshop" for link in links))

    def test_linked_workshop_scope_uses_verified_common_deadline(self):
        home = "https://example.org/"
        pages = {home: self.page('<p>Workshop Paper Submission: 12 September 2026</p><a href="/workshop-ai">Workshop on AI</a>'),
                 home + 'workshop-ai': self.page('<h1>Workshop on AI</h1><p>This workshop studies wireless networks and communications systems.</p>')}
        event, checks = c.enrich_event({'url': home, 'startDate': '2026-12-17'}, FakeFetcher(pages))
        self.assertEqual([(item['label'], item['date']) for item in event['deadlines']], [('Workshop paper', '2026-09-12')])
        self.assertFalse(any(item.get('sharedDeadline') for item in event['deadlines']))
        scope_check = next(check for check in checks if check['url'].endswith('workshop-ai'))
        self.assertEqual(scope_check['recordsFound'], 0)
        self.assertIn(home, scope_check['message'])
        self.assertTrue(all(check['status'] == 'ok' for check in checks))

    def test_workshop_policy_navigation_is_not_a_cfp_track(self):
        home = "https://example.org/"
        html = self.page('<p>Workshop Paper Submission: 20 December 2026</p><nav><a href="/workshops/conference-policies/">Conference Policies</a></nav><a href="/workshop-ai">Workshop on AI</a>')
        self.assertEqual([link['url'] for link in c.cfp_links(html, home)], [home + 'workshop-ai'])
        pages = {home: html, home + 'workshop-ai': self.page('<h1>Workshop on AI</h1><p>Paper Submission: 22 December 2026</p>')}
        event, checks = c.enrich_event({'url': home, 'startDate': '2027-06-20'}, FakeFetcher(pages))
        self.assertEqual(len(event['deadlines']), 2)
        self.assertTrue(any(item.get('track') == 'Workshop on AI' for item in event['deadlines']))
        self.assertFalse(any('Policies' in item['label'] for item in event['deadlines']))

    def test_verified_event_without_a_public_cfp_is_not_a_parser_failure(self):
        home = "https://example.org/"
        event, checks = c.enrich_event({'url': home, 'startDate': '2027-05-01'}, FakeFetcher({home: self.page('<h1>Invited talks program</h1><p>Speakers and session times will be listed here.</p><h2>Important Dates</h2><p>Conference Begins: 1 May 2027</p>')}))
        self.assertEqual(event['submissionStatus'], 'not-published')
        self.assertTrue(all(check['status'] == 'ok' for check in checks))

    def test_diagnostic_redirect_identifiers_are_not_published(self):
        url = "https://www.nature.com/collections/test?type=collection&page=2&error=cookies_not_supported&code=temporary-id"
        self.assertEqual(c.public_url(url), "https://www.nature.com/collections/test?type=collection&page=2")
        self.assertEqual(c.public_url("https://example.org/js/app.js?updated=20240802"), "https://example.org/js/app.js?updated=20240802")

    def test_journal_collection_generic_submission_deadline(self):
        html = '<main><h1>Wi-Fi 8 and beyond</h1><p>Submission deadline: 15 February 2027</p><h2>Scope</h2><p>Wireless LAN and IEEE 802.11.</p></main>'
        issue = c.parse_issue(html, {"url": "https://www.nature.com/collections/test"}, {"journal": "npj Wireless Technology", "publisher": "Springer Nature"}, NOW)
        self.assertEqual(issue["deadline"], "2027-02-15")

    def test_call_for_workshop_is_not_all_deadlines_aoe(self):
        html = '<h2>Technical Papers</h2><p>Paper Submission: 18 December 2026</p><h2>Call for Workshop Proposals</h2><p>Proposal Deadline: 23 November 2026 AoE</p>'
        result = c.extract_deadlines(c.soup_for(html), "https://example.org/authors")
        main = next(item for item in result if item["label"] == "Paper submission")
        self.assertNotIn("timezone", main)

    def test_authors_sections_preserve_main_wip_workshop_and_experience(self):
        html = '<h2>Technical Papers</h2><p>Paper Submission: 3 December 2026</p><h2>Work-in-progress papers</h2><p>Paper Submission: 5 October 2026</p><h2>Workshops</h2><p>Paper Submission: 7 March 2027</p><h2>Experience Session Papers</h2><p>Paper Submission: 15 December 2026</p>'
        result = c.extract_deadlines(c.soup_for(html), "https://example.org/authors")
        self.assertEqual({(item["label"], item["date"]) for item in result}, {
            ("Paper submission", "2026-12-03"), ("Work-in-progress paper", "2026-10-05"),
            ("Workshop paper", "2027-03-07"), ("Experience session paper", "2026-12-15")})

    def test_demo_page_does_not_produce_a_main_paper_deadline(self):
        result = c.extract_deadlines(c.soup_for('<h1>Call for Demo Papers</h1><p>Paper Submission: 31 January 2027</p>'), "https://example.org/authors/call-demo-papers")
        self.assertEqual(result[0]["label"], "Poster / Demo")


class JournalSources(unittest.TestCase):
    def test_monitor_uses_nonempty_article_and_does_not_treat_regular_scope_as_issue(self):
        html = '<main></main><article></article><article><h1>IEEE Transactions on Mobile Computing</h1><p>' + 'Regular rolling submissions cover wireless LAN research. ' * 5 + '</p></article>'
        source = {'kind': 'monitor-home', 'url': 'https://example.org/tm', 'identityPattern': 'Transactions on Mobile Computing', 'candidatePathPattern': '/tm/'}
        self.assertIn('Regular rolling', c.body_for(c.soup_for(html)).get_text())
        self.assertEqual(c.issue_candidates(html, source, NOW), ([], []))
        with self.assertRaises(ValueError):
            c.issue_candidates('<h1>Transactions on Mobile Computing</h1>', source, NOW)

    def test_monitor_secondary_index_only_follows_owned_special_calls(self):
        source = {'name': 'TMC', 'journal': 'Transactions on Mobile Computing', 'publisher': 'IEEE', 'kind': 'monitor-home', 'url': 'https://example.org/tm/regular', 'identityPattern': 'Transactions on Mobile Computing', 'candidatePathPattern': '/tm/', 'additionalIndexes': ['https://example.org/calls']}
        context = '<p>Transactions on Mobile Computing. ' + 'Official publication information. ' * 6 + '</p>'
        pages = {source['url']: context, 'https://example.org/calls': '<main>' + context + '</main><div><a href="/tm/regular">Call for Papers</a><a href="/other/new">Special Issue</a><a href="/tm/new">Special Issue on WLAN</a></div>', 'https://example.org/tm/new': '<h1>Special Issue on WLAN</h1><p>Paper Submission: 1 February 2027</p><p>Scope: wireless LAN and IEEE 802.11.</p>'}
        fetcher = FakeFetcher(pages)
        issues, report, _ = c.collect_journal(source, fetcher)
        self.assertEqual(len(issues), 1)
        self.assertEqual(fetcher.called.count(source['url']), 1)
        self.assertNotIn('https://example.org/other/new', fetcher.called)
        self.assertEqual(report['status'], 'ok')

    def test_access_explicit_empty_statement_does_not_follow_published_archive(self):
        source = {'kind': 'linked-cfp', 'url': 'https://example.org/sections/', 'section': 'Open Special Sections', 'emptyPattern': 'no Special Sections open for article submission', 'candidatePathPattern': '/sections/.+'}
        html = '<h2>Open Special Sections</h2><p>There are currently no Special Sections open for article submission.</p><h2>Published Special Sections</h2><a href="/sections/wlan">WLAN</a>'
        self.assertEqual(c.issue_candidates(html, source, NOW), ([], []))

    def test_iot_upcoming_skips_commented_list_and_stops_at_closed_heading(self):
        source = {'kind': 'linked-cfp', 'url': 'https://example.org/issues', 'section': 'Upcoming Special Issues', 'sectionTag': 'h4', 'candidatePathPattern': '/files/.*\\.pdf$'}
        html = '<h4>Upcoming Special Issues</h4><ul><!--<a href="/files/comment.pdf">Old</a>--></ul><ul><li><a href="/files/open.pdf">Industrial Networks</a></li></ul><h4>Closed Special Issues</h4><a href="/files/closed.pdf">Closed</a>'
        candidates, _ = c.issue_candidates(html, source, NOW)
        self.assertEqual([item['url'] for item in candidates], ['https://example.org/files/open.pdf'])

    def test_duplicate_pdf_icon_and_title_share_authoritative_closed_card_deadline(self):
        source = {'kind': 'linked-cfp', 'url': 'https://example.org/calls', 'section': 'Current Calls', 'candidatePathPattern': '/files/.*\\.pdf$'}
        html = '<h2>Current Calls</h2><article><div><a href="/files/one.pdf"><img src="pdf.png"></a></div><div><h3><a href="https://example.org/files/one.pdf">Wireless Networks</a></h3><p>Deadline: 1 November 2026</p></div></article>'
        candidates, closed = c.issue_candidates(html, source, NOW)
        self.assertEqual(candidates, [])
        self.assertEqual(closed, ['example.org/files/one.pdf'])

    def test_jcn_inline_title_and_initial_deadline_are_separate_from_revision(self):
        source = {'kind': 'direct-cfp', 'journal': 'Journal of Communications and Networks', 'publisher': 'KICS', 'titleSelector': 'p.other'}
        html = '<h1>Call for Papers</h1><p class="other">Wireless LAN Networking</p><p>Scope: IEEE 802.11 and Wi-Fi.</p><p>Paper Submission: 15 March 2027</p><p>Revised Paper Submission: 15 June 2027</p><p>Final Manuscripts Due: 31 July 2027</p>'
        item = c.parse_issue(html, {'url': 'https://example.org/cfp'}, source, NOW)
        self.assertEqual((item['title'], item['deadline']), ('Wireless LAN Networking', '2027-03-15'))

    def test_kics_board_identity_pagination_and_regular_call_exclusion(self):
        url = 'https://www.kics.or.kr/html/?pmode=BBBS0000300099'
        source = {'kind': 'kics-board', 'url': url}
        html = '<form id="actForm" action="?pmode=BBBS0000300099&smode=view"></form><a class="btnTitle" seq="4077">Special Issue on Networks</a><a class="btnTitle" seq="3022">Special Issue on Wireless LAN</a><a class="btnTitle" seq="999">Call for Survey and Tutorial Papers</a><a data-page="1">1</a><a data-page="2">2</a>'
        candidates, _ = c.issue_candidates(html, source, NOW)
        self.assertEqual(len({c.canonical(item['url']) for item in candidates}), 2)
        self.assertEqual(c.next_directory_page(html, url), url + '&page=2')
        self.assertEqual(c.canonical(candidates[0]['url']), c.canonical('https://kics.or.kr/html/?seq=4077&smode=view&pmode=BBBS0000300099'))

    def test_kics_attachment_uses_official_post_and_keeps_bulletin_source(self):
        url = 'https://www.kics.or.kr/html/?pmode=BBBS0000300099'
        detail_url = url + '&smode=view&seq=1993'
        html = '<div class="v_txt"><img src="cfp.png"><a class="btnDownload" fnm="official.pdf" fseq="2297" href="javascript:;">CFP.pdf</a></div>'
        action, form = c.kics_pdf_attachment(html, detail_url)
        self.assertEqual(form, {'fileSeq': '2297'})
        self.assertIn('fn=FileDownloadSeq&bseq=1993', action)
        source = {'name': 'ICT Express', 'journal': 'ICT Express', 'publisher': 'KICS', 'kind': 'kics-board', 'url': url, 'contentSelector': '.v_txt'}
        fetcher = FakeFetcher({url: '<form id="actForm" action="?pmode=BBBS0000300099&smode=view"></form><a class="btnTitle" seq="1993">Special Issue on Wireless LAN</a>', detail_url: html})
        with patch.object(fetcher, 'post', create=True, return_value=c.pdf_html('Special Issue on Wireless LAN\nScope\nIEEE 802.11 networks.\nImportant Dates\nManuscript Submission Deadline: 1 February 2027')) as post:
            items, report, _ = c.collect_journal(source, fetcher)
        post.assert_called_once_with(action, form)
        self.assertEqual(items[0]['url'], detail_url)
        self.assertEqual(report['pages'][-1]['url'], detail_url)
        self.assertEqual(report['status'], 'ok')

    def test_image_only_cfp_is_not_a_successful_zero_match(self):
        url = 'https://www.kics.or.kr/html/?pmode=BBBS0000300099'
        source = {'name': 'ICT Express', 'journal': 'ICT Express', 'publisher': 'KICS', 'kind': 'kics-board', 'url': url, 'contentSelector': '.v_txt'}
        fetcher = FakeFetcher({url: '<form id="actForm" action="?pmode=BBBS0000300099&smode=view"></form><a class="btnTitle" seq="1993">Special Issue on Networks</a>', url + '&smode=view&seq=1993': '<div class="v_txt"><img src="cfp.png"></div>'})
        items, report, _ = c.collect_journal(source, fetcher)
        self.assertEqual(items, [])
        self.assertEqual(report['status'], 'partial')
        self.assertIn('Image-only CFP', report['pages'][-1]['message'])

    def test_download_post_is_limited_to_exact_readonly_action_and_cached_by_body(self):
        fetcher = c.Fetcher(NOW)
        action = 'https://www.kics.or.kr/html/?pmode=BBBS0000300099&smode=ajax&fn=FileDownloadSeq&bseq=1993'
        with patch.object(fetcher, 'get', return_value='PDF') as get:
            self.assertEqual(fetcher.post(action, {'fileSeq': '2297'}), 'PDF')
            get.assert_called_once_with(action, form={'fileSeq': '2297'})
        for target, form in [(action.replace('FileDownloadSeq', 'Delete'), {'fileSeq': '2297'}), (action.replace('kics.or.kr', 'other.org'), {'fileSeq': '2297'}), (action, {'fileSeq': '2297', 'delete': '1'})]:
            with self.assertRaises(ValueError):
                fetcher.post(target, form)
        fetcher.cache[action] = 'GET value'
        fetcher.cache[('POST', action, (('fileSeq', '2297'),))] = 'first PDF'
        fetcher.cache[('POST', action, (('fileSeq', '2298'),))] = 'second PDF'
        self.assertEqual(fetcher.get(action), 'GET value')
        self.assertEqual(fetcher.post(action, {'fileSeq': '2297'}), 'first PDF')
        self.assertEqual(fetcher.post(action, {'fileSeq': '2298'}), 'second PDF')

    def test_icoin_weekday_banner_and_official_cfp(self):
        self.assertEqual(c.parse_date_range('JAN. 13 WED. - 15 FRI. 2027'), ('2027-01-13', '2027-01-15'))
        result = c.extract_deadlines(c.soup_for('<h2>Important Dates</h2><p>Paper Submission Deadline (firm): October 23, 2026</p><p>Final Paper Submission: December 5, 2026</p>'), 'https://icoin.org/about_info')
        self.assertEqual([(item['label'], item['date']) for item in result], [('Paper submission', '2026-10-23')])

    def test_generic_pdf_link_uses_card_or_explicit_pdf_issue_heading(self):
        source = {'name': 'IEEE TVT', 'journal': 'IEEE Transactions on Vehicular Technology', 'publisher': 'IEEE',
                  'url': 'https://example.org/cfp', 'kind': 'linked-cfp', 'candidatePathPattern': r'/files/.*\.pdf$'}
        html = '<article><h3>Special Issue on Wireless Mobility</h3><a href="/files/cfp.pdf">Download PDF</a><p>Deadline: 15 January 2027</p></article>'
        candidates, _ = c.issue_candidates(html, source, NOW)
        self.assertEqual(candidates[0]['title'], 'Special Issue on Wireless Mobility')
        body = c.pdf_html('IEEE Transactions on Vehicular Technology\nSpecial Issue on Wireless LAN Mobility\nScope\nIEEE 802.11 networks.\nImportant Dates\nManuscript Submission Deadline: 15 January 2027')
        issue = c.parse_issue(body, {'url': 'https://example.org/files/cfp.pdf', 'title': 'CFP'}, source, NOW)
        self.assertEqual(issue['title'], 'Special Issue on Wireless LAN Mobility')
        missing = c.pdf_html('IEEE Transactions on Vehicular Technology\nScope\nIEEE 802.11 networks.\nImportant Dates\nManuscript Submission Deadline: 15 January 2027')
        self.assertIsNone(c.parse_issue(missing, {'url': 'https://example.org/files/cfp.pdf', 'title': 'Download PDF'}, source, NOW))

    def test_linked_open_pdf_is_filtered_by_wlan_scope_and_extension(self):
        url = 'https://example.org/cfp'
        pdf = 'https://example.org/files/open.pdf?download=1'
        source = {'name': 'IEEE TVT', 'journal': 'IEEE Transactions on Vehicular Technology', 'publisher': 'IEEE',
                  'url': url, 'kind': 'linked-cfp', 'section': 'Open Call for Papers', 'candidatePathPattern': r'/files/.*\.pdf$', 'mandatory': True}
        listing = '<h2>Open Call for Papers</h2><article><h3><a href="/files/open.pdf?download=1">Special Issue on Wireless Mobility</a></h3><p>Deadline: 15 January 2027</p></article><h2>Past Special Sections</h2><article><h3><a href="/files/past.pdf">Old WLAN Issue</a></h3><p>Deadline: 1 February 2027</p></article>'
        detail = c.pdf_html('Special Issue on Wireless Mobility\nScope\nThis issue covers IEEE 802.11 and wireless LAN mobility.\nImportant Dates\nManuscript Submission Deadline: 1 November 2026\nFinal Manuscripts Due: 1 March 2027\nGuest Editors\nAn editor biography.')
        fetcher = FakeFetcher({url: listing, pdf: detail})
        issues, report, _ = c.collect_journal(source, fetcher)
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]['deadline'], '2027-01-15')
        self.assertEqual(issues[0]['deadlineSourceUrl'], url)
        self.assertIn('IEEE 802.11', issues[0]['matchedKeywords'])
        self.assertNotIn('https://example.org/files/past.pdf', fetcher.called)
        self.assertEqual((report['status'], report['sourceType'], report['mandatory']), ('ok', 'journal', True))

    def test_closed_tce_home_extension_does_not_follow_old_pdfs(self):
        source = {'name': 'IEEE TCE', 'journal': 'IEEE Transactions on Consumer Electronics', 'publisher': 'IEEE',
                  'url': 'https://example.org/tce', 'kind': 'linked-cfp', 'candidatePathPattern': r'/Approved_CFP/.*\.pdf$'}
        html = '<p><a href="/Approved_CFP/one.pdf">Special Section: Consumer Networks</a> ends on <span style="text-decoration: line-through;">January 31, 2027</span> November 15, 2026</p><a href="/guidelines/template.pdf">Special Section Template</a>'
        fetcher = FakeFetcher({source['url']: html})
        issues, report, closed = c.collect_journal(source, fetcher)
        self.assertEqual(issues, [])
        self.assertEqual(closed, ['example.org/Approved_CFP/one.pdf'])
        self.assertEqual(fetcher.called, [source['url']])
        self.assertEqual(report['status'], 'ok')

    def test_pdf_editor_biography_is_not_a_wlan_scope_match(self):
        source = {'journal': 'IEEE TVT', 'publisher': 'IEEE'}
        body = c.pdf_html('Special Issue on Underwater Vehicles\nScope\nThis issue concerns underwater edge intelligence.\nGuest Editors\nThe editor also studies Wi-Fi and WLAN.\nImportant Dates\nManuscript Submission Deadline: 15 December 2026')
        issue = c.parse_issue(body, {'url': 'https://example.org/underwater.pdf', 'title': 'Underwater Vehicles'}, source, NOW)
        self.assertIsNone(issue)

    def test_direct_cfp_uses_special_issue_title_and_original_submission(self):
        html = '<h1>IEEE Transactions on Networking Call for Papers</h1><h2>Special Issue on Wi-Fi Networks</h2><h3>Important Dates</h3><p>Paper Submission: 15 January 2027</p><p>Final Manuscripts Due: 15 May 2027</p><h3>Scope</h3><p>IEEE 802.11 networks.</p><h3>Guest Editors</h3>'
        issue = c.parse_issue(html, {'url': 'https://example.org/cfp'}, {'kind': 'direct-cfp', 'journal': 'IEEE TNET', 'publisher': 'IEEE'}, NOW)
        self.assertEqual(issue['title'], 'Special Issue on Wi-Fi Networks')
        self.assertEqual(issue['deadline'], '2027-01-15')


class Exclusions(unittest.TestCase):
    def setUp(self):
        self.policy = json.loads((SCRIPT.parents[1] / 'config' / 'sources.json').read_text(encoding='utf-8'))['exclusions']

    def test_all_requested_series_and_publishers_match_varied_evidence(self):
        for acronym in ('ICBC', 'HPSR', 'LatinIoT', 'NetSoft', 'MeditCom', 'CTW', 'HEALTHCOM'):
            self.assertTrue(c.exclusion_reason({'url': f'https://{acronym.lower()}2028.example.org/'}, self.policy))
        self.assertTrue(c.exclusion_reason({'url': 'https://www.comsoc.org/conferences-events/ieee-international-conference-high-performance-switching-and-routing-2028'}, self.policy))
        self.assertTrue(c.exclusion_reason({'publisher': 'MDPI'}, self.policy))
        self.assertTrue(c.exclusion_reason({'url': 'https://www.mdpi.com/journal/new/special_issues/x'}, self.policy))
        self.assertFalse(c.exclusion_reason({'acronym': 'IEEE ICMLCN 2027'}, self.policy))
        self.assertFalse(c.exclusion_reason({'acronym': 'IEEE APWCS 2027'}, self.policy))

    def test_new_series_and_journal_are_precise_without_blocking_nsdi_or_ieee(self):
        for record in ({'url': 'https://www.usenix.org/conference/osdi28'}, {'url': 'https://www.usenix.org/conference/usenixsecurity28'},
                       {'name': 'USENIX Security 2028'}, {'name': 'IEEE SmartGridComm 2028'},
                       {'url': 'https://www.comsoc.org/conferences-events/ieee-international-conference-communications-control-and-computing-technologies-smart-grids-2028'},
                       {'journal': 'IEEE Open Journal of the Communications Society'}, {'name': 'IEEE OJ-COMS · New Wi-Fi special issue'},
                       {'url': 'https://www.comsoc.org/publications/journals/ieee-ojcoms/cfp/new?x=1#scope'}):
            self.assertTrue(c.exclusion_reason(record, self.policy), record)
        for record in ({'url': 'https://www.usenix.org/conference/nsdi28'}, {'name': 'USENIX NSDI 2028'},
                       {'publisher': 'IEEE', 'journal': 'IEEE Journal on Selected Areas in Communications'},
                       {'journal': 'IEEE Transactions on Network Science and Engineering'},
                       {'title': 'A comparison with IEEE OJ-COMS', 'journal': 'IEEE Network'},
                       {'url': 'https://www.comsoc.org/publications/journals/ieee-ojcoms-other/cfp'},
                       {'url': 'https://www.comsoc.org.evil.test/publications/journals/ieee-ojcoms/cfp'}):
            self.assertFalse(c.exclusion_reason(record, self.policy), record)

    def test_removed_journal_cannot_reappear_from_stored_records_or_diagnostics(self):
        url = 'https://www.comsoc.org/publications/journals/ieee-ojcoms/cfp/new'
        issue = {'id': 'ojcoms', 'journal': 'IEEE Open Journal of the Communications Society', 'publisher': 'IEEE', 'url': url, 'deadline': '2027-12-31'}
        snapshot = {'specialIssues': [issue], 'sources': [{'name': 'IEEE OJ-COMS', 'url': url, 'status': 'blocked', 'pages': []}], 'closedIssueUrls': [c.canonical(url)]}
        self.assertEqual(c.merge_records(snapshot, snapshot, [issue], 'specialIssues', NOW, exclusions=self.policy), [])
        filtered = c.filtered_catalog(snapshot, self.policy, NOW)
        self.assertEqual((filtered['specialIssues'], filtered['sources'], filtered['closedIssueUrls']), ([], [], []))
        config = {'exclusions': self.policy, 'conferenceDirectories': [], 'conferenceSeries': [],
                  'journalDirectories': [{'name': 'IEEE OJ-COMS', 'journal': issue['journal'], 'publisher': 'IEEE', 'kind': 'comsoc', 'url': url}]}
        fetcher = FakeFetcher({}); fetcher.requests = 0
        with tempfile.TemporaryDirectory() as directory, patch.object(c, 'ROOT', Path(directory)), patch.object(c, 'Fetcher', return_value=fetcher), patch.object(c, 'read_json', side_effect=lambda path: config if path.name == 'sources.json' else snapshot):
            result = c.run(NOW, output=Path(directory) / 'audit.json')
        self.assertEqual(fetcher.called, [])
        self.assertEqual(result['specialIssues'], [])

    def test_excluded_directory_cards_never_request_detail_and_pagination_continues(self):
        url = 'https://www.comsoc.org/conferences-events/search'
        blocked = 'https://www.comsoc.org/conferences-events/opaque-title'
        next_url = url + '?page=1'
        allowed = 'https://www.comsoc.org/conferences-events/ieee-icc-2027'
        fetcher = FakeFetcher({url: f'<article class="node--type-event"><h6><a href="{blocked}">IEEE HPSR 2027</a></h6></article><li class="pager__item--next"><a href="{next_url}">Next</a></li>',
                               next_url: f'<article class="node--type-event"><h6><a href="{allowed}">IEEE ICC 2027</a></h6></article>', allowed: '<h1>Dates pending</h1>'})
        fetcher.exclusions = self.policy
        c.collect_directory({'name': 'ComSoc', 'url': url, 'maxPages': 2}, fetcher)
        self.assertNotIn(blocked, fetcher.called)
        self.assertIn(next_url, fetcher.called)
        self.assertIn(allowed, fetcher.called)

    def test_previous_seed_and_fresh_cannot_resurrect_exclusions(self):
        record = {'id': 'hpsr-2027', 'acronym': 'IEEE HPSR 2027', 'name': 'HPSR', 'url': 'https://hpsr2027.ieee-hpsr.org/', 'startDate': '2027-05-01', 'endDate': '2027-05-03', 'deadlines': []}
        self.assertEqual(c.merge_records({'conferences': [record]}, {'conferences': [record]}, [record], 'conferences', NOW, exclusions=self.policy), [])
        issue = {'id': 'mdpi', 'publisher': 'MDPI', 'url': 'https://www.mdpi.com/x', 'deadline': '2027-12-31'}
        self.assertEqual(c.merge_records({'specialIssues': [issue]}, {'specialIssues': [issue]}, [issue], 'specialIssues', NOW, exclusions=self.policy), [])

    def test_live_run_does_not_recheck_excluded_known_records_or_sources(self):
        event = {'id': 'hpsr-2027', 'acronym': 'HPSR 2027', 'url': 'https://hpsr2027.ieee-hpsr.org/', 'endDate': '2027-05-03'}
        issue = {'id': 'mdpi', 'publisher': 'MDPI', 'url': 'https://www.mdpi.com/x', 'deadline': '2027-12-31'}
        snapshot = {'conferences': [event], 'specialIssues': [issue], 'sources': [{'name': 'MDPI', 'url': issue['url'], 'status': 'blocked', 'pages': []}]}
        config = {'exclusions': self.policy, 'conferenceDirectories': [], 'conferenceSeries': [{'name': 'HPSR', 'url': event['url']}], 'journalDirectories': [{'name': 'MDPI', 'publisher': 'MDPI', 'url': issue['url']}]}
        fetcher = FakeFetcher({}); fetcher.requests = 0
        with tempfile.TemporaryDirectory() as directory, patch.object(c, 'ROOT', Path(directory)), patch.object(c, 'Fetcher', return_value=fetcher), patch.object(c, 'read_json', side_effect=lambda path: config if path.name == 'sources.json' else snapshot):
            catalog = c.run(NOW, output=Path(directory) / 'audit.json')
        self.assertEqual(fetcher.called, [])
        self.assertEqual(catalog['conferences'], [])
        self.assertEqual(catalog['specialIssues'], [])
        self.assertEqual(catalog['sources'], [])
        self.assertEqual(catalog['exclusions'], self.policy)

    def test_offline_diagnostics_remove_excluded_pages_and_failure(self):
        source = {'name': 'ComSoc', 'url': 'https://www.comsoc.org/conferences-events/search', 'status': 'partial', 'pages': [
            {'url': 'https://icc2027.ieee-icc.org/', 'finalUrl': 'https://icc2027.ieee-icc.org/', 'status': 'ok', 'optional': False},
            {'url': 'https://hpsr2027.ieee-hpsr.org/', 'finalUrl': 'https://hpsr2027.ieee-hpsr.org/', 'status': 'blocked', 'optional': False}]}
        result = c.filtered_catalog({'sources': [source], 'closedIssueUrls': ['mdpi.com/x']}, self.policy, NOW)
        self.assertEqual(result['sources'][0]['status'], 'ok')
        self.assertEqual(len(result['sources'][0]['pages']), 1)
        self.assertEqual(result['closedIssueUrls'], [])


if __name__ == "__main__":
    unittest.main()
