import copy
from datetime import date, datetime, timedelta, timezone
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from icalendar import Calendar, Event


spec = importlib.util.spec_from_file_location("sync_google_calendar", Path(__file__).with_name("sync_google_calendar.py"))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def make_ics(uid: str = "show-1") -> bytes:
    calendar = Calendar()
    calendar.add("VERSION", "2.0")
    calendar.add("PRODID", "-//test//")
    event = Event()
    event.add("UID", uid)
    event.add("DTSTART", datetime(2027, 1, 23, 8, tzinfo=timezone.utc))
    event.add("DTEND", datetime(2027, 1, 23, 10, tzinfo=timezone.utc))
    event.add("SUMMARY", "ライブ")
    event.add("LOCATION", "会場, 住所")
    calendar.add_component(event)
    return calendar.to_ical()


class GoogleCalendarSyncTests(unittest.TestCase):
    def test_loads_all_ics_and_validates_before_sync(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "a.ics").write_bytes(make_ics("show-1"))
            (path / "b.ics").write_bytes(make_ics("show-2"))
            events = module.load_events(path)
            self.assertEqual(len(events), 2)
            self.assertEqual(events[0]["location"], "会場, 住所")
            self.assertNotEqual(events[0]["id"], events[1]["id"])
            (path / "b.ics").write_bytes(make_ics("show-1"))
            with self.assertRaisesRegex(ValueError, "重複"):
                module.load_events(path)
            (path / "b.ics").write_text("BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "予定がありません"):
                module.load_events(path)
            (path / "b.ics").write_text("invalid", encoding="utf-8")
            with self.assertRaises(ValueError):
                module.load_events(path)

    def test_no_files_or_recurrence_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            with self.assertRaisesRegex(ValueError, "ICS がありません"):
                module.load_events(path)
            calendar = Calendar.from_ical(make_ics())
            calendar.walk("VEVENT")[0].add("RRULE", {"FREQ": "WEEKLY"})
            (path / "recurring.ics").write_bytes(calendar.to_ical())
            with self.assertRaisesRegex(ValueError, "繰り返し"):
                module.load_events(path)

    def test_all_day_and_naive_time_handling(self):
        event = Calendar.from_ical(make_ics()).walk("VEVENT")[0]
        event.pop("DTSTART")
        event.pop("DTEND")
        event.add("DTSTART", date(2027, 1, 23))
        event.add("DTEND", date(2027, 1, 24))
        result = module.to_google_event(event)
        self.assertEqual(result["start"], {"date": "2027-01-23"})
        self.assertEqual(result["end"], {"date": "2027-01-24"})
        event.pop("DTSTART")
        event.add("DTSTART", datetime(2027, 1, 23, 12))
        with self.assertRaisesRegex(ValueError, "タイムゾーン"):
            module.to_google_event(event)

    def test_sync_creates_updates_and_deletes_only_managed_events(self):
        event = module.to_google_event(Calendar.from_ical(make_ics()).walk("VEVENT")[0])
        unchanged = copy.deepcopy(event)
        unchanged["start"]["dateTime"] = "2027-01-23T17:00:00+09:00"
        unchanged["end"]["dateTime"] = "2027-01-23T19:00:00+09:00"
        to_update = copy.deepcopy(event)
        to_update["id"] = "updated"
        to_create = copy.deepcopy(event)
        to_create["id"] = "created"
        old_updated = copy.deepcopy(to_update)
        old_updated["summary"] = "古い名前"
        old_removed = copy.deepcopy(event)
        old_removed["id"] = "removed"
        service = MagicMock()
        api = service.events.return_value
        api.list.return_value.execute.side_effect = [
            {"items": [unchanged, old_updated], "nextPageToken": "next"},
            {"items": [old_removed]},
        ]
        result = module.sync_events(service, "calendar-id", [event, to_update, to_create])
        self.assertEqual(result, (1, 1, 1))
        self.assertEqual(api.list.call_count, 2)
        self.assertEqual(api.list.call_args.kwargs["pageToken"], "next")
        self.assertEqual(api.list.call_args.kwargs["privateExtendedProperty"], f"{module.SYNC_MARKER}=true")
        api.insert.assert_called_once_with(calendarId="calendar-id", body=to_create)
        api.update.assert_called_once_with(calendarId="calendar-id", eventId="updated", body=to_update)
        api.delete.assert_called_once_with(calendarId="calendar-id", eventId="removed")

    def test_unmanaged_response_is_never_deleted(self):
        service = MagicMock()
        api = service.events.return_value
        api.list.return_value.execute.return_value = {"items": [{"id": "other"}]}
        with self.assertRaisesRegex(ValueError, "マーカー"):
            module.sync_events(service, "calendar-id", [])
        api.delete.assert_not_called()

    def test_failed_insert_does_not_delete_old_events(self):
        event = module.to_google_event(Calendar.from_ical(make_ics()).walk("VEVENT")[0])
        old = copy.deepcopy(event)
        old["id"] = "old"
        service = MagicMock()
        api = service.events.return_value
        api.list.return_value.execute.return_value = {"items": [old]}
        api.insert.return_value.execute.side_effect = RuntimeError("API error")
        with self.assertRaisesRegex(RuntimeError, "API error"):
            module.sync_events(service, "calendar-id", [event])
        api.delete.assert_not_called()

    def test_rejects_bad_time_and_duplicate_uid_before_api_access(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "a.ics").write_bytes(make_ics())
            (path / "b.ics").write_bytes(make_ics())
            with (
                patch.object(module, "ICS_DIRECTORY", path),
                patch.dict("os.environ", {"CALENDAR_ID": "id", "CALENDAR_SERVICE_ACCOUNT_JSON": "{}"}),
            ):
                with self.assertRaisesRegex(ValueError, "重複"):
                    module.main()
            calendar = Calendar.from_ical(make_ics())
            event = calendar.walk("VEVENT")[0]
            event["DTEND"].dt = event["DTSTART"].dt - timedelta(hours=1)
            with self.assertRaisesRegex(ValueError, "終了時刻"):
                module.to_google_event(event)


if __name__ == "__main__":
    unittest.main()
