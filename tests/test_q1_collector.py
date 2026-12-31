"""Independent Q1 view: evidence, topic scope, closure and failure retention."""
import importlib.util
import json
from pathlib import Path
from datetime import datetime, timezone
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("q1_collector", Path(__file__).resolve().parents[1] / "scripts/update_data.py")
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)
NOW = datetime(2027, 1, 1, tzinfo=timezone.utc)
SOURCE = {"name": "IEEE Network", "journal": "IEEE Network", "publisher": "IEEE", "url": "https://example.org/cfp", "kind": "direct-cfp"}
RANKS = {"jcrEdition": 2026, "jifYear": 2025, "checkedOn": "2027-01-01", "journals": [
    {"journal": "IEEE Network", "jif": 8.2, "quartile": "Q1", "category": "Telecommunications", "evidenceUrl": "https://example.org/jcr", "evidenceLabel": "Official JCR"}]}


def parse(body, candidate=None):
    return c.parse_issue(body, candidate or {"url": "https://example.org/issue"}, SOURCE, NOW, topic_mode="research")


def issue(**changes):
    return {"id": "q1-test", "journal": "IEEE Network", "publisher": "IEEE", "title": "Digital twins for wireless networks", "url": "https://example.org/issue", "sourceUrl": "https://example.org/issue", "deadline": "2027-03-01", "verifiedAt": "2026-12-01T00:00:00Z", "areas": ["communications", "digitalTwin"], "matchedKeywords": ["Wireless", "Digital twin"], **changes}


