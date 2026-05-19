#!/usr/bin/env python3
"""
Export artists from Deezer and track them on Songkick.

Usage:
    1. Get your Deezer ARL cookie:
       - Log into deezer.com in your browser
       - DevTools (F12) → Application → Cookies → www.deezer.com → "arl"
       - Copy the value (192 chars)
    2. Run: uv run python deezer_to_songkick.py

Prerequisites (handled by uv via pyproject.toml):
    requests, beautifulsoup4
"""

import json
import os
import re
import sys
import time
import urllib.parse

import requests
from bs4 import BeautifulSoup

# --- Config ---
STATE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".state.json")
SONGKICK_BASE = "https://www.songkick.com"
RATE_LIMIT_SEC = 1.5
DEBUG = "--debug" in sys.argv


# =============================================================================
# Deezer artist export (via ARL cookie)
# =============================================================================

def _deezer_session(arl):
    """Authenticate with Deezer and return (session, user_id, api_token)."""
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    })
    session.cookies.set("arl", arl, domain=".deezer.com")

    r = session.post(
        "https://www.deezer.com/ajax/gw-light.php",
        params={"method": "deezer.getUserData", "input": "3", "api_version": "1.0", "api_token": ""},
    )
    user_data = r.json().get("results", {})
    user_id = user_data.get("USER", {}).get("USER_ID")
    api_token = user_data.get("checkForm")

    if not user_id or user_id == 0:
        print("ERROR: Could not authenticate with Deezer. ARL may be expired.")
        print("       Grab a fresh one from your browser (F12 → Storage → Cookies → arl).")
        sys.exit(1)

    if DEBUG:
        print(f"  [debug] user_id={user_id}, api_token={api_token[:20]}...")
        print(f"  [debug] session cookies: {[c.name for c in session.cookies]}")
    return session, user_id, api_token


def get_deezer_artists(user_id):
    """Fetch all followed artists from Deezer via public API."""
    artists = []
    url = f"https://api.deezer.com/user/{user_id}/artists?limit=100"

    while url:
        r = requests.get(url).json()
        if "error" in r:
            if DEBUG:
                print(f"  [debug] getFavoriteArtists error: {r['error']}")
            break
        artists.extend(a.get("name", "") for a in r.get("data", []))
        url = r.get("next")

    return artists


def get_deezer_track_artists(user_id):
    """Extract unique artist names from user's favorite/liked tracks via public API."""
    artists = set()
    url = f"https://api.deezer.com/user/{user_id}/tracks?limit=100"

    while url:
        r = requests.get(url).json()
        if "error" in r:
            if DEBUG:
                print(f"  [debug] getFavoriteTracks error: {r['error']}")
            break
        for track in r.get("data", []):
            name = track.get("artist", {}).get("name")
            if name:
                artists.add(name)
        url = r.get("next")

    return list(artists)


# =============================================================================
# Songkick login + tracking
# =============================================================================

def levenshtein(a, b):
    """Levenshtein distance between two strings."""
    n, m = len(a), len(b)
    if n > m:
        a, b = b, a
        n, m = m, n
    current = list(range(n + 1))
    for i in range(1, m + 1):
        previous, current = current, [i] + [0] * n
        for j in range(1, n + 1):
            add, delete = previous[j] + 1, current[j - 1] + 1
            change = previous[j - 1] + (0 if a[j - 1] == b[i - 1] else 1)
            current[j] = min(add, delete, change)
    return current[n]


def songkick_session(skweb_cookie, auth_cookie):
    """Create an authenticated Songkick session."""
    s = requests.Session()
    s.headers.update({"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:150.0) Gecko/20100101 Firefox/150.0"})
    s.cookies.set("_skweb_session", urllib.parse.unquote(skweb_cookie), domain="www.songkick.com")
    s.cookies.set("auth_http_s", auth_cookie, domain=".songkick.com")

    # Get authenticity_token from a server-rendered page
    r = s.get(f"{SONGKICK_BASE}/settings/account-settings")
    soup = BeautifulSoup(r.content, "html.parser")
    token_input = soup.find("input", attrs={"name": "authenticity_token"})

    if not token_input:
        print("ERROR: Could not get authenticity token. Cookies may be expired.")
        return None

    s._csrf_token = token_input["value"]

    if DEBUG:
        print(f"  [debug] songkick csrf: {s._csrf_token[:30]}...")

    print("Songkick session OK.")
    return s


