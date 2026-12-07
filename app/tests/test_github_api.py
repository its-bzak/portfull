"""Tests for github_api.py. A fake opener stands in for urllib: nothing reaches the network."""

import json
import urllib.error
import urllib.request
from email.message import Message
from io import BytesIO
from typing import Any

import pytest

import github_api
from github_api import API_BASE, GitHubApiError, GitHubClient

TOKEN = "github_pat_test_0123456789abcdef"  # not a real token
# Captured at import: conftest.py's github_is_unreachable replaces it in every test.
REAL_DEFAULT_OPENER = github_api._default_opener


def headers_of(values: dict[str, str] | None = None) -> Message:
    message = Message()
    for name, value in (values or {}).items():
        message[name] = value
    return message


class FakeResponse:
    def __init__(self, body: Any, headers: dict[str, str] | None = None, *, raw: bytes | None = None) -> None:
        self._raw = raw if raw is not None else json.dumps(body).encode("utf-8")
        self.headers = headers_of(headers)

    def read(self) -> bytes:
        return self._raw

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *exc_info: object) -> None:
        pass


class FakeOpener:
    """Answers each request with the next queued response, or raises the queued error."""

    def __init__(self, *answers: FakeResponse | Exception) -> None:
        self.answers = list(answers)
        self.requests: list[urllib.request.Request] = []
        self.timeouts: list[float] = []

    def __call__(self, request: urllib.request.Request, *, timeout: float) -> FakeResponse:
        self.requests.append(request)
        self.timeouts.append(timeout)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def http_error(code: int, headers: dict[str, str] | None = None) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(API_BASE + "repos/x/y", code, "error", headers_of(headers), BytesIO(b"{}"))


def page_link(url: str) -> dict[str, str]:
    return {"Link": f'<{url}>; rel="next", <{API_BASE}repositories/1/issues?page=9>; rel="last"'}


# ---------------------------------------------------------------- requests


def test_get_sends_github_headers_without_a_token() -> None:
    opener = FakeOpener(FakeResponse({"id": 1}))

    body = GitHubClient(None, opener=opener).get("/repos/octo-org/website")

    assert body == {"id": 1}
    [request] = opener.requests
    assert request.full_url == API_BASE + "repos/octo-org/website"
    assert request.get_header("Accept") == "application/vnd.github+json"
    assert request.get_header("X-github-api-version") == "2022-11-28"
    assert request.get_header("User-agent") == "Portfull"
    assert not request.has_header("Authorization")
    assert opener.timeouts == [github_api.TIMEOUT_SECONDS]


def test_a_token_is_sent_as_a_bearer_token() -> None:
    opener = FakeOpener(FakeResponse({}))

    GitHubClient(TOKEN, opener=opener).get("/rate_limit")

    assert opener.requests[0].get_header("Authorization") == f"Bearer {TOKEN}"


def test_an_empty_token_means_no_token() -> None:
    # GITHUB_TOKEN='' in .env.
    opener = FakeOpener(FakeResponse({}))
    client = GitHubClient("", opener=opener)

    client.get("/rate_limit")

    assert not client.authenticated
    assert not opener.requests[0].has_header("Authorization")


def test_params_are_encoded_into_the_query() -> None:
    opener = FakeOpener(FakeResponse([]))

    GitHubClient(None, opener=opener).get_list(
        "/repos/octo-org/website/issues", {"state": "all", "labels": "client-updates"}, limit=10
    )

    assert opener.requests[0].full_url == API_BASE + "repos/octo-org/website/issues?state=all&labels=client-updates"


# -------------------------------------------------------------- pagination


def test_get_list_follows_next_links_until_the_last_page() -> None:
    second = API_BASE + "repositories/1/issues?page=2"
    opener = FakeOpener(FakeResponse([1, 2], page_link(second)), FakeResponse([3]))

    items = GitHubClient(None, opener=opener).get_list("/repos/octo-org/website/issues", limit=100)

    assert items == [1, 2, 3]
    assert [request.full_url for request in opener.requests][1] == second


def test_requests_are_counted_including_failed_ones() -> None:
    opener = FakeOpener(FakeResponse({}), FakeResponse([1], page_link(API_BASE + "repositories/1/issues?page=2")),
                        FakeResponse([2]), http_error(404))
    client = GitHubClient(None, opener=opener)

    client.get("/repos/octo-org/website")
    client.get_list("/repos/octo-org/website/issues", limit=10)
    with pytest.raises(GitHubApiError):
        client.get("/repos/octo-org/missing")

    assert client.requests_made == 4


def test_get_list_stops_at_the_limit() -> None:
    opener = FakeOpener(FakeResponse([1, 2, 3], page_link(API_BASE + "repositories/1/issues?page=2")))

    items = GitHubClient(None, opener=opener).get_list("/repos/octo-org/website/issues", limit=2)

    assert items == [1, 2]
    assert len(opener.requests) == 1  # no request for a page it doesn't need


def test_get_list_stops_after_max_pages() -> None:
    looping = page_link(API_BASE + "repositories/1/issues?page=2")
    opener = FakeOpener(*(FakeResponse([n], looping) for n in range(github_api.MAX_PAGES + 5)))

    items = GitHubClient(None, opener=opener).get_list("/repos/octo-org/website/issues", limit=1000)

    assert len(items) == github_api.MAX_PAGES


def test_get_list_reads_a_wrapped_list_by_key() -> None:
    opener = FakeOpener(FakeResponse({"total_count": 2, "workflow_runs": [{"id": 1}, {"id": 2}]}))

    runs = GitHubClient(None, opener=opener).get_list(
        "/repos/octo-org/website/actions/runs", limit=100, key="workflow_runs"
    )

    assert runs == [{"id": 1}, {"id": 2}]


