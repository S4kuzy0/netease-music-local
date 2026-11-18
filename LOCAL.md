# Local NetEase Music MCP

This local edition extends Rain's MIT-licensed server with the official MCP Python SDK's stdio transport. The MCP host starts and stops the process. Login state is stored locally. A separate release watcher can run on a schedule on the same computer.

## Install and connect

Use Python 3.13. Create a virtual environment in the project and install `requirements-local.lock.txt`. The lock records the exact dependency versions used for this installation. `requirements-local.txt` expresses the supported direct dependency ranges.

```powershell
py -V:3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-local.lock.txt
codex mcp add netease-music-local -- <absolute-python-path> -u <absolute-local_mcp.py-path>
```

Set the entry's startup timeout to 30 seconds and tool timeout to 180 seconds when requesting large snapshots. `NETEASE_MCP_DATA_DIR` can select a different local data directory; the default is `.local` beside `local_mcp.py`.

Call `get_netease_login_status`, then `start_netease_qr_login` when needed. Open its loopback `login_url` on the same computer, scan with the NetEase Music app, and confirm. If required, complete the official interactive security challenge on that page. The challenge explicitly uses HTTPS even though the loopback page uses HTTP. Cookie values are never returned by these tools. Login attempts expire after ten minutes; an unfinished attempt cannot survive a process restart.

## Library tools

- `list_my_playlists(limit, offset)` returns structured pages, ownership, and special playlist types.
- `get_liked_songs(limit, offset)` identifies the owned `specialType=5` playlist and reads up to 500 entries from a complete ID snapshot. Song details are requested in batches of 50.
- `get_playlist_songs(playlist_id, limit, offset)` provides the same order and completeness guarantees for another playlist.
- `check_liked_song_ids(song_ids)` checks up to 500 recommendation candidates against the entire liked library, including likes older than the recent 500.
- The existing metadata search, song details, personalized daily recommendations, play rankings, recent plays and podcast reads remain available.

Missing songs retain their original positions with `found=false`; they are also listed in `missing_song_ids`. A `snapshot_id` hashes the complete ordered IDs so callers can detect changes across pages. Incomplete upstream ID lists are rejected. The adapter preserves server playlist order; exact like timestamps and manual reorder history remain unverified. Do not sort by numeric song ID or release date to infer recency.

Callers should save one snapshot, report selected/found/missing counts, and avoid combining pages with different snapshot IDs. Recommendation interpretation belongs to the calling assistant; the MCP does not claim to have listened to audio or independently classified every track.

Playlist lookup requests only one embedded track while retaining the full `trackIds` list. Song metadata is then fetched for the requested page. This keeps large liked libraries below the bounded response reader's limit. Incomplete ID lists still fail explicitly.

## Music-library writes

The local launcher reuses the existing login, ownership checks, audit log and idempotency handling. After changing its arguments, reconnect the MCP host and inspect the tool list. Playlist creation defaults to private. Supply a stable idempotency key for create and batch operations.

- `create_playlist` and `create_curated_playlist` create new playlists. `update_playlist`, `update_playlist_cover`, `add_to_playlist`, `remove_from_playlist` and `reorder_playlist_tracks` edit an owned playlist.
- `like_song` changes the red-heart state. `set_album_favorite`, `set_playlist_favorite` and `set_artist_follow` take an exact ID and an explicit target state. The tool reads the state before and after writing.
- `search_albums` and `search_artists` resolve names to IDs. `list_favorite_albums` and `list_followed_artists` return paginated account lists.
- `delete_owned_playlist` applies only to normal playlists owned by the account. The audit log saves the playlist metadata and track IDs before deletion. The original playlist ID cannot be recovered.
- `get_operation_log` shows the outcome of a write. `undo_operation` can reverse an audited favorite, follow, heart or supported playlist edit while its recorded after-state is still current.

## Watch followed artists

`release_watch.py` reads NetEase's followed-artists release feed using the same local login. On the selected account, initialize once, then run the checker from a local schedule that can read this project directory.

```powershell
.\.venv\Scripts\python.exe -B release_watch.py --initialize
.\.venv\Scripts\python.exe -B release_watch.py
```

Initialization records a baseline without modifying the music account. Subsequent runs recognize song and album releases and deduplicate both releases and tracks across overlapping scans. Each check with new tracks creates a new private `待听` playlist, using additional parts of up to 50 unique tracks when needed. Runs never use existing playlists as destinations. The output is JSON with `batches`, each carrying detected release metadata and the verified playlist IDs or errors. A scheduling host can deliver those results as user notifications. The program requires the computer to be running and the account session to be valid.

The ignored `.local/release-watch.sqlite3` persists the baseline, seen IDs, queued playlists and outcomes. Keep it when upgrading. The watcher keeps the previous checkpoint if an upstream scan is incomplete and retains the audit outcome if playlist creation needs attention. Use the playlist ID in an incomplete result to inspect it. Avoid repeating a failed create with a different idempotency key until you know whether NetEase created a playlist.

The release feed and write paths rely on NetEase Web endpoints. The feed format and album endpoints are documented in [NetEase Cloud Music API Enhanced](https://github.com/NeteaseCloudMusicApiEnhanced/api-enhanced). New releases can only be detected after they appear in the account's followed-artists feed.

## Local access and data

The default stdio catalog exposes music reads and login tools. Pass `--library-writes` after `local_mcp.py` to expose music-library writes on this local connection. The transient web listener binds only to loopback, accepts matching Host/Origin values, and serves only the original temporary login routes. Login URLs have high-entropy short-lived identifiers, and request paths are not logged.

`.local/session.sqlite3` contains sensitive login state. Keep the database and its backups local. Raw library exports, real environment configuration, logs and dependency directories are ignored by Git. The SQLite facade uses short independent transactions; the adapter refreshes its session cache before each tool invocation so another local MCP process's persisted login is observed. Do not run concurrent account-writing deployments against this database.

If uninstalling, remove the `netease-music-local` MCP configuration first. Preserve a backup of `.local` if the login is still needed. If you have scheduled the release watcher, pause or remove its schedule before uninstalling.

An existing locally saved NetEase session can also be migrated with the user's authorization. Verify it against the fixed `https://music.163.com/api/nuser/account/get` endpoint and check the expected account before storing the normalized session through `SessionManager.save`. Back up an existing SQLite database with SQLite's backup API first. Never pass cookie contents as MCP arguments, command-line text, or log output. No cookie import tool is exposed to the model; login status and library reads work normally after the local migration. Reuse does not extend the upstream session's lifetime.

## Verify

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -q
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -u scripts/local_session.py
```

The interactive verification client performs a real MCP initialize/tools-list handshake and accepts newline-delimited tool requests. Example:

```json
{"tool":"get_netease_login_status"}
{"tool":"get_liked_songs","arguments":{"limit":500},"save_path":"<local-export-path>","summary":true}
{"exit":true}
```

`save_path` belongs to this local terminal client and is not an MCP server tool parameter. Automated tests use synthetic data; real account login and library access must be verified separately. NetEase Web interfaces are unofficial and may change or trigger official security checks.
