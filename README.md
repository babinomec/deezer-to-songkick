# Deezer → Songkick artist sync

## What it does

Takes your followed artists and liked tracks from Deezer, finds them on Songkick, and tracks them so you get concert notifications.

**Requires your Deezer profile to be public** — the script reads your artists/tracks via Deezer's public API.

## Disclaimer

- This was fully vibe-coded (I have no idea what I'm doing)
- It is provided as-is with no guarantees
- It relies on undocumented APIs and web scraping
- It may break at any time if Deezer or Songkick change anything on their end

## Setup

```bash
git clone https://github.com/babinomec/deezer-to-songkick.git
cd deezer-to-songkick
uv run python deezer_to_songkick.py
```

Requires [uv](https://docs.astral.sh/uv/). It handles the virtualenv and dependencies automatically.

## First run

The script will prompt for cookies (cached in `.state.json` for subsequent runs):

### 1. Deezer ARL cookie

1. Log into [deezer.com](https://www.deezer.com)
2. Open DevTools (F12)
   - **Firefox:** Storage → Cookies → `https://www.deezer.com`
   - **Chrome:** Application → Cookies → `https://www.deezer.com`
3. Find `arl` (192 characters long)
4. Copy the value

Lasts ~3 months before expiring.

### 2. Songkick cookies (two needed)

1. Log into [songkick.com](https://www.songkick.com)
2. Open DevTools (F12)
   - **Firefox:** Storage → Cookies
   - **Chrome:** Application → Cookies
3. Copy `_skweb_session` from `www.songkick.com`
4. Copy `auth_http_s` from `.songkick.com`

These expire relatively quickly. If tracking fails mid-run, the script will ask for fresh ones.

## Usage

```bash
uv run python deezer_to_songkick.py              # full sync
uv run python deezer_to_songkick.py --dry-run    # test 10 artists, search only, no tracking
uv run python deezer_to_songkick.py --resync     # ignore previous progress, redo all
uv run python deezer_to_songkick.py --debug      # verbose output
```

Flags can be combined: `--dry-run --debug`

## Re-running

Cookies and sync progress are cached in `.state.json`. If interrupted (Ctrl+C, crash), re-running resumes where it left off. Use `--resync` to start over, or delete the file.

## Notes

- Rate-limited to ~1 request every 1.5s to avoid hammering Songkick
- Artists with Levenshtein distance ≥ 10 from the best Songkick match are skipped
- If tracking fails 3 times in a row, the script prompts for fresh Songkick cookies

## Fragility & dependencies

This script relies on undocumented/unofficial interfaces that could break without notice:

| Component | Risk | What would break it |
|---|---|---|
| Deezer ARL cookie | Low | Deezer changes their session mechanism |
| Deezer internal API (`gw-light.php`) | Low | Only used to get your user ID |
| Deezer public API | Low | Deezer restricts public profile access |
| Songkick search HTML parsing | Medium | Songkick redesigns their search results page |
| Songkick tracking POST (`/trackings`) | Medium | Endpoint, payload format, or auth mechanism changes |
| Songkick cookies (`_skweb_session` + `auth_http_s`) | Medium | Cookie names change or auth flow changes |

Neither Deezer nor Songkick officially support these integrations.
