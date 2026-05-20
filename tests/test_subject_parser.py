from datetime import datetime

import pytest

from foto_recog.tools.subject_parser import fallback_from_date, parse_subject


@pytest.mark.parametrize(
    "subject,expected_dt,expected_cam",
    [
        ("May 11 2026 12:48:13, F3 S378", datetime(2026, 5, 11, 12, 48, 13), "F3 S378"),
        ("Dec  3 2026 04:09:00, F12 S001", datetime(2026, 12, 3, 4, 9, 0), "F12 S001"),
        ("Jan 1 2026 00:00:00, A1 B2", datetime(2026, 1, 1, 0, 0, 0), "A1 B2"),
        ("Trail cam: May 11 2026 12:48:13, F3 S378 motion", datetime(2026, 5, 11, 12, 48, 13), "F3 S378"),
        ("may 11 2026 12:48:13, F3 S378", datetime(2026, 5, 11, 12, 48, 13), "F3 S378"),
    ],
)
def test_parse_subject_happy(subject, expected_dt, expected_cam):
    parsed = parse_subject(subject)
    assert parsed is not None
    assert parsed.captured_at == expected_dt
    assert parsed.camera_id == expected_cam


def test_parse_subject_buckets_and_slug():
    parsed = parse_subject("May 11 2026 12:48:13, F3 S378")
    assert parsed is not None
    assert parsed.date_bucket == "20260511"
    assert parsed.time_prefix == "124813"
    assert parsed.camera_slug == "f3-s378"


@pytest.mark.parametrize(
    "subject",
    [
        "",
        "no date here, F3 S378",
        "May 11 2026 12:48:13",  # missing camera
        "Foo 11 2026 12:48:13, F3 S378",  # bad month
        "May 32 2026 12:48:13, F3 S378",  # impossible day
    ],
)
def test_parse_subject_miss(subject):
    assert parse_subject(subject) is None


def test_fallback_from_date_strips_tz():
    from datetime import timezone

    aware = datetime(2026, 5, 11, 12, 48, 13, tzinfo=timezone.utc)
    parsed = fallback_from_date(aware)
    assert parsed.captured_at == datetime(2026, 5, 11, 12, 48, 13)
    assert parsed.camera_id == "unknown"
    assert parsed.date_bucket == "20260511"
