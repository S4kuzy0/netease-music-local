"""Check followed artists and prepare private NetEase playlists for new releases."""

from __future__ import annotations

import argparse
from contextlib import closing
from dataclasses import dataclass
from itertools import batched
import json
import os
import sqlite3
import sys
import time
from typing import Any

LOOKBACK_MS = 24 * 60 * 60 * 1000
MAX_PAGES = 100
PAGE_SIZE = 50


@dataclass(frozen=True)
class Release:
    kind: str
    resource_id: int
    name: str
    artist: str
    published_ms: int
    song_ids: tuple[int, ...]

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.resource_id}"


def normalize_release(row: dict[str, Any]) -> Release:
    kind = row.get("blockType")
    title = row.get("blockTitle")
    if kind not in {"song", "album"} or not isinstance(title, dict):
        raise ValueError("Unrecognized item in the followed-artists release feed.")
    resource_id = title.get("resourceId")
    published_ms = row.get("publishTime")
    if not valid_id(resource_id) or not valid_id(published_ms):
        raise ValueError("Release metadata is missing its resource ID or publication time.")
    songs = row.get("songLists")
    if not isinstance(songs, list):
        raise ValueError("Release metadata is missing its track list.")
    if any(not isinstance(song, dict) or not valid_id(song.get("id")) for song in songs):
        raise ValueError("The feed returned a track without a valid song ID.")
    return Release(
        kind, resource_id, str(title.get("resourceName") or resource_id),
        str(title.get("artistName") or ""), published_ms,
        tuple(dict.fromkeys(song["id"] for song in songs)),
    )


def valid_id(value: Any) -> bool:
    return type(value) is int and value > 0


def scan_feed(backend: Any, cutoff: int, now: int) -> list[Release]:
    cursor = now + 1
    limit = PAGE_SIZE
    releases: dict[str, Release] = {}
    for _ in range(MAX_PAGES):
        response = backend.library_weapi("sub/artist/new/works/song/list", {
            "limit": limit, "startTimestamp": cursor,
        })
        data = response.get("data")
        if response.get("code") != 200 or not isinstance(data, dict):
            raise ValueError("NetEase did not return the followed-artists release feed.")
        rows = data.get("newWorks")
        has_more = data.get("hasMore")
        if not isinstance(rows, list) or not isinstance(has_more, bool) or (not rows and has_more):
            raise ValueError("NetEase returned an incomplete release page.")
        timestamps = []
        for row in rows:
            timestamp = row.get("publishTime") if isinstance(row, dict) else None
            if not valid_id(timestamp) or timestamp >= cursor:
                raise ValueError("NetEase returned an invalid release cursor.")
            timestamps.append(timestamp)
            if timestamp < cutoff:
                continue
            release = normalize_release(row)
            reported_count = row.get("albumSongCount")
            if release.kind == "album" and valid_id(reported_count) and len(release.song_ids) < reported_count:
                release = complete_album(backend, release)
            earlier = releases.get(release.key)
            if earlier is None:
                releases[release.key] = release
            elif set(release.song_ids) - set(earlier.song_ids):
                releases[release.key] = Release(
                    earlier.kind, earlier.resource_id, earlier.name, earlier.artist, earlier.published_ms,
                    tuple(dict.fromkeys(earlier.song_ids + release.song_ids)),
                )
        if not has_more or min(timestamps) < cutoff:
            return list(releases.values())
        # The API cursor is exclusive. Overlap the final millisecond so a page
        # boundary does not drop other releases published at the same time.
        next_cursor = min(timestamps) + 1
        if next_cursor < cursor:
            cursor, limit = next_cursor, PAGE_SIZE
        elif limit < 200:
            limit *= 2
        else:
            raise ValueError("The release feed stopped paginating at a shared timestamp.")
    raise ValueError("The release feed scan exceeded its page limit; the checkpoint was retained.")


def complete_album(backend: Any, release: Release) -> Release:
    result = backend.library_weapi(f"v1/album/{release.resource_id}", {})
    songs = result.get("songs")
    if result.get("code") != 200 or not isinstance(songs, list) or not songs:
        raise ValueError(f"Could not read all tracks of NetEase album {release.resource_id}.")
    if any(not isinstance(song, dict) or not valid_id(song.get("id")) for song in songs):
        raise ValueError(f"NetEase album {release.resource_id} returned invalid track IDs.")
    return Release(release.kind, release.resource_id, release.name, release.artist,
                   release.published_ms, tuple(dict.fromkeys(song["id"] for song in songs)))


SCHEMA = """
CREATE TABLE IF NOT EXISTS watch_cursor (
    account INTEGER PRIMARY KEY,
    checked_ms INTEGER NOT NULL,
    initialized_ms INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS watch_seen (
    account INTEGER NOT NULL,
    resource_key TEXT NOT NULL,
    PRIMARY KEY (account, resource_key)
);
CREATE TABLE IF NOT EXISTS watch_batches (
    account INTEGER NOT NULL,
    checked_ms INTEGER NOT NULL,
    releases TEXT NOT NULL,
    reported INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (account, checked_ms)
);
CREATE TABLE IF NOT EXISTS watch_playlists (
    account INTEGER NOT NULL,
    checked_ms INTEGER NOT NULL,
    part INTEGER NOT NULL,
    song_ids TEXT NOT NULL,
    outcome TEXT,
    PRIMARY KEY (account, checked_ms, part)
);
"""


def remember(db: sqlite3.Connection, account: int, key: str) -> bool:
    return db.execute("INSERT OR IGNORE INTO watch_seen VALUES (?, ?)", (account, key)).rowcount == 1


