"""GitHub's webhook format: signature verification and plain-English translation.

Nothing here uses Flask or the database: a payload goes in and a Translation
comes out, so pytest covers every wording with plain dictionaries. The wording
follows web/demo-data.js; _TRANSLATORS lists the events handled, and each
translator the actions that count.

Most events become activity. Comments are different: an /update comment on
the issue labelled client-updates is a message from the developer to the
client (a DeveloperNote), kept apart from activity.

Payloads are only translated after their signature is verified, but they are
still treated as untrusted: a field the translation needs that is missing or
has the wrong type raises PayloadError instead of a KeyError or TypeError.
"""

import hashlib
import hmac
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

SIGNATURE_PREFIX = "sha256="

# The widths of activity_events.title and activity_events.source_key. SQL
# Server counts NVARCHAR(n) in UTF-16 code units, so an emoji counts as two.
TITLE_MAX_LENGTH = 500
SOURCE_KEY_MAX_LENGTH = 200

CHECKS_PASSED_TITLE = "Automated checks passed"
CHECKS_FAILED_TITLE = "Automated checks spotted a problem; the team is on it"
FAILED_CONCLUSIONS = ("failure", "timed_out")

# The developer's messages to the client are comments that start with
# /update, on an issue with this label. The issue itself isn't activity.
CLIENT_UPDATES_LABEL = "client-updates"
# "/update", in any case, then whitespace or nothing: "/updates" isn't one.
UPDATE_COMMAND = re.compile(r"\s*/update(?:\s(.*))?", re.IGNORECASE | re.DOTALL)
# Anyone can comment on a public repository; only these comment authors can
# write to it. The comment's author_association, not the sender's: the sender
# of an edit can be someone else who edited the comment.
WRITE_ASSOCIATIONS = ("OWNER", "MEMBER", "COLLABORATOR")
# The width of progress_notes.author.
AUTHOR_MAX_LENGTH = 100


class PayloadError(ValueError):
    """A payload lacks a field its event always has, or the field has the wrong type."""


@dataclass(frozen=True)
class NewActivity:
    """An activity_events row to store, already in plain English."""

    kind: str
    title: str
    occurred_at: datetime  # aware, in UTC
    source_key: str


@dataclass(frozen=True)
class DeveloperNote:
    """A message from the developer to the client: a progress_notes row to write.

    The comment ID identifies it, so an edit to the comment rewrites the same note.
    """

    comment_id: int
    body: str  # the comment's text after /update; plain text, shown as written
    author: str  # the commenter's GitHub username
    created_at: datetime  # when the comment was posted; aware, in UTC


@dataclass(frozen=True)
class Translation:
    """What a delivery means for the status page.

    Either ignored_reason is set and nothing else matters, or the delivery
    does one or more of: store an activity, change the repository's
    checks_state, write a developer's note, or remove the note of a comment
    that is no longer a message (deleted, or edited without /update).
    """

    repository_github_id: int | None
    activity: NewActivity | None = None
    checks_state: str | None = None
    note: DeveloperNote | None = None
    removed_note_comment_id: int | None = None
    ignored_reason: str | None = None

    @property
    def ignored(self) -> bool:
        return self.ignored_reason is not None


def verify_signature(secret: str, body: bytes, header: str | None) -> bool:
    """Return True if header is GitHub's X-Hub-Signature-256 for body.

    body must be the raw request body: re-serialized JSON would not match.
    The comparison is constant-time and on bytes, because hmac.compare_digest
    raises TypeError for str values with non-ASCII characters, which would
    turn a forged header into a server error instead of a rejection.
    """
    if not secret:
        # An empty key still produces an HMAC, which anyone could compute.
        raise ValueError("The webhook secret is empty; refuse the delivery instead.")
    if header is None:
        return False
    try:
        received = header.encode("ascii")
    except UnicodeEncodeError:
        return False  # a real signature is always ASCII
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    expected = (SIGNATURE_PREFIX + digest).encode("ascii")
    return hmac.compare_digest(expected, received)


