import pytest

from app import clock

# Scenario tests assert exact dates, so they run on a fixed clock: Monday, April 13, 2026 at 5 p.m. Eastern.
TEST_NOW = "2026-04-13T21:00:00+00:00"


@pytest.fixture(autouse=True)
def fixed_clock():
    source = clock.Fixed(TEST_NOW)
    previous = clock.use(source)
    yield source
    clock.use(previous)
