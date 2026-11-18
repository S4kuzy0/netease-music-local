"""Select released tracks by followed vocal-synth producers."""

from __future__ import annotations

from itertools import batched
import json
from pathlib import Path
import re
import sqlite3
import time
from typing import Any
from unicodedata import normalize

from release_watch import Release, valid_id

PRODUCER_PROFILE = re.compile(
    r"ボカロ\s*p(?![a-z0-9])|\bvocalo[- ]?p\b"
    r"|(?:vocaloid|vocal synth|synthesizer v|cevio|utau)\s+(?:music\s+)?producer\b"
    r"|(?:vocaloid|vocal\s*synth|v家|术力口|虚拟歌姬|歌声合成|虚拟歌手)\s*"
    r"(?:原创|音乐|歌曲|曲目|作品|中文|类|系){0,4}\s*(?:p主|制作人|创作者|作曲家|曲师)"
    r"|(?:歌声合成|ボーカロイド)(?:楽曲)?(?:の)?(?:作曲家|プロデューサー)",
    re.IGNORECASE,
)
OTHER_CREATOR_REFERENCE = re.compile(
    r"(?:\b(?:with|by)\s+(?:(?:a|the|another|fellow)\s+)?|与|和|による)$",
    re.IGNORECASE,
)
VOICEBANK_LABEL = re.compile(r"虚拟歌手|虚拟歌姬|バーチャルシンガー|voicebank|voice bank", re.IGNORECASE)
VOICEBANK_IDS = {159692, 190527, 160154, 190523, 188274, 188285, 976003, 12096079,
                 12095248, 1141075, 47893107, 201393, 12107090, 30089226}
RADIO_TITLE = re.compile(
    r"\b(?:a state of trance|asot)\b(?:\s*[-:#(|]?\s*(?:episode|radio|year mix|\d{2,}))"
    r"|\b(?:radio show|radio episode|podcast|continuous mix|dj set|mix show)\b"
    r"|\b(?:abgt|group therapy|club life|future sound of egypt|fsoe)\s*(?:[-:#]\s*)?(?:episode\s*)?\d{2,}\b"
    r"|(?:电台|播客|ラジオ).{0,10}(?:第\s*\d+\s*期|[#№]\s*\d+|节目|放送)|第\s*\d+\s*期.{0,10}(?:电台|播客|ラジオ)",
    re.IGNORECASE,
)
ROLE_TTL = 7 * 24 * 60 * 60

ROLE_SCHEMA = """
CREATE TABLE IF NOT EXISTS weekly_artist_profiles (
    artist_id INTEGER PRIMARY KEY, producer INTEGER NOT NULL, checked_at INTEGER NOT NULL
);
"""


def locally_verified_producers(config: Path) -> set[int]:
    if not config.is_file():
        return set()
    raw = json.loads(config.read_text(encoding="utf-8-sig"))
    producers = raw.get("verified_producers") if isinstance(raw, dict) else None
    if not isinstance(producers, dict) or any(
        not (key.isascii() and key.isdigit() and valid_id(int(key)) and isinstance(value, str) and value)
        for key, value in producers.items()
    ):
        raise ValueError("The local verified-producer file has invalid entries.")
    return {int(key) for key in producers}


def followed_artist_ids(backend: Any) -> set[int]:
    offset = 0
    followed = set()
    for _ in range(100):
        page = backend.list_library_subscriptions("artist", limit=100, offset=offset)
        followed.update(item["artist_id"] for item in page["items"])
        next_offset = page["next_offset"]
        if next_offset is None:
            return followed
        if next_offset <= offset:
            break
        offset = next_offset
    raise ValueError("The NetEase followed-artist list is incomplete.")


def artist_is_producer(backend: Any, db: sqlite3.Connection, artist_id: int, verified: set[int]) -> bool:
    if artist_id in VOICEBANK_IDS:
        return False
    if artist_id in verified:
        return True
    now = int(time.time())
    cached = db.execute("SELECT producer, checked_at FROM weekly_artist_profiles WHERE artist_id = ?", (artist_id,)).fetchone()
    if cached is not None and 0 <= now - cached[1] < ROLE_TTL:
        return bool(cached[0])
    response = backend.library_weapi("artist/head/info/get", {"id": artist_id})
    data = response.get("data")
    if response.get("code") != 200 or not isinstance(data, dict) or not isinstance(data.get("artist"), dict):
        # A failed lookup must not permanently downgrade a producer.
        return False
    artist = data["artist"]
    identity = data.get("identify")
    category = identity.get("imageDesc") if isinstance(identity, dict) else ""
    description = str(artist.get("briefDesc") or "")
    profile = normalize("NFKC", f"{category or ''}\n{description}")
    producer = not VOICEBANK_LABEL.search(str(category or "")) and any(
        not OTHER_CREATOR_REFERENCE.search(profile[:match.start()])
        for match in PRODUCER_PROFILE.finditer(profile)
    )
    db.execute("INSERT OR REPLACE INTO weekly_artist_profiles VALUES (?, ?, ?)", (artist_id, int(producer), now))
    return producer


def is_radio_item(song: dict[str, Any], release: Release) -> bool:
    album = song.get("al")
    album_name = album.get("name") if isinstance(album, dict) else ""
    titles = (song.get("name"), album_name, release.name)
    return valid_id(song.get("djId")) or any(
        RADIO_TITLE.search(normalize("NFKC", str(title or ""))) is not None for title in titles
    )


def filter_releases(
    backend: Any, db: sqlite3.Connection, releases: list[Release], reviewed: set[int],
) -> tuple[list[Release], dict[str, int]]:
    requested = list(dict.fromkeys(song_id for release in releases for song_id in release.song_ids))
    counts = {"candidates": len(requested), "radio": 0, "unverified": 0, "eligible": 0}
    if not requested:
        return [], counts
    followed = followed_artist_ids(backend)
    songs = {
        song["id"]: song for chunk in batched(requested, 50)
        for song in backend._fetch_song_records(list(chunk))
    }
    radio_ids, eligible_ids = set(), set()
    roles = {}
    for release in releases:
        for song_id in release.song_ids:
            song = songs.get(song_id)
            if song is None or song_id in eligible_ids:
                continue
            if is_radio_item(song, release):
                radio_ids.add(song_id)
                continue
            candidates = {
                credit["id"] for credit in song.get("ar") or []
                if isinstance(credit, dict) and valid_id(credit.get("id")) and credit["id"] in followed
            }
            for artist_id in candidates:
                if artist_id not in roles:
                    roles[artist_id] = artist_is_producer(backend, db, artist_id, reviewed)
                if roles[artist_id]:
                    eligible_ids.add(song_id)
                    break
    filtered = []
    for release in releases:
        song_ids = tuple(song_id for song_id in release.song_ids
                         if song_id in eligible_ids and not is_radio_item(songs[song_id], release))
        if song_ids:
            filtered.append(Release(release.kind, release.resource_id, release.name, release.artist,
                                    release.published_ms, song_ids))
    counts["radio"] = len(radio_ids - eligible_ids)
    counts["eligible"] = len(eligible_ids)
    counts["unverified"] = counts["candidates"] - counts["eligible"] - counts["radio"]
    return filtered, counts
