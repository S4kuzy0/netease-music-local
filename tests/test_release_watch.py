import json
import sqlite3
import unittest
from unittest import mock

import release_watch as watch


class ReleaseWatchTests(unittest.TestCase):
    now = 1_800_000_000_000

    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript(watch.SCHEMA)
        self.backend = mock.Mock()
        self.backend._milliseconds_time_context.return_value = {"local": "2027-01-15T12:00:00+08:00"}
        self.backend.get_uid.return_value = 1
        self.backend.NetEaseError = RuntimeError
        self.backend.NetEaseAuthExpired = ConnectionError
        self.backend._redact_secrets.side_effect = str
        self.backend.call_tool.return_value = json.dumps({"status": "success", "result": {"playlist_id": 55}})

    def set_feed(self, *rows):
        self.backend.library_weapi.return_value = {
            "code": 200, "data": {"newWorks": list(rows), "hasMore": False},
        }

    def row(self, kind, resource_id, timestamp, songs):
        return {
            "blockType": kind, "publishTime": timestamp,
            "blockTitle": {"resourceId": resource_id, "resourceName": f"release-{resource_id}"},
            "songLists": [{"id": song_id} for song_id in songs],
        }

    def test_baseline_and_overlap_only_queue_new_tracks_once(self):
        existing = self.row("song", 11, self.now - 1, [11])
        self.set_feed(existing)
        self.assertEqual(watch.collect_changes(self.db, self.backend, 1, self.now, True), "initialized")
        watch.create_pending(self.db, self.backend, 1)
        self.backend.call_tool.assert_not_called()
        self.assertEqual(watch.unreported_batches(self.db, 1), [])

        new = self.row("album", 22, self.now + 1, [11, 12])
        self.set_feed(new, existing)
        watch.collect_changes(self.db, self.backend, 1, self.now + 2, False)
        watch.create_pending(self.db, self.backend, 1)
        args = self.backend.call_tool.call_args.args
        self.assertEqual(args[0], "create_curated_playlist")
        self.assertEqual((args[1]["song_ids"], args[1]["privacy"]), ([12], 10))
        batch, = watch.unreported_batches(self.db, 1)
        self.assertEqual((batch["releases"][0]["kind"], batch["playlists"][0]["playlist_id"]), ("album", 55))

        watch.collect_changes(self.db, self.backend, 1, self.now + 3, False)
        watch.create_pending(self.db, self.backend, 1)
        self.backend.call_tool.assert_called_once()
        self.assertEqual(watch.unreported_batches(self.db, 1), [])

    def test_uninitialized_account_cannot_write(self):
        with self.assertRaisesRegex(ValueError, "Initialize"):
            watch.collect_changes(self.db, self.backend, 9, self.now, False)
        self.backend.library_weapi.assert_not_called()
        self.backend.call_tool.assert_not_called()

    def test_uncertain_creation_is_reported_and_never_reissued(self):
        self.set_feed()
        watch.collect_changes(self.db, self.backend, 1, self.now, True)
        self.set_feed(self.row("song", 33, self.now + 1, [33]))
        watch.collect_changes(self.db, self.backend, 1, self.now + 2, False)
        self.backend.call_tool.side_effect = RuntimeError('{"playlist_id": 56, "status": "partial_success"}')
        watch.create_pending(self.db, self.backend, 1)
        watch.create_pending(self.db, self.backend, 1)
        self.backend.call_tool.assert_called_once()
        batch, = watch.unreported_batches(self.db, 1)
        self.assertEqual(batch["playlists"][0]["status"], "needs_attention")
        self.assertEqual(batch["playlists"][0]["playlist_id"], 56)

    def test_page_boundary_preserves_releases_with_same_timestamp(self):
        first = self.row("song", 11, self.now - 1, [11])
        same_time = self.row("song", 12, self.now - 1, [12])
        older = self.row("song", 13, self.now - 2, [13])
        self.backend.library_weapi.side_effect = [
            {"code": 200, "data": {"newWorks": [first], "hasMore": True}},
            {"code": 200, "data": {"newWorks": [first, same_time, older], "hasMore": False}},
        ]
        releases = watch.scan_feed(self.backend, self.now - 3, self.now)
        self.assertEqual([release.resource_id for release in releases], [11, 12, 13])
        self.assertEqual(self.backend.library_weapi.call_args.args[1]["startTimestamp"], self.now)
