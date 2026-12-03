from utils.usage_limiter import UsageLimiter


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_per_client_limit_and_window_expiry():
    clock = FakeClock()
    limiter = UsageLimiter(per_client=2, global_limit=100, window_seconds=3600, clock=clock)

    assert limiter.try_acquire("a") is None
    clock.now += 600
    assert limiter.try_acquire("a") is None
    assert limiter.try_acquire("a") == 3000  # oldest call expires 3000s from now
    assert limiter.try_acquire("b") is None  # other clients are unaffected

    clock.now += 3000
    assert limiter.try_acquire("a") is None


def test_global_limit_applies_across_clients():
    limiter = UsageLimiter(per_client=5, global_limit=2, clock=FakeClock())

    assert limiter.try_acquire("a") is None
    assert limiter.try_acquire("b") is None
    assert limiter.try_acquire("c") is not None


def test_denied_attempts_do_not_consume_quota():
    clock = FakeClock()
    limiter = UsageLimiter(per_client=1, global_limit=100, window_seconds=60, clock=clock)

    limiter.try_acquire("a")
    for _ in range(5):
        assert limiter.try_acquire("a") is not None

    clock.now += 60
    assert limiter.try_acquire("a") is None
