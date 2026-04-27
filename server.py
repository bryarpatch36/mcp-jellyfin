"""Jellyfin MCP server for Lume.

Read-only tools for active sessions, library search, recently added media,
and lightweight recommendations against a Jellyfin server. Credentials come
from Lume's encrypted vault via the X-PA-Credentials header:

  {
    "jellyfin_url": "https://jellyfin.example.com",
    "jellyfin_api_key": "...",
    "jellyfin_user_id": "abcdef..."
  }

JELLYFIN_URL, JELLYFIN_API_KEY, and JELLYFIN_USER_ID env vars are accepted
as bootstrap-admin fallbacks when the header is absent.

Auth uses the X-Emby-Token header (Jellyfin retains the Emby-compatible API
surface). user_id is required because most catalog endpoints are user-scoped.
"""

import json
import os
from typing import Any
from urllib.parse import urljoin

import httpx
from mcp.server.fastmcp import Context, FastMCP

mcp = FastMCP("jellyfin", host="0.0.0.0", port=8019)

DEFAULT_JELLYFIN_URL = os.environ.get("JELLYFIN_URL", "")
DEFAULT_JELLYFIN_API_KEY = os.environ.get("JELLYFIN_API_KEY", "")
DEFAULT_JELLYFIN_USER_ID = os.environ.get("JELLYFIN_USER_ID", "")


# ─── Credential plumbing ──────────────────────────────────────────────────────


def _header_creds(ctx: Context | None) -> dict[str, Any] | None:
    if ctx is None:
        return None
    try:
        req = ctx.request_context.request
    except AttributeError:
        return None
    if req is None:
        return None
    raw = req.headers.get("x-pa-credentials")
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None


def _config(ctx: Context | None) -> tuple[str, str, str] | None:
    creds = _header_creds(ctx)
    if creds is not None:
        url = (creds.get("jellyfin_url") or "").strip()
        api_key = (creds.get("jellyfin_api_key") or "").strip()
        user_id = (creds.get("jellyfin_user_id") or "").strip()
    else:
        url = DEFAULT_JELLYFIN_URL.strip()
        api_key = DEFAULT_JELLYFIN_API_KEY.strip()
        user_id = DEFAULT_JELLYFIN_USER_ID.strip()
    if not url or not api_key or not user_id:
        return None
    return url.rstrip("/"), api_key, user_id


def _not_configured() -> str:
    return (
        "Jellyfin is not configured. Set jellyfin_url, jellyfin_api_key, and "
        "jellyfin_user_id in Lume plugin settings. Create the API key in "
        "Jellyfin → Dashboard → API Keys; copy your user id from the URL when "
        "viewing your profile."
    )


# ─── HTTP ─────────────────────────────────────────────────────────────────────


def _client() -> httpx.Client:
    return httpx.Client(timeout=15.0)


def _headers(api_key: str) -> dict[str, str]:
    return {
        "X-Emby-Token": api_key,
        "Accept": "application/json",
        "User-Agent": "lume-jellyfin-plugin",
    }


def _get_json(
    base_url: str,
    api_key: str,
    path: str,
    params: dict[str, Any] | None = None,
) -> Any:
    url = urljoin(base_url + "/", path.lstrip("/"))
    with _client() as client:
        response = client.get(url, params=params or {}, headers=_headers(api_key))
        response.raise_for_status()
    return response.json()


def _format_http_error(e: httpx.HTTPStatusError) -> str:
    try:
        detail = e.response.json()
        if isinstance(detail, dict):
            detail = detail.get("Message") or detail.get("ErrorMessage") or str(detail)[:200]
    except Exception:
        detail = e.response.text[:200]
    return f"Jellyfin API error {e.response.status_code}: {detail}"


# ─── Formatting ───────────────────────────────────────────────────────────────


def _truncate(text: str, limit: int) -> str:
    text = (text or "").strip().replace("\r", "")
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def _media_kind(item: dict[str, Any]) -> str:
    raw = (item.get("Type") or "").strip()
    return {
        "Movie": "Movie",
        "Series": "Show",
        "Season": "Season",
        "Episode": "Episode",
        "Audio": "Track",
        "MusicAlbum": "Album",
        "MusicArtist": "Artist",
        "Book": "Book",
        "AudioBook": "Audiobook",
        "Photo": "Photo",
        "Video": "Video",
    }.get(raw, raw or "Item")


