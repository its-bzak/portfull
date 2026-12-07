"""A small client for GitHub's REST API, over urllib, so no new dependency.

The backfill uses it, from a CLI command; nothing here uses Flask or the
database. The token is optional: public repositories can be read without one,
within GitHub's lower limit for unauthenticated requests.

The token is sent only to API_BASE: every URL is checked, including the next
page's link, and redirects are followed only within API_BASE. It never
appears in an error message or in repr().
"""

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime
from email.message import Message
from typing import Any

API_BASE = "https://api.github.com/"
API_VERSION = "2022-11-28"
TIMEOUT_SECONDS = 30
# A list never needs more than this many pages here; the cap stops a
# misbehaving next link from looping.
MAX_PAGES = 10
NEXT_LINK = re.compile(r'<([^>]+)>\s*;\s*rel="next"')

Opener = Callable[..., Any]


class GitHubApiError(Exception):
    """GitHub refused or failed a request. The message says what to do, and never holds the token."""


class _ApiOnlyRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Follow redirects within API_BASE only.

    urllib copies the request's headers, Authorization included, to the
    redirected request. GitHub redirects a renamed repository to another URL
    on the API; anything else isn't followed.
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001, ANN201 - urllib's signature
        if not newurl.startswith(API_BASE):
            return None  # urllib then raises HTTPError for the redirect itself
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _default_opener() -> Opener:
    return urllib.request.build_opener(_ApiOnlyRedirectHandler()).open


class GitHubClient:
    """Reads GitHub's REST API, with a token if one is given."""

    def __init__(self, token: str | None, *, opener: Opener | None = None) -> None:
        self._token = token or None  # an empty GITHUB_TOKEN means no token
        self._opener = opener or _default_opener()
        # Requests sent, for the backfill's report: without a token, GitHub allows 60 an hour.
        self.requests_made = 0

    @property
    def authenticated(self) -> bool:
        return self._token is not None

    def __repr__(self) -> str:
        return f"GitHubClient(authenticated={self.authenticated})"

    def get(self, path: str, params: dict[str, str | int] | None = None) -> Any:
        """GET one resource and return its JSON."""
        body, _ = self._request(_url(path, params))
        return body

    def get_list(
        self, path: str, params: dict[str, str | int] | None = None, *, limit: int, key: str | None = None
    ) -> list[Any]:
        """GET a list, following the next page's link until there are limit items or no more pages.

        key names the list inside an object, for endpoints that wrap it
        (the workflow runs are in {"total_count": ..., "workflow_runs": [...]}).
        """
        items: list[Any] = []
        url: str | None = _url(path, params)
        pages = 0
        while url is not None and len(items) < limit and pages < MAX_PAGES:
            body, headers = self._request(url)
            pages += 1
            page = body.get(key) if key is not None and isinstance(body, dict) else body
            if not isinstance(page, list):
                raise GitHubApiError(f"GitHub sent something other than a list for {_path_of(url)}.")
            items.extend(page)
            url = _next_link(headers)
        return items[:limit]

    def _request(self, url: str) -> tuple[Any, Message]:
        if not url.startswith(API_BASE):
            # Checked for every URL, so the token can't be sent anywhere else,
            # even by a next link in a response.
            raise GitHubApiError(f"Refused to send a request outside the GitHub API: {_path_of(url)}.")
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": API_VERSION,
            "User-Agent": "Portfull",
        }
        if self._token is not None:
            headers["Authorization"] = f"Bearer {self._token}"
        request = urllib.request.Request(url, headers=headers)
        self.requests_made += 1
        try:
            with self._opener(request, timeout=TIMEOUT_SECONDS) as response:
                raw = response.read()
                response_headers = response.headers
        except urllib.error.HTTPError as error:
            try:
                raise self._http_error(error.code, error.headers, url) from None
            finally:
                error.close()
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            reason = getattr(error, "reason", None) or type(error).__name__
            raise GitHubApiError(f"Couldn't reach GitHub ({reason}). Check the connection and try again.") from None

        try:
            return json.loads(raw.decode("utf-8")), response_headers
        except (UnicodeDecodeError, ValueError):
            raise GitHubApiError(f"GitHub sent a response that isn't JSON for {_path_of(url)}.") from None

    def _http_error(self, code: int, headers: Message | None, url: str) -> GitHubApiError:
        """A message for the developer, from the status code and GitHub's rate-limit headers."""
        headers = headers if headers is not None else Message()
        path = _path_of(url)
        if code in (403, 429) and headers.get("x-ratelimit-remaining") == "0":
            message = f"GitHub's rate limit is used up{_reset_time(headers.get('x-ratelimit-reset'))}."
            if not self.authenticated:
                message += " Set GITHUB_TOKEN to allow 5,000 requests an hour instead of 60 (docs/setup.md)."
            return GitHubApiError(message)
        if code in (403, 429) and headers.get("retry-after"):
            return GitHubApiError(
                f"GitHub asked to slow down (a secondary rate limit). Try again in {headers['retry-after']} seconds."
            )
        if code == 401:
            return GitHubApiError(
                "GitHub refused GITHUB_TOKEN (401): it may have expired or been revoked. "
                "Create a new one (docs/setup.md), or leave it empty for public repositories."
            )
        if code == 404:
            if self.authenticated:
                return GitHubApiError(f"GitHub found nothing at {path}, or it's private and the token can't read it.")
            return GitHubApiError(
                f"GitHub found nothing at {path}. If the repository is private, set GITHUB_TOKEN (docs/setup.md)."
            )
        if code == 403:
            return GitHubApiError(f"GitHub refused the request for {path} (403).")
        return GitHubApiError(f"GitHub answered {code} for {path}.")


def _url(path: str, params: dict[str, str | int] | None) -> str:
    url = API_BASE + path.lstrip("/")
    if params:
        url += "?" + urllib.parse.urlencode(params)
    return url


def _path_of(url: str) -> str:
    """The URL's path, without its host or query, for messages."""
    return urllib.parse.urlsplit(url).path or "/"


def _next_link(headers: Message | None) -> str | None:
    """The next page's URL from the Link header, if there is one."""
    link = headers.get("Link") if headers is not None else None
    match = NEXT_LINK.search(link) if link else None
    return match.group(1) if match else None


def _reset_time(reset: str | None) -> str:
    """ "; it resets at 15:04 UTC", from x-ratelimit-reset (Unix seconds), or nothing."""
    try:
        when = datetime.fromtimestamp(int(reset), UTC) if reset else None
    except (ValueError, OverflowError, OSError):
        when = None
    return f"; it resets at {when:%H:%M} UTC" if when else ""
