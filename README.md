# NetEase Music Local MCP

在本机的 MCP 客户端查询网易云音乐、读取自己的喜欢与歌单、为推荐去重。启用写入后可管理自己的音乐库，也可以独立在 Windows 上追踪已关注制作人的新作。

**默认以本地 stdio 运行，音乐库写入需显式启用。** 扫码页面只在本机开放，登录状态保存在本机 SQLite。

## 快速开始

需要 Python 3.13。Windows PowerShell 示例：

```powershell
git clone https://github.com/S4kuzy0/netease-music-local.git
Set-Location netease-music-local
py -V:3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-local.lock.txt
```

[Windows 锁文件](requirements-local.lock.txt)包含平台专用依赖。其他平台使用 Python 3.13 环境和 [requirements-local.txt](requirements-local.txt)。

在 MCP 客户端添加一个 **stdio** 服务，命令是虚拟环境 Python 的绝对路径，参数依次是 `-B`、`-u` 和 `local_mcp.py` 的绝对路径。Codex CLI 可在仓库目录运行：

```powershell
$python = (Resolve-Path '.\.venv\Scripts\python.exe').Path
$server = (Resolve-Path '.\local_mcp.py').Path
codex mcp add netease-music-local -- $python -B -u $server
```

需要自定义状态目录时，给 MCP 进程设置 `NETEASE_MCP_DATA_DIR`。客户端连接细节与超时配置见 [Codex 配置](docs/CONNECT_CODEX.md)和[本地运行手册](LOCAL.md)。

## 登录后可以做什么

1. 调用 `get_netease_login_status` 查看状态。如果尚未登录，调用 `start_netease_qr_login`，在同一台电脑打开返回的链接，再用自己的网易云音乐 App 扫码。官方安全验证由账号本人完成。
2. 调用 `get_liked_songs`，先取 `limit=100`、`offset=0`。每页最多 500 个位置，翻页时核对 `snapshot_id` 与结果计数。缺失歌曲保留在原位置并标记 `found=false`。返回顺序来自上游歌单。
3. 要为推荐去重，调用 `check_liked_song_ids`，它对照整个喜欢列表。日常浏览可使用 `list_my_playlists`、`get_playlist_songs`、歌曲搜索、日推或播放记录。

## 可选：音乐库写入与新作监测

| 功能 | 使用方式 |
| --- | --- |
| 管理音乐库 | 给 MCP 启动参数加 `--library-writes` 并重新连接。可管理自建歌单、歌曲红心、专辑与歌单收藏和艺人关注。写入有审计记录。 |
| 跟踪关注制作人的新作 | 使用 [`weekly_releases.py`](weekly_releases.py) 和同一份本地会话。脚本筛选本周有已关注制作人署名的新歌，并按北京时间的日期范围维护私密周歌单。选项、验证和 Windows 后台运行步骤见[本地运行手册](LOCAL.md)。 |

## 数据、依赖与验证

- 歌曲搜索和详情使用 [netease_song_catalog](netease_song_catalog/) 中的共享实现。音乐库服务继续使用自己的登录会话，调用方可为同一个查询模块提供匿名请求。
- 每位使用者运行自己的实例、登录自己的账号。默认状态目录的 `session.sqlite3` 保存登录态，和真实 `.env`、审计日志及库导出一起留在本机。扫码链接十分钟失效。服务进程重启后，未完成的扫码需重新开始。
- 音乐数据来自非官方网易云 Web 接口。接口行为和可访问内容受平台及账号权限影响。本工具处理元数据与音乐库操作，音频播放与下载由网易云客户端处理。
- 开发时运行 `.\.venv\Scripts\python.exe -m unittest discover -s tests -q`。测试使用合成数据，真实账号连通性需要单独确认。另见[本地开发](docs/LOCAL_DEVELOPMENT.md)与[安全说明](SECURITY.md)。

## 来源与许可

基于 [Rainlxyl/netease-music-mcp-safe](https://github.com/Rainlxyl/netease-music-mcp-safe)，其上游为 [Vael-KY/netease-music-mcp](https://github.com/Vael-KY/netease-music-mcp)。本仓库保留[上游原说明](README.upstream.md)与 [MIT 许可证](LICENSE)。这是独立社区项目。音乐、账号与第三方平台内容仍适用各自的权利和条款。
