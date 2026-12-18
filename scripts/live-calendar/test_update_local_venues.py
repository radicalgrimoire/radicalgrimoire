from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest

from icalendar import Calendar, Event

import update_local_venues as module


URL = "https://sumika-atticroom.com/s/n62/ticket/detail/ticket260814"


def write_calendar(path: Path, events: list[tuple[str, datetime, str]]) -> None:
    calendar = Calendar()
    calendar.add("VERSION", "2.0")
    calendar.add("PRODID", "-//test//")
    for url, start, location in events:
        event = Event()
        event.add("URL", url)
        event.add("DTSTART", start)
        event.add("LOCATION", location)
        calendar.add_component(event)
    path.write_bytes(calendar.to_ical())


class UpdateLocalVenuesTests(unittest.TestCase):
    def test_append_missing_preserve_existing_and_repeat(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "local-venues.env"
            original = (
                f"# 手入力済み\r\n{URL}|2027-01-23|埼玉公演|確認済み住所\r\n"
                "https://example.org/tour|2027-01-25||別の会場\r\n"
            ).encode("utf-8")
            path.write_bytes(original)
            write_calendar(root / "tour.ics", [
                (URL, datetime(2027, 1, 23, 8, tzinfo=timezone.utc), "公式会場"),
                (URL + "?ima=123", datetime(2027, 1, 23, 16, tzinfo=timezone.utc), "新しい会場, 住所"),
            ])
            self.assertEqual(module.update_local_venues(root, path), 1)
            expected = original + f"{URL}|2027-01-24||新しい会場, 住所\r\n".encode("utf-8")
            self.assertEqual(path.read_bytes(), expected)
            self.assertEqual(module.update_local_venues(root, path), 0)
            self.assertEqual(path.read_bytes(), expected)

    def test_same_day_shows_are_deduplicated(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "local-venues.env"
            path.write_bytes(b"# venues\n")
            write_calendar(root / "tour.ics", [
                (URL, datetime(2027, 1, 23, 2, tzinfo=timezone.utc), "会場"),
                (URL, datetime(2027, 1, 23, 8, tzinfo=timezone.utc), "会場"),
            ])
            self.assertEqual(module.update_local_venues(root, path), 1)
            self.assertEqual(path.read_bytes(), b"# venues\n" + f"{URL}|2027-01-23||会場\n".encode("utf-8"))

    def test_conflict_or_invalid_event_never_writes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "local-venues.env"
            original = b"# venues\n"
            path.write_bytes(original)
            start = datetime(2027, 1, 23, 8, tzinfo=timezone.utc)
            for events in (
                [(URL, start, "会場A"), (URL, start, "会場B")],
                [(URL, start, "会場"), (URL, datetime(2027, 1, 24, 8), "会場")],
                [(URL, start, "会場"), (URL, datetime(2027, 1, 24, 8, tzinfo=timezone.utc), "")],
            ):
                with self.subTest(events=events):
                    write_calendar(root / "tour.ics", events)
                    with self.assertRaises(ValueError):
                        module.update_local_venues(root, path)
                    self.assertEqual(path.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
