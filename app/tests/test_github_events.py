"""Tests for github_events.py: signature verification and event translation.

No Flask and no database. Payloads come from app/tests/payloads/; each test
changes its own copy to make a variant (a draft, an unmerged close, ...).
"""

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import pytest

import models
from github_events import (
    CHECKS_FAILED_TITLE,
    CHECKS_PASSED_TITLE,
    SOURCE_KEY_MAX_LENGTH,
    TITLE_MAX_LENGTH,
    PayloadError,
    translate_event,
    verify_signature,
)

LoadPayload = Callable[[str], dict[str, Any]]

REPOSITORY_ID = 9_000_000_000_101  # the placeholder repository in every payload
RECEIVED_AT = datetime(2026, 12, 5, 14, 31, tzinfo=UTC)
PUSH_AFTER = "a10867b14bb761a232cd80139fbd4c0d33264240"
DELETE = object()  # set_path() value that removes the field


def set_path(payload: dict[str, Any], path: str, value: object) -> dict[str, Any]:
    """Set (or, with DELETE, remove) the field at a dotted path; returns the payload."""
    *parents, last = path.split(".")
    target = payload
    for key in parents:
        target = target[key]
    if value is DELETE:
        del target[last]
    else:
        target[last] = value
    return payload


def utf16_length(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


# ---------------------------------------------------------------- signatures


class TestVerifySignature:
    # GitHub's published example, from "Validating webhook deliveries".
    SECRET = "It's a Secret to Everybody"
    BODY = b"Hello, World!"
    SIGNATURE = "sha256=757107ea0eb2509fc211221cce984b8a37570b6d7586c22c46f4379c8b043e17"

    def test_accepts_githubs_published_example(self) -> None:
        assert verify_signature(self.SECRET, self.BODY, self.SIGNATURE) is True

    def test_rejects_a_missing_header(self) -> None:
        assert verify_signature(self.SECRET, self.BODY, None) is False

    def test_rejects_an_empty_header(self) -> None:
        assert verify_signature(self.SECRET, self.BODY, "") is False

    def test_rejects_the_sha1_prefix(self) -> None:
        sha1_style = self.SIGNATURE.replace("sha256=", "sha1=")

        assert verify_signature(self.SECRET, self.BODY, sha1_style) is False

    def test_rejects_the_digest_without_its_prefix(self) -> None:
        assert verify_signature(self.SECRET, self.BODY, self.SIGNATURE.removeprefix("sha256=")) is False

    def test_rejects_a_wrong_secret(self) -> None:
        assert verify_signature("It's a Secret to Nobody", self.BODY, self.SIGNATURE) is False

    def test_rejects_a_changed_body(self) -> None:
        assert verify_signature(self.SECRET, b"Hello, World?", self.SIGNATURE) is False

    def test_rejects_a_non_ascii_header_without_raising(self) -> None:
        # hmac.compare_digest raises TypeError for non-ASCII str values.
        assert verify_signature(self.SECRET, self.BODY, "sha256=757107ea0eb2509fc211221cce984b8é") is False

    def test_refuses_to_verify_with_an_empty_secret(self) -> None:
        with pytest.raises(ValueError, match="secret is empty"):
            verify_signature("", self.BODY, self.SIGNATURE)


# ---------------------------------------------------------------------- push


def test_push_with_new_commits_is_work_saved(load_payload: LoadPayload) -> None:
    translation = translate_event("push", load_payload("push"), RECEIVED_AT)

    assert translation.ignored is False
    assert translation.repository_github_id == REPOSITORY_ID
    assert translation.checks_state is None
    activity = translation.activity
    assert activity is not None
    assert activity.kind == "work_saved"
    assert activity.title == "3 changes saved"
    assert activity.occurred_at == datetime(2026, 12, 5, 14, 30, tzinfo=UTC)  # repository.pushed_at
    assert activity.source_key == f"push:refs/heads/main:{PUSH_AFTER}"


def test_push_with_one_commit_says_one_change(load_payload: LoadPayload) -> None:
    payload = load_payload("push")
    payload["commits"] = payload["commits"][:1]

    activity = translate_event("push", payload, RECEIVED_AT).activity

    assert activity is not None
    assert activity.title == "1 change saved"


def test_push_counts_only_commits_not_pushed_before(load_payload: LoadPayload) -> None:
    # Merging a branch lists its commits again, marked distinct: false.
    payload = load_payload("push")
    for commit in payload["commits"][:2]:
        commit["distinct"] = False

    activity = translate_event("push", payload, RECEIVED_AT).activity

    assert activity is not None
    assert activity.title == "1 change saved"


def test_push_counts_every_commit_when_distinct_is_missing(load_payload: LoadPayload) -> None:
    payload = load_payload("push")
    for commit in payload["commits"]:
        del commit["distinct"]

    activity = translate_event("push", payload, RECEIVED_AT).activity

    assert activity is not None
    assert activity.title == "3 changes saved"


def test_push_with_no_new_commits_is_ignored(load_payload: LoadPayload) -> None:
    # For example, fast-forwarding main to a branch that was already pushed.
    payload = load_payload("push")
    for commit in payload["commits"]:
        commit["distinct"] = False

    translation = translate_event("push", payload, RECEIVED_AT)

    assert translation.ignored_reason == "no new commits"
    assert translation.activity is None


def test_push_with_no_commits_is_ignored(load_payload: LoadPayload) -> None:
    payload = load_payload("push")
    payload["commits"] = []

    assert translate_event("push", payload, RECEIVED_AT).ignored_reason == "no new commits"


def test_push_that_deletes_a_branch_is_ignored(load_payload: LoadPayload) -> None:
    payload = load_payload("push")
    payload.update(deleted=True, after="0" * 40, commits=[], head_commit=None)

    assert translate_event("push", payload, RECEIVED_AT).ignored is True


def test_push_to_a_tag_is_ignored(load_payload: LoadPayload) -> None:
    payload = load_payload("push")
    payload["ref"] = "refs/tags/v1.0.0"

    translation = translate_event("push", payload, RECEIVED_AT)

    assert translation.ignored is True
    assert "tag" in (translation.ignored_reason or "")


@pytest.mark.parametrize(
    ("pushed_at", "expected"),
    [
        pytest.param(1_796_481_000, datetime(2026, 12, 5, 14, 30, tzinfo=UTC), id="unix-seconds"),
        pytest.param("2026-12-05T09:30:00-05:00", datetime(2026, 12, 5, 14, 30, tzinfo=UTC), id="iso-with-offset"),
        pytest.param("2026-12-05T14:30:00Z", datetime(2026, 12, 5, 14, 30, tzinfo=UTC), id="iso-utc"),
        pytest.param(DELETE, RECEIVED_AT, id="missing"),
        pytest.param(None, RECEIVED_AT, id="null"),
        pytest.param("yesterday", RECEIVED_AT, id="not-a-time"),
        pytest.param("2026-12-05T14:30:00", RECEIVED_AT, id="iso-without-zone"),
        pytest.param(True, RECEIVED_AT, id="boolean"),
    ],
)
def test_push_time_comes_from_pushed_at_or_the_delivery(
    load_payload: LoadPayload, pushed_at: object, expected: datetime
) -> None:
    payload = set_path(load_payload("push"), "repository.pushed_at", pushed_at)

    activity = translate_event("push", payload, RECEIVED_AT).activity

    assert activity is not None
    assert activity.occurred_at == expected
    assert activity.occurred_at.tzinfo is UTC


def test_push_source_key_fits_its_column_for_a_long_branch_name(load_payload: LoadPayload) -> None:
    payload = load_payload("push")
    payload["ref"] = "refs/heads/" + "feature/" * 30 + "ordering"

    first = translate_event("push", payload, RECEIVED_AT).activity
    second = translate_event("push", payload, RECEIVED_AT).activity

    assert first is not None and second is not None
    assert utf16_length(first.source_key) <= SOURCE_KEY_MAX_LENGTH
    assert first.source_key.startswith("push:") and first.source_key.endswith(f":{PUSH_AFTER}")
    assert first.source_key == second.source_key  # stable, so redelivered pushes still dedupe


# -------------------------------------------------------------- pull requests


def test_opened_pull_request_is_ready_for_review(load_payload: LoadPayload) -> None:
    translation = translate_event("pull_request", load_payload("pull_request_opened"), RECEIVED_AT)

    assert translation.repository_github_id == REPOSITORY_ID
    activity = translation.activity
    assert activity is not None
    assert activity.kind == "review_started"
    assert activity.title == "Ready for review: Online ordering form"
    assert activity.occurred_at == datetime(2026, 12, 5, 11, 0, tzinfo=UTC)  # pull_request.created_at
    assert activity.source_key == "pull_request:42:review_started"


def test_opened_draft_pull_request_is_ignored(load_payload: LoadPayload) -> None:
    payload = set_path(load_payload("pull_request_opened"), "pull_request.draft", True)

    translation = translate_event("pull_request", payload, RECEIVED_AT)

    assert translation.ignored_reason == "draft pull request"


def test_draft_marked_ready_for_review_matches_an_opened_pull_request(load_payload: LoadPayload) -> None:
    payload = load_payload("pull_request_opened")
    payload["action"] = "ready_for_review"
    set_path(payload, "pull_request.updated_at", "2026-12-05T12:00:00Z")

    activity = translate_event("pull_request", payload, RECEIVED_AT).activity

    assert activity is not None
    assert activity.kind == "review_started"
    assert activity.title == "Ready for review: Online ordering form"
    assert activity.occurred_at == datetime(2026, 12, 5, 12, 0, tzinfo=UTC)  # pull_request.updated_at
    # The same key as "opened", so a pull request is announced only once.
    assert activity.source_key == "pull_request:42:review_started"


def test_merged_pull_request_is_feature_finished(load_payload: LoadPayload) -> None:
    activity = translate_event("pull_request", load_payload("pull_request_closed_merged"), RECEIVED_AT).activity

    assert activity is not None
    assert activity.kind == "feature_finished"
    assert activity.title == "Finished and added: Online ordering form"
    assert activity.occurred_at == datetime(2026, 12, 5, 14, 30, tzinfo=UTC)  # pull_request.merged_at
    assert activity.source_key == "pull_request:42:merged"


def test_pull_request_closed_without_merging_is_ignored(load_payload: LoadPayload) -> None:
    payload = load_payload("pull_request_closed_merged")
    set_path(payload, "pull_request.merged", False)
    set_path(payload, "pull_request.merged_at", None)

    translation = translate_event("pull_request", payload, RECEIVED_AT)

    assert translation.ignored_reason == "pull request closed without merging"


@pytest.mark.parametrize("action", ["synchronize", "labeled", "reopened", "converted_to_draft", "edited"])
def test_other_pull_request_actions_are_ignored(load_payload: LoadPayload, action: str) -> None:
    payload = load_payload("pull_request_opened")
    payload["action"] = action

    translation = translate_event("pull_request", payload, RECEIVED_AT)

    assert translation.ignored_reason == f"unsupported action: pull_request {action}"


def test_unsupported_actions_are_ignored_before_the_payload_is_checked() -> None:
    # A new action may come with a different payload; it must not be a 400.
    translation = translate_event("pull_request", {"action": "something_new"}, RECEIVED_AT)

    assert translation.ignored is True


# --------------------------------------------------------------------- issues


def test_opened_issue_is_item_added(load_payload: LoadPayload) -> None:
    activity = translate_event("issues", load_payload("issues_opened"), RECEIVED_AT).activity

    assert activity is not None
    assert activity.kind == "item_added"
    assert activity.title == "Added to the list: Menu prices showed without tax"
    assert activity.occurred_at == datetime(2026, 12, 4, 9, 15, tzinfo=UTC)  # issue.created_at
    assert activity.source_key == "issue:17:opened"


def test_closed_issue_is_item_resolved(load_payload: LoadPayload) -> None:
    activity = translate_event("issues", load_payload("issues_closed"), RECEIVED_AT).activity

    assert activity is not None
    assert activity.kind == "item_resolved"
    assert activity.title == "Resolved: Menu prices showed without tax"
    assert activity.occurred_at == datetime(2026, 12, 5, 13, 0, tzinfo=UTC)  # issue.closed_at
    assert activity.source_key == "issue:17:closed:2026-12-05T13:00:00Z"


@pytest.mark.parametrize("state_reason", [DELETE, None, "completed"], ids=["missing", "null", "completed"])
def test_issue_closed_as_completed_or_without_a_reason_is_resolved(
    load_payload: LoadPayload, state_reason: object
) -> None:
    payload = set_path(load_payload("issues_closed"), "issue.state_reason", state_reason)

    activity = translate_event("issues", payload, RECEIVED_AT).activity

    assert activity is not None
    assert activity.kind == "item_resolved"


@pytest.mark.parametrize("state_reason", ["not_planned", "duplicate", "a_reason_github_adds_later"])
def test_issue_closed_for_another_reason_is_ignored(load_payload: LoadPayload, state_reason: str) -> None:
    payload = set_path(load_payload("issues_closed"), "issue.state_reason", state_reason)

    translation = translate_event("issues", payload, RECEIVED_AT)

    assert translation.ignored_reason == f"issue closed as {state_reason}"


def test_closing_an_issue_again_is_a_new_activity(load_payload: LoadPayload) -> None:
    first_close = translate_event("issues", load_payload("issues_closed"), RECEIVED_AT).activity
    reclosed = set_path(load_payload("issues_closed"), "issue.closed_at", "2026-12-06T08:00:00Z")
    second_close = translate_event("issues", reclosed, RECEIVED_AT).activity

    assert first_close is not None and second_close is not None
    assert first_close.source_key != second_close.source_key


def test_issue_close_key_is_the_same_whatever_offset_github_uses(load_payload: LoadPayload) -> None:
    # The backfill may read the same close in another format; the key must match.
    payload = set_path(load_payload("issues_closed"), "issue.closed_at", "2026-12-05T08:00:00-05:00")

    activity = translate_event("issues", payload, RECEIVED_AT).activity

    assert activity is not None
    assert activity.source_key == "issue:17:closed:2026-12-05T13:00:00Z"


@pytest.mark.parametrize("action", ["reopened", "edited", "labeled", "deleted"])
def test_other_issue_actions_are_ignored(load_payload: LoadPayload, action: str) -> None:
    payload = load_payload("issues_opened")
    payload["action"] = action

    assert translate_event("issues", payload, RECEIVED_AT).ignored_reason == f"unsupported action: issues {action}"


@pytest.mark.parametrize("payload_name", ["issues_opened", "issues_closed"])
@pytest.mark.parametrize("label", ["client-updates", "Client-Updates"])
def test_the_client_updates_issue_is_not_activity(load_payload: LoadPayload, payload_name: str, label: str) -> None:
    payload = load_payload(payload_name)
    payload["issue"]["labels"] = [{"name": "documentation"}, {"name": label}]

    assert translate_event("issues", payload, RECEIVED_AT).ignored_reason == "issue labelled client-updates"


@pytest.mark.parametrize("labels", [DELETE, None, "client-updates", ["client-updates"], [{"name": None}]])
def test_issues_without_a_list_of_label_objects_still_count(load_payload: LoadPayload, labels: object) -> None:
    # Only a label object named client-updates keeps an issue out of the feed;
    # anything else in the field must not turn an ordinary issue into a 400.
    payload = set_path(load_payload("issues_opened"), "issue.labels", labels)

    activity = translate_event("issues", payload, RECEIVED_AT).activity

    assert activity is not None
    assert activity.kind == "item_added"


# -------------------------------------------------------------- issue comments


COMMENT_ID = 9_000_000_000_501  # the comment in the issue_comment payloads


def test_update_comment_is_a_note_from_the_developer(load_payload: LoadPayload) -> None:
    translation = translate_event("issue_comment", load_payload("issue_comment_created"), RECEIVED_AT)

    assert translation.ignored is False
    assert translation.repository_github_id == REPOSITORY_ID
    assert translation.activity is None  # messages are kept apart from activity
    assert translation.note is not None
    assert translation.note.comment_id == COMMENT_ID
    # GitHub's \r\n line breaks become \n, and the /update line goes.
    assert translation.note.body == (
        "The online ordering form is ready for review.\n"
        "Next we connect card payments, so customers can pay when they order."
    )
    assert translation.note.author == "octocat"
    assert translation.note.created_at == datetime(2026, 12, 5, 14, 30, tzinfo=UTC)


def test_edited_update_comment_rewrites_the_note_and_keeps_its_time(load_payload: LoadPayload) -> None:
    note = translate_event("issue_comment", load_payload("issue_comment_edited"), RECEIVED_AT).note

    assert note is not None
    assert note.comment_id == COMMENT_ID
    assert note.body.endswith("so customers can pay online.")
    assert note.created_at == datetime(2026, 12, 5, 14, 30, tzinfo=UTC)  # comment.created_at, not updated_at


def test_deleted_comment_removes_its_note(load_payload: LoadPayload) -> None:
    translation = translate_event("issue_comment", load_payload("issue_comment_deleted"), RECEIVED_AT)

    assert translation.ignored is False
    assert translation.repository_github_id == REPOSITORY_ID
    assert translation.note is None
    assert translation.removed_note_comment_id == COMMENT_ID


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("issue.labels", []),
        ("comment.author_association", "NONE"),
        ("comment.body", "Thanks, looks good!"),
    ],
    ids=["unlabelled issue", "author without write access", "not an /update"],
)
def test_a_deleted_comment_is_removed_whatever_it_was(load_payload: LoadPayload, path: str, value: object) -> None:
    # Checking would only let a message that's gone stay on the page.
    payload = set_path(load_payload("issue_comment_deleted"), path, value)

    assert translate_event("issue_comment", payload, RECEIVED_AT).removed_note_comment_id == COMMENT_ID


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("/update Card payments work now.", "Card payments work now."),
        ("/UPDATE Card payments work now.", "Card payments work now."),
        ("  \n/Update\n\nCard payments work now.\n\n", "Card payments work now."),
        ("/update\tLine one.\r\nLine two.", "Line one.\nLine two."),
        ("/update Use <b>/update</b> & \"quotes\"", 'Use <b>/update</b> & "quotes"'),
    ],
    ids=["same line", "upper case", "own line", "tab and line breaks", "markup kept as text"],
)
def test_update_text_is_the_rest_of_the_comment(load_payload: LoadPayload, body: str, expected: str) -> None:
    payload = set_path(load_payload("issue_comment_created"), "comment.body", body)

    note = translate_event("issue_comment", payload, RECEIVED_AT).note

    assert note is not None
    assert note.body == expected