def search_and_track(session, artist_name, dry_run=False):
    """Search for an artist on Songkick and track the best match."""
    query_url = f"{SONGKICK_BASE}/search?type=artists&query={urllib.parse.quote(artist_name)}"
    r = session.get(query_url)
    soup = BeautifulSoup(r.content, "html.parser")

    # Parse artist results: find links matching /artists/{id}-{slug}
    artist_pattern = re.compile(r"^/artists/(\d+)-(.+)$")
    candidates = []

    for link in soup.find_all("a", href=artist_pattern):
        match = artist_pattern.match(link.get("href", ""))
        if match and link.get_text(strip=True):
            artist_id = match.group(1)
            name = link.get_text(strip=True)
            # Avoid duplicates
            if not any(c[0] == artist_id for c in candidates):
                candidates.append((artist_id, name))

    if not candidates:
        return "no_results", None

    # Find best match by Levenshtein distance
    clean = lambda s: s.lower().replace("the ", "")
    distances = [(levenshtein(clean(c[1]), clean(artist_name)), idx) for idx, c in enumerate(candidates)]
    min_dist, best_idx = min(distances)

    best_id, best_name = candidates[best_idx]

    if min_dist >= 10:
        return "too_different", best_name

    if dry_run:
        return "dry_run", best_name

    # Track the artist via POST
    headers = {
        "X-Requested-With": "XMLHttpRequest",
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        "Accept": "*/*",
        "Origin": SONGKICK_BASE,
    }
    payload = {
        "utf8": "✓",
        "authenticity_token": session._csrf_token,
        "relationship_type": "concerts",
        "tracking_context": "default",
        "subject_id": best_id,
        "subject_type": "Artist",
        "success_url": f"/artists/{best_id}",
    }

    resp = session.post(f"{SONGKICK_BASE}/trackings", data=payload, headers=headers)

    if DEBUG:
        print(f"  [debug] track POST: status={resp.status_code} body={resp.text[:200]}")

    if resp.status_code == 200:
        return "tracked", best_name
    else:
        return "track_failed", best_name


# =============================================================================
# Main
# =============================================================================

def load_state():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE) as f:
            return json.load(f)
    return {}


def save_state(state):
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2)


