"""Tests for backfill.translate_history(), with recorded REST responses (app/tests/payloads/rest_*.json).

No network and no database: the history is built from the recordings.
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from backfill import RepositoryHistory, UpdatesIssue, translate_history
from github_events import Translation, translate_event
from status_page import ACTIVITY_LIMIT

LoadPayload = Callable[[str], Any]

REPOSITORY_ID = 9_000_000_000_101  # octo-org/website, as in every test payload
RECEIVED_AT = datetime(2026, 12, 6, 9, 0, tzinfo=UTC)


def history_of(load_payload: LoadPayload, **changes: Any) -> RepositoryHistory:
    """The recorded history of octo-org/website, with any field replaced."""
    issues = load_payload("rest_issues")
    [updates_issue] = [issue for issue in issues if issue["number"] == 3]
    recorded = {
        "github_id": REPOSITORY_ID,
        "full_name": "octo-org/website",
        "default_branch": "main",
        "issues": issues,
        "pulls": load_payload("rest_pulls"),
        "workflow_runs": load_payload("rest_workflow_runs")["workflow_runs"],
        "updates_issues": [UpdatesIssue(updates_issue, load_payload("rest_issue_comments"))],
    }
    return RepositoryHistory(**(recorded | changes))


def keys(translations: list[Translation]) -> list[str]:
    return [translation.activity.source_key for translation in translations]


def at(text: str) -> datetime:
    return datetime.fromisoformat(text)


# ----------------------------------------------------------------- activity


def test_the_recorded_history_becomes_activity_newest_first(load_payload: LoadPayload) -> None:
    plan = translate_history(history_of(load_payload), RECEIVED_AT)

    assert [(t.activity.occurred_at, t.activity.kind, t.activity.source_key) for t in plan.activity] == [
        (at("2026-12-05T14:35:00Z"), "checks_passed", "workflow_run:9000000030433:1"),
        (at("2026-12-05T14:30:00Z"), "feature_finished", "pull_request:42:merged"),
        (at("2026-12-05T13:00:00Z"), "item_resolved", "issue:17:closed:2026-12-05T13:00:00Z"),
        (at("2026-12-05T11:00:00Z"), "review_started", "pull_request:42:review_started"),
        (at("2026-12-04T15:00:00Z"), "review_started", "pull_request:43:review_started"),
        (at("2026-12-04T10:10:00Z"), "checks_failed", "workflow_run:9000000030420:1"),
        (at("2026-12-04T09:15:00Z"), "item_added", "issue:17:opened"),
        (at("2026-12-03T16:40:00Z"), "item_added", "issue:19:opened"),
        (at("2026-11-28T10:00:00Z"), "item_added", "issue:12:opened"),
        (at("2026-11-27T10:00:00Z"), "review_started", "pull_request:40:review_started"),
        (at("2026-11-26T08:30:00Z"), "item_resolved", "issue:9:closed:2026-11-26T08:30:00Z"),
        (at("2026-11-25T12:00:00Z"), "item_added", "issue:9:opened"),
    ]
    assert plan.skipped == 0


def test_titles_are_the_webhooks_plain_english(load_payload: LoadPayload) -> None:
    plan = translate_history(history_of(load_payload), RECEIVED_AT)
    titles = {t.activity.source_key: t.activity.title for t in plan.activity}

    assert titles["pull_request:42:merged"] == "Finished and added: Online ordering form"
    assert titles["pull_request:43:review_started"] == "Ready for review: Opening hours on the contact page"
    assert titles["issue:19:opened"] == "Added to the list: Add a gluten-free section to the menu"
    assert titles["issue:17:closed:2026-12-05T13:00:00Z"] == "Resolved: Menu prices showed without tax"
    assert titles["workflow_run:9000000030420:1"] == "Automated checks spotted a problem; the team is on it"


def test_what_webhooks_ignore_is_left_out(load_payload: LoadPayload) -> None:
    found = keys(translate_history(history_of(load_payload), RECEIVED_AT).activity)

    assert not any(key.startswith("pull_request:44:") for key in found)  # a draft
    assert not any(key.startswith("issue:12:closed") for key in found)  # closed as not planned
    assert not any(key.startswith("issue:3:") for key in found)  # the client-updates issue
    assert not any(key.startswith("issue:42:") for key in found)  # a pull request in the issues list
    assert not any(key.startswith("pull_request:40:merged") for key in found)  # closed without merging
    for run_id in (9000000030440, 9000000030425, 9000000030415):  # cancelled; a fork's; another branch's
        assert f"workflow_run:{run_id}:1" not in found


def test_pull_requests_in_the_issues_list_are_left_to_the_pulls_list(load_payload: LoadPayload) -> None:
    [pull_request_as_issue] = [issue for issue in load_payload("rest_issues") if "pull_request" in issue]
    history = history_of(load_payload, issues=[pull_request_as_issue], pulls=[], workflow_runs=[], updates_issues=[])

    assert translate_history(history, RECEIVED_AT).activity == []


def test_the_same_object_twice_gives_one_activity_per_key(load_payload: LoadPayload) -> None:
    issues = load_payload("rest_issues")
    history = history_of(load_payload, issues=issues + issues, pulls=[], workflow_runs=[], updates_issues=[])

    found = keys(translate_history(history, RECEIVED_AT).activity)

    assert len(found) == len(set(found)) == 6


def test_only_the_newest_items_the_page_shows_are_kept(load_payload: LoadPayload) -> None:
    [template] = [issue for issue in load_payload("rest_issues") if issue["number"] == 19]
    start = datetime(2026, 10, 1, tzinfo=UTC)
    issues = [
        template | {"number": n, "created_at": (start + timedelta(hours=n)).strftime("%Y-%m-%dT%H:%M:%SZ")}
        for n in range(1, ACTIVITY_LIMIT + 11)
    ]
    history = history_of(load_payload, issues=issues, pulls=[], workflow_runs=[], updates_issues=[])

    found = keys(translate_history(history, RECEIVED_AT).activity)

    assert found == [f"issue:{n}:opened" for n in range(ACTIVITY_LIMIT + 10, 10, -1)]


def test_activity_carries_no_checks_state(load_payload: LoadPayload) -> None:
    # The state is set once, from the newest run, not by each stored run.
    plan = translate_history(history_of(load_payload), RECEIVED_AT)

    assert all(translation.checks_state is None for translation in plan.activity)


# ------------------------------------------------------------------- checks


def run_at(load_payload: LoadPayload, **changes: Any) -> dict[str, Any]:
    """A successful run on main, from the recording, with changes."""
    [run] = [run for run in load_payload("rest_workflow_runs")["workflow_runs"] if run["id"] == 9000000030433]
    return run | changes


def test_checks_follow_the_newest_run_that_says_something(load_payload: LoadPayload) -> None:
    # The newest run was cancelled, which leaves the checks as the run before left them.
    assert translate_history(history_of(load_payload), RECEIVED_AT).checks_state == "passing"


@pytest.mark.parametrize(
    ("newest", "expected"),
    [
        ({"status": "completed", "conclusion": "failure"}, "failing"),
        ({"status": "completed", "conclusion": "timed_out"}, "failing"),
        ({"status": "in_progress", "conclusion": None}, "pending"),
        ({"status": "queued", "conclusion": None}, "pending"),
        ({"status": "completed", "conclusion": "skipped"}, "passing"),  # says nothing: the older run counts
    ],
)
def test_the_newest_run_sets_the_checks(load_payload: LoadPayload, newest: dict[str, Any], expected: str) -> None:
    runs = [
        run_at(load_payload, id=2, updated_at="2026-12-06T08:00:00Z", **newest),
        run_at(load_payload, id=1, updated_at="2026-12-05T08:00:00Z"),
    ]
    history = history_of(load_payload, workflow_runs=runs)

    assert translate_history(history, RECEIVED_AT).checks_state == expected


def test_a_rerun_that_finished_last_counts_as_newest(load_payload: LoadPayload) -> None:
    # Run 1 was re-run after run 2 failed, and passed: the last webhook said "passing".
    runs = [
        run_at(load_payload, id=2, conclusion="failure", updated_at="2026-12-05T10:00:00Z"),
        run_at(load_payload, id=1, run_attempt=2, updated_at="2026-12-05T11:00:00Z"),
    ]

    assert translate_history(history_of(load_payload, workflow_runs=runs), RECEIVED_AT).checks_state == "passing"


def test_no_runs_leave_the_checks_unknown(load_payload: LoadPayload) -> None:
    assert translate_history(history_of(load_payload, workflow_runs=[]), RECEIVED_AT).checks_state is None


# -------------------------------------------------------------------- notes


def test_update_comments_by_writers_become_notes(load_payload: LoadPayload) -> None:
    plan = translate_history(history_of(load_payload), RECEIVED_AT)
    notes = {translation.note.comment_id: translation.note for translation in plan.notes}

    assert set(notes) == {9000000000501, 9000000000502}  # not a stranger's, not a plain comment
    assert notes[9000000000502].body == "Menu pages are live, with the new photos."
    assert notes[9000000000502].author == "octocat"
    assert notes[9000000000502].created_at == at("2026-12-01T10:00:00Z")
    assert notes[9000000000501].body.startswith("The online ordering form is ready for review.\nNext")


def test_comments_on_an_issue_without_the_label_give_no_notes(load_payload: LoadPayload) -> None:
    [updates_issue] = history_of(load_payload).updates_issues
    unlabelled = UpdatesIssue(updates_issue.issue | {"labels": []}, updates_issue.comments)

    plan = translate_history(history_of(load_payload, updates_issues=[unlabelled]), RECEIVED_AT)

    assert plan.notes == []


def test_notes_are_not_activity(load_payload: LoadPayload) -> None:
    history = history_of(load_payload, issues=[], pulls=[], workflow_runs=[])

    plan = translate_history(history, RECEIVED_AT)

    assert plan.activity == []
    assert len(plan.notes) == 2


# --------------------------------------------------------- untrusted input


def test_malformed_objects_are_skipped_and_counted(load_payload: LoadPayload) -> None:
    issues = load_payload("rest_issues")
    without_title = {key: value for key, value in issues[3].items() if key != "title"}  # issue #19
    runs = [run_at(load_payload, id="not a number")]
    history = history_of(load_payload, issues=[*issues, "not an object", without_title], workflow_runs=runs)

    plan = translate_history(history, RECEIVED_AT)

    assert plan.skipped == 3  # the string, the issue without a title, the run with a bad ID
    assert "issue:17:opened" in keys(plan.activity)  # the rest still counts


def test_an_updates_issue_that_isnt_an_object_is_skipped(load_payload: LoadPayload) -> None:
    history = history_of(load_payload, updates_issues=[UpdatesIssue("not an issue", ["/update hi"])])

    assert translate_history(history, RECEIVED_AT).skipped == 1


def test_received_at_must_be_aware(load_payload: LoadPayload) -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        translate_history(history_of(load_payload), datetime(2026, 12, 6, 9, 0))


# ------------------------------------------- the same result as the webhooks


def strip_merged(pull_request: dict[str, Any]) -> dict[str, Any]:
    """A webhook's pull request as the pulls list sends it: without the merged flag."""
    return {key: value for key, value in pull_request.items() if key != "merged"}


