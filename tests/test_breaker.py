from app.breaker import CircuitBreaker


def make():
    now = [0.0]
    return CircuitBreaker(threshold=3, cooldown_s=10, clock=lambda: now[0]), now


def test_opens_after_threshold_then_lets_one_probe_through():
    breaker, now = make()
    for _ in range(3):
        assert breaker.allow()
        breaker.failure()
    assert breaker.state == "open" and not breaker.allow()
    now[0] = 10
    assert breaker.allow()  # the probe
    assert not breaker.allow()  # everyone else keeps waiting
    breaker.success()
    assert breaker.state == "closed" and breaker.allow()


def test_failed_probe_opens_again():
    breaker, now = make()
    for _ in range(3):
        breaker.failure()
    now[0] = 10
    assert breaker.allow()
    breaker.failure()
    assert breaker.state == "open"


def test_abandoned_probe_frees_the_slot():
    breaker, now = make()
    for _ in range(3):
        breaker.failure()
    now[0] = 10
    assert breaker.allow()
    breaker.release()
    assert breaker.allow()


def test_success_resets_the_count():
    breaker, _ = make()
    for _ in range(5):
        breaker.failure()
        breaker.failure()
        breaker.success()
    assert breaker.state == "closed"


def test_late_success_does_not_close_an_open_circuit():
    breaker, _ = make()
    for _ in range(3):
        breaker.failure()
    breaker.success()
    assert breaker.state == "open"


def test_late_success_after_cooldown_does_not_close_the_circuit_without_a_probe():
    breaker, now = make()
    assert breaker.allow()  # a slow request starts while everything is healthy
    for _ in range(3):
        breaker.failure()  # then the outage begins
    now[0] = 10  # the cooldown ends, but no probe has been sent
    breaker.success()  # the slow request finally finishes
    assert breaker.state == "half_open"


def test_late_failure_does_not_restart_the_cooldown():
    breaker, now = make()
    for _ in range(3):
        breaker.failure()
    now[0] = 9
    breaker.failure()  # a slow request from before the outage finally fails
    now[0] = 11
    assert breaker.state == "half_open"
