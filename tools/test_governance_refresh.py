"""Publication age, exact write ownership and GitHub orchestration regressions."""
import copy
import datetime
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from jsonschema import ValidationError

from governance_refresh import FILES, check_approval_age, parse, prepare, publication_state, timestamp_only
from governance_maintenance import BRANCH, MARKER, TITLE, maintain, prior_refresh, report_state
from marketplace_github import GitHubError
import governance_maintenance
import governance_refresh

START = datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc)


def feed(stamp="2026-01-01T00:00:00Z", entries=None):
    return (json.dumps({"schemaVersion": 1, "generatedAt": stamp, "entries": entries or []}, indent=2) + "\n").encode()


class RefreshTests(unittest.TestCase):
    def test_age_boundaries_distinguish_preparation_and_notification(self):
        for hours, state in ((71.99, "current"), (72, "refresh_due"), (120, "refresh_due"), (120.01, "expired")):
            self.assertEqual(state, publication_state(feed(), START + datetime.timedelta(hours=hours)))

    def test_future_publication_rejected(self):
        with self.assertRaisesRegex(ValueError, "future"):
            publication_state(feed(), START - datetime.timedelta(minutes=6))

    def test_refresh_preserves_revocation_bytes_and_every_other_field(self):
        entry = {"id": "example.plugin", "version": "1.0.0", "sha256": "a" * 64,
                 "status": "revoked", "reason": "Synthetic denial", "updatedAt": "2026-01-01T00:00:00Z"}
        original = feed(entries=[entry])
        updates = prepare(dict.fromkeys(FILES, original), START + datetime.timedelta(hours=72))
        for path in FILES:
            timestamp_only(original, updates[path])
            self.assertEqual([entry], parse(updates[path])["entries"])
            self.assertEqual(original.replace(b"2026-01-01T00:00:00Z", b"2026-01-04T00:00:00Z", 1), updates[path])

    def test_current_publication_does_not_create_new_candidate(self):
        self.assertIsNone(prepare(dict.fromkeys(FILES, feed()), START + datetime.timedelta(hours=71)))

    def test_valid_ledger_order_does_not_change_bytes_or_block_refresh(self):
        entries = [{"id": "example." + name, "version": "1.0.0", "sha256": "a" * 64,
                    "status": "revoked", "reason": "Synthetic denial", "updatedAt": "2026-01-01T00:00:00Z"}
                   for name in ("zeta", "alpha")]
        documents = {FILES[0]: feed(entries=entries), FILES[1]: feed(entries=entries[::-1])}
        updates = prepare(documents, START + datetime.timedelta(hours=73))
        for path in FILES:
            timestamp_only(documents[path], updates[path])
            self.assertEqual(parse(documents[path])["entries"], parse(updates[path])["entries"])

    def test_ledger_feed_disagreement_and_extra_files_rejected(self):
        for documents in ({FILES[0]: feed(), FILES[1]: feed("2026-01-02T00:00:00Z")},
                          {**dict.fromkeys(FILES, feed()), "index.json": b"{}"}):
            with self.assertRaises(ValueError):
                prepare(documents, START + datetime.timedelta(hours=72))

    def test_non_timestamp_edit_and_rollback_rejected(self):
        with self.assertRaises(ValueError):
            timestamp_only(feed(), feed().replace(b'"entries": []', b'"entries": [ ]'))
        with self.assertRaisesRegex(ValueError, "rollback"):
            timestamp_only(feed("2026-01-02T00:00:00Z"), feed())

    def test_approval_age_is_rechecked_after_human_wait(self):
        check_approval_age(feed(), START + datetime.timedelta(hours=24))
        with self.assertRaisesRegex(ValueError, "24 hours"):
            check_approval_age(feed(), START + datetime.timedelta(hours=24, seconds=1))

    def test_duplicate_timestamp_and_non_json_are_invalid(self):
        for payload in (b'{}', b'not-json', b'{"schemaVersion":1,"generatedAt":"2026-01-01T00:00:00Z","generatedAt":"2026-01-02T00:00:00Z","entries":[]}'):
            with self.subTest(payload=payload), self.assertRaises((ValueError, ValidationError)):
                parse(payload)


