"""Trusted scheduled maintenance: prepare one PR and report publication state.

No approval, merge, Release, review or governance-entry mutation is implemented.
"""
import argparse
import base64
import hashlib
import os
import urllib.error
import urllib.request
from jsonschema import ValidationError

from governance_refresh import (APPROVAL_MAX_AGE_HOURS, FILES, GovernanceSourceError, age_hours,
                                emit_result, now_utc, parse, prepare, publication_state, timestamp_only)
from marketplace_github import GitHub, GitHubError, NoRedirect, SHA, verify_pull_request

BRANCH = "automation/governance-refresh"
TITLE = "chore(market): refresh governance publication timestamp"
ALERT_TITLE = "Marketplace governance publication needs attention"
MARKER = "<!-- marketplace-governance-maintenance -->"
REVIEW = "/actions/workflows/maintainer-review.yml"


def published_feed(repository, default_branch):
    if default_branch != "main":
        raise ValueError("Governance publication is configured for main")
    url = "https://raw.githubusercontent.com/" + repository + "/main/governance.json"
    request = urllib.request.Request(url, headers={"User-Agent": "bot-agent-marketplace", "Cache-Control": "no-cache"})
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=30) as response:
            payload = response.read(2 * 1024 * 1024 + 1)
    except urllib.error.HTTPError as error:
        raise GitHubError("public_http_" + str(error.code)) from None
    except (urllib.error.URLError, TimeoutError):
        raise GitHubError("public_unavailable") from None
    parse(payload)
    return payload


def report_state(api, state):
    issues = api.get("/issues?state=open&creator=github-actions%5Bbot%5D&per_page=100")
    matches = [issue for issue in issues if issue.get("title") == ALERT_TITLE and MARKER in (issue.get("body") or "")]
    if len(matches) > 1:
        raise ValueError("Multiple maintenance alerts require maintainer reconciliation")
    existing = matches[0] if matches else None
    healthy = state in ("current", "pending_review")
    if healthy:
        if existing:
            api.write("POST", "/issues/" + str(existing["number"]) + "/comments", {"body": "The published governance feed is available and within the notification age limit again."})
            api.write("PATCH", "/issues/" + str(existing["number"]), {"state": "closed", "state_reason": "completed"})
        return
    body = MARKER + "\n\nPublication state: \u0060" + state + "\u0060.\nCheck the published governance feed and the pending timestamp PR. No package or approval was changed."
    if existing:
        if existing["body"] != body:
            api.write("PATCH", "/issues/" + str(existing["number"]), {"body": body})
            api.write("POST", "/issues/" + str(existing["number"]) + "/comments", {"body": "Publication state changed to \u0060" + state + "\u0060."})
    else:
        api.write("POST", "/issues", {"title": ALERT_TITLE, "body": body})


def prior_refresh(api, default_branch, base_sha):
    owner = api.repository.split("/")[0]
    pulls = api.get("/pulls?state=open&base=" + default_branch + "&head=" + owner + ":" + BRANCH + "&per_page=10")
    if len(pulls) > 1:
        raise ValueError("Multiple refresh PRs require reconciliation")
    reference = api.get("/git/ref/heads/" + BRANCH, missing_ok=True)
    if not pulls:
        if reference:
            closed = api.get("/pulls?state=closed&base=" + default_branch + "&head=" + owner + ":" + BRANCH + "&per_page=100")
            merged = [item for item in closed if item.get("merged_at") and item["head"]["sha"] == reference["object"]["sha"]
                      and item["title"] == TITLE and MARKER in (item.get("body") or "")]
            if len(merged) != 1:
                raise ValueError("Unknown or unmerged refresh branch; preserve it for maintainer review")
            verify_owned_diff(api, merged[0], base_sha)
        return None, reference
    pull = pulls[0]
    if (pull["title"] != TITLE or MARKER not in (pull.get("body") or "")
            or pull["head"]["repo"]["full_name"] != api.repository
            or not reference or reference["object"]["sha"] != pull["head"]["sha"]):
        raise ValueError("Refresh branch identity changed")
    verify_owned_diff(api, pull, base_sha)
    return pull, reference