class ResearchParsing(unittest.TestCase):
    def test_date_only_deadline_uses_korean_midnight_unless_a_zone_is_given(self):
        midnight = datetime(2026, 12, 31, 15, 0, tzinfo=timezone.utc)
        self.assertFalse(c.open_q1_issue(issue(deadline="2026-12-31"), midnight))
        self.assertTrue(c.open_q1_issue(issue(deadline="2026-12-31", timezone="AoE"), midnight))
        self.assertTrue(c.open_q1_issue(issue(deadline="2026-12-31T15:01:00Z"), midnight))
        self.assertFalse(c.open_q1_issue(issue(deadline="2026-12-31T15:00:00Z"), midnight))
        self.assertEqual(c.parse_dates("Submission deadline: 15 Semptember 2022"), ["2022-09-15"])

    def test_two_areas_and_digital_twin_only_without_journal_name_inference(self):
        self.assertEqual(c.research_areas("Network digital twins for 6G", "", "IEEE Network")[0], ["communications", "digitalTwin"])
        self.assertEqual(c.research_areas("Digital twin of a factory", "IEEE Communications Magazine IEEE Communications Society", "IEEE Communications Magazine")[0], ["digitalTwin"])
        self.assertEqual(c.research_areas("Graph learning", "Regular papers in IEEE Communications Society publications.", "IEEE Network")[0], [])
        self.assertEqual(c.research_areas("IoT activity recognition", "Machine learning of sensor samples.")[0], [])
        self.assertEqual(c.research_areas("Cellular biology", "Cell communication is studied by Nature Communications.", "Scientific Reports")[0], [])
        self.assertEqual(c.research_areas("Quantum communication", "Quantum optical channels.", "Scientific Reports")[0], ['communications'])

    def test_editor_bio_and_submission_guidelines_do_not_add_a_topic(self):
        html = '<h1>Digital Twins for Manufacturing</h1><h2>Scope</h2><p>Digital twin design for production.</p><h2>Guest Editors</h2><p>Expert in wireless communications.</p><p>Manuscript Submission: 1 March 2027</p>'
        self.assertEqual(parse(html)['areas'], ['digitalTwin'])
        self.assertIsNone(parse('<h1>Graph Learning</h1><p>Graph algorithms.</p><h2>Submission Guidelines</h2><p>Author communication is by email.</p><p>Paper Submission: 1 March 2027</p>'))

    def test_initial_deadline_not_final_revision_or_proposal(self):
        html = '<h1>Digital Twin Networks</h1><p>Scope: digital twins and wireless systems.</p><p>Manuscript Submission by: 1 February 2027</p><p>Revised Manuscript: 1 May 2027</p><p>Final Manuscript Submission: 1 July 2027</p>'
        self.assertEqual(parse(html)['deadline'], '2027-02-01')
        self.assertIsNone(parse(html.replace('Manuscript Submission by: 1 February 2027', 'Proposal Submission: 1 February 2027')))
        self.assertIsNone(parse(html.replace('Digital Twin Networks', 'Call for Special Issue Proposals')))

    def test_inline_jcn_dd_dates_are_parsed_without_revisions(self):
        html = '<h1>6G Satellite Networks</h1><p>Scope: wireless links and digital twins.</p><dl><dd>Manuscript Submission Deadline: 15 March, 2027<br>Initial Decision: 15 May, 2027<br>Revised Manuscript Due: 15 June, 2027<br>Final Manuscript Due: 31 July, 2027</dd></dl>'
        self.assertEqual(parse(html)['deadline'], '2027-03-15')

    def test_pdf_same_line_first_review_date_cannot_replace_submission(self):
        html = '<h1>Wireless Networks</h1><p>Manuscript submission: 28 February 2027 First review cycle: 30 April 2027</p><p>Revised manuscript due: 15 June 2027</p>'
        self.assertEqual(parse(html)['deadline'], '2027-02-28')
        vtm = '<h1>Wireless Antennas</h1><p>Manuscript Submission by: 1 February 2027</p><p>First Round Reviews by: 1 May 2027</p><p>Second Round Submissions by: 1 July 2027</p>'
        self.assertEqual(parse(vtm)['deadline'], '2027-02-01')

    def test_conflict_uses_earlier_evidence_and_explicit_extension_is_authoritative(self):
        html = '<h1>Sovereign AI for 6G</h1><p>Manuscript Submission Deadline: 15 May 2027</p>'
        candidate = {'url': 'https://example.org/issue', 'deadline': '2027-04-15', 'deadlineSourceUrl': SOURCE['url']}
        result = parse(html, candidate)
        self.assertEqual(result['deadline'], '2027-04-15')
        self.assertTrue(result['deadlineConflict'])
        self.assertEqual({e['date'] for e in result['deadlineEvidence']}, {'2027-04-15', '2027-05-15'})
        candidate.update(deadline='2027-06-15', deadlineExtended=True)
        extended = parse(html, candidate)
        self.assertEqual(extended['deadline'], '2027-06-15')
        self.assertNotIn('deadlineConflict', extended)

    def test_same_day_listing_keeps_precise_official_cutoff(self):
        result = parse('<h1>Wireless Networks</h1><p>Paper submission: 1 February 2027, 5:59 pm EST</p>', {'url': 'https://example.org/issue', 'deadline': '2027-02-01'})
        self.assertEqual(result['deadline'], '2027-02-01T17:59:00-05:00')
        self.assertEqual(result['timezone'], 'EST')
        self.assertNotIn('deadlineConflict', result)

    def test_invited_conference_extensions_are_labeled(self):
        result = parse('<h1>Extended Papers from the IEEE Sensing and Communications Conference</h1><p>Manuscript Submission: 1 April 2027</p>')
        self.assertEqual(result['submissionRestriction'], 'limited')
        self.assertIn('제출 대상', result['note'])
        unrestricted = parse('<h1>Digital twins for drug discovery</h1><p>We encourage submissions from all authors—and not by invitation only.</p><p>Manuscript Submission: 1 April 2027</p>')
        self.assertNotIn('submissionRestriction', unrestricted)

    def test_closure_wins_future_stale_date_and_proposal_policy_is_not_paper_closure(self):
        body = '<h1>Wireless Networks</h1><p>Manuscript Submission: 1 March 2027</p>'
        self.assertIsNone(parse(body + '<p>Paper submissions are closed.</p>'))
        self.assertIsNotNone(parse(body + '<p>Special issue proposals are not accepted.</p>'))

    def test_research_analysis_reuses_same_download_without_changing_wlan_output(self):
        fetcher = c.Fetcher(NOW); fetcher.q1_enabled = True
        html = '<h1>Digital Twins for Wireless LAN</h1><p>IEEE 802.11 wireless systems and digital twins.</p><p>Paper Submission: 1 March 2027 AoE</p>'
        candidate = {'url': 'https://example.org/issue'}
        before = c.parse_issue(html, candidate, SOURCE, NOW)
        c.observe_research_issue(html, candidate, SOURCE, fetcher)
        self.assertEqual(c.parse_issue(html, candidate, SOURCE, NOW), before)
        self.assertEqual(fetcher.requests, 0)
        self.assertEqual(fetcher.q1_fresh[0]['timezone'], 'AoE')

    def test_download_parentheses_are_not_an_issue_title_and_empty_page_is_unparsed(self):
        self.assertFalse(c.descriptive_issue_title('Download (PDF)', SOURCE))
        fetcher = c.Fetcher(NOW); fetcher.q1_enabled = True
        c.observe_research_issue('<h1>Please wait</h1>', {'url': 'https://example.org/issue', 'title': 'Power equipment diagnosis'}, SOURCE, fetcher)
        self.assertEqual(fetcher.q1_candidates[0]['status'], 'unparsed')
        self.assertEqual(fetcher.q1_reviewed, set())


