"""Loading a repository's recent history once, through GitHub's REST API.

Webhooks only report new events, so a newly connected repository's page would
start empty. The backfill reads its newest issues, pull requests, CI runs and
/update comments, and stores them as if their webhooks had arrived: each REST
object is wrapped in a webhook-shaped payload and translated by
github_events.translate_event(). The titles, the source keys and every rule
(drafts, closes that count, the client-updates issue, CI on the default
branch, who can write an update) are then the webhooks' own. The keys make a
backfill safe to run again, and keep it and a webhook from storing the same
event twice.

Pushes aren't loaded. The REST API keeps no push history, and since October
2025 the Events API's pushes no longer say how many commits they had. Pushes
show from the moment a repository is connected.

translate_history() is pure, so pytest covers it with recorded responses.
"""

from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

from github_events import PayloadError, Translation, translate_event
from status_page import ACTIVITY_LIMIT


@dataclass(frozen=True)
class UpdatesIssue:
    """An issue labelled client-updates, with its comments."""

    issue: Any
    comments: list[Any]


@dataclass(frozen=True)
class RepositoryHistory:
    """What GitHub's REST API returned for a repository, still untranslated and untrusted."""

    github_id: int
    full_name: str  # as GitHub spells it now
    default_branch: str
    issues: list[Any] = field(default_factory=list)  # the issues list holds pull requests too
    pulls: list[Any] = field(default_factory=list)
    workflow_runs: list[Any] = field(default_factory=list)  # on the default branch
    updates_issues: list[UpdatesIssue] = field(default_factory=list)


@dataclass(frozen=True)
class BackfillPlan:
    """What to store: translations with activity (newest first), notes, and the checks state."""

    activity: list[Translation]
    notes: list[Translation]
    checks_state: str | None
    skipped: int  # objects GitHub sent that couldn't be translated


def translate_history(history: RepositoryHistory, received_at: datetime) -> BackfillPlan:
    """Translate the history into what to store, keeping the ACTIVITY_LIMIT newest activities.

    received_at is passed through to translate_event(), which only uses it
    for pushes; it must be aware.
    """
    if received_at.utcoffset() is None:
        raise ValueError("received_at must be timezone-aware, for example datetime.now(UTC).")
    translator = _Translator(history, received_at.astimezone(UTC))

    for issue in history.issues:
        translator.issue(issue)
    for pull in history.pulls:
        translator.pull_request(pull)
    for run in history.workflow_runs:
        translator.workflow_run(run)
    for updates_issue in history.updates_issues:
        for comment in updates_issue.comments:
            translator.comment(updates_issue.issue, comment)

    # One activity per key: a webhook would have stored the first and skipped the rest.
    by_key: dict[str, Translation] = {}
    for translation in translator.activity:
        by_key.setdefault(translation.activity.source_key, translation)
    newest = sorted(
        by_key.values(), key=lambda each: (each.activity.occurred_at, each.activity.source_key), reverse=True
    )[:ACTIVITY_LIMIT]

    notes_by_comment = {translation.note.comment_id: translation for translation in translator.notes}
    return BackfillPlan(
        # The checks state is set once, from the newest run, rather than by
        # each stored run in turn.
        activity=[replace(translation, checks_state=None) for translation in newest],
        notes=list(notes_by_comment.values()),
        checks_state=translator.checks_state(),
        skipped=translator.skipped,
    )


class _Translator:
    """Wraps REST objects as webhook payloads and collects their translations."""

    def __init__(self, history: RepositoryHistory, received_at: datetime) -> None:
        # The fields of `repository` that the translators read.
        self._repository = {"id": history.github_id, "default_branch": history.default_branch}
        self._received_at = received_at
        self.activity: list[Translation] = []
        self.notes: list[Translation] = []
        self._checks: list[tuple[datetime, str]] = []  # (when the run last changed, its state)
        self.skipped = 0

    def issue(self, issue: Any) -> None:
        if not isinstance(issue, dict):
            self.skipped += 1
            return
        if issue.get("pull_request") is not None:
            return  # a pull request: the issues list includes them; pull_request() handles them
        actions = ["opened", "closed"] if issue.get("state") == "closed" else ["opened"]
        for action in actions:
            self._translate("issues", {"action": action, "issue": issue})

    def pull_request(self, pull: Any) -> None:
        if not isinstance(pull, dict):
            self.skipped += 1
            return
        # List responses have merged_at but not the webhook's merged flag.
        merged = pull.get("merged_at") is not None
        pull = pull | {"merged": merged}
        # A draft gives nothing for "opened", as with the webhook.
        actions = ["opened", "closed"] if merged else ["opened"]
        for action in actions:
            self._translate("pull_request", {"action": action, "number": pull.get("number"), "pull_request": pull})

    def workflow_run(self, run: Any) -> None:
        if not isinstance(run, dict):
            self.skipped += 1
            return
        action = "completed" if run.get("status") == "completed" else "in_progress"
        translation = self._translate("workflow_run", {"action": action, "workflow_run": run})
        if translation is not None and translation.checks_state is not None:
            changed_at = _parse_time(run.get("updated_at"))
            if changed_at is not None:
                self._checks.append((changed_at, translation.checks_state))

    def comment(self, issue: Any, comment: Any) -> None:
        if not isinstance(issue, dict) or not isinstance(comment, dict):
            self.skipped += 1
            return
        self._translate("issue_comment", {"action": "created", "issue": issue, "comment": comment})

    def checks_state(self) -> str | None:
        """The state the newest run left, as the last webhook would have. None: no run says."""
        return max(self._checks)[1] if self._checks else None

    def _translate(self, event: str, payload: dict[str, Any]) -> Translation | None:
        try:
            translation = translate_event(event, payload | {"repository": self._repository}, self._received_at)
        except PayloadError:
            # One odd object mustn't block the backfill for good.
            self.skipped += 1
            return None
        if translation.ignored:
            return translation
        if translation.activity is not None:
            self.activity.append(translation)
        if translation.note is not None:
            self.notes.append(translation)
        return translation


def _parse_time(text: Any) -> datetime | None:
    """One of GitHub's ISO 8601 times as aware UTC, or None."""
    if not isinstance(text, str):
        return None
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed.astimezone(UTC) if parsed.utcoffset() is not None else None
