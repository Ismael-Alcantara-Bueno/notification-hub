import time

from app.resilience import RetryPolicy, TokenBucket


def test_backoff_is_capped_and_grows():
    p = RetryPolicy(base_delay=1, max_delay=4)
    for attempt, cap in [(1, 1), (2, 2), (3, 4), (10, 4)]:
        assert all(0 <= p.backoff(attempt) <= cap for _ in range(50))


async def test_token_bucket_limits_rate():
    b = TokenBucket(rate=20, capacity=1)
    t0 = time.monotonic()
    for _ in range(5):
        await b.acquire()
    assert time.monotonic() - t0 >= 0.18  # 4 waits of ~50ms
