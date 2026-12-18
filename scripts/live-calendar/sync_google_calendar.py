from __future__ import annotations

from datetime import date, datetime
import hashlib
import json
import os
from pathlib import Path

from icalendar import Calendar


ROOT = Path(__file__).resolve().parents[2]
ICS_DIRECTORY = ROOT / "calender" / "ics"
SYNC_MARKER = "radicalgrimoireCalendarSync"
API_RETRIES = 6


def event_datetime(value, name: str) -> dict[str, str]:
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError(f"{name} にタイムゾーンがありません")
        return {"dateTime": value.isoformat()}
    if isinstance(value, date):
        return {"date": value.isoformat()}
    raise ValueError(f"{name} の形式が不正です")


def to_google_event(event) -> dict:
    if event.errors:
        raise ValueError(f"VEVENT に解析できないプロパティがあります: {event.errors}")
    if any(field in event for field in ("RRULE", "RDATE", "EXDATE", "RECURRENCE-ID")):
        raise ValueError("繰り返し予定の同期には対応していません")
    uid = str(event.get("UID", "")).strip()
    if not uid:
        raise ValueError("VEVENT に UID がありません")
    start_property, end_property = event.get("DTSTART"), event.get("DTEND")
    if start_property is None or end_property is None:
        raise ValueError(f"VEVENT に DTSTART または DTEND がありません: {uid}")
    start_value, end_value = start_property.dt, end_property.dt
    start = event_datetime(start_value, "DTSTART")
    end = event_datetime(end_value, "DTEND")
    if start.keys() != end.keys() or end_value <= start_value:
        raise ValueError(f"VEVENT の終了時刻が不正です: {uid}")
    status = str(event.get("STATUS", "CONFIRMED")).lower()
    if status not in {"confirmed", "tentative", "cancelled"}:
        raise ValueError(f"VEVENT の STATUS が不正です: {uid} ({status})")
    return {
        "id": hashlib.sha256(f"{SYNC_MARKER}:{uid}".encode("utf-8")).hexdigest(),
        "summary": str(event.get("SUMMARY", "")),
        "description": str(event.get("DESCRIPTION", "")),
        "location": str(event.get("LOCATION", "")),
        "start": start,
        "end": end,
        "status": status,
        "extendedProperties": {"private": {SYNC_MARKER: "true", "sourceUid": uid}},
    }


def load_events(directory: Path) -> list[dict]:
    paths = sorted(directory.glob("*.ics"))
    if not paths:
        raise ValueError(f"同期する ICS がありません: {directory}")
    events = []
    seen = set()
    for path in paths:
        calendar = Calendar.from_ical(path.read_bytes())
        components = list(calendar.walk("VEVENT"))
        if calendar.errors or not components:
            raise ValueError(f"ICS にエラーがあるか予定がありません: {path}")
        for component in components:
            event = to_google_event(component)
            if event["id"] in seen:
                raise ValueError(f"ICS に重複した UID があります: {path}: {event['extendedProperties']['private']['sourceUid']}")
            seen.add(event["id"])
            events.append(event)
    return events


def list_managed_events(service, calendar_id: str) -> dict[str, dict]:
    events = {}
    page_token = None
    while True:
        response = service.events().list(
            calendarId=calendar_id,
            privateExtendedProperty=f"{SYNC_MARKER}=true",
            maxResults=2500,
            pageToken=page_token,
        ).execute(num_retries=API_RETRIES)
        for event in response.get("items", []):
            if event.get("extendedProperties", {}).get("private", {}).get(SYNC_MARKER) != "true":
                raise ValueError(f"同期管理マーカーがない予定を受信しました: {event.get('id')}")
            events[event["id"]] = event
        page_token = response.get("nextPageToken")
        if not page_token:
            return events


def same_event_time(existing: dict, desired: dict) -> bool:
    if "date" in desired:
        return existing.get("date") == desired["date"]
    value = existing.get("dateTime")
    if not isinstance(value, str):
        return False
    return datetime.fromisoformat(value.replace("Z", "+00:00")) == datetime.fromisoformat(desired["dateTime"])


def event_matches(existing: dict, desired: dict) -> bool:
    if any(existing.get(field, "") != desired[field] for field in ("summary", "description", "location")):
        return False
    if existing.get("status", "confirmed") != desired["status"]:
        return False
    private = existing.get("extendedProperties", {}).get("private", {})
    if any(private.get(key) != value for key, value in desired["extendedProperties"]["private"].items()):
        return False
    return all(same_event_time(existing.get(field, {}), desired[field]) for field in ("start", "end"))


def sync_events(service, calendar_id: str, desired_events: list[dict]) -> tuple[int, int, int]:
    existing_events = list_managed_events(service, calendar_id)
    created = updated = 0
    for event in desired_events:
        event_id = event["id"]
        existing = existing_events.pop(event_id, None)
        if existing is None:
            service.events().insert(calendarId=calendar_id, body=event).execute(num_retries=API_RETRIES)
            created += 1
        elif not event_matches(existing, event):
            service.events().update(
                calendarId=calendar_id, eventId=event_id, body=event
            ).execute(num_retries=API_RETRIES)
            updated += 1
    for event_id in existing_events:
        service.events().delete(calendarId=calendar_id, eventId=event_id).execute(num_retries=API_RETRIES)
    return created, updated, len(existing_events)


def main() -> None:
    desired_events = load_events(ICS_DIRECTORY)
    credentials_json = os.environ.get("CALENDAR_SERVICE_ACCOUNT_JSON")
    calendar_id = os.environ.get("CALENDAR_ID")
    if not credentials_json or not calendar_id:
        raise ValueError("CALENDAR_SERVICE_ACCOUNT_JSON と CALENDAR_ID を設定してください")
    from google.oauth2 import service_account
    from googleapiclient.discovery import build

    credentials = service_account.Credentials.from_service_account_info(
        json.loads(credentials_json), scopes=["https://www.googleapis.com/auth/calendar.events"]
    )
    service = build("calendar", "v3", credentials=credentials, cache_discovery=False)
    created, updated, deleted = sync_events(service, calendar_id, desired_events)
    print(f"Google Calendar sync complete: {created} created, {updated} updated, {deleted} deleted")


if __name__ == "__main__":
    main()
