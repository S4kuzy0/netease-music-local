"""Build and update private weekly playlists from the followed-artists release feed."""

from __future__ import annotations

import argparse
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, time as clock_time, timedelta
import hashlib
from itertools import batched
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time
from typing import Any
from zoneinfo import ZoneInfo

from release_watch import Release, scan_feed, valid_id
from weekly_release_filter import ROLE_SCHEMA, filter_releases, locally_verified_producers

TIMEZONE = ZoneInfo("Asia/Shanghai")
WEEK = timedelta(days=7)
ROOT = Path(__file__).resolve().parent
CHECK_SECONDS = 4 * 60 * 60
RECHECK_SECONDS = 15 * 60
WATCH_DATABASE = "weekly-releases.sqlite3"
WATCH_CONFIG = "weekly-producers.json"
WATCH_LOG = "weekly-release-monitor.log"
STOP_FILE = "weekly-release-monitor.stop"
WEEKLY_SCHEMA = """
CREATE TABLE IF NOT EXISTS weekly_account (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1), account INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS weekly_playlists (
    account INTEGER NOT NULL, week_start TEXT NOT NULL, playlist_id INTEGER NOT NULL,
    PRIMARY KEY (account, week_start), UNIQUE (account, playlist_id)
);
"""


@dataclass(frozen=True)
class ReleaseWeek:
    start: date

    @property
    def end(self) -> date:
        return self.start + WEEK

    @property
    def name(self) -> str:
        return f"关注P主新歌｜{self.start.isoformat()} 至 {(self.end - timedelta(days=1)).isoformat()}"

    @property
    def start_ms(self) -> int:
        return midnight_ms(self.start)

    @property
    def end_ms(self) -> int:
        return midnight_ms(self.end)

    def select(self, releases: list[Release]) -> list[Release]:
        return [release for release in releases if self.start_ms <= release.published_ms < self.end_ms]


def midnight_ms(day: date) -> int:
    return int(datetime.combine(day, clock_time.min, TIMEZONE).timestamp() * 1000)


def release_week(now: datetime) -> ReleaseWeek:
    day = now.astimezone(TIMEZONE).date()
    return ReleaseWeek(day - timedelta(days=day.weekday()))


