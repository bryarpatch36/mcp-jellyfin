# mcp-jellyfin

Jellyfin MCP server for [Lume](https://pa.bryar.tech) — read-only access to your Jellyfin library so the assistant can answer "what's playing", "search the library", "what's recently added", and "recommend something to watch."

## Tools

| Tool | Purpose |
|---|---|
| `get_now_playing` | List active Jellyfin sessions (movies, shows, music currently playing) |
| `search_library` | Full-text search across movies, shows, episodes, music, and books |
| `recently_added` | Latest items added to your libraries |
| `recommend_media` | Per-user suggestions, or library search if a mood/query is provided |

All tools are read-only. Jellyfin write actions (resume playback, transcode controls, library scans) are intentionally out of scope for v1.

## Authentication

Per-user model: the api process injects a JSON `X-PA-Credentials` header on each call; this server reads three credentials from it:

| Credential | Purpose |
|---|---|
| `jellyfin_url` | Base URL of your Jellyfin server (e.g. `https://jellyfin.example.com`) |
| `jellyfin_api_key` | API key created in **Dashboard → API Keys**. Sent as `X-Emby-Token`. |
| `jellyfin_user_id` | Your Jellyfin user id (catalog endpoints are user-scoped) |

`JELLYFIN_URL`, `JELLYFIN_API_KEY`, and `JELLYFIN_USER_ID` env vars are accepted as bootstrap-admin fallbacks when the header is absent.

### Finding your user id

The fastest way: while logged in to your Jellyfin web UI, open your profile and copy the `userId=` value from the URL. Alternatively, hit `GET /Users/Me` on your server with the API key in the `X-Emby-Token` header — the response's `Id` field is your user id.

## Running

The plugin is intended to run as a sidecar to the PA-iOS docker-compose stack. To install:

1. Clone this repo next to your PA-iOS clone:
   ```
   git clone https://github.com/bryarpatch36/mcp-jellyfin.git
   ```
2. Merge the [`compose.fragment.yml`](./compose.fragment.yml) snippet into your `PA-iOS/docker-compose.yml`.
3. `docker compose up -d --build mcp-jellyfin`.
4. Install the plugin in Lume from Settings → Plugins → Discover (after the catalog entry ships) or with a custom URL pointing at `http://mcp-jellyfin:8019` while it's still validating.

## Manifest

The Lume plugin manifest lives at [`manifest.json`](./manifest.json). When this plugin is added to the Lume marketplace catalog, that manifest is fetched from `https://raw.githubusercontent.com/bryarpatch36/mcp-jellyfin/main/manifest.json`.

## Roadmap

- v1.0 — read-only (this release)
- v1.x — playback control (play/pause/queue), gated behind Lume's two-phase confirmation protocol
- Library scans, server admin actions remain out of scope; those should run from the Jellyfin dashboard, not an LLM tool call.

## License

MIT