@pytest.mark.parametrize(
    "body",
    ["Thanks, looks good!", "/updates are great", "/update: payments", "Note: /update payments", "/update", "/update  \r\n "],
    ids=["no command", "/updates", "/update:", "command not first", "nothing after it", "only whitespace after it"],
)
def test_comments_that_are_not_an_update_are_ignored(load_payload: LoadPayload, body: str) -> None:
    payload = set_path(load_payload("issue_comment_created"), "comment.body", body)

    assert translate_event("issue_comment", payload, RECEIVED_AT).ignored_reason == "comment is not an /update"


@pytest.mark.parametrize("body", ["Thanks, looks good!", "/update"], ids=["no command", "nothing after it"])
def test_editing_update_out_of_a_comment_removes_its_note(load_payload: LoadPayload, body: str) -> None:
    payload = set_path(load_payload("issue_comment_edited"), "comment.body", body)

    translation = translate_event("issue_comment", payload, RECEIVED_AT)

    assert translation.note is None
    assert translation.removed_note_comment_id == COMMENT_ID


def test_editing_a_comment_into_an_update_writes_a_note(load_payload: LoadPayload) -> None:
    # The note is upserted by comment ID, so it doesn't matter that "created" was ignored.
    payload = load_payload("issue_comment_edited")
    payload["changes"]["body"]["from"] = "Card payments work now."

    note = translate_event("issue_comment", payload, RECEIVED_AT).note

    assert note is not None
    assert note.comment_id == COMMENT_ID