class ResearchMerge(unittest.TestCase):
    def setUp(self):
        self.fetcher = c.Fetcher(NOW); self.fetcher.exclusions = {}
        self.config = {'journalDirectories': [SOURCE]}

    def build(self, previous=None, seed=None, closed=(), ranks=None):
        return c.build_q1_catalog(self.config, previous or {}, seed or {}, ranks or RANKS, self.fetcher, closed, [])

    def test_failure_retains_manual_evidence_date_and_current_rank(self):
        result, coverage, _, _ = self.build(seed={'issues': [issue()]})
        self.assertEqual(result[0]['verifiedAt'], '2026-12-01T00:00:00Z')
        self.assertTrue(result[0]['stale'])
        self.assertEqual(result[0]['jcr']['jifYear'], 2025)
        self.assertEqual(coverage['rankedJournals'], ['IEEE Network'])

    def test_q1_required_and_expired_or_excluded_records_are_removed(self):
        not_q1 = json.loads(json.dumps(RANKS)); not_q1['journals'][0]['quartile'] = 'Q2'
        self.assertEqual(self.build(seed={'issues': [issue()]}, ranks=not_q1)[0], [])
        self.assertEqual(self.build(seed={'issues': [issue(deadline='2026-12-01')]})[0], [])
        self.fetcher.exclusions = {'publishers': ['IEEE']}
        self.assertEqual(self.build(seed={'issues': [issue()]})[0], [])

    def test_latest_extension_replaces_old_date_and_same_title_pdf_is_deduplicated(self):
        self.fetcher.q1_fresh = [issue(url='https://example.org/issue.pdf', deadline='2027-04-01', verifiedAt=c.stamp(NOW))]
        output = self.build(previous={'q1Issues': [issue()]})[0]
        self.assertEqual(len(output), 1)
        self.assertEqual(output[0]['deadline'], '2027-04-01')
        self.assertFalse(output[0]['stale'])

    def test_closed_tombstone_survives_failed_next_run_and_reopening_wins(self):
        key = c.canonical(issue()['url'])
        self.fetcher.q1_closed.add(key)
        output, _, retired, _ = self.build(seed={'issues': [issue()]})
        self.assertEqual(output, [])
        self.fetcher.q1_closed.clear()
        self.assertEqual(self.build(previous={'closedQ1IssueUrls': retired}, seed={'issues': [issue()]})[0], [])
        self.fetcher.q1_fresh.append(issue(deadline='2027-04-01', verifiedAt=c.stamp(NOW)))
        self.assertEqual(len(self.build(previous={'closedQ1IssueUrls': retired}, seed={'issues': [issue()]})[0]), 1)

    def test_successful_scope_change_removes_old_positive(self):
        self.fetcher.q1_reviewed.add(c.canonical(issue()['url']))
        self.assertEqual(self.build(previous={'q1Issues': [issue()]})[0], [])

    def test_resolved_conflict_and_removed_timezone_do_not_survive_refresh(self):
        old = issue(deadlineConflict=True, deadlineEvidence=[{'date': '2027-03-01'}], timezone='AoE', note='공식 목록 마감(2027-03-01)과 본문이 다릅니다.')
        self.fetcher.q1_fresh = [issue(verifiedAt=c.stamp(NOW))]
        refreshed = self.build(previous={'q1Issues': [old]})[0][0]
        for field in ('deadlineConflict', 'deadlineEvidence', 'timezone', 'note'):
            self.assertNotIn(field, refreshed)

    def test_seed_same_as_observed_candidate_never_fetches_again(self):
        self.fetcher.q1_reviewed.add(c.canonical(issue()['url']))
        with patch.object(self.fetcher, 'get') as get:
            reports = c.refresh_research_seeds(self.config, {}, {'issues': [issue()]}, self.fetcher, [])
        self.assertEqual(reports, [])
        get.assert_not_called()

    def test_cross_journal_collection_preserves_verified_journal_independent_of_order(self):
        other = issue(journal='Scientific Reports', verifiedAt=c.stamp(NOW))
        for fresh in ([other, issue(verifiedAt=c.stamp(NOW))], [issue(verifiedAt=c.stamp(NOW)), other]):
            self.fetcher.q1_fresh = fresh
            output = self.build(seed={'issues': [issue()]})[0]
            self.assertEqual(len(output), 1)
            self.assertEqual(output[0]['journal'], 'IEEE Network')


if __name__ == '__main__':
    unittest.main()