def translate_event(event: str, payload: dict[str, Any], received_at: datetime) -> Translation:
    """Translate one delivery (X-GitHub-Event plus its JSON payload).

    received_at is when the delivery arrived; a push uses it when the payload
    doesn't say when the push happened.
    """
    if received_at.utcoffset() is None:
        raise ValueError("received_at must be timezone-aware, for example datetime.now(UTC).")
    if event == "ping":
        return _ignored("ping")  # sent once, when the webhook is created
    translate = _TRANSLATORS.get(event)
    if translate is None:
        return _ignored(f"unsupported event: {event}")
    return translate(payload, received_at.astimezone(UTC))


# ------------------------------------------------------------------ events


def _translate_push(payload: dict[str, Any], received_at: datetime) -> Translation:
    repository_github_id = _field(payload, "repository.id", int)
    ref = _field(payload, "ref", str)
    if payload.get("deleted") is True:
        return _ignored("a branch or tag was deleted")
    if not ref.startswith("refs/heads/"):
        return _ignored("a tag was pushed, not a branch")

    commits = _field(payload, "commits", list)
    if not all(isinstance(commit, dict) for commit in commits):
        raise PayloadError("commits contains something other than objects")
    # Commits already pushed to another branch are listed again, marked
    # distinct: false, when that branch is merged; the client saw that work
    # then. Count every commit if GitHub leaves the field out.
    new_commit_count = sum(1 for commit in commits if commit.get("distinct", True) is not False)
    if new_commit_count == 0:
        return _ignored("no new commits")

    after = _field(payload, "after", str)
    source_key = f"push:{ref}:{after}"
    if _utf16_length(source_key) > SOURCE_KEY_MAX_LENGTH:
        # Branch names can be long; the key only has to be unique, not readable.
        source_key = f"push:{hashlib.sha256(ref.encode('utf-8')).hexdigest()[:16]}:{after}"

    title = "1 change saved" if new_commit_count == 1 else f"{new_commit_count} changes saved"
    return Translation(
        repository_github_id,
        activity=NewActivity("work_saved", title, _push_time(payload, received_at), source_key),
    )


def _translate_pull_request(payload: dict[str, Any], received_at: datetime) -> Translation:
    action = _field(payload, "action", str)
    if action not in ("opened", "ready_for_review", "closed"):
        return _ignored(f"unsupported action: pull_request {action}")

    repository_github_id = _field(payload, "repository.id", int)
    pull_request = _field(payload, "pull_request", dict)
    number = _field(payload, "pull_request.number", int)
    title = _field(payload, "pull_request.title", str)

    if action == "closed":
        if pull_request.get("merged") is not True:
            return _ignored("pull request closed without merging")
        activity = NewActivity(
            "feature_finished",
            _title("Finished and added: ", title),
            _github_time(payload, "pull_request.merged_at"),
            f"pull_request:{number}:merged",
        )
        return Translation(repository_github_id, activity=activity)

    if action == "opened" and pull_request.get("draft") is True:
        return _ignored("draft pull request")
    # Opened (not as a draft) and ready_for_review share a source_key, so a
    # pull request that goes back to draft and returns is announced once.
    time_field = "pull_request.created_at" if action == "opened" else "pull_request.updated_at"
    activity = NewActivity(
        "review_started",
        _title("Ready for review: ", title),
        _github_time(payload, time_field),
        f"pull_request:{number}:review_started",
    )
    return Translation(repository_github_id, activity=activity)


def _translate_issues(payload: dict[str, Any], received_at: datetime) -> Translation:
    action = _field(payload, "action", str)
    if action not in ("opened", "closed"):
        return _ignored(f"unsupported action: issues {action}")

    repository_github_id = _field(payload, "repository.id", int)
    issue = _field(payload, "issue", dict)
    if _has_client_updates_label(issue):
        # The issue that holds the developer's messages isn't work to report.
        # Only a label it already has counts, so create it with the label.
        return _ignored(f"issue labelled {CLIENT_UPDATES_LABEL}")
    number = _field(payload, "issue.number", int)
    title = _field(payload, "issue.title", str)

    if action == "opened":
        activity = NewActivity(
            "item_added",
            _title("Added to the list: ", title),
            _github_time(payload, "issue.created_at"),
            f"issue:{number}:opened",
        )
        return Translation(repository_github_id, activity=activity)

    # Only a completed close is "resolved". Not planned, duplicate, and any
    # reason GitHub adds later are skipped; a close without a reason counts.
    state_reason = issue.get("state_reason")
    if state_reason not in (None, "completed"):
        return _ignored(f"issue closed as {state_reason}")
    closed_at = _github_time(payload, "issue.closed_at")
    # closed_at is in the key, so closing, reopening and closing again
    # records both closes.
    activity = NewActivity(
        "item_resolved",
        _title("Resolved: ", title),
        closed_at,
        f"issue:{number}:closed:{closed_at.strftime('%Y-%m-%dT%H:%M:%SZ')}",
    )
    return Translation(repository_github_id, activity=activity)


