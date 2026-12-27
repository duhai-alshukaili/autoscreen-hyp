from typing import Any

import pytest

TIMINGS: list[tuple[str, ...]] = []  # filled by test_ollama_real.py


def pytest_terminal_summary(terminalreporter: Any) -> None:
    if not TIMINGS:
        return
    terminalreporter.section("time per page (made-up documents)")
    widths = [max(len(row[i]) for row in TIMINGS) for i in range(len(TIMINGS[0]))]
    for row in TIMINGS:
        terminalreporter.write_line("  ".join(c.ljust(w) for c, w in zip(row, widths, strict=True)))


@pytest.fixture(scope="session")
def timings() -> list[tuple[str, ...]]:
    return TIMINGS
