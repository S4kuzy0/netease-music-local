"""Read-only song catalog queries shared by the NetEase MCP services."""

from __future__ import annotations

import json
from typing import Any, Protocol
from urllib.parse import quote


class CatalogRequest(Protocol):
    def __call__(
        self, url: str, *, data: dict[str, Any] | None = None,
    ) -> dict[str, Any]: ...


def search_song_records(request: CatalogRequest, query: str, limit: int) -> list[dict[str, Any]]:
    url = f"https://music.163.com/api/search/get?s={quote(query.strip())}&type=1&limit={limit}"
    result = request(url).get("result")
    songs = result.get("songs") if isinstance(result, dict) else None
    if not isinstance(songs, list):
        return []
    return [song for song in songs[:limit] if isinstance(song, dict)]


def fetch_song_records(request: CatalogRequest, song_ids: list[int]) -> list[dict[str, Any]]:
    if not song_ids:
        return []
    payload = json.dumps([{"id": song_id} for song_id in song_ids], separators=(",", ":"))
    songs = request("https://music.163.com/api/v3/song/detail", data={"c": payload}).get("songs")
    if not isinstance(songs, list):
        return []
    by_id = {
        song["id"]: song
        for song in songs
        if isinstance(song, dict) and type(song.get("id")) is int
    }
    return [by_id[song_id] for song_id in song_ids if song_id in by_id]


def song_summary(song: dict[str, Any]) -> dict[str, Any]:
    artists = song.get("ar", song.get("artists", []))
    if not isinstance(artists, list):
        artists = []
    return {
        "song_id": song.get("id"),
        "name": song.get("name"),
        "artists": [
            {"id": artist.get("id"), "name": artist.get("name")}
            for artist in artists
            if isinstance(artist, dict)
        ],
    }


def song_album(song: dict[str, Any]) -> dict[str, Any]:
    album = song.get("al", song.get("album"))
    return album if isinstance(album, dict) else {}


def song_duration_ms(song: dict[str, Any]) -> int | None:
    duration = song.get("dt", song.get("duration"))
    return duration if type(duration) is int else None
