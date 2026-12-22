import httpx
import pytest

from app.channels.slack import SlackNotifier
from app.domain import Message, PermanentError, TransientError

MSG = Message("t", "b")


def slack_with(status: int, headers: dict | None = None):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = request.content
        return httpx.Response(status, headers=headers or {}, text="x")

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return SlackNotifier("https://hooks.slack.test/abc", client), seen


async def test_slack_success_posts_text():
    s, seen = slack_with(200)
    await s.send(MSG)
    assert b"*t*" in seen["body"]


@pytest.mark.parametrize("code,exc", [(500, TransientError), (503, TransientError),
                                      (400, PermanentError), (404, PermanentError)])
async def test_slack_error_mapping(code, exc):
    s, _ = slack_with(code)
    with pytest.raises(exc):
        await s.send(MSG)


async def test_slack_429_carries_retry_after():
    s, _ = slack_with(429, {"Retry-After": "7"})
    with pytest.raises(TransientError) as e:
        await s.send(MSG)
    assert e.value.retry_after == 7.0
