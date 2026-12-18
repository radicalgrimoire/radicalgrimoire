from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

from icalendar import Calendar

from import_live_tour import JST, LOCATIONS_PATH, OUTPUT_DIRECTORY, canonical_url, load_local_venues


def update_local_venues(ics_directory: Path, venues_path: Path) -> int:
    existing = load_local_venues(venues_path)
    paths = sorted(ics_directory.glob("*.ics"))
    if not paths:
        raise ValueError(f"対象の ICS がありません: {ics_directory}")

    pending: dict[tuple[str, date], str] = {}
    for path in paths:
        calendar = Calendar.from_ical(path.read_bytes())
        events = list(calendar.walk("VEVENT"))
        if calendar.errors or not events:
            raise ValueError(f"ICS にエラーがあるか予定がありません: {path}")
        for event in events:
            if event.errors:
                raise ValueError(f"ICS の予定に解析エラーがあります: {path}: {event.errors}")
            url_value = event.get("URL")
            start = event.get("DTSTART")
            if not url_value or start is None:
                raise ValueError(f"ICS の予定に URL または DTSTART がありません: {path}")
            url, _ = canonical_url(str(url_value))
            if "|" in url:
                raise ValueError(f"ICS の URL に区切り文字が含まれています: {path}")
            moment = start.dt
            if isinstance(moment, datetime):
                if moment.tzinfo is None or moment.utcoffset() is None:
                    raise ValueError(f"ICS の日時にタイムゾーンがありません: {path}")
                day = moment.astimezone(JST).date()
            elif isinstance(moment, date):
                day = moment
            else:
                raise ValueError(f"ICS の日時が不正です: {path}")
            key = (url, day)
            if key in existing:
                continue
            location = str(event.get("LOCATION", "")).strip()
            if not location or any(ord(char) < 32 or ord(char) == 127 for char in location):
                raise ValueError(f"ICS の会場が空または複数行です: {path}: {day}")
            if key in pending and pending[key] != location:
                raise ValueError(f"同じURL・日付の会場が複数あります: {url} {day}")
            pending[key] = location

    if not pending:
        return 0
    contents = venues_path.read_bytes()
    separator = b"\r\n" if b"\r\n" in contents else b"\n"
    if contents and not contents.endswith(b"\n"):
        contents += separator
    lines = [f"{url}|{day.isoformat()}||{location}".encode("utf-8") for (url, day), location in pending.items()]
    venues_path.write_bytes(contents + separator.join(lines) + separator)
    return len(pending)


def main() -> None:
    count = update_local_venues(OUTPUT_DIRECTORY, LOCATIONS_PATH)
    print(f"{count}件の公演を local-venues.env に追加しました。")


if __name__ == "__main__":
    main()
