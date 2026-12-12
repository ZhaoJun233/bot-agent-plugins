"""Timestamp-only governance refresh policy; no package, review or entry edits."""
import argparse
import copy
import datetime
import json
import re
import sys
from pathlib import Path

from jsonschema import ValidationError

from generate_catalog import _invalid_json, _unique_keys
from validate_governance import validate_governance

REFRESH_AFTER_HOURS = 72
ALERT_AFTER_HOURS = 120
APPROVAL_MAX_AGE_HOURS = 24
FILES = ("governance/ledger.json", "governance.json")
STAMP_FIELD = re.compile(rb'("generatedAt"[ \t\r\n]*:[ \t\r\n]*)"[^"\r\n]*"')


class GovernanceSourceError(ValueError):
    pass


def utc(value):
    return datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))


def now_utc():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)


def parse(payload):
    if len(payload) > 2 * 1024 * 1024:
        raise ValueError("Governance document exceeds limit")
    value = json.loads(payload.decode("utf-8"), object_pairs_hook=_unique_keys,
                       parse_constant=lambda _: _invalid_json())
    validate_governance(value)
    return value


def age_hours(payload, now):
    age = (now - utc(parse(payload)["generatedAt"])).total_seconds() / 3600
    if age < -5 / 60:
        raise ValueError("Governance timestamp is in the future")
    return age


def publication_state(payload, now):
    age = age_hours(payload, now)
    return "expired" if age > ALERT_AFTER_HOURS else "refresh_due" if age >= REFRESH_AFTER_HOURS else "current"


def replace_stamp(payload, stamp):
    # Preserve entries, whitespace and all other bytes, rather than reserializing
    # the ledger and silently broadening the automation's write scope.
    updated, count = STAMP_FIELD.subn(lambda match: match[1] + b'"' + stamp.encode("ascii") + b'"', payload)
    if count != 1:
        raise ValueError("Expected one plain generatedAt field")
    before, after = parse(payload), parse(updated)
    validate_governance(after, before)
    expected = copy.deepcopy(before)
    expected["generatedAt"] = stamp
    if after != expected:
        raise ValueError("Refresh changed governance entries")
    return updated


def timestamp_only(before, after):
    stamp = parse(after)["generatedAt"]
    if replace_stamp(before, stamp) != after:
        raise ValueError("Refresh may change only generatedAt bytes")


def prepare(documents, now):
    try:
        if set(documents) != set(FILES):
            raise ValueError("Exactly the two governance files are required")
        values = [parse(documents[path]) for path in FILES]
        for value in values:
            value["entries"].sort(key=lambda item: (item["id"], item["version"], item["sha256"]))
        if values[0] != values[1]:
            raise ValueError("Ledger and published governance must agree")
    except (ValueError, KeyError, UnicodeError, ValidationError) as error:
        raise GovernanceSourceError(str(error)) from None
    if publication_state(documents[FILES[1]], now) == "current":
        return None
    stamp = now.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {path: replace_stamp(payload, stamp) for path, payload in documents.items()}


def check_approval_age(payload, now):
    if age_hours(payload, now) > APPROVAL_MAX_AGE_HOURS:
        raise ValueError("Governance candidate is over 24 hours old; refresh and approve the new SHA")


def emit_result(result):
    print(json.dumps(result))
    if result["state"] in ("current", "pending_review") and not result.get("alert_failed"):
        return 0
    print("::error::Governance maintenance: " + result["state"], file=sys.stderr)
    if result.get("alert_failed"):
        print("::error::Governance issue notification failed", file=sys.stderr)
    return 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    try:
        now = now_utc()
        documents = {path: (args.root / path).read_bytes() for path in FILES}
        updates = prepare(documents, now)
        state = publication_state(documents[FILES[1]], now)
    except (OSError, ValueError, ValidationError, RecursionError):
        return emit_result({"state": "source_invalid"})
    if not updates:
        return emit_result({"state": state})
    try:
        for path, payload in updates.items():
            (args.root / path).write_bytes(payload)
    except OSError:
        return emit_result({"state": "refresh_blocked"})
    return emit_result({"state": "expired" if state == "expired" else "pending_review", "candidate": "pending_review"})


if __name__ == "__main__":
    raise SystemExit(main())
