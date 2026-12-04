import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lambda"))
from find_overdue import today_in_tokyo  # noqa: E402


@pytest.mark.parametrize(
    ("utc", "expected"),
    [
        ("2026-12-04T14:59:59Z", "2026-12-04"),
        ("2026-12-04T15:00:00Z", "2026-12-05"),
    ],
)
def test_today_in_tokyo_boundary(utc: str, expected: str):
    now = datetime.fromisoformat(utc.replace("Z", "+00:00")).astimezone(timezone.utc)
    assert today_in_tokyo(now) == expected