@pytest.mark.parametrize("association", ["OWNER", "MEMBER", "COLLABORATOR"])
@pytest.mark.parametrize("payload_name", ["issue_comment_created", "issue_comment_edited"])
def test_authors_who_can_write_to_the_repository_post_updates(
    load_payload: LoadPayload, payload_name: str, association: str
) -> None:
    payload = set_path(load_payload(payload_name), "comment.author_association", association)

    assert translate_event("issue_comment", payload, RECEIVED_AT).note is not None


@pytest.mark.parametrize("association", ["CONTRIBUTOR", "FIRST_TIME_CONTRIBUTOR", "FIRST_TIMER", "MANNEQUIN", "NONE"])
@pytest.mark.parametrize("payload_name", ["issue_comment_created", "issue_comment_edited"])
def test_comments_by_anyone_else_change_nothing(load_payload: LoadPayload, payload_name: str, association: str) -> None:
    # Anyone can comment on a public repository, including on the updates issue.
    payload = set_path(load_payload(payload_name), "comment.author_association", association)

    translation = translate_event("issue_comment", payload, RECEIVED_AT)

    assert translation.ignored_reason == f"comment by an author who can't write to the repository ({association})"
    assert translation.removed_note_comment_id is None


def test_the_sender_of_an_edit_does_not_decide(load_payload: LoadPayload) -> None:
    # A maintainer editing a stranger's comment doesn't make it the developer's message.
    payload = set_path(load_payload("issue_comment_edited"), "comment.author_association", "NONE")
    payload["sender"] = {"login": "octo-maintainer", "id": 9_000_000_000_003, "type": "User"}

    assert translate_event("issue_comment", payload, RECEIVED_AT).ignored is True


