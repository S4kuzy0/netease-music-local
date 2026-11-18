# Local NetEase MCP project memory

## Confirmed scope — 2026-10-19, Asia/Shanghai

- User selected Rainlxyl/netease-music-mcp-safe as the implementation base and authorized local installation, Codex integration, account login, reading the most recent 500 liked tracks, and personalized new-song recommendations.
- Upstream baseline: `39c995e89498f3044fb964f89f275ecf6b46b0b7` (MIT).
- Preserve all existing unrelated MCP configurations. No account playlist or like mutations are required.
- Local adapter uses the official MCP Python SDK over stdio. Account state persists in ignored `.local/session.sqlite3`; a transient loopback-only login page exists only while its MCP process is alive.
- `library_tools.py` identifies the owned `specialType=5` playlist, retains complete upstream ID order and missing positions, batches details in groups of 50, and checks recommendation candidates against the entire liked library.
- Upstream playlist order is preserved. Exact like timestamps and manual reorder history are not currently verified; never fabricate them.
- Original hosted HTTP implementation remains available as upstream reference. Local entry point is `local_mcp.py`.

## Verification and remaining work

- Completed: dependencies installed and pinned, 132 upstream/local tests passed, pip check and compile passed, actual MCP handshake passed, Codex registered as `netease-music-local`, and unrelated MCP entries preserved exactly.
- Fixed two local integration issues: refresh persisted sessions before each call, and force the official challenge SDK to HTTPS on the HTTP loopback page. The latter was diagnosed from the official SDK's page-protocol default and the page's HTTPS-only CSP; a regression test failed before the fix and passed afterwards. Current served login HTML was checked for the explicit HTTPS option.
- Private source repository created and pushed; remote visibility and branch contents verified. The GitHub connector cannot access this new private repository, so repository operations use the user's existing Git credential helper without printing credentials.
- The user subsequently authorized reusing the other assistant's existing locally saved NetEase session. Verified it live against the account endpoint, matched the expected account, backed up the local SQLite database, and saved only the normalized session. Native Codex MCP login status now confirms authentication; native get_liked_songs successfully returned 500 records with no missing positions. No new QR scan was needed.
- Real library access exposed a truncated JSON bug: requesting excessive embedded tracks returned a response larger than the bounded reader. Playlist lookup now requests one embedded track, retains every trackId, and fetches selected metadata separately. The new regression failed before the fix and passed afterwards. Both the SDK client and the native Codex tool completed live reads and full-library candidate exclusion.
- The existing MCP connection initially retained old Python code. Adding Python's -B flag to the saved local launcher caused this host to refresh the connection; the native tool was then verified against the updated implementation. No Codex app restart or unrelated configuration change was performed. This observed refresh is not a general hot-reload guarantee for other hosts.
- The user's other assistant had produced an existing library export. Its recent 500 IDs were checked against the exact first 500 of the full 4,268-ID playlist, and all 4,268 metadata IDs were checked against the full ordered ID list. Personal exports remain outside this source repository.
- Earlier snapshot-only phase: 20 candidates were checked against all liked IDs and exact title/artist matches, with all 20 separately reverified against public song metadata. That phase had no audio review or new live account refresh.
- Current recommendation phase: the native MCP completed fresh full-library exclusion for ten new selections. Five were originally released within the last year and five use pre-2006 recordings. All candidate artist IDs were absent from the full metadata export, whose complete ordered IDs still matched the fresh live playlist. Dates and versions were checked against external release sources; this is not an audio-review claim.
- A direct DSH headless consultation was attempted but did not obtain a model answer because its official API route lacked credentials. The other assistant's actual project scripts and non-secret exports supplied the verified reading-route evidence instead. A follow-up question is being left in the shared handoff.
- Session DB, raw user library exports, logs, credentials, local configuration and backups must remain outside version control.


## 2026-10-19 公开整理

User authorized public repository preparation. README now prioritizes the local stdio adapter and explicitly distinguishes inherited hosted/write features; README.upstream.md preserves the prior document and upstream attribution. Existing MIT notices are retained. Ignored work/dist/build directories keep local test output out of Git. All 132 existing tests passed against isolated/synthetic state using the existing local Python environment. No live account, login or playlist mutation was performed. CI uses public direct dependencies and synthetic tests.


## Music-library writes and release watcher — 2026-11-18, Asia/Shanghai

- The user selected music-library management and requested a local API-only workflow. Use the live account only for an authorized new private test playlist. Existing playlists were outside the test scope. Real album favorites must wait for a specified album.
- The local launcher now opts into audited writes with `--library-writes`. The verified Codex configuration change affects only that launch command. An ignored backup preserves the previous configuration.
- The account endpoints support library search, listing, playlist operations, hearts, and album, artist and playlist subscriptions. The existing write engine handles ownership, audit, idempotency and supported undo. Real subscription state reads passed. No album favorite, heart, follow or deletion was performed in live tests.
- The real MCP stdio smoke test created one private playlist and verified add, remove and reorder by reading it back. Preexisting playlist summaries matched before and after. The deployed launcher also completed an initialize/tools-list/login handshake.
- The release watcher reads the followed-artists feed using the same account. It has an account-scoped local checkpoint, deduplicated tracks, persistent playlist jobs and fixed create idempotency keys. Baseline and normal read checks completed online. New release creation and duplicates were exercised with synthetic fixtures. A local Codex schedule was enabled for four-hour checks on the original chat.
- The monitor and session databases, config backups, actual playlist IDs and account exports stay local. Use the program's structured status to diagnose login or upstream failures before reissuing writes.

## Weekly release playlists — 2026-11-18, Asia/Shanghai

- The user selected a windowless monitor that starts at Windows sign-in. The previous Codex release schedule was deleted and rechecked. The Windows Startup shortcut was registered and exercised from the current signed-in session.
- The worker maintains one private date-labeled playlist per Beijing calendar week. It scans the existing followed-artists feed and verifies a followed P producer in the individual track credits. Tracks by a followed P producer remain eligible with a voicebank vocalist. Radio episodes, podcasts, and unverified producer credits are excluded.
- The live preview was checked before writing. The first sync created and verified a single private weekly playlist. The background run reused it and added zero duplicates. The lock prevents concurrent monitor instances. Account-specific producer evidence, playlist IDs, logs and SQLite remain local and ignored by Git.
- The implementation uses the existing Python environment. The app wakes to scan on launch, every four hours, on the new-week boundary, and after a shorter error retry. A separate short-lived process performs the NetEase sync.