def verify_owned_diff(api, pull, base_sha):
    changed = api.get("/pulls/" + str(pull["number"]) + "/files?per_page=100")
    if len(changed) != 2 or {item["filename"] for item in changed} != set(FILES) or any(item["status"] != "modified" for item in changed):
        raise ValueError("Existing PR contains changes beyond governance timestamps")
    head = pull["head"]["sha"]
    ancestor = api.get("/compare/" + base_sha + "..." + head)["merge_base_commit"]["sha"]
    stamps = set()
    for path in FILES:
        candidate = api.file(path, head)
        timestamp_only(api.file(path, ancestor), candidate)
        stamps.add(parse(candidate)["generatedAt"])
    if len(stamps) != 1:
        raise ValueError("Candidate timestamps disagree")


def verified_review_run(api, number, base_sha, head):
    if type(number) is not int or number <= 0 or not SHA.fullmatch(base_sha) or not SHA.fullmatch(head):
        raise ValueError("Invalid refresh review identity")
    response = api.get(REVIEW + "/runs?branch=main&event=workflow_dispatch&head_sha=" + base_sha + "&per_page=100")
    runs = response["workflow_runs"]
    if not isinstance(runs, list) or type(response["total_count"]) is not int or response["total_count"] != len(runs):
        raise ValueError("Incomplete review run history")
    prefix = f"Review PR {number} at "
    matches = [run for run in runs if run["display_title"].startswith(prefix)]
    if not matches:
        raise ValueError("No matching review dispatch; verify or dispatch the exact candidate manually")
    if any(type(run[key]) is not int or run[key] <= 0 for run in matches for key in ("id", "run_number", "run_attempt")):
        raise ValueError("Invalid review run identity")
    if any(len({run[key] for run in matches}) != len(matches) for key in ("id", "run_number")):
        raise ValueError("Ambiguous review run history")
    latest = max(matches, key=lambda run: run["run_number"])
    if (latest["display_title"] != prefix + head or latest["event"] != "workflow_dispatch"
            or latest["path"] != ".github/workflows/maintainer-review.yml"
            or latest["head_branch"] != "main" or latest["head_sha"] != base_sha):
        raise ValueError("Review run does not match the trusted workflow and base")
    active = latest["status"] in ("queued", "in_progress", "waiting", "pending", "requested") and latest["conclusion"] is None
    if not active and not (latest["status"] == "completed" and latest["conclusion"] == "success"):
        raise ValueError("Latest review is neither active nor successful")
    return latest["id"]