@pytest.mark.parametrize("labels", [[], [{"name": "documentation"}], DELETE], ids=["none", "another", "missing"])
@pytest.mark.parametrize("payload_name", ["issue_comment_created", "issue_comment_edited"])
def test_comments_on_other_issues_are_ignored(load_payload: LoadPayload, payload_name: str, labels: object) -> None:
    payload = set_path(load_payload(payload_name), "issue.labels", labels)

    translation = translate_event("issue_comment", payload, RECEIVED_AT)

    assert translation.ignored_reason == "comment on an issue not labelled client-updates"
    assert translation.removed_note_comment_id is None


def test_the_label_matches_in_any_case(load_payload: LoadPayload) -> None:
    payload = set_path(load_payload("issue_comment_created"), "issue.labels", [{"name": "Client-Updates"}])

    assert translate_event("issue_comment", payload, RECEIVED_AT).note is not None


def test_comments_on_pull_requests_are_ignored(load_payload: LoadPayload) -> None:
    payload = load_payload("issue_comment_created")
    payload["issue"]["pull_request"] = {"url": "https://api.github.com/repos/octo-org/website/pulls/3"}

    assert translate_event("issue_comment", payload, RECEIVED_AT).ignored_reason == "comment on a pull request"


def test_long_logins_are_cut_to_fit_the_author_column(load_payload: LoadPayload) -> None:
    payload = set_path(load_payload("issue_comment_created"), "comment.user.login", "x" * 150)

    note = translate_event("issue_comment", payload, RECEIVED_AT).note

    assert note is not None
    assert note.author == "x" * models.ProgressNote.__table__.c.author.type.length