def _media_title(item: dict[str, Any]) -> str:
    name = (item.get("Name") or "").strip() or "Untitled"
    item_type = (item.get("Type") or "").strip()

    if item_type == "Episode":
        series = (item.get("SeriesName") or "").strip()
        season = (item.get("SeasonName") or "").strip()
        index = item.get("IndexNumber")
        suffix = f" episode {index}: {name}" if index is not None else f": {name}"
        if series and season:
            return f"{series} - {season}{suffix}"
        if series:
            return f"{series}{suffix}"
        return name

    if item_type == "Audio":
        album = (item.get("Album") or "").strip()
        artist = (
            (item.get("AlbumArtist") or "").strip()
            or ", ".join(item.get("Artists") or [])
        )
        if artist and album:
            return f"{artist} — {album}: {name}"
        if album:
            return f"{album}: {name}"
        return name

    if item_type == "MusicAlbum":
        artist = (item.get("AlbumArtist") or "").strip() or ", ".join(item.get("Artists") or [])
        return f"{artist} — {name}" if artist else name

    return name


def _format_item(item: dict[str, Any]) -> str:
    title = _media_title(item)
    kind = _media_kind(item)
    year = item.get("ProductionYear")
    rating = (item.get("OfficialRating") or "").strip()
    overview = _truncate(item.get("Overview") or "", 180)

    pieces: list[str] = [kind]
    if year:
        pieces.append(str(year))
    if rating:
        pieces.append(rating)

    line = f"• {title} ({', '.join(pieces)})"
    if overview:
        line += f"\n  {overview}"
    return line


def _format_session(session: dict[str, Any]) -> str:
    item = session.get("NowPlayingItem")
    if not item:
        return ""
    base = _format_item(item)
    user = (session.get("UserName") or "").strip()
    client = (session.get("Client") or "").strip()
    device = (session.get("DeviceName") or "").strip()
    play_state = session.get("PlayState") or {}
    paused = play_state.get("IsPaused")
    state = "paused" if paused else "playing"
    suffix_parts = [p for p in [user, " / ".join([c for c in [client, device] if c]), state] if p]
    suffix = " · ".join(suffix_parts)
    return base + (f"\n  {suffix}" if suffix else "")


# ─── Tools ────────────────────────────────────────────────────────────────────


@mcp.tool()
def get_now_playing(ctx: Context) -> str:
    """Show active Jellyfin sessions."""
    config = _config(ctx)
    if config is None:
        return _not_configured()
    base_url, api_key, _user_id = config
    try:
        sessions = _get_json(base_url, api_key, "/Sessions")
    except httpx.HTTPStatusError as e:
        return _format_http_error(e)
    except Exception as e:
        return f"Error fetching Jellyfin sessions: {e}"

    if not isinstance(sessions, list):
        return "Unexpected Jellyfin response when listing sessions."

    active = [s for s in sessions if isinstance(s, dict) and s.get("NowPlayingItem")]
    if not active:
        return "Nothing is currently playing on Jellyfin."

    lines = [_format_session(s) for s in active]
    lines = [line for line in lines if line]
    return f"Now playing on Jellyfin ({len(lines)}):\n\n" + "\n\n".join(lines)


@mcp.tool()
def search_library(ctx: Context, query: str, max_results: int = 10) -> str:
    """Search the Jellyfin library.

    Returns up to `max_results` matches across movies, shows, episodes,
    albums, tracks, and artists.
    """
    config = _config(ctx)
    if config is None:
        return _not_configured()
    if not query.strip():
        return "Search query cannot be empty."
    base_url, api_key, user_id = config
    try:
        payload = _get_json(
            base_url,
            api_key,
            f"/Users/{user_id}/Items",
            {
                "searchTerm": query.strip(),
                "Recursive": "true",
                "Limit": max(1, min(max_results, 50)),
                "IncludeItemTypes": "Movie,Series,Episode,MusicAlbum,Audio,MusicArtist,Book",
                "Fields": "Overview,ProductionYear,OfficialRating,SeriesName,SeasonName,IndexNumber,Album,AlbumArtist,Artists",
            },
        )
    except httpx.HTTPStatusError as e:
        return _format_http_error(e)
    except Exception as e:
        return f"Error searching Jellyfin library: {e}"

    items = (payload or {}).get("Items") if isinstance(payload, dict) else None
    if not items:
        return f"No Jellyfin results matched '{query}'."

    cropped = items[: max(1, min(max_results, 50))]
    return f"Jellyfin search results for '{query}' ({len(cropped)}):\n\n" + "\n\n".join(
        _format_item(item) for item in cropped
    )