def create_refresh(api, base_sha, default_branch, documents, updates, now):
    pull, reference = prior_refresh(api, default_branch, base_sha)
    if pull:
        head = pull["head"]["sha"]
        ancestor = api.get("/compare/" + base_sha + "..." + head)["merge_base_commit"]["sha"]
        if ancestor != base_sha:
            raise ValueError("Pending refresh base changed; preserve the candidate for maintainer reconciliation")
        if age_hours(api.file("governance.json", head), now) <= APPROVAL_MAX_AGE_HOURS:
            run_id = verified_review_run(api, pull["number"], base_sha, head)
            # Closing a PR can leave both refs unchanged while the run lookup is in flight.
            current = verify_pull_request(api, pull["number"], base_sha, head)
            if (current["head"]["ref"] != BRANCH or current["head"]["repo"]["full_name"] != api.repository
                    or api.get("/git/ref/heads/main")["object"]["sha"] != base_sha
                    or api.get("/git/ref/heads/" + BRANCH)["object"]["sha"] != head):
                raise ValueError("Refresh identity changed during candidate verification")
            return {"pr_number": pull["number"], "candidate_sha": head, "base_sha": base_sha,
                    "pending_current": True, "review_run_id": run_id}
    base = api.get("/git/commits/" + base_sha)
    entries = []
    for path in FILES:
        timestamp_only(documents[path], updates[path])
        blob = api.write("POST", "/git/blobs", {"content": base64.b64encode(updates[path]).decode("ascii"), "encoding": "base64"})
        entries.append({"path": path, "mode": "100644", "type": "blob", "sha": blob["sha"]})
    tree = api.write("POST", "/git/trees", {"base_tree": base["tree"]["sha"], "tree": entries})
    parents = [base_sha]
    if reference and reference["object"]["sha"] != base_sha:
        parents.append(reference["object"]["sha"])
    commit = api.write("POST", "/git/commits", {"message": TITLE, "tree": tree["sha"], "parents": parents})
    # Recheck main before updating an owned branch. A concurrent branch change
    # also makes the non-force ref update fail instead of losing its commits.
    if api.get("/git/ref/heads/" + default_branch)["object"]["sha"] != base_sha:
        raise ValueError("Main changed during preparation; retry on its new snapshot")
    if reference:
        api.write("PATCH", "/git/refs/heads/" + BRANCH, {"sha": commit["sha"], "force": False})
    else:
        api.write("POST", "/git/refs", {"ref": "refs/heads/" + BRANCH, "sha": commit["sha"]})
    if pull is None:
        pull = api.write("POST", "/pulls", {"title": TITLE, "head": BRANCH, "base": default_branch,
            "body": MARKER + "\n\nOnly generatedAt in governance/ledger.json and governance.json changes. Maintainer approval and merge are required; this automation never approves or merges."})
    # Token-created PRs must not rely on an implicit PR event running validation.
    api.write("POST", REVIEW + "/dispatches", {"ref": default_branch,
        "inputs": {"pr_number": str(pull["number"]), "base_sha": base_sha, "candidate_sha": commit["sha"]}})
    return {"pr_number": pull["number"], "candidate_sha": commit["sha"], "base_sha": base_sha}


def notify(api, result):
    try:
        report_state(api, result["state"])
    except (GitHubError, OSError, ValueError, TypeError, KeyError, AttributeError):
        result["alert_failed"] = True
    return result


class RefreshBlocked(ValueError):
    def __init__(self, reason, result):
        super().__init__(reason)
        self.result = result


def maintain(api, read_public=published_feed, now=None):
    now = now or now_utc()
    default_branch = "main"
    try:
        base_sha = api.get("/git/ref/heads/main")["object"]["sha"]
        published = read_public(api.repository, default_branch)
        state = publication_state(published, now)
        documents = {path: api.file(path, base_sha) for path in FILES}
        if hashlib.sha256(published).digest() != hashlib.sha256(documents["governance.json"]).digest():
            return notify(api, {"state": "public_source_mismatch"})
        updates = prepare(documents, now)
    except (GitHubError, OSError) as error:
        state = str(error) if isinstance(error, GitHubError) and str(error).startswith("public_") else "github_api_unavailable"
        return notify(api, {"state": state})
    except GovernanceSourceError:
        return notify(api, {"state": "source_invalid"})
    except (ValueError, KeyError, TypeError, AttributeError, ValidationError, RecursionError):
        return notify(api, {"state": "public_invalid"})
    if updates is None:
        return notify(api, {"state": state})
    try:
        prepared = create_refresh(api, base_sha, default_branch, documents, updates, now)
    except (ValueError, GitHubError, OSError, KeyError, TypeError, AttributeError, ValidationError, RecursionError) as error:
        result = notify(api, {"state": "refresh_blocked", "publication": state})
        raise RefreshBlocked(str(error), result) from error
    return notify(api, {"state": "expired" if state == "expired" else "pending_review",
                        "candidate": "pending_review", **prepared})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", required=True)
    args = parser.parse_args()
    if (os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("GITHUB_REF") != "refs/heads/main"
            or os.environ.get("GITHUB_EVENT_NAME") not in ("schedule", "workflow_dispatch")):
        raise SystemExit("Run maintenance only from the trusted main-branch workflow")
    try:
        result = maintain(GitHub(args.repository), published_feed)
    except RefreshBlocked as error:
        result = error.result
    except (KeyError, ValueError, GitHubError):
        result = {"state": "github_api_unavailable", "alert_failed": True}
    return emit_result(result)


if __name__ == "__main__":
    raise SystemExit(main())