@pytest.mark.parametrize("action", ["pinned", "unpinned", "something_new"])
def test_other_comment_actions_are_ignored(load_payload: LoadPayload, action: str) -> None:
    payload = load_payload("issue_comment_created")
    payload["action"] = action

    translation = translate_event("issue_comment", payload, RECEIVED_AT)

    assert translation.ignored_reason == f"unsupported action: issue_comment {action}"


# -------------------------------------------------------------------- CI runs


def test_successful_run_on_the_default_branch_passes_checks(load_payload: LoadPayload) -> None:
    translation = translate_event("workflow_run", load_payload("workflow_run_completed"), RECEIVED_AT)

    assert translation.repository_github_id == REPOSITORY_ID
    assert translation.checks_state == "passing"
    activity = translation.activity
    assert activity is not None
    assert activity.kind == "checks_passed"
    assert activity.title == CHECKS_PASSED_TITLE == "Automated checks passed"
    assert activity.occurred_at == datetime(2026, 12, 5, 14, 35, tzinfo=UTC)  # workflow_run.updated_at
    assert activity.source_key == "workflow_run:9000000030433:1"


@pytest.mark.parametrize("conclusion", ["failure", "timed_out"])
def test_failed_run_fails_checks(load_payload: LoadPayload, conclusion: str) -> None:
    payload = set_path(load_payload("workflow_run_completed"), "workflow_run.conclusion", conclusion)

    translation = translate_event("workflow_run", payload, RECEIVED_AT)

    assert translation.checks_state == "failing"
    assert translation.activity is not None
    assert translation.activity.kind == "checks_failed"
    assert translation.activity.title == CHECKS_FAILED_TITLE