def account_tool(backend: Any, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    audit = json.loads(backend.call_tool(name, arguments))
    if audit.get("status") != "success" or not isinstance(audit.get("result"), dict):
        raise ValueError(f"NetEase did not confirm {name}.")
    return audit["result"]


def verified_playlist(backend: Any, playlist_id: int, account: int) -> dict[str, Any]:
    playlist = backend._curated_playlist_snapshot(playlist_id)
    if str(playlist.get("creator_id")) != str(account) or playlist.get("privacy") != 10:
        raise ValueError("The weekly playlist is no longer private and owned by this account.")
    return playlist


def sync_playlist(
    db: sqlite3.Connection, backend: Any, account: int, week: ReleaseWeek,
    releases: list[Release],
) -> dict[str, Any]:
    week_key = week.start.isoformat()
    record = db.execute("SELECT playlist_id FROM weekly_playlists WHERE account = ? AND week_start = ?",
                        (account, week_key)).fetchone()
    if record is None:
        created = account_tool(backend, "create_playlist", {
            "name": week.name, "privacy": 10, "description": "仅收录本周有已关注P主署名的新歌，按北京时间归档。",
            "idempotency_key": f"weekly-watch:create:{week_key}",
        })
        playlist_id = created.get("playlist_id")
        if not valid_id(playlist_id):
            raise ValueError("NetEase did not return a verified weekly playlist ID.")
        created_state = verified_playlist(backend, playlist_id, account)
        if created_state["name"] != week.name:
            raise ValueError("NetEase returned a weekly playlist with an unexpected name.")
        db.execute("INSERT INTO weekly_playlists VALUES (?, ?, ?)", (account, week_key, playlist_id))
    else:
        playlist_id = record[0]

    backend._session_manager().refresh_from_storage()
    if backend.get_uid() != account:
        raise ValueError("The signed-in NetEase account changed during the weekly scan.")

    state = verified_playlist(backend, playlist_id, account)
    present = set(state["track_ids"])
    expected = list(dict.fromkeys(song_id for release in releases for song_id in release.song_ids))
    missing = [song_id for song_id in expected if song_id not in present]
    for chunk in batched(missing, 50):
        digest = hashlib.sha256(json.dumps(chunk).encode("ascii")).hexdigest()[:20]
        account_tool(backend, "add_to_playlist", {
            "playlist_id": playlist_id, "song_ids": list(chunk),
            "idempotency_key": f"weekly-watch:add:{week_key}:{digest}",
        })

    final = verified_playlist(backend, playlist_id, account) if missing else state
    if set(expected) - set(final["track_ids"]):
        raise ValueError("NetEase has not confirmed all of the week's new songs in the playlist.")
    return {
        "week_start": week_key,
        "week_end": (week.end - timedelta(days=1)).isoformat(),
        "playlist_id": playlist_id,
        "playlist_name": final["name"],
        "release_count": len(releases),
        "track_count": len(expected),
        "added": len(missing),
        "created": record is None,
    }


def sync_current_week(
    backend: Any, database: Path, now: datetime | None = None, *, preview: bool = False,
) -> dict[str, Any]:
    backend._session_manager().refresh_from_storage()
    account = backend.get_uid()
    now = now or datetime.now(TIMEZONE)
    week = release_week(now)
    previous = ReleaseWeek(week.start - WEEK)
    reviewed = locally_verified_producers(database.with_name(WATCH_CONFIG))

    with closing(sqlite3.connect(database, timeout=5)) as db:
        db.executescript(WEEKLY_SCHEMA + ROLE_SCHEMA)
        with db:
            db.execute("BEGIN IMMEDIATE")
            owner = db.execute("SELECT account FROM weekly_account WHERE singleton = 1").fetchone()
            if owner is not None and owner[0] != account:
                raise ValueError("The signed-in account does not match the weekly monitor account.")
            previous_owned = db.execute(
                "SELECT 1 FROM weekly_playlists WHERE account = ? AND week_start = ?",
                (account, previous.start.isoformat()),
            ).fetchone() is not None
            oldest = previous.start_ms if previous_owned else week.start_ms
            releases = scan_feed(backend, oldest, int(now.timestamp() * 1000))
            filtered, counts = filter_releases(backend, db, week.select(releases), reviewed)
            if preview:
                return {"status": "preview", "playlist_name": week.name, **counts,
                        "release_names": list(dict.fromkeys(item.name for item in filtered))}
            if owner is None:
                db.execute("INSERT INTO weekly_account VALUES (1, ?)", (account,))
            backend._session_manager().refresh_from_storage()
            if backend.get_uid() != account:
                raise ValueError("The signed-in NetEase account changed during the release scan.")
            result = sync_playlist(db, backend, account, week, filtered)
        if previous_owned:
            with db:
                db.execute("BEGIN IMMEDIATE")
                older, _ = filter_releases(backend, db, previous.select(releases), reviewed)
                result["previous_week_added"] = sync_playlist(db, backend, account, previous, older)["added"]
    return {"status": "success", **result, "filter": counts}


def sync_once(data: Path, *, preview: bool) -> int:
    os.environ["NETEASE_MCP_ENABLE_WRITES"] = "false" if preview else "true"
    from local_mcp import upstream

    try:
        result = sync_current_week(upstream, data / WATCH_DATABASE, preview=preview)
        print(json.dumps(result, ensure_ascii=False), flush=True)
        return 0
    except (upstream.NetEaseError, ValueError, OSError, sqlite3.Error) as exc:
        print(json.dumps({"status": "error", "error": upstream._redact_secrets(exc)}, ensure_ascii=False), flush=True)
        return 1


def monitor(data: Path) -> int:
    if os.name != "nt":
        raise SystemExit("The login monitor is supported on Windows.")
    import msvcrt

    logger = logging.getLogger("weekly-releases")
    logger.setLevel(logging.INFO)
    logfile = RotatingFileHandler(data / WATCH_LOG, maxBytes=65_536, backupCount=1, encoding="utf-8")
    logger.addHandler(logfile)

    stop_file = data / STOP_FILE
    python = Path(sys.executable).with_name("python.exe")
    with (data / "weekly-release-monitor.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return 0
        while not stop_file.exists():
            delay = CHECK_SECONDS
            try:
                result = subprocess.run(
                    [str(python), "-X", "utf8", "-B", str(Path(__file__).resolve()), "--once"],
                    capture_output=True, text=True, encoding="utf-8", errors="replace",
                    timeout=600, creationflags=subprocess.CREATE_NO_WINDOW,
                )
                output = result.stdout.strip()
                if output:
                    logger.info("%s %s", datetime.now(TIMEZONE).isoformat(timespec="seconds"), output)
                if result.returncode:
                    if not output:
                        logger.error("%s Sync process exited with code %s.",
                                     datetime.now(TIMEZONE).isoformat(timespec="seconds"), result.returncode)
                    delay = RECHECK_SECONDS
            except (OSError, subprocess.TimeoutExpired) as exc:
                logger.error("%s Sync could not finish (%s).",
                             datetime.now(TIMEZONE).isoformat(timespec="seconds"), type(exc).__name__)
                delay = RECHECK_SECONDS
            next_week = datetime.combine(release_week(datetime.now(TIMEZONE)).end, clock_time.min, TIMEZONE)
            deadline = min(time.time() + delay, next_week.timestamp())
            while time.time() < deadline and not stop_file.exists():
                time.sleep(max(0, min(30, deadline - time.time())))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--preview", action="store_true", help="Read and filter this week without account writes.")
    mode.add_argument("--once", action="store_true", help="Synchronize once (the default).")
    mode.add_argument("--watch", action="store_true", help="Run the headless Windows login monitor.")
    mode.add_argument("--stop", action="store_true", help="Pause the running monitor and future login launches.")
    mode.add_argument("--resume", action="store_true", help="Clear the monitor's pause marker.")
    args = parser.parse_args()
    data = Path(os.environ.get("NETEASE_MCP_DATA_DIR", str(ROOT / ".local"))).resolve()
    data.mkdir(parents=True, exist_ok=True)

    if args.stop:
        (data / STOP_FILE).touch()
        return 0
    if args.resume:
        (data / STOP_FILE).unlink(missing_ok=True)
        return 0
    if args.watch:
        return monitor(data)
    return sync_once(data, preview=args.preview)


if __name__ == "__main__":
    raise SystemExit(main())