class FakeApi:
    repository = "example/market"
    def __init__(self):
        self.calls = []
        self.issues = []
        self.reference = None
        self.pulls = []
        self.closed = []
        self.documents = dict.fromkeys(FILES, feed())
        self.candidate_documents = None
        self.base = "a" * 40
        self.head = "b" * 40
        self.new_sha = self.head
        self.runs = [{"id": 23, "run_number": 7, "run_attempt": 1, "event": "workflow_dispatch",
                      "path": ".github/workflows/maintainer-review.yml", "head_branch": "main", "head_sha": self.base,
                      "display_title": "Review PR 17 at " + self.head, "status": "waiting", "conclusion": None}]
        self.run_queries = 0
        self.changed = [{"filename": path, "status": "modified"} for path in FILES]
        self.compare = {"status": "ahead", "merge_base_commit": {"sha": self.base}}
    def file(self, path, revision):
        if revision == self.head and self.candidate_documents is not None:
            return self.candidate_documents[path]
        return self.documents[path]
    def get(self, path, **kwargs):
        if path == "/actions/workflows/maintainer-review.yml/runs?branch=main&event=workflow_dispatch&head_sha=" + self.base + "&per_page=100":
            self.run_queries += 1
            return {"total_count": len(self.runs), "workflow_runs": copy.deepcopy(self.runs)}
        if path == "/git/ref/heads/main": return {"object": {"sha": self.base}}
        if path.startswith("/issues?"): return copy.deepcopy([i for i in self.issues if i["state"] == "open"])
        if path.startswith("/pulls?state=open"): return copy.deepcopy(self.pulls)
        if path.startswith("/pulls?state=closed"): return copy.deepcopy(self.closed)
        if path == "/pulls/17": return copy.deepcopy(self.pulls[0])
        if path == "/git/ref/heads/" + BRANCH: return self.reference
        if path.startswith("/git/commits/"): return {"tree": {"sha": "c" * 40}}
        if path.startswith("/compare/"): return self.compare
        if path.endswith("/files?per_page=100"): return self.changed
        raise AssertionError("Unexpected GET " + path)
    def write(self, method, path, data):
        self.calls.append((method, path, copy.deepcopy(data)))
        if path == "/issues":
            self.issues.append({"number": 1, "state": "open", **data})
            return self.issues[-1]
        if path == "/issues/1" and method == "PATCH": self.issues[0].update(data)
        if path == "/pulls": return {"number": 17}
        if path in ("/git/blobs", "/git/trees", "/git/commits"): return {"sha": self.new_sha}
        return None


