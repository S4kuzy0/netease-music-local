from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

from release_watch import Release
from weekly_releases import TIMEZONE, release_week, sync_current_week


class WeeklySyncTests(unittest.TestCase):
    def test_beijing_week_changes_at_midnight(self):
        boundary = datetime(2026, 11, 15, 16, tzinfo=timezone.utc)
        self.assertEqual(release_week(boundary).start.isoformat(), "2026-11-16")
        self.assertEqual(release_week(boundary - timedelta(seconds=1)).start.isoformat(), "2026-11-09")

    def test_filters_credits_and_radio_before_a_single_private_playlist_is_written(self):
        now = datetime(2026, 11, 18, 22, tzinfo=TIMEZONE)
        timestamp = int(now.timestamp() * 1000) - 1
        tracks = [
            {"id": 1, "name": "Original feat. Hatsune Miku", "ar": [{"id": 42}, {"id": 159692}]},
            {"id": 2, "name": "Voicebank upload", "ar": [{"id": 159692}, {"id": 43}]},
            {"id": 3, "name": "Love (ASOT 1234)", "ar": [{"id": 42}]},
            {"id": 4, "name": "Elsewhere", "ar": [{"id": 44}]},
            {"id": 5, "name": "Another (Radio Edit)", "ar": [{"id": 42}]},
            {"id": 6, "name": "Podcast track", "djId": 25, "ar": [{"id": 42}]},
        ]
        releases = [
            Release("song", track["id"], track["name"], "", timestamp, (track["id"],))
            for track in tracks
        ] + [Release("album", 20, "Album edition", "", timestamp, (1,))]
        backend = mock.Mock()
        backend.get_uid.return_value = 8
        backend.list_library_subscriptions.return_value = {
            "items": [{"artist_id": artist} for artist in (42, 44, 159692)], "next_offset": None,
        }
        profiles = {
            42: {"briefDesc": "ボカロPとして活動しています。"},
            44: {"briefDesc": "Hardcore techno DJ. Collaborates with a Vocaloid producer."},
        }
        backend.library_weapi.side_effect = lambda _, fields: {
            "code": 200, "data": {"artist": profiles[fields["id"]]},
        }
        backend._fetch_song_records.return_value = tracks
        songs = []

        def call(name, arguments):
            if name == "create_playlist":
                self.assertEqual(arguments["privacy"], 10)
                self.assertIn("2026-11-16 至 2026-11-22", arguments["name"])
            elif name == "add_to_playlist":
                songs.extend(arguments["song_ids"])
            else:
                self.fail(f"Unexpected mutation {name}")
            return json.dumps({"status": "success", "result": {"playlist_id": 99}})

        backend.call_tool.side_effect = call
        backend._curated_playlist_snapshot.side_effect = lambda _: {
            "creator_id": 8, "privacy": 10, "name": release_week(now).name, "track_ids": songs[:],
        }
        with TemporaryDirectory() as directory, mock.patch("weekly_releases.scan_feed", return_value=releases):
            database = Path(directory) / "test.sqlite3"
            preview = sync_current_week(backend, database, now, preview=True)
            self.assertEqual((preview["eligible"], preview["radio"], preview["unverified"]), (2, 2, 2))
            backend.call_tool.assert_not_called()
            result = sync_current_week(backend, database, now)
            self.assertEqual((result["playlist_id"], songs), (99, [1, 5]))
            retry = sync_current_week(backend, database, now + timedelta(minutes=1))
            self.assertEqual((retry["playlist_id"], retry["added"]), (99, 0))
            self.assertEqual(backend.call_tool.call_count, 2)
            backend.get_uid.return_value = 12
            with self.assertRaisesRegex(ValueError, "does not match"):
                sync_current_week(backend, database, now)