def test_rerunning_a_workflow_is_a_new_activity(load_payload: LoadPayload) -> None:
    payload = set_path(load_payload("workflow_run_completed"), "workflow_run.run_attempt", 2)

    activity = translate_event("workflow_run", payload, RECEIVED_AT).activity

    assert activity is not None
    assert activity.source_key == "workflow_run:9000000030433:2"


@pytest.mark.parametrize("conclusion", ["cancelled", "skipped", "neutral", "action_required", "stale", None])
def test_other_conclusions_change_nothing(load_payload: LoadPayload, conclusion: str | None) -> None:
    payload = set_path(load_payload("workflow_run_completed"), "workflow_run.conclusion", conclusion)

    translation = translate_event("workflow_run", payload, RECEIVED_AT)

    assert translation.ignored is True
    assert translation.checks_state is None
    assert translation.activity is None


@pytest.mark.parametrize("action", ["requested", "in_progress"])
def test_started_run_marks_checks_pending_without_activity(load_payload: LoadPayload, action: str) -> None:
    payload = load_payload("workflow_run_completed")
    payload["action"] = action
    payload["workflow_run"].update(status=action, conclusion=None)

    translation = translate_event("workflow_run", payload, RECEIVED_AT)

    assert translation.ignored is False
    assert translation.repository_github_id == REPOSITORY_ID
    assert translation.checks_state == "pending"
    assert translation.activity is None