class MaintenanceTests(unittest.TestCase):
    def pending(self, api, stamp):
        api.reference = {"object": {"sha": api.head}}
        api.pulls = [{"number": 17, "title": TITLE, "body": MARKER, "state": "open",
                      "base": {"sha": api.base, "ref": "main", "repo": {"full_name": api.repository, "default_branch": "main"}},
                      "head": {"sha": api.head, "ref": BRANCH, "repo": {"full_name": api.repository}}}]
        api.candidate_documents = dict.fromkeys(FILES, feed(stamp))

    def test_real_write_contract_creates_one_pr_and_dispatches_no_approval(self):
        api = FakeApi()
        result = maintain(api, lambda *_: feed(), START + datetime.timedelta(hours=73))
        self.assertEqual(17, result["pr_number"])
        self.assertEqual(1, sum(path == "/pulls" for _, path, _ in api.calls))
        self.assertEqual(2, sum(path == "/git/blobs" for _, path, _ in api.calls))
        dispatch = [data for _, path, data in api.calls if path.endswith("/dispatches")][0]
        self.assertEqual({"pr_number": "17", "base_sha": api.base, "candidate_sha": api.head}, dispatch["inputs"])
        self.assertFalse(any("merge" in path or "reviews" in path or "releases" in path for _, path, _ in api.calls))

    def test_current_publication_has_no_git_or_pr_writes(self):
        api = FakeApi()
        self.assertEqual({"state": "current"}, maintain(api, lambda *_: feed(), START))
        self.assertEqual([], api.calls)

    def test_fresh_pending_candidate_is_not_rewritten_or_redispatched(self):
        for hours in (73, 96):
            api = FakeApi()
            self.pending(api, "2026-01-04T00:00:00Z")
            result = maintain(api, lambda *_: feed(), START + datetime.timedelta(hours=hours))
            self.assertTrue(result["pending_current"])
            self.assertEqual(api.head, result["candidate_sha"])
            self.assertEqual([], api.calls)

    def test_unowned_branch_at_main_is_preserved(self):
        api = FakeApi()
        api.reference = {"object": {"sha": api.base}}
        with self.assertRaisesRegex(ValueError, "preserve"):
            prior_refresh(api, "main", api.base)
        self.assertEqual([], api.calls)

    def test_base_advance_preserves_pending_sha_and_reports_block(self):
        api = FakeApi()
        self.pending(api, "2026-01-04T00:00:00Z")
        api.compare["merge_base_commit"]["sha"] = "c" * 40
        with self.assertRaisesRegex(ValueError, "base changed"):
            maintain(api, lambda *_: feed(), START + datetime.timedelta(hours=73))
        self.assertFalse(any(path.startswith("/git/") or path.endswith("/dispatches") for _, path, _ in api.calls))
        self.assertEqual(api.head, api.reference["object"]["sha"])
        self.assertIn("refresh_blocked", api.issues[0]["body"])

    def test_invalid_ledger_keeps_alert_open_and_never_prepares(self):
        api = FakeApi()
        report_state(api, "expired")
        api.calls.clear()
        api.documents[FILES[0]] = feed("2026-01-02T00:00:00Z")
        self.assertEqual({"state": "source_invalid"}, maintain(api, lambda *_: feed(), START + datetime.timedelta(hours=73)))
        self.assertEqual("open", api.issues[0]["state"])
        self.assertIn("source_invalid", api.issues[0]["body"])
        self.assertFalse(any(data.get("state") == "closed" for _, _, data in api.calls))
        self.assertFalse(any(path.startswith("/git/") for _, path, _ in api.calls))

    def test_aged_pending_candidate_gets_new_sha_without_force_or_new_pr(self):
        api = FakeApi()
        self.pending(api, "2026-01-04T00:00:00Z")
        api.new_sha = "d" * 40
        result = maintain(api, lambda *_: feed(), START + datetime.timedelta(hours=100))
        self.assertEqual(api.new_sha, result["candidate_sha"])
        self.assertFalse(any(path == "/pulls" for _, path, _ in api.calls))
        commit = [data for _, path, data in api.calls if path == "/git/commits"][0]
        self.assertEqual([api.base, api.head], commit["parents"])
        update = [data for _, path, data in api.calls if path == "/git/refs/heads/" + BRANCH][0]
        self.assertFalse(update["force"])

    def test_squash_merged_owned_branch_can_be_reused_but_unmerged_branch_is_preserved(self):
        api = FakeApi()
        self.pending(api, "2026-01-04T00:00:00Z")
        api.closed = [{**api.pulls[0], "merged_at": "2026-01-04T01:00:00Z"}]
        api.pulls = []
        api.compare["status"] = "diverged"
        self.assertEqual((None, api.reference), prior_refresh(api, "main", api.base))
        api.closed[0]["merged_at"] = None
        with self.assertRaisesRegex(ValueError, "preserve"):
            prior_refresh(api, "main", api.base)
        self.assertEqual([], api.calls)

    def test_alert_unchanged_is_quiet_and_recovery_closes_once(self):
        api = FakeApi()
        report_state(api, "expired")
        first_count = len(api.calls)
        report_state(api, "expired")
        self.assertEqual(first_count, len(api.calls))
        report_state(api, "current")
        self.assertEqual("closed", api.issues[0]["state"])
        recovered_count = len(api.calls)
        report_state(api, "current")
        self.assertEqual(recovered_count, len(api.calls))

    def test_http_invalid_and_mismatched_publications_do_not_prepare_pr(self):
        for reader, expected in ((lambda *_: (_ for _ in ()).throw(GitHubError("public_http_404")), "public_http_404"),
                                 (lambda *_: b"{}", "public_invalid"),
                                 (lambda *_: feed("2026-01-02T00:00:00Z"), "public_source_mismatch")):
            api = FakeApi()
            self.assertEqual(expected, maintain(api, reader, START + datetime.timedelta(hours=73))["state"])
            self.assertFalse(any(path.startswith("/git/") or path == "/pulls" for _, path, _ in api.calls))

    def test_external_edits_in_owned_pr_are_preserved_and_rejected(self):
        api = FakeApi()
        api.reference = {"object": {"sha": api.head}}
        api.pulls = [{"number": 17, "title": TITLE, "body": MARKER,
                      "head": {"sha": api.head, "repo": {"full_name": api.repository}}}]
        api.changed.append({"filename": "index.json", "status": "modified"})
        with self.assertRaisesRegex(ValueError, "beyond governance"):
            prior_refresh(api, "main", api.base)
        self.assertEqual([], api.calls)

    def test_main_race_never_updates_branch(self):
        api = FakeApi()
        original_get = api.get
        reads = []
        def raced_get(path, **kwargs):
            if path == "/git/ref/heads/main":
                reads.append(path)
                if len(reads) > 1: return {"object": {"sha": "d" * 40}}
            return original_get(path, **kwargs)
        api.get = raced_get
        with self.assertRaisesRegex(ValueError, "Main changed"):
            maintain(api, lambda *_: feed(), START + datetime.timedelta(hours=73))
        self.assertFalse(any(path.startswith("/git/refs") for _, path, _ in api.calls))