@pytest.mark.parametrize("body", [{"message": "not a list"}, "text", None])
def test_get_list_refuses_something_other_than_a_list(body: Any) -> None:
    opener = FakeOpener(FakeResponse(body))

    with pytest.raises(GitHubApiError, match="other than a list"):
        GitHubClient(None, opener=opener).get_list("/repos/octo-org/website/issues", limit=10)


def test_a_next_link_outside_the_api_is_never_requested() -> None:
    # A response can't make the client send the token somewhere else.
    opener = FakeOpener(FakeResponse([1], page_link("https://example.com/collect?page=2")))

    with pytest.raises(GitHubApiError, match="outside the GitHub API"):
        GitHubClient(TOKEN, opener=opener).get_list("/repos/octo-org/website/issues", limit=10)

    assert len(opener.requests) == 1


@pytest.mark.parametrize(
    ("new_url", "followed"),
    [
        (API_BASE + "repositories/9000000000101", True),  # a renamed repository
        ("https://example.com/repositories/9000000000101", False),
        ("http://api.github.com/repositories/9000000000101", False),
    ],
)
def test_redirects_are_followed_only_within_the_api(new_url: str, followed: bool) -> None:
    request = urllib.request.Request(API_BASE + "repos/octo-org/website", headers={"Authorization": f"Bearer {TOKEN}"})
    handler = github_api._ApiOnlyRedirectHandler()

    redirected = handler.redirect_request(request, BytesIO(), 301, "Moved", headers_of(), new_url)

    assert (redirected is not None) is followed


def test_the_default_opener_uses_the_redirect_guard() -> None:
    opener = REAL_DEFAULT_OPENER()

    handlers = opener.__self__.handlers  # the OpenerDirector behind .open
    assert any(isinstance(handler, github_api._ApiOnlyRedirectHandler) for handler in handlers)
    assert not any(type(handler) is urllib.request.HTTPRedirectHandler for handler in handlers)


# ------------------------------------------------------------------ errors


def test_a_used_up_rate_limit_says_when_it_resets() -> None:
    reset = "1796572800"  # 2026-12-06 16:00:00 UTC
    opener = FakeOpener(http_error(403, {"x-ratelimit-remaining": "0", "x-ratelimit-reset": reset}))

    with pytest.raises(GitHubApiError) as raised:
        GitHubClient(None, opener=opener).get("/repos/octo-org/website")

    assert "rate limit is used up; it resets at 16:00 UTC" in str(raised.value)
    assert "Set GITHUB_TOKEN" in str(raised.value)


def test_the_rate_limit_message_suggests_a_token_only_without_one() -> None:
    opener = FakeOpener(http_error(429, {"x-ratelimit-remaining": "0"}))

    with pytest.raises(GitHubApiError) as raised:
        GitHubClient(TOKEN, opener=opener).get("/repos/octo-org/website")

    assert str(raised.value) == "GitHub's rate limit is used up."


def test_a_secondary_rate_limit_says_how_long_to_wait() -> None:
    opener = FakeOpener(http_error(403, {"retry-after": "60"}))

    with pytest.raises(GitHubApiError, match="Try again in 60 seconds"):
        GitHubClient(None, opener=opener).get("/repos/octo-org/website")


@pytest.mark.parametrize(
    ("code", "token", "expected"),
    [
        (401, TOKEN, "GitHub refused GITHUB_TOKEN (401)"),
        (404, None, "GitHub found nothing at /repos/x/y. If the repository is private, set GITHUB_TOKEN"),
        (404, TOKEN, "or it's private and the token can't read it"),
        (403, None, "GitHub refused the request for /repos/x/y (403)."),
        (500, None, "GitHub answered 500 for /repos/x/y."),
    ],
)
def test_http_errors_explain_what_to_do(code: int, token: str | None, expected: str) -> None:
    opener = FakeOpener(http_error(code))

    with pytest.raises(GitHubApiError) as raised:
        GitHubClient(token, opener=opener).get("/repos/x/y")

    assert expected in str(raised.value)


def test_a_network_failure_is_reported_without_a_traceback() -> None:
    opener = FakeOpener(urllib.error.URLError("Name or service not known"))

    with pytest.raises(GitHubApiError, match=r"Couldn't reach GitHub \(Name or service not known\)"):
        GitHubClient(None, opener=opener).get("/repos/octo-org/website")


def test_a_response_that_isnt_json_is_an_error() -> None:
    opener = FakeOpener(FakeResponse(None, raw=b"<html>busy</html>"))

    with pytest.raises(GitHubApiError, match="isn't JSON"):
        GitHubClient(None, opener=opener).get("/repos/octo-org/website")


@pytest.mark.parametrize(
    "answer",
    [
        http_error(401),
        http_error(403),
        http_error(404),
        http_error(403, {"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1796572800"}),
        http_error(429, {"retry-after": "5"}),
        http_error(502),
        urllib.error.URLError("timed out"),
        FakeResponse(None, raw=b"not json"),
        FakeResponse({"not": "a list"}),
    ],
)
def test_the_token_never_appears_in_an_error(answer: FakeResponse | Exception) -> None:
    client = GitHubClient(TOKEN, opener=FakeOpener(answer))

    with pytest.raises(GitHubApiError) as raised:
        client.get_list("/repos/octo-org/website/issues", limit=10)

    error = raised.value
    assert TOKEN not in str(error)
    assert TOKEN not in repr(error)
    # No urllib error chained to it, whose traceback would show the request.
    assert error.__cause__ is None
    assert error.__context__ is None or error.__suppress_context__


def test_the_token_never_appears_in_the_clients_repr() -> None:
    client = GitHubClient(TOKEN, opener=FakeOpener())

    assert TOKEN not in repr(client)
    assert repr(client) == "GitHubClient(authenticated=True)"