@mcp.tool()
def recently_added(ctx: Context, max_results: int = 10) -> str:
    """List recently added Jellyfin library items."""
    config = _config(ctx)
    if config is None:
        return _not_configured()
    base_url, api_key, user_id = config
    try:
        items = _get_json(
            base_url,
            api_key,
            f"/Users/{user_id}/Items/Latest",
            {
                "Limit": max(1, min(max_results, 50)),
                "Fields": "Overview,ProductionYear,OfficialRating,SeriesName,SeasonName,IndexNumber,Album,AlbumArtist,Artists",
            },
        )
    except httpx.HTTPStatusError as e:
        return _format_http_error(e)
    except Exception as e:
        return f"Error fetching recently added Jellyfin media: {e}"

    if not isinstance(items, list) or not items:
        return "No recently added Jellyfin media found."

    cropped = items[: max(1, min(max_results, 50))]
    return f"Recently added on Jellyfin ({len(cropped)}):\n\n" + "\n\n".join(
        _format_item(item) for item in cropped
    )


@mcp.tool()
def recommend_media(ctx: Context, mood_or_query: str = "", max_results: int = 5) -> str:
    """Recommend Jellyfin media.

    With `mood_or_query`, performs a library search. Without it, falls back to
    Jellyfin's per-user suggestions, then recently-added if the suggestions
    endpoint is unavailable.
    """
    config = _config(ctx)
    if config is None:
        return _not_configured()
    base_url, api_key, user_id = config

    query = mood_or_query.strip()
    limit = max(1, min(max_results, 20))

    if query:
        try:
            payload = _get_json(
                base_url,
                api_key,
                f"/Users/{user_id}/Items",
                {
                    "searchTerm": query,
                    "Recursive": "true",
                    "Limit": limit,
                    "IncludeItemTypes": "Movie,Series,MusicAlbum,Audio,MusicArtist",
                    "Fields": "Overview,ProductionYear,OfficialRating,SeriesName,SeasonName,IndexNumber,Album,AlbumArtist,Artists",
                },
            )
            items = (payload or {}).get("Items") if isinstance(payload, dict) else None
        except httpx.HTTPStatusError as e:
            return _format_http_error(e)
        except Exception as e:
            return f"Error fetching Jellyfin recommendations: {e}"

        if not items:
            return f"I could not find a Jellyfin recommendation for '{query}'."
        cropped = items[:limit]
        return f"Jellyfin recommendations for '{query}':\n\n" + "\n\n".join(
            _format_item(item) for item in cropped
        )

    # No query: try Suggestions, fall back to Latest.
    try:
        payload = _get_json(
            base_url,
            api_key,
            f"/Users/{user_id}/Suggestions",
            {
                "Limit": limit,
                "Fields": "Overview,ProductionYear,OfficialRating,SeriesName,SeasonName,IndexNumber,Album,AlbumArtist,Artists",
            },
        )
        items = (payload or {}).get("Items") if isinstance(payload, dict) else None
    except Exception:
        items = None

    if not items:
        try:
            items = _get_json(
                base_url,
                api_key,
                f"/Users/{user_id}/Items/Latest",
                {
                    "Limit": limit,
                    "Fields": "Overview,ProductionYear,OfficialRating,SeriesName,SeasonName,IndexNumber,Album,AlbumArtist,Artists",
                },
            )
        except httpx.HTTPStatusError as e:
            return _format_http_error(e)
        except Exception as e:
            return f"Error fetching Jellyfin recommendations: {e}"

    if not items:
        return "I could not find a Jellyfin recommendation right now."

    cropped = items[:limit]
    return "Jellyfin recommendations:\n\n" + "\n\n".join(
        _format_item(item) for item in cropped
    )


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