class ExitContractTests(unittest.TestCase):
    def setUp(self):
        self.api = FakeApi()

    def check_cli(self, seconds, expected, code, payload=None):
        env = {"GITHUB_ACTIONS": "true", "GITHUB_REF": "refs/heads/main", "GITHUB_EVENT_NAME": "schedule"}
        with (patch.dict(os.environ, env, clear=True),
              patch("sys.argv", ["maintenance", "--repository", self.api.repository]),
              patch("governance_maintenance.GitHub", return_value=self.api),
              patch("governance_maintenance.now_utc", return_value=START + datetime.timedelta(seconds=seconds)),
              patch("governance_maintenance.published_feed", return_value=feed() if payload is None else payload,
                    side_effect=payload if isinstance(payload, Exception) else None),
              patch("sys.stdout", new_callable=io.StringIO) as output,
              patch("sys.stderr", new_callable=io.StringIO) as errors):
            self.assertEqual(code, governance_maintenance.main())
        result = json.loads(output.getvalue())
        self.assertEqual(expected, result["state"])
        self.assertEqual(bool(code), "::error::" in errors.getvalue())
        if code:
            self.assertIn(expected, errors.getvalue())
        return result

    def test_preparation_and_expiry_seconds(self):
        for seconds, state, code in ((72*3600-1, "current", 0), (72*3600, "pending_review", 0),
                                     (120*3600, "pending_review", 0), (120*3600+1, "expired", 1)):
            with self.subTest(seconds=seconds):
                self.api = FakeApi()
                result = self.check_cli(seconds, state, code)
                if state != "current":
                    self.assertEqual("pending_review", result["candidate"])
                    self.assertEqual(17, result["pr_number"])
                self.assertEqual(code, len(self.api.issues))

    def test_future_tolerance_seconds(self):
        self.check_cli(-300, "current", 0)
        self.check_cli(-301, "public_invalid", 1)

    def test_pending_age_and_repeated_run(self):
        MaintenanceTests.pending(self, self.api, "2026-01-04T00:00:00Z")
        for seconds in (96*3600-1, 96*3600, 96*3600):
            self.assertTrue(self.check_cli(seconds, "pending_review", 0)["pending_current"])
        self.assertFalse(self.api.calls)
        self.api.new_sha = "e" * 40
        result = self.check_cli(96*3600+1, "pending_review", 0)
        self.assertEqual(self.api.new_sha, result["candidate_sha"])
        self.assertEqual(1, sum(path.endswith("/dispatches") for _, path, _ in self.api.calls))

    def test_unknown_branch_preserved_and_alert_deduplicated(self):
        self.api.reference = {"object": {"sha": self.api.head}}
        for _ in range(2):
            self.check_cli(72*3600, "refresh_blocked", 1)
        self.assertEqual(["/issues"], [path for _, path, _ in self.api.calls])
        self.assertIn("refresh_blocked", self.api.issues[0]["body"])

    def test_changed_base_blocks_dispatch(self):
        MaintenanceTests.pending(self, self.api, "2026-01-04T00:00:00Z")
        self.api.compare["merge_base_commit"]["sha"] = "e" * 40
        self.check_cli(73*3600, "refresh_blocked", 1)
        self.assertEqual(["/issues"], [path for _, path, _ in self.api.calls])

    def test_pending_files_must_have_same_stamp(self):
        MaintenanceTests.pending(self, self.api, "2026-01-04T00:00:00Z")
        self.api.candidate_documents[FILES[0]] = feed("2026-01-04T00:00:01Z")
        self.check_cli(73*3600, "refresh_blocked", 1)

    def test_dispatch_failure_is_not_pending(self):
        write = self.api.write

        def fail_dispatch(method, path, data):
            if path.endswith("/dispatches"):
                raise GitHubError("unavailable")
            return write(method, path, data)

        self.api.write = fail_dispatch
        result = self.check_cli(72*3600, "refresh_blocked", 1)
        self.assertNotIn("candidate", result)
        self.assertIn("refresh_blocked", self.api.issues[0]["body"])

    def test_failed_dispatch_cannot_recover_from_fresh_pr_alone(self):
        write = self.api.write
        self.api.runs.clear()

        def fail_dispatch(method, path, data):
            if path.endswith('/dispatches'):
                MaintenanceTests.pending(self, self.api, '2026-01-04T00:00:00Z')
                raise GitHubError('unavailable')
            return write(method, path, data)

        self.api.write = fail_dispatch
        self.check_cli(72*3600, 'refresh_blocked', 1)
        self.api.calls.clear()
        for hours in (73, 74):
            result = self.check_cli(hours*3600, 'refresh_blocked', 1)
            self.assertNotIn('candidate', result)
            self.assertEqual('open', self.api.issues[0]['state'])
            self.assertEqual([], self.api.calls)
        self.assertEqual(2, self.api.run_queries)
        self.api.runs = FakeApi().runs
        for hours in (75, 76):
            result = self.check_cli(hours*3600, 'pending_review', 0)
            self.assertEqual(23, result['review_run_id'])
        self.assertEqual('closed', self.api.issues[0]['state'])
        self.assertEqual(['/issues/1/comments', '/issues/1'], [path for _, path, _ in self.api.calls])

    def test_pending_requires_latest_exact_review(self):
        for change in ({'event': 'push'}, {'path': 'other'}, {'head_branch': 'dev'}, {'head_sha': 'c'*40},
                       {'display_title': 'Review PR 18 at ' + 'b'*40}, {'display_title': 'Review PR 17 at ' + 'c'*40},
                       {'status': 'completed', 'conclusion': 'failure'}, {'status': 'completed', 'conclusion': 'cancelled'},
                       {'status': 'completed', 'conclusion': 'skipped'}, {'status': 'unknown'}, {'id': None}):
            with self.subTest(change=change):
                self.api = FakeApi()
                MaintenanceTests.pending(self, self.api, '2026-01-04T00:00:00Z')
                self.api.runs[0].update(change)
                self.check_cli(73*3600, 'refresh_blocked', 1)
                self.assertEqual(['/issues'], [path for _, path, _ in self.api.calls])

    def test_failed_newer_review_blocks_older_success(self):
        MaintenanceTests.pending(self, self.api, '2026-01-04T00:00:00Z')
        run = self.api.runs[0]
        run.update(status='completed', conclusion='success')
        self.api.runs.append({**run, 'id': 24, 'run_number': 8, 'conclusion': 'failure'})
        self.check_cli(73*3600, 'refresh_blocked', 1)
        self.api.runs[1].update(run_attempt=2, conclusion='success')
        self.assertEqual(24, self.check_cli(74*3600, 'pending_review', 0)['review_run_id'])
        self.api.runs[1].update(display_title='Review PR 17 at ' + 'c'*40)
        self.check_cli(75*3600, 'refresh_blocked', 1)

    def test_ref_change_during_run_verification_is_not_recovery(self):
        MaintenanceTests.pending(self, self.api, '2026-01-04T00:00:00Z')
        read = self.api.get

        def moved(path, **kwargs):
            result = read(path, **kwargs)
            if path.startswith('/actions/'):
                self.api.reference = {'object': {'sha': 'd'*40}}
            return result

        self.api.get = moved
        self.check_cli(73*3600, 'refresh_blocked', 1)
        self.assertEqual(['/issues'], [path for _, path, _ in self.api.calls])

    def test_review_lookup_failure_or_partial_list_stays_blocked(self):
        MaintenanceTests.pending(self, self.api, '2026-01-04T00:00:00Z')
        read = self.api.get
        for response in (GitHubError('unavailable'), {'total_count': 101, 'workflow_runs': self.api.runs}):
            def incomplete(path, **kwargs):
                if path.startswith('/actions/'):
                    if isinstance(response, Exception):
                        raise response
                    return response
                return read(path, **kwargs)
            self.api.get = incomplete
            self.check_cli(73*3600, 'refresh_blocked', 1)
        self.assertEqual(['/issues'], [path for _, path, _ in self.api.calls])

    def test_closed_pr_during_review_lookup_preserves_dispatch_alert(self):
        MaintenanceTests.pending(self, self.api, '2026-01-04T00:00:00Z')
        report_state(self.api, 'refresh_blocked')
        self.api.calls.clear()
        read = self.api.get

        def closed(path, **kwargs):
            result = read(path, **kwargs)
            if path.startswith('/actions/'):
                self.api.pulls[0]['state'] = 'closed'
            return result

        self.api.get = closed
        self.check_cli(73*3600, 'refresh_blocked', 1)
        self.assertEqual('open', self.api.issues[0]['state'])
        self.assertEqual([], self.api.calls)

    def test_duplicate_run_id_cannot_confirm_dispatch(self):
        MaintenanceTests.pending(self, self.api, '2026-01-04T00:00:00Z')
        self.api.runs.append({**self.api.runs[0], 'run_number': 8})
        self.check_cli(73*3600, 'refresh_blocked', 1)
        self.assertEqual(['/issues'], [path for _, path, _ in self.api.calls])

    def test_closed_unmerged_refresh_stays_blocked_when_due(self):
        MaintenanceTests.pending(self, self.api, '2026-01-04T00:00:00Z')
        self.api.closed = [{**self.api.pulls.pop(), 'state': 'closed', 'merged_at': None,
                            'merge_commit_sha': 'c'*40}]
        self.check_cli(71*3600, 'current', 0)
        for hours in (72, 73, 121):
            self.check_cli(hours*3600, 'refresh_blocked', 1)
        self.assertEqual(self.api.head, self.api.reference['object']['sha'])
        self.assertEqual(['/issues'], [path for _, path, _ in self.api.calls])

    def test_alert_failure_preserves_primary_error(self):
        with patch.object(self.api, "get", side_effect=GitHubError("unavailable")):
            result = self.check_cli(0, "github_api_unavailable", 1)
        self.assertTrue(result["alert_failed"])

    def test_public_errors_and_recovery(self):
        for value, state in ((GitHubError("public_unavailable"), "public_unavailable"),
                             (b"{}", "public_invalid"), (feed("2026-01-02T00:00:00Z"), "public_source_mismatch")):
            self.check_cli(73*3600, state, 1, value)
            count = len(self.api.calls)
            self.check_cli(73*3600, state, 1, value)
            self.assertEqual(count, len(self.api.calls))
        self.api.documents[FILES[0]] = b"{}"
        self.check_cli(73*3600, "source_invalid", 1)
        self.api.documents[FILES[0]] = feed()
        self.check_cli(73*3600, "pending_review", 0)
        self.assertEqual(["closed"], [issue["state"] for issue in self.api.issues])

    def test_local_preparation_exit_codes(self):
        for hours, payload, expected, code in ((0, feed(), "current", 0), (72, feed(), "pending_review", 0),
                                               (121, feed(), "expired", 1), (0, b"{}", "source_invalid", 1)):
            with (self.subTest(state=expected), tempfile.TemporaryDirectory() as root,
                  patch("sys.argv", ["refresh", "--root", root]),
                  patch("governance_refresh.now_utc", return_value=START + datetime.timedelta(hours=hours)),
                  patch("sys.stdout", new_callable=io.StringIO) as output,
                  patch("sys.stderr", new_callable=io.StringIO) as errors):
                for path in FILES:
                    target = Path(root) / path
                    target.parent.mkdir(exist_ok=True)
                    target.write_bytes(payload)
                self.assertEqual(code, governance_refresh.main())
                self.assertEqual(expected, json.loads(output.getvalue())["state"])
                self.assertEqual(bool(code), "::error::" in errors.getvalue())


if __name__ == "__main__":
    unittest.main()