def _translate_issue_comment(payload: dict[str, Any], received_at: datetime) -> Translation:
    """An /update comment is the developer's message; the page follows its edits and deletion."""
    action = _field(payload, "action", str)
    if action not in ("created", "edited", "deleted"):
        return _ignored(f"unsupported action: issue_comment {action}")

    repository_github_id = _field(payload, "repository.id", int)
    comment_id = _field(payload, "comment.id", int)
    if action == "deleted":
        # No label or author check: a note is only ever stored for a message,
        # and removing a note that isn't there changes nothing.
        return Translation(repository_github_id, removed_note_comment_id=comment_id)

    issue = _field(payload, "issue", dict)
    if issue.get("pull_request") is not None:
        return _ignored("comment on a pull request")
    if not _has_client_updates_label(issue):
        return _ignored(f"comment on an issue not labelled {CLIENT_UPDATES_LABEL}")
    association = _field(payload, "comment.author_association", str)
    if association not in WRITE_ASSOCIATIONS:
        return _ignored(f"comment by an author who can't write to the repository ({association})")

    body = _update_text(_field(payload, "comment.body", str))
    if body is None:
        if action == "edited":
            # Edited to take /update out (or to leave it empty): the comment
            # is no longer a message, so its note, if any, goes.
            return Translation(repository_github_id, removed_note_comment_id=comment_id)
        return _ignored("comment is not an /update")

    note = DeveloperNote(
        comment_id,
        body,
        _cut_to_utf16_length(_field(payload, "comment.user.login", str), AUTHOR_MAX_LENGTH),
        # Kept on an edit, so an edited message stays in its place in the list.
        _github_time(payload, "comment.created_at"),
    )
    return Translation(repository_github_id, note=note)


def _translate_workflow_run(payload: dict[str, Any], received_at: datetime) -> Translation:
    action = _field(payload, "action", str)
    if action not in ("requested", "in_progress", "completed"):
        return _ignored(f"unsupported action: workflow_run {action}")

    repository_github_id = _field(payload, "repository.id", int)
    workflow_run = _field(payload, "workflow_run", dict)
    default_branch = _field(payload, "repository.default_branch", str)
    # Only the default branch counts, so runs on pull request branches don't
    # flood the client's feed or flip the repository's checks.
    if workflow_run.get("head_branch") != default_branch:
        return _ignored("workflow run not on the default branch")
    # A fork's pull request from its own branch named like the default branch
    # would otherwise pass the check above.
    head_repository = workflow_run.get("head_repository")
    if isinstance(head_repository, dict) and head_repository.get("id", repository_github_id) != repository_github_id:
        return _ignored("workflow run from a fork")

    if action in ("requested", "in_progress"):
        return Translation(repository_github_id, checks_state="pending")

    conclusion = workflow_run.get("conclusion")
    if conclusion == "success":
        checks_state, kind, title = "passing", "checks_passed", CHECKS_PASSED_TITLE
    elif conclusion in FAILED_CONCLUSIONS:
        checks_state, kind, title = "failing", "checks_failed", CHECKS_FAILED_TITLE
    else:
        # Cancelled, skipped, neutral, ...: nothing the client needs to know.
        return _ignored(f"workflow run concluded {conclusion}")

    run_id = _field(payload, "workflow_run.id", int)
    run_attempt = _field(payload, "workflow_run.run_attempt", int)
    activity = NewActivity(
        kind,
        title,
        _github_time(payload, "workflow_run.updated_at"),
        f"workflow_run:{run_id}:{run_attempt}",
    )
    return Translation(repository_github_id, activity=activity, checks_state=checks_state)