def main():
    dry_run = "--dry-run" in sys.argv
    print("=== Deezer → Songkick artist sync ===")
    if dry_run:
        print("(DRY RUN — search only, no tracking, limited to 10 artists)")
    print()

    state = load_state()

    # --- Deezer ---
    arl = state.get("deezer_arl")
    if not arl:
        print("-- Deezer setup --")
        print("How to get your ARL cookie:")
        print("  1. Log into deezer.com in your browser")
        print("  2. Open DevTools (F12)")
        print("     - Firefox: Storage → Cookies → https://www.deezer.com")
        print("     - Chrome:  Application → Cookies → https://www.deezer.com")
        print("  3. Find 'arl' (192 characters long)")
        print("  4. Copy the value")
        print()
        arl = input("Paste ARL cookie: ").strip()
        state["deezer_arl"] = arl
        save_state(state)
        print()

    print("Fetching Deezer artists...")
    _, user_id, _ = _deezer_session(arl)
    print(f"Logged in as Deezer user {user_id}")

    artists = get_deezer_artists(user_id)
    print(f"Found {len(artists)} followed artists on Deezer.")

    # Also get artists from favorite tracks
    print("Fetching artists from favorite tracks...")
    track_artists = get_deezer_track_artists(user_id)
    combined = sorted(set(artists + track_artists))
    new_from_tracks = len(combined) - len(set(artists))
    print(f"Found {new_from_tracks} additional artists from liked tracks.")
    print(f"Total unique artists: {len(combined)}\n")
    artists = combined

    if not artists:
        print("No artists to sync.")
        return

    # --- Songkick ---
    skweb = state.get("songkick_skweb")
    auth = state.get("songkick_auth")

    if not skweb or not auth:
        print("-- Songkick setup --")
        print("How to get your cookies:")
        print("  1. Log into songkick.com in your browser")
        print("  2. Open DevTools (F12)")
        print("     - Firefox: Storage → Cookies → https://www.songkick.com")
        print("     - Chrome:  Application → Cookies → https://www.songkick.com")
        print("  3. Copy '_skweb_session' (www.songkick.com)")
        print("  4. Copy 'auth_http_s' (.songkick.com)")
        print()
        skweb = input("Paste _skweb_session: ").strip()
        auth = input("Paste auth_http_s: ").strip()

    session = songkick_session(skweb, auth)
    if not session:
        # Clear cached values and re-prompt
        state.pop("songkick_skweb", None)
        state.pop("songkick_auth", None)
        save_state(state)
        print("\nPlease grab fresh cookies and try again.")
        sys.exit(1)

    state["songkick_skweb"] = skweb
    state["songkick_auth"] = auth
    save_state(state)

    # --- Sync ---
    already_done = set() if "--resync" in sys.argv else set(state.get("synced_artists", []))
    to_sync = [a for a in artists if a not in already_done]

    if dry_run:
        to_sync = to_sync[:10]

    if already_done and not dry_run:
        print(f"Resuming: {len(already_done)} already synced, {len(to_sync)} remaining.\n")
    else:
        print(f"Syncing {len(to_sync)} artists to Songkick...\n")

    print(f"{'Artist':<40} {'Status':<20} {'Matched as'}")
    print("-" * 90)

    stats = {"tracked": 0, "no_results": 0, "too_different": 0, "dry_run": 0, "track_failed": 0}

    for artist in to_sync:
        status, matched = search_and_track(session, artist, dry_run=dry_run)

        # Retry logic for track failures (likely expired cookies)
        if status == "track_failed":
            retries = 0
            while status == "track_failed" and retries < 3:
                retries += 1
                if retries == 1:
                    print(f"  Track failed for {artist}, retrying...")
                time.sleep(RATE_LIMIT_SEC)
                status, matched = search_and_track(session, artist, dry_run=dry_run)

            if status == "track_failed":
                print("\n  Tracking keeps failing — cookies likely expired.")
                print("  Please grab fresh cookies from your browser.\n")
                skweb = input("  Paste _skweb_session: ").strip()
                auth = input("  Paste auth_http_s: ").strip()
                session = songkick_session(skweb, auth)
                if not session:
                    print("  Still failing. Exiting.")
                    state["songkick_skweb"] = None
                    state["songkick_auth"] = None
                    save_state(state)
                    sys.exit(1)
                state["songkick_skweb"] = skweb
                state["songkick_auth"] = auth
                save_state(state)
                # Retry once more with new session
                status, matched = search_and_track(session, artist, dry_run=dry_run)
                if status == "track_failed":
                    print("  Still failing after cookie refresh. Exiting.")
                    sys.exit(1)

        stats[status] += 1

        icon = {"tracked": "✓", "no_results": "✗", "too_different": "?", "dry_run": "·", "track_failed": "!"}[status]
        print(f"{icon} {artist:<38} {status:<20} {matched or ''}")

        if not dry_run:
            already_done.add(artist)
            state["synced_artists"] = list(already_done)
            save_state(state)

        time.sleep(RATE_LIMIT_SEC)

    # --- Summary ---
    matched = stats["tracked"] + stats["dry_run"]
    print("\n" + "=" * 50)
    print(f"Matched:          {matched}")
    print(f"No results:       {stats['no_results']}")
    print(f"Too different:    {stats['too_different']}")
    print(f"Track failed:     {stats['track_failed']}")
    print(f"Total:            {len(to_sync)}")


if __name__ == "__main__":
    main()