@pytest.mark.parametrize("action", ["completed", "in_progress"])
@pytest.mark.parametrize("head_branch", ["feature/ordering-form", None])
def test_runs_on_other_branches_are_ignored(load_payload: LoadPayload, action: str, head_branch: str | None) -> None:
    payload = load_payload("workflow_run_completed")
    payload["action"] = action
    set_path(payload, "workflow_run.head_branch", head_branch)

    translation = translate_event("workflow_run", payload, RECEIVED_AT)

    assert translation.ignored_reason == "workflow run not on the default branch"
    assert translation.checks_state is None


def test_runs_from_a_fork_are_ignored(load_payload: LoadPayload) -> None:
    # A fork's pull request from its own "main" has head_branch "main" too.
    payload = set_path(load_payload("workflow_run_completed"), "workflow_run.head_repository.id", 123)

    translation = translate_event("workflow_run", payload, RECEIVED_AT)

    assert translation.ignored_reason == "workflow run from a fork"
    assert translation.checks_state is None


def test_runs_count_when_head_repository_is_missing(load_payload: LoadPayload) -> None:
    payload = set_path(load_payload("workflow_run_completed"), "workflow_run.head_repository", DELETE)

    assert translate_event("workflow_run", payload, RECEIVED_AT).checks_state == "passing"


# ---------------------------------------------------------- everything else


def test_ping_is_ignored(load_payload: LoadPayload) -> None:
    translation = translate_event("ping", load_payload("ping"), RECEIVED_AT)

    assert translation.ignored_reason == "ping"
    assert translation.activity is None


@pytest.mark.parametrize("event", ["star", "check_suite", "release", "fork"])
def test_unsupported_events_are_ignored(event: str) -> None:
    translation = translate_event(event, {}, RECEIVED_AT)

    assert translation.ignored_reason == f"unsupported event: {event}"


def test_received_at_must_be_timezone_aware(load_payload: LoadPayload) -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        translate_event("push", load_payload("push"), datetime(2026, 12, 5, 14, 31))


# --------------------------------------------------------------------- titles