_TRANSLATORS: dict[str, Callable[[dict[str, Any], datetime], Translation]] = {
    "push": _translate_push,
    "pull_request": _translate_pull_request,
    "issues": _translate_issues,
    "issue_comment": _translate_issue_comment,
    "workflow_run": _translate_workflow_run,
}


# ----------------------------------------------------------------- helpers


def _ignored(reason: str) -> Translation:
    return Translation(repository_github_id=None, ignored_reason=reason)


def _has_client_updates_label(issue: dict[str, Any]) -> bool:
    """True if the issue carries the client-updates label, in any case, as GitHub matches label names.

    Lenient: issues without a list of labels simply don't have it, so
    ordinary issue deliveries never fail on this check.
    """
    labels = issue.get("labels")
    if not isinstance(labels, list):
        return False
    return any(
        isinstance(label, dict)
        and isinstance(label.get("name"), str)
        and label["name"].casefold() == CLIENT_UPDATES_LABEL
        for label in labels
    )


def _update_text(body: str) -> str | None:
    """The message in an /update comment, or None if the comment isn't one or says nothing.

    Line breaks are kept (the page shows them) as \\n; GitHub sends \\r\\n.
    """
    match = UPDATE_COMMAND.fullmatch(body.replace("\r\n", "\n"))
    if match is None:
        return None
    text = (match.group(1) or "").strip()
    return text or None


def _field(payload: dict[str, Any], path: str, expected_type: type) -> Any:
    """Return the value at a dotted path, or raise PayloadError."""
    value: Any = payload
    for key in path.split("."):
        if not isinstance(value, dict) or key not in value:
            raise PayloadError(f"missing {path}")
        value = value[key]
    # bool is a subclass of int, but true is not a valid ID or number.
    if not isinstance(value, expected_type) or (isinstance(value, bool) and expected_type is not bool):
        raise PayloadError(f"{path} is not of type {expected_type.__name__}")
    return value


def _github_time(payload: dict[str, Any], path: str) -> datetime:
    """Parse one of GitHub's ISO 8601 times ("2026-12-05T14:30:00Z") into aware UTC."""
    text = _field(payload, path, str)
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as error:
        raise PayloadError(f"{path} is not an ISO 8601 time") from error
    if parsed.utcoffset() is None:
        raise PayloadError(f"{path} has no time zone")
    return parsed.astimezone(UTC)


def _push_time(payload: dict[str, Any], received_at: datetime) -> datetime:
    """When the push happened: repository.pushed_at, else when the delivery arrived.

    GitHub's docs don't state pushed_at's type; push payloads have sent Unix
    seconds, unlike other events, so both forms are accepted. Commit times
    aren't used: they carry the author's offset and can be much older than
    the push.
    """
    repository = payload.get("repository")
    pushed_at = repository.get("pushed_at") if isinstance(repository, dict) else None
    if isinstance(pushed_at, int) and not isinstance(pushed_at, bool):
        try:
            return datetime.fromtimestamp(pushed_at, UTC)
        except (OverflowError, OSError, ValueError):
            return received_at
    if isinstance(pushed_at, str):
        try:
            parsed = datetime.fromisoformat(pushed_at)
        except ValueError:
            return received_at
        if parsed.utcoffset() is not None:
            return parsed.astimezone(UTC)
    return received_at


def _title(prefix: str, text: str) -> str:
    """Prefix untrusted text, cut to what activity_events.title holds."""
    return _cut_to_utf16_length(prefix + text, TITLE_MAX_LENGTH)


def _utf16_length(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def _cut_to_utf16_length(text: str, max_length: int) -> str:
    encoded = text.encode("utf-16-le")
    if len(encoded) <= max_length * 2:
        return text
    # Cutting can split an emoji's surrogate pair; "ignore" drops the half.
    return encoded[: max_length * 2].decode("utf-16-le", errors="ignore")
