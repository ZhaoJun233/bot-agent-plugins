"""Gate regressions: trust routing and stale approval identity, without GitHub writes."""
import copy
import unittest
import datetime
import json
from marketplace_gate import classify_paths, inspect_signal, verify_premerge
from marketplace_github import GitHub, verify_pull_request
from validate import ROOT


class FakeGitHub:
    repository = "example/market"
    def __init__(self):
        self.pull = {"state": "open", "base": {"sha": "a" * 40, "ref": "main", "repo": {
            "full_name": self.repository, "default_branch": "main"}},
            "head": {"sha": "b" * 40, "repo": {"full_name": "author/market"}}}
        self.status = {"context": "marketplace-gate", "state": "success", "creator": {"login": "github-actions[bot]"}}
        self.status["description"] = "Approved PR 17 base " + "a" * 40
        self.changed_stamp = "2026-01-04T00:00:00Z"
    def get(self, path):
        if path.endswith("/statuses"):
            return [self.status]
        return copy.deepcopy(self.pull)
    def file(self, path, revision):
        stamp = self.changed_stamp if revision == "b" * 40 else "2026-01-01T00:00:00Z"
        return json.dumps({"schemaVersion": 1, "generatedAt": stamp, "entries": []}).encode()


class SignalTests(unittest.TestCase):
    def setUp(self):
        self.api = FakeGitHub()
        self.api.pull['head']['ref'] = 'fix/test&base=other'
        self.matches = [{'number': 17}]
        self.api.get = self.get
        self.run = {'event': 'pull_request', 'conclusion': 'success', 'path': '.github/workflows/pr-signal.yml',
                    'repository': {'full_name': self.api.repository}, 'head_repository': {'full_name': 'author/market'},
                    'head_branch': self.api.pull['head']['ref'], 'head_sha': 'b' * 40, 'pull_requests': []}
        self.event = {'action': 'completed', 'workflow_run': self.run, 'repository': self.api.pull['base']['repo']}

    def get(self, path):
        if path.startswith('/pulls?'):
            self.assertEqual('/pulls?state=open&base=main&head=author%3Afix%2Ftest%26base%3Dother&per_page=2', path)
            return self.matches
        self.assertEqual('/pulls/17', path)
        return self.api.pull

    def test_fork_without_embedded_pr_resolves_from_live_api(self):
        self.assertEqual({'pr_number': 17, 'head_repository': 'author/market', 'base_sha': 'a' * 40,
                          'candidate_sha': 'b' * 40}, inspect_signal(self.api, self.event, 'a' * 40))

    def test_signal_requires_unique_live_pr(self):
        for matches in ([], [{'number': 17}, {'number': 18}]):
            self.matches = matches
            with self.assertRaisesRegex(ValueError, 'one open PR'):
                inspect_signal(self.api, self.event, 'a' * 40)

    def test_wrong_or_failed_signal_rejected(self):
        for key, value in [('event', 'push'), ('path', 'other.yml'), ('conclusion', 'failure'),
                           ('repository', {'full_name': 'other/market'}), ('head_repository', None),
                           ('head_sha', 'main'), ('head_sha', 'c' * 40)]:
            event = copy.deepcopy(self.event)
            event['workflow_run'][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                inspect_signal(self.api, event, 'a' * 40)

    def test_live_pr_identity_must_not_drift(self):
        with self.assertRaises(ValueError):
            inspect_signal(self.api, self.event, 'c' * 40)
        self.api.pull['head']['ref'] = 'other'
        with self.assertRaises(ValueError):
            inspect_signal(self.api, self.event, 'a' * 40)
        self.api.pull['head']['ref'] = self.run['head_branch']
        self.api.pull['head']['repo']['full_name'] = 'author/other'
        with self.assertRaises(ValueError):
            inspect_signal(self.api, self.event, 'a' * 40)


class GateTests(unittest.TestCase):
    def test_native_lane_runs_without_executing_data_candidate_code(self):
        for filename, lane, head, base, repository in (
            ("validate.yml", "needs.data-and-routing.outputs.lane", "github.event.workflow_run.head_sha",
             "github.sha", "needs.data-and-routing.outputs.head_repository"),
            ("maintainer-review.yml", "needs.prepare.outputs.lane", "inputs.candidate_sha",
             "inputs.base_sha", "needs.prepare.outputs.head_repository"),
        ):
            text = (ROOT / ".github/workflows" / filename).read_text(encoding="utf-8")
            self.assertIn(f"{lane} == 'tooling' && {head} || {base}", text)
            self.assertIn(f"{lane} == 'tooling' && {repository} || github.repository", text)
            self.assertNotIn(f"if: {lane} == 'tooling'", text)
        self.assertIn("needs.prepare.result == 'success' && needs.tooling.result == 'success'", text)

    def test_contributor_and_maintainer_have_distinct_lanes(self):
        self.assertEqual("contributor", classify_paths({"submissions/example.plugin/1.0.0.json", "repository.json"}))
        self.assertEqual("maintainer", classify_paths({"reviews/example.plugin/1.0.0.json", "presentation.json"}))
        self.assertEqual("maintainer", classify_paths({"governance.json", "governance/ledger.json"}))

    def test_tooling_has_its_own_lane_but_cannot_publish_data(self):
        self.assertEqual("tooling", classify_paths({"tools/package.py", ".github/workflows/validate.yml"}))
        self.assertEqual("tooling", classify_paths({".coderabbit.yaml"}))
        self.assertEqual("tooling", classify_paths({"plugins-src/music/backend/Plugin.cs", "OfficialPlugins.slnx"}))
        for path in ("submissions/example.plugin/1.0.0.json", "repository.json", "governance.json"):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "separate PRs"):
                classify_paths({"tools/validate.py", path})
        with self.assertRaisesRegex(ValueError, "separate PRs"):
            classify_paths({"plugins-src/music/backend/Plugin.cs", "submissions/preset.feature.music/1.1.0.json"})

    def test_unknown_and_empty_changes_are_not_approved(self):
        for paths in (set(), {".env"}, {"artifacts/plugin.zip"}, {"reviews/not-canonical.json"}):
            with self.subTest(paths=paths), self.assertRaises(ValueError):
                classify_paths(paths)

    def test_correct_fork_candidate_can_be_checked(self):
        pull = verify_pull_request(FakeGitHub(), 17, "a" * 40, "b" * 40)
        self.assertEqual("author/market", pull["head"]["repo"]["full_name"])

    def test_old_approval_cannot_cover_changed_head_or_base(self):
        for field in ("head", "base"):
            api = FakeGitHub()
            api.pull[field]["sha"] = "c" * 40
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "changed"):
                verify_pull_request(api, 17, "a" * 40, "b" * 40)

    def test_closed_wrong_repository_and_non_default_base_rejected(self):
        for mutate in (lambda p: p.update(state="closed"),
                       lambda p: p["base"]["repo"].update(full_name="other/market"),
                       lambda p: p["base"].update(ref="unprotected")):
            api = FakeGitHub()
            mutate(api.pull)
            with self.assertRaises(ValueError):
                verify_pull_request(api, 17, "a" * 40, "b" * 40)

    def test_mutable_refs_and_invalid_pr_numbers_rejected(self):
        for number, base, head in ((0, "a" * 40, "b" * 40), (True, "a" * 40, "b" * 40), (17, "main", "b" * 40), (17, "a" * 40, "latest")):
            with self.subTest(number=number, base=base, head=head), self.assertRaises(ValueError):
                verify_pull_request(FakeGitHub(), number, base, head)

    def test_api_token_cannot_follow_a_foreign_path(self):
        api = GitHub("example/market", token="synthetic-only")
        for path in ("https://example.com/steal", "/repos/other/market/pulls", "/repos/example/market-evil/pulls"):
            with self.assertRaises(ValueError):
                api.request("GET", path)

    def test_merge_rechecks_age_even_after_earlier_successful_approval(self):
        api = FakeGitHub()
        verify_premerge(api, 17, "a" * 40, "b" * 40, datetime.datetime(2026, 1, 4, 12, tzinfo=datetime.timezone.utc))
        with self.assertRaisesRegex(ValueError, "24 hours"):
            verify_premerge(api, 17, "a" * 40, "b" * 40, datetime.datetime(2026, 1, 5, 1, tzinfo=datetime.timezone.utc))

    def test_merge_requires_success_from_the_gate_workflow(self):
        for mutate in (lambda s: s.update(state="pending"), lambda s: s["creator"].update(login="another-bot")):
            api = FakeGitHub()
            mutate(api.status)
            with self.assertRaisesRegex(ValueError, "owner gate"):
                verify_premerge(api, 17, "a" * 40, "b" * 40)

    def test_old_success_cannot_be_reused_on_the_same_head_with_a_new_base(self):
        api = FakeGitHub()
        api.pull["base"]["sha"] = "c" * 40
        with self.assertRaisesRegex(ValueError, "different PR or base"):
            verify_premerge(api, 17, "c" * 40, "b" * 40)


if __name__ == "__main__":
    unittest.main()