@pytest.mark.parametrize(
    ("event", "payload_name", "as_history"),
    [
        ("issues", "issues_opened", lambda p: {"issues": [p["issue"]]}),
        ("issues", "issues_closed", lambda p: {"issues": [p["issue"]]}),
        ("pull_request", "pull_request_opened", lambda p: {"pulls": [strip_merged(p["pull_request"])]}),
        ("pull_request", "pull_request_closed_merged", lambda p: {"pulls": [strip_merged(p["pull_request"])]}),
        ("workflow_run", "workflow_run_completed", lambda p: {"workflow_runs": [p["workflow_run"]]}),
    ],
)
def test_a_backfilled_event_has_the_webhooks_key_title_and_time(
    load_payload: LoadPayload, event: str, payload_name: str, as_history: Callable[[dict[str, Any]], dict[str, Any]]
) -> None:
    # So the unique (repository_id, source_key) stops a webhook and the
    # backfill from storing the same event twice.
    payload = load_payload(payload_name)
    from_webhook = translate_event(event, payload, RECEIVED_AT).activity
    empty = {"issues": [], "pulls": [], "workflow_runs": [], "updates_issues": []}

    plan = translate_history(history_of(load_payload, **(empty | as_history(payload))), RECEIVED_AT)

    assert from_webhook in [translation.activity for translation in plan.activity]


def test_a_backfilled_update_is_the_webhooks_note(load_payload: LoadPayload) -> None:
    payload = load_payload("issue_comment_created")
    from_webhook = translate_event("issue_comment", payload, RECEIVED_AT).note
    history = history_of(
        load_payload, issues=[], pulls=[], workflow_runs=[],
        updates_issues=[UpdatesIssue(payload["issue"], [payload["comment"]])],
    )

    [translation] = translate_history(history, RECEIVED_AT).notes

    assert translation.note == from_webhook
