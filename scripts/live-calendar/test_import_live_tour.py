import importlib.util
import io
from pathlib import Path
import tempfile
import unittest
from datetime import date, timedelta
from unittest.mock import patch
from urllib.error import HTTPError

from icalendar import Calendar


spec = importlib.util.spec_from_file_location("import_live_tour", Path(__file__).with_name("import_live_tour.py"))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

URL = "https://sumika-atticroom.com/s/n62/ticket/detail/ticket261213"
HTML = """<html><div class="concert_information">
<p>公演情報</p><b>sumika Live Tour 2027</b><br>
○岐阜公演<br>7⽉2⽇(⾦)開場18:00/開演19:00<br>
⻑良川国際会議場 メインホール<br>
7⽉3⽇(土)開場16:00/開演17:00<br>別の会場<br>
【チケット券種・料金】<br>2026年12月13日
</div></html>"""
EVENTS = [
    {"date": "2027-07-02", "open": "18:00", "start": "19:00", "venue": "長良川国際会議場 メインホール"},
    {"date": "2027-07-03", "open": "16:00", "start": "17:00", "venue": "別の会場"},
]


class ImportLiveTourTests(unittest.TestCase):
    def test_api_http_error_identifies_source_and_redacts_key(self):
        body = b'{"error":{"message":"API key test-key is invalid"}}'
        error = HTTPError("https://example.org", 400, "Bad Request", {}, io.BytesIO(body))
        with patch.object(module.urllib.request, "urlopen", side_effect=error):
            with self.assertRaises(ValueError) as raised:
                module.request_tour("text", "test-key")
        self.assertIn("Gemini API", str(raised.exception))
        self.assertIn("HTTP 400", str(raised.exception))
        self.assertIn("[REDACTED]", str(raised.exception))
        self.assertNotIn("test-key", str(raised.exception))

    def test_page_http_error_identifies_source(self):
        error = HTTPError(URL, 400, "Bad Request", {}, io.BytesIO(b""))
        with patch.object(module.urllib.request, "build_opener") as build:
            build.return_value.open.side_effect = error
            with self.assertRaisesRegex(ValueError, "公演ページ.*HTTP 400"):
                module.fetch_page(URL)

    def test_api_http_error_with_non_json_body_still_reports_status(self):
        error = HTTPError("https://example.org", 503, "Unavailable", {}, io.BytesIO(b"Unavailable"))
        with patch.object(module.urllib.request, "urlopen", side_effect=error):
            with self.assertRaisesRegex(ValueError, "Gemini API.*HTTP 503"):
                module.request_tour("text", "test-key")

    def test_import_saves_calendar_in_ics_directory(self):
        response = {"title": "sumika Live Tour 2027", "events": EVENTS}
        with (
            patch("sys.argv", ["import_live_tour.py"]),
            patch.object(module, "load_config", return_value=[(2, URL, "sumika-ticket261213")]),
            patch.object(module, "load_local_venues", return_value={
                (URL, date(2027, 7, 2)): module.VenueOverride("岐阜公演", "確認済み会場, 住所"),
                ("https://example.org/tour", date(2027, 7, 2)): module.VenueOverride("別公演", "別ツアーの会場"),
            }),
            patch.dict("os.environ", {"GEMINI_APIKEY": "test-key"}),
            patch.object(module, "fetch_page", return_value=HTML),
            patch.object(module, "request_tour", return_value=response),
            patch.object(Path, "exists", return_value=False),
            patch.object(Path, "mkdir"),
            patch.object(Path, "write_bytes", autospec=True) as write,
        ):
            module.main()
        path, contents = write.call_args.args
        self.assertEqual(path, module.ROOT / "calender" / "ics" / "sumika-ticket261213.ics")
        shows = list(Calendar.from_ical(contents).walk("VEVENT"))
        self.assertEqual(len(shows), 2)
        self.assertEqual(str(shows[0]["SUMMARY"]), "sumika Live Tour 2027 岐阜公演")
        self.assertEqual(str(shows[1]["SUMMARY"]), "sumika Live Tour 2027")
        self.assertEqual(str(shows[0]["LOCATION"]), "確認済み会場, 住所")
        self.assertIn("公式掲載の会場: 長良川国際会議場 メインホール", str(shows[0]["DESCRIPTION"]))
        self.assertEqual(str(shows[1]["LOCATION"]), "別の会場")
        self.assertNotIn("公式掲載の会場:", str(shows[1]["DESCRIPTION"]))

    def test_import_reuses_previous_calendar_in_ics_directory(self):
        response = {"title": "sumika Live Tour 2027", "events": EVENTS}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "calender" / "ics"
            with (
                patch("sys.argv", ["import_live_tour.py"]),
                patch.object(module, "ROOT", root),
                patch.object(module, "OUTPUT_DIRECTORY", output),
                patch.object(module, "load_config", return_value=[(2, URL, "sumika-ticket261213")]),
                patch.object(module, "load_local_venues", return_value={}),
                patch.dict("os.environ", {"GEMINI_APIKEY": "test-key"}),
                patch.object(module, "fetch_page", return_value=HTML),
                patch.object(module, "request_tour", return_value=response),
            ):
                module.main()
                path = output / "sumika-ticket261213.ics"
                first = path.read_bytes()
                module.main()
                self.assertEqual(path.read_bytes(), first)

    def test_local_venues_validate_entries(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "local-venues.env"
            path.write_text(
                f"# comment\n{URL}?ima=123|2027-07-02|東京公演|会場, 住所=別館|入口\n"
                "https://example.org/tour?x=1|2027-07-02||別の会場\n"
                "https://example.org/tour?x=1|2027-07-03|東京公演|\n",
                encoding="utf-8",
            )
            self.assertEqual(
                module.load_local_venues(path),
                {
                    (URL, date(2027, 7, 2)): module.VenueOverride("東京公演", "会場, 住所=別館|入口"),
                    ("https://example.org/tour?x=1", date(2027, 7, 2)): module.VenueOverride("", "別の会場"),
                    ("https://example.org/tour?x=1", date(2027, 7, 3)): module.VenueOverride("東京公演", ""),
                },
            )
            for content in (
                f"{URL}|2027-02-30||住所\n",
                f"{URL}||公演|住所\n",
                "2027-07-02|公演|住所\n",
                f"{URL}|2027-07-02||住所\n{URL}?ima=123|2027-07-02|別公演|別住所\n",
            ):
                with self.subTest(content=content):
                    path.write_text(content, encoding="utf-8")
                    with self.assertRaises(ValueError):
                        module.load_local_venues(path)

    def test_changed_location_updates_existing_event(self):
        title, events = module.validate_tour(
            {"title": "sumika Live Tour 2027", "events": EVENTS}, module.concert_text(HTML)
        )
        original = module.make_calendar(title, events, URL, 2)
        updated = module.make_calendar(
            title, events, URL, 2, original,
            {date(2027, 7, 2): module.VenueOverride("", "確認済み会場")},
        )
        old = list(Calendar.from_ical(original).walk("VEVENT"))[0]
        show = list(Calendar.from_ical(updated).walk("VEVENT"))[0]
        self.assertEqual(show["UID"], old["UID"])
        self.assertEqual(int(show["SEQUENCE"]), 1)
        self.assertEqual(str(show["LOCATION"]), "確認済み会場")

    def test_title_suffix_without_google_location_preserves_uid(self):
        title, events = module.validate_tour(
            {"title": "sumika Live Tour 2027", "events": EVENTS}, module.concert_text(HTML)
        )
        original = module.make_calendar(title, events, URL, 2)
        overrides = {date(2027, 7, 2): module.VenueOverride("岐阜公演", "")}
        updated = module.make_calendar(title, events, URL, 2, original, overrides)
        old = list(Calendar.from_ical(original).walk("VEVENT"))[0]
        show, other = list(Calendar.from_ical(updated).walk("VEVENT"))
        self.assertEqual(str(show["SUMMARY"]), f"{title} 岐阜公演")
        self.assertEqual(str(show["LOCATION"]), events[0]["venue"])
        self.assertEqual(str(show["DESCRIPTION"]), f"開場 18:00\n{URL}")
        self.assertEqual(str(other["SUMMARY"]), title)
        self.assertEqual(show["UID"], old["UID"])
        self.assertEqual(int(show["SEQUENCE"]), 1)

    def test_same_day_overrides_multiple_venues_and_ignores_unknown_date(self):
        title, events = module.validate_tour(
            {"title": "sumika Live Tour 2027", "events": EVENTS}, module.concert_text(HTML)
        )
        events[1]["start"] = events[0]["start"] + timedelta(hours=4)
        venues = {
            date(2027, 7, 2): module.VenueOverride("岐阜公演", "確認済み会場, 住所"),
            date(2027, 8, 1): module.VenueOverride("", "住所"),
        }
        shows = list(Calendar.from_ical(module.make_calendar(title, events, URL, 2, local_venues=venues)).walk("VEVENT"))
        self.assertEqual([str(show["LOCATION"]) for show in shows], ["確認済み会場, 住所"] * 2)
        self.assertEqual([str(show["SUMMARY"]) for show in shows], [f"{title} 岐阜公演"] * 2)

    def test_same_venue_on_same_day_applies_to_both_shows(self):
        title, events = module.validate_tour(
            {"title": "sumika Live Tour 2027", "events": EVENTS}, module.concert_text(HTML)
        )
        events[1]["start"] = events[0]["start"] + timedelta(hours=4)
        events[1]["venue"] = events[0]["venue"]
        venues = {date(2027, 7, 2): module.VenueOverride("", "確認済み会場")}
        shows = list(Calendar.from_ical(module.make_calendar(title, events, URL, 2, local_venues=venues)).walk("VEVENT"))
        self.assertEqual([str(show["LOCATION"]) for show in shows], ["確認済み会場", "確認済み会場"])

    def test_calendar_has_all_jst_shows_and_is_repeatable(self):
        text = module.concert_text(HTML)
        title, events = module.validate_tour({"title": "sumika Live Tour 2027", "events": EVENTS}, text)
        first = module.make_calendar(title, events, URL, 2)
        second = module.make_calendar(title, events, URL, 2, first)
        self.assertEqual(first, second)
        calendar = Calendar.from_ical(first)
        shows = list(calendar.walk("VEVENT"))
        self.assertEqual(len(shows), 2)
        self.assertEqual(shows[0].decoded("DTSTART").astimezone(module.JST).hour, 19)
        self.assertEqual(shows[0].decoded("DTEND") - shows[0].decoded("DTSTART"), timedelta(hours=2))
        self.assertEqual(str(shows[0]["LOCATION"]), "長良川国際会議場 メインホール")
        self.assertEqual(str(shows[0]["DESCRIPTION"]), f"開場 18:00\n{URL}")
        self.assertEqual(str(shows[0]["URL"]), URL)
        self.assertNotEqual(shows[0]["UID"], shows[1]["UID"])
        self.assertNotIn(b"\n", first.replace(b"\r\n", b""))

    def test_per_tour_duration_is_used(self):
        text = module.concert_text(HTML)
        title, events = module.validate_tour({"title": "sumika Live Tour 2027", "events": EVENTS}, text)
        calendar = Calendar.from_ical(module.make_calendar(title, events, URL, 3))
        show = list(calendar.walk("VEVENT"))[0]
        self.assertEqual(show.decoded("DTEND") - show.decoded("DTSTART"), timedelta(hours=3))

    def test_changed_duration_updates_existing_events_without_changing_uid(self):
        text = module.concert_text(HTML)
        title, events = module.validate_tour({"title": "sumika Live Tour 2027", "events": EVENTS}, text)
        first = module.make_calendar(title, events, URL, 2)
        changed = module.make_calendar(title, events, URL, 3, first)
        old = list(Calendar.from_ical(first).walk("VEVENT"))[0]
        updated = list(Calendar.from_ical(changed).walk("VEVENT"))[0]
        self.assertEqual(old["UID"], updated["UID"])
        self.assertEqual(int(updated["SEQUENCE"]), 1)
        self.assertEqual(updated.decoded("DTEND") - updated.decoded("DTSTART"), timedelta(hours=3))
        self.assertEqual(module.make_calendar(title, events, URL, 3, changed), changed)

    def test_csv_loads_multiple_hours_and_rejects_bad_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "tours.csv"
            config.write_text(f"# comment\n2,{URL}?ima=123\n3,https://example.org/tour\n", encoding="utf-8")
            entries = module.load_config(config)
            self.assertEqual([(hours, url) for hours, url, _ in entries],
                             [(2, URL), (3, "https://example.org/tour")])
            for content in ("0,https://example.org/tour\n", "3,not-a-url\n",
                            f"2,{URL}\n3,{URL}?ima=other\n", "2,https://example.org,extra\n", "# empty\n"):
                with self.subTest(content=content):
                    config.write_text(content, encoding="utf-8")
                    with self.assertRaises(ValueError):
                        module.load_config(config)

    def test_batch_does_not_write_if_a_page_fails(self):
        response = {"title": "sumika Live Tour 2027", "events": EVENTS}
        entries = [(2, URL, "sumika-ticket261213"), (3, "https://example.org/tour", "tour-other")]
        with (
            patch("sys.argv", ["import_live_tour.py"]),
            patch.object(module, "load_config", return_value=entries),
            patch.dict("os.environ", {"GEMINI_APIKEY": "test-key"}),
            patch.object(module, "fetch_page", side_effect=[HTML, ValueError("失敗")]),
            patch.object(module, "request_tour", return_value=response),
            patch.object(Path, "exists", return_value=False),
            patch.object(Path, "write_bytes", autospec=True) as write,
        ):
            with self.assertRaisesRegex(ValueError, "example.org"):
                module.main()
            write.assert_not_called()

    def test_shared_time_schedule_of_another_site(self):
        html = """<html><body><h1>Another Tour 2027</h1>
        <p>■ 日程／会場</p>
        <p>2027.04.22(木)｜大阪 会場A</p><p>2027.04.23(金)｜東京 会場B</p>
        <p>■時間</p><p>OPEN 18:00 / START 19:00</p>
        <script>2027.04.24 Fake venue</script></body></html>"""
        events = [
            {"date": "2027-04-22", "open": "18:00", "start": "19:00", "venue": "大阪 会場A"},
            {"date": "2027-04-23", "open": "18:00", "start": "19:00", "venue": "東京 会場B"},
        ]
        text = module.concert_text(html)
        _, records = module.validate_tour({"title": "Another Tour 2027", "events": events}, text)
        self.assertEqual(len(records), 2)
        with self.assertRaises(ValueError):
            module.validate_tour({"title": "Another Tour 2027", "events": events[:1]}, text)

    def test_performance_time_labels_are_order_independent(self):
        labels = (
            "15:00 開場 ／ 16:00 開演",
            "開場 15:00 / 開演 16:00",
            "16:00 開演、15:00 開場",
            "OPEN 15:00 START 16:00",
            "開場：１５：００<br>１６：００ 開演",
        )
        event = {"date": "2026-12-31", "open": "15:00", "start": "16:00", "venue": "オリックス劇場"}
        for timing in labels:
            html = f"""<html><body><h1>SOPHIA YEAR END LIVE 2026</h1>
            <p>2026年12月31日(木) {timing}<br>会場: オリックス劇場</p></body></html>"""
            with self.subTest(timing=timing):
                text = module.concert_text(html)
                _, records = module.validate_tour({"title": "SOPHIA YEAR END LIVE 2026", "events": [event]}, text)
                self.assertEqual(records[0]["open"], "15:00")
                self.assertEqual(records[0]["start"].hour, 16)
                wrong = dict(event, open="16:00", start="15:00")
                with self.assertRaises(ValueError):
                    module.validate_tour({"title": "SOPHIA YEAR END LIVE 2026", "events": [wrong]}, text)

    def test_date_with_incomplete_times_does_not_allow_partial_tour(self):
        html = """<html><body><h1>Tour 2027</h1>
        <p>2027年7月2日(金) 開場18:00 / 開演19:00<br>会場A</p>
        <p>2027年7月3日(土) 17:00 開演<br>会場B</p></body></html>"""
        event = {"date": "2027-07-02", "open": "18:00", "start": "19:00", "venue": "会場A"}
        with self.assertRaises(ValueError):
            module.validate_tour({"title": "Tour 2027", "events": [event]}, module.concert_text(html))

    def test_explicit_year_and_single_digit_hours_are_validated(self):
        html = """<html><body><h1>Tour 2027</h1>
        <p>2026年7月2日(木) 9:00 開場 / 10:00 開演<br>会場A</p></body></html>"""
        event = {"date": "2026-07-02", "open": "09:00", "start": "10:00", "venue": "会場A"}
        text = module.concert_text(html)
        _, records = module.validate_tour({"title": "Tour 2027", "events": [event]}, text)
        self.assertEqual(records[0]["open"], "09:00")
        with self.assertRaises(ValueError):
            module.validate_tour(
                {"title": "Tour 2027", "events": [dict(event, date="2027-07-02")]}, text
            )

    def test_missing_duplicate_or_hallucinated_show_is_rejected(self):
        text = module.concert_text(HTML)
        for events in (EVENTS[:1], EVENTS + EVENTS[:1], [dict(EVENTS[0], venue="存在しない会場"), EVENTS[1]]):
            with self.subTest(events=events), self.assertRaises(ValueError):
                module.validate_tour({"title": "sumika Live Tour 2027", "events": events}, text)

    def test_venue_with_parenthetical_on_next_line(self):
        html = """<html><div class="concert_information">
        <p>sumika Live Tour 2027</p>
        7月4日(日)開場16:00/開演17:00<br>
        シンフォニアテクノロジー響ホール伊勢<br>(伊勢市観光⽂化会館)
        </div></html>"""
        text = module.concert_text(html)
        event = {
            "date": "2027-07-04", "open": "16:00", "start": "17:00",
            "venue": "シンフォニアテクノロジー響ホール伊勢(伊勢市観光文化会館)",
        }
        _, records = module.validate_tour({"title": "sumika Live Tour 2027", "events": [event]}, text)
        self.assertEqual(records[0]["venue"], event["venue"])
        event["venue"] = "シンフォニアテクノロジー響ホール伊勢(別の会館)"
        with self.assertRaisesRegex(ValueError, "会場"):
            module.validate_tour({"title": "sumika Live Tour 2027", "events": [event]}, text)

    def test_validation_error_identifies_unmatched_year_or_venue(self):
        text = module.concert_text(HTML)
        for event, expected in (
            (dict(EVENTS[0], date="2028-07-02"), ("公演年", "2028-07-02")),
            (dict(EVENTS[0], venue="存在しない会場"), ("会場", "2027-07-02", "存在しない会場")),
        ):
            with self.subTest(event=event), self.assertRaises(ValueError) as error:
                module.validate_tour({"title": "sumika Live Tour 2027", "events": [event, EVENTS[1]]}, text)
            for value in expected:
                self.assertIn(value, str(error.exception))

    def test_missing_or_unrecognized_page_is_rejected(self):
        with self.assertRaises(ValueError):
            module.concert_text("<html>ログインしてください</html>")
        with self.assertRaises(ValueError):
            module.validate_tour({"title": "sumika", "events": []}, "sumika 2027")

    def test_https_urls_accept_other_domains_and_keep_query(self):
        self.assertEqual(module.canonical_url(URL + "?ima=123"), (URL, "sumika-ticket261213"))
        other = "https://example.org/tour?show=123"
        canonical, filename = module.canonical_url(other + "#details")
        self.assertEqual(canonical, other)
        self.assertTrue(filename.startswith("tour-"))
        self.assertEqual(module.canonical_url(other)[1], filename)
        self.assertNotEqual(module.canonical_url("https://example.org/tour?show=456")[1], filename)

    def test_import_passes_other_domain_and_query_to_fetch(self):
        url = "https://example.org/tour?show=123"
        response = {"title": "sumika Live Tour 2027", "events": EVENTS}
        with (
            patch("sys.argv", ["import_live_tour.py"]),
            patch.object(module, "load_config", return_value=[(3, url, "tour-test")]),
            patch.dict("os.environ", {"GEMINI_APIKEY": "test-key"}),
            patch.object(module, "fetch_page", return_value=HTML) as fetch,
            patch.object(module, "request_tour", return_value=response),
            patch.object(Path, "exists", return_value=False),
            patch.object(Path, "mkdir"),
            patch.object(Path, "write_bytes", autospec=True) as write,
        ):
            module.main()
        fetch.assert_called_once_with(url)
        path, contents = write.call_args.args
        self.assertEqual(path.parent, module.ROOT / "calender" / "ics")
        self.assertTrue(path.name.startswith("tour-"))
        show = list(Calendar.from_ical(contents).walk("VEVENT"))[0]
        self.assertEqual(str(show["URL"]), url)

    def test_invalid_urls_are_rejected(self):
        for url in ("http://sumika-atticroom.com/s/n62/ticket/detail/ticket1",
                    "https:///tour", "https://user:password@example.org/tour",
                    "https://example.org:99999/tour", "https://example.org/a b"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                module.canonical_url(url)


if __name__ == "__main__":
    unittest.main()