def collect_changes(db: sqlite3.Connection, backend: Any, account: int, now: int, initialize: bool) -> str:
    with db:
        db.execute("BEGIN IMMEDIATE")
        cursor = db.execute("SELECT checked_ms, initialized_ms FROM watch_cursor WHERE account = ?", (account,)).fetchone()
        if cursor is not None and initialize:
            return "already_initialized"
        if cursor is not None and now <= cursor[0]:
            return "unchanged"
        baseline = cursor is None
        if baseline and not initialize:
            raise ValueError("Initialize the release watcher for this signed-in account first.")
        checked, initialized = cursor or (now, now)
        cutoff = checked - LOOKBACK_MS
        releases = scan_feed(backend, cutoff, now)
        new_releases, tracks = [], []
        for release in releases:
            new_work = remember(db, account, f"work:{release.key}")
            added = [song for song in release.song_ids if remember(db, account, f"track:{song}")]
            if new_work or added:
                when = backend._milliseconds_time_context(release.published_ms)["local"]
                new_releases.append({"kind": release.kind, "id": release.resource_id,
                                     "name": release.name, "artist": release.artist,
                                     "published_local": when, "new_tracks": len(added)})
                tracks.extend(added)
        if not baseline and new_releases:
            db.execute("INSERT INTO watch_batches(account, checked_ms, releases) VALUES (?, ?, ?)",
                       (account, now, json.dumps(new_releases, ensure_ascii=False)))
            db.executemany(
                "INSERT INTO watch_playlists(account, checked_ms, part, song_ids) VALUES (?, ?, ?, ?)",
                [(account, now, index, json.dumps(ids)) for index, ids in enumerate(batched(tracks, 50), 1)],
            )
        db.execute("""INSERT INTO watch_cursor VALUES (?, ?, ?)
            ON CONFLICT(account) DO UPDATE SET checked_ms = excluded.checked_ms""", (account, now, initialized))
        return "initialized" if baseline else "checked"


def create_pending(db: sqlite3.Connection, backend: Any, account: int) -> None:
    while True:
        with db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT checked_ms, part, song_ids FROM watch_playlists WHERE account = ? AND outcome IS NULL "
                "ORDER BY checked_ms, part LIMIT 1", (account,),
            ).fetchone()
            if row is None:
                return
            timestamp, part, raw_songs = row
            # A delayed job must never write after a user changes the local login.
            backend._session_manager().refresh_from_storage()
            if backend.get_uid() != account:
                raise ValueError("The signed-in NetEase account changed during the release scan.")
            when = backend._milliseconds_time_context(timestamp)["local"]
            name = f"待听｜关注艺人新作 {when[:10]} {when[11:16]} · {part}"
            songs = json.loads(raw_songs)
            try:
                audit = json.loads(backend.call_tool("create_curated_playlist", {
                    "name": name, "privacy": 10, "description": "来自网易云关注艺人新作。",
                    "song_ids": songs, "idempotency_key": f"release-watch:{timestamp}:{part}",
                }))
                outcome = {"status": audit["status"], "name": name,
                           "playlist_id": audit["result"]["playlist_id"], "song_count": len(songs)}
            except backend.NetEaseAuthExpired:
                raise
            except (backend.NetEaseError, ValueError, PermissionError) as exc:
                outcome = {"status": "needs_attention", "name": name, "error": backend._redact_secrets(exc)}
                try:
                    failure = json.loads(str(exc))
                    if valid_id(failure.get("playlist_id")):
                        outcome["playlist_id"] = failure["playlist_id"]
                except (ValueError, AttributeError):
                    pass
            db.execute("UPDATE watch_playlists SET outcome = ? WHERE account = ? AND checked_ms = ? AND part = ?",
                       (json.dumps(outcome, ensure_ascii=False), account, timestamp, part))


def unreported_batches(db: sqlite3.Connection, account: int) -> list[dict[str, Any]]:
    with db:
        db.execute("BEGIN IMMEDIATE")
        result = []
        for checked, releases in db.execute(
            "SELECT checked_ms, releases FROM watch_batches WHERE account = ? AND reported = 0 ORDER BY checked_ms",
            (account,),
        ):
            outcomes = db.execute(
                "SELECT outcome FROM watch_playlists WHERE account = ? AND checked_ms = ? ORDER BY part",
                (account, checked),
            ).fetchall()
            if any(outcome is None for (outcome,) in outcomes):
                continue
            result.append({"releases": json.loads(releases), "playlists": [json.loads(row[0]) for row in outcomes]})
            db.execute("UPDATE watch_batches SET reported = 1 WHERE account = ? AND checked_ms = ?", (account, checked))
        return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--initialize", action="store_true", help="Record existing releases without writing a NetEase playlist.")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    os.environ["NETEASE_MCP_ENABLE_WRITES"] = "false" if args.initialize else "true"
    from local_mcp import DATA, upstream

    try:
        upstream._session_manager().refresh_from_storage()
        account = upstream.get_uid()
        with closing(sqlite3.connect(DATA / "release-watch.sqlite3", timeout=5)) as db:
            db.executescript(SCHEMA)
            status = collect_changes(db, upstream, account, time.time_ns() // 1_000_000, args.initialize)
            batches = []
            if not args.initialize and status != "initialized":
                create_pending(db, upstream, account)
                batches = unreported_batches(db, account)
            print(json.dumps({"status": status, "batches": batches}, ensure_ascii=False), flush=True)
        return 0
    except (upstream.NetEaseError, ValueError, PermissionError, sqlite3.Error) as exc:
        print(json.dumps({"status": "error", "error": upstream._redact_secrets(exc)}, ensure_ascii=False), flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