def test_title_lengths_match_the_database_columns() -> None:
    columns = models.ActivityEvent.__table__.c
    assert TITLE_MAX_LENGTH == columns.title.type.length
    assert SOURCE_KEY_MAX_LENGTH == columns.source_key.type.length


def test_long_titles_are_cut_to_fit_the_column(load_payload: LoadPayload) -> None:
    payload = set_path(load_payload("pull_request_opened"), "pull_request.title", "a" * 600)

    activity = translate_event("pull_request", payload, RECEIVED_AT).activity

    assert activity is not None
    assert len(activity.title) == TITLE_MAX_LENGTH
    assert activity.title.startswith("Ready for review: aaa")


def test_titles_are_cut_in_utf16_units_without_splitting_an_emoji(load_payload: LoadPayload) -> None:
    # NVARCHAR(500) counts UTF-16 code units, and each 🎂 is two of them.
    payload = set_path(load_payload("issues_opened"), "issue.title", "🎂" * 300)

    activity = translate_event("issues", payload, RECEIVED_AT).activity

    assert activity is not None
    assert utf16_length(activity.title) <= TITLE_MAX_LENGTH
    activity.title.encode("utf-8")  # raises if half a surrogate pair was left behind
    assert activity.title.endswith("🎂")


def test_titles_keep_untrusted_text_as_it_is(load_payload: LoadPayload) -> None:
    # The page writes titles with textContent, so markup is shown, not run.
    title = '<img src=x onerror="alert(1)"> Crème brûlée & "tarts"'
    payload = set_path(load_payload("issues_opened"), "issue.title", title)

    activity = translate_event("issues", payload, RECEIVED_AT).activity

    assert activity is not None
    assert activity.title == f"Added to the list: {title}"


# ---------------------------------------------------------- malformed payloads


@pytest.mark.parametrize(
    ("event", "payload_name", "path", "value", "message"),
    [
        ("push", "push", "repository", DELETE, "missing repository.id"),
        ("push", "push", "repository.id", "9000000000101", "repository.id is not of type int"),
        ("push", "push", "repository.id", True, "repository.id is not of type int"),
        ("push", "push", "commits", DELETE, "missing commits"),
        ("push", "push", "commits", ["not a commit"], "commits contains something other than objects"),
        ("push", "push", "after", DELETE, "missing after"),
        ("pull_request", "pull_request_opened", "pull_request.title", DELETE, "missing pull_request.title"),
        ("pull_request", "pull_request_opened", "pull_request.number", "42", "pull_request.number is not of type int"),
        ("pull_request", "pull_request_closed_merged", "pull_request.merged_at", None, "pull_request.merged_at is not"),
        ("issues", "issues_closed", "issue.closed_at", "last Tuesday", "issue.closed_at is not an ISO 8601 time"),
        ("issues", "issues_opened", "issue.created_at", "2026-12-04T09:15:00", "issue.created_at has no time zone"),
        ("workflow_run", "workflow_run_completed", "workflow_run.run_attempt", DELETE, "missing workflow_run.run_attempt"),
        ("workflow_run", "workflow_run_completed", "repository.default_branch", DELETE, "missing repository.default_branch"),
        ("issue_comment", "issue_comment_created", "comment.id", "9000000000501", "comment.id is not of type int"),
        ("issue_comment", "issue_comment_deleted", "comment", DELETE, "missing comment.id"),
        ("issue_comment", "issue_comment_created", "comment.body", None, "comment.body is not of type str"),
        ("issue_comment", "issue_comment_created", "comment.author_association", DELETE, "missing comment.author"),
        ("issue_comment", "issue_comment_created", "comment.user", DELETE, "missing comment.user.login"),
        ("issue_comment", "issue_comment_edited", "comment.created_at", "yesterday", "comment.created_at is not an ISO"),
        ("issue_comment", "issue_comment_created", "issue", DELETE, "missing issue"),
    ],
)
def test_malformed_payloads_raise_payload_error(
    load_payload: LoadPayload, event: str, payload_name: str, path: str, value: object, message: str
) -> None:
    payload = set_path(load_payload(payload_name), path, value)

    with pytest.raises(PayloadError, match=message):
        translate_event(event, payload, RECEIVED_AT)
