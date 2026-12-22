import pytest

from app.dispatcher import ValidationError
from app.domain import PermanentError, TransientError
from tests.conftest import FakeNotifier


async def test_fan_out_to_every_channel(make_hub):
    a, b = FakeNotifier(), FakeNotifier()
    hub = make_hub(a=a, b=b)
    r = await hub.dispatch("PING", ["a", "b"], {"message": "hi"})
    await hub.queue.join()
    assert len(a.calls) == 1 and len(b.calls) == 1
    rec = hub.store.get(r.notification_id)
    assert {c["status"] for c in rec.channels.values()} == {"sent"}


async def test_transient_error_is_retried_then_succeeds(make_hub):
    n = FakeNotifier(fail_times=2, error=TransientError("503"))
    hub = make_hub(n=n)
    r = await hub.dispatch("PING", ["n"], {})
    await hub.queue.join()
    assert len(n.calls) == 3
    assert hub.store.get(r.notification_id).channels["n"] == {
        "status": "sent", "attempts": 3, "error": None}
    assert hub.dlq.items == []


async def test_retries_exhausted_go_to_dlq(make_hub):
    n = FakeNotifier(fail_times=99, error=TransientError("timeout"))
    hub = make_hub(n=n)
    r = await hub.dispatch("PING", ["n"], {})
    await hub.queue.join()
    assert len(n.calls) == 3  # max_attempts
    assert len(hub.dlq.items) == 1
    assert hub.store.get(r.notification_id).channels["n"]["status"] == "failed"


async def test_permanent_error_goes_to_dlq_without_retry(make_hub):
    n = FakeNotifier(fail_times=99, error=PermanentError("400 bad recipient"))
    hub = make_hub(n=n)
    await hub.dispatch("PING", ["n"], {})
    await hub.queue.join()
    assert len(n.calls) == 1
    assert hub.dlq.items[0].last_error == "400 bad recipient"


async def test_one_channel_failing_does_not_affect_others(make_hub):
    ok, bad = FakeNotifier(), FakeNotifier(fail_times=99, error=PermanentError("x"))
    hub = make_hub(ok=ok, bad=bad)
    r = await hub.dispatch("PING", ["ok", "bad"], {})
    await hub.queue.join()
    ch = hub.store.get(r.notification_id).channels
    assert ch["ok"]["status"] == "sent" and ch["bad"]["status"] == "failed"


async def test_unexpected_exception_does_not_kill_worker(make_hub):
    boom = FakeNotifier(fail_times=1, error=RuntimeError("bug"))
    hub = make_hub(boom=boom)
    await hub.dispatch("PING", ["boom"], {})
    await hub.queue.join()
    await hub.dispatch("PING", ["boom"], {})  # worker still alive
    await hub.queue.join()
    assert len(boom.calls) == 2 and len(hub.dlq.items) == 1


async def test_unknown_channel_and_event_are_rejected(make_hub):
    hub = make_hub(a=FakeNotifier())
    with pytest.raises(ValidationError) as e:
        await hub.dispatch("NOPE", ["a", "pigeon"], {})
    assert len(e.value.errors) == 2


async def test_idempotency_key_returns_same_notification(make_hub):
    n = FakeNotifier()
    hub = make_hub(n=n)
    r1 = await hub.dispatch("PING", ["n"], {}, idempotency_key="k1")
    r2 = await hub.dispatch("PING", ["n"], {}, idempotency_key="k1")
    await hub.queue.join()
    assert r1.notification_id == r2.notification_id and r2.duplicate
    assert len(n.calls) == 1
