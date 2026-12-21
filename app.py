#!/usr/bin/env python3
"""Convert the sports live-TV JSON feed into an XMLTV guide for Jellyfin.

v3.1: programmes now carry an <icon> so Jellyfin shows artwork on program cards.
v3: matches feed games to ESPN's scoreboard by the two team nicknames, in
either order, so feed entries with home/away swapped still get real times.
"""

import json
import os
import re
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

# --- CONFIGURATION ---------------------------------------------------------
JSON_URL = os.environ.get("JSON_URL", "https://example.com")
OUTPUT_XML_PATH = "/var/www/localhost/htdocs/xmltv.xml"

TZ = ZoneInfo("America/Chicago")      # Central US (handles CST/CDT automatically)
XMLTV_FMT = "%Y%m%d%H%M%S %z"

GAME_BLOCK_HOURS = 6                  # fallback length when no ESPN match is found
LONG_BLOCK_DAYS = 2                   # blocks for 24/7 channels and replays

# Which JSON field becomes the XMLTV channel id (must match tvg-id in your M3U).
CHANNEL_ID_FIELD = "channel_name"     # alternative: "epg_key"

# ESPN scoreboard lookup. Keys must match the feed's "game_type" values.
# The script adds "/scoreboard?dates=..." itself, so leave it off these paths.
ESPN_BASE = "https://site.api.espn.com/apis/site/v2/sports"
ESPN_LEAGUES = {
    "NFL": "football/nfl",
    "NBA": "basketball/nba",
    "NHL": "hockey/nhl",
    "MLB": "baseball/mlb",
}
# How long each game is shown in the guide once it starts (hours).
GAME_HOURS = {"NFL": 3.5, "NBA": 3, "NHL": 3, "MLB": 3.5}

# True: programme title/description use ESPN's "away @ home" order.
# False: keep the feed's wording. Channel ids and names are never changed.
USE_ESPN_TEAM_ORDER = True
# ---------------------------------------------------------------------------


def fmt(dt):
    return dt.astimezone(TZ).strftime(XMLTV_FMT)


def clean(name):
    return str(name).replace("-", " ").strip()


def nickname(team):
    """'Green Bay Packers' -> 'packers'. Last word only, letters only.

    Matching on the nickname survives typos in the city part of the feed
    (for example 'Atlanta0-Falcons' or 'Orleans-Saints'). 'Sox' teams keep
    two words so the White Sox and Red Sox stay distinct.
    """
    words = re.sub(r"[^a-z ]", "", team.lower()).split()
    if not words:
        return ""
    if words[-1] == "sox" and len(words) > 1:
        return words[-2] + words[-1]
    return words[-1]


def matchup_key(league, team_a, team_b):
    """Same key whichever team is listed first."""
    return (league, frozenset((nickname(team_a), nickname(team_b))))


class Guide:
    """Collects channels and programmes, skipping duplicate channel ids."""

    def __init__(self):
        self.channels = []
        self.programmes = []
        self._seen = set()

    def add(self, ch_id, name, logo, start, stop, title, desc, category, prog_logo=None):
        if not ch_id or ch_id == "None" or ch_id in self._seen:
            return
        self._seen.add(ch_id)

        ch = ET.Element("channel", {"id": ch_id})
        ET.SubElement(ch, "display-name").text = name
        if logo:
            ET.SubElement(ch, "icon", {"src": logo})
        self.channels.append(ch)

        prog = ET.Element(
            "programme",
            {"channel": ch_id, "start": fmt(start), "stop": fmt(stop)},
        )
        ET.SubElement(prog, "title", {"lang": "en"}).text = title
        ET.SubElement(prog, "desc", {"lang": "en"}).text = desc
        ET.SubElement(prog, "category", {"lang": "en"}).text = category
        # Jellyfin's program cards use the programme's own icon, not the channel's.
        icon = prog_logo or logo
        if icon:
            ET.SubElement(prog, "icon", {"src": icon})
        self.programmes.append(prog)


def fetch_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def parse_event(event):
    """Pull the fields we need out of one ESPN scoreboard event, or None."""
    try:
        comp = event["competitions"][0]
        teams = comp["competitors"]
        home = next(t for t in teams if t["homeAway"] == "home")
        away = next(t for t in teams if t["homeAway"] == "away")
        info = {
            "id": event["id"],
            "start": datetime.fromisoformat(event["date"].replace("Z", "+00:00")),
            "home": home["team"]["displayName"],
            "away": away["team"]["displayName"],
        }
    except (KeyError, IndexError, StopIteration, ValueError, TypeError):
        return None

    venue = comp.get("venue", {})
    address = venue.get("address", {})
    place = ", ".join(
        part for part in (venue.get("fullName"), address.get("city"), address.get("state")) if part
    )
    info["venue"] = place
    info["tv"] = comp.get("broadcast", "")
    return info


def fetch_schedule(leagues):
    """Return {(league, frozenset of two nicknames): [event info, ...]}."""
    schedule = {}
    seen_ids = set()
    today = datetime.now(TZ).date()

    for league in sorted(leagues):
        path = ESPN_LEAGUES.get(league)
        if not path:
            print(f"No ESPN schedule source configured for league: {league}")
            continue

        # Yesterday, today and tomorrow, so late games and early-starting
        # tomorrow games are both covered.
        for offset in (-1, 0, 1):
            day = (today + timedelta(days=offset)).strftime("%Y%m%d")
            url = f"{ESPN_BASE}/{path}/scoreboard?dates={day}"
            try:
                data = fetch_json(url)
            except Exception as e:
                print(f"Schedule lookup failed for {league} {day}: {e}")
                continue

            for event in data.get("events", []):
                info = parse_event(event)
                if not info or (league, info["id"]) in seen_ids:
                    continue
                seen_ids.add((league, info["id"]))
                key = matchup_key(league, info["away"], info["home"])
                schedule.setdefault(key, []).append(info)

    return schedule


def build_guide(data, schedule):
    guide = Guide()
    now = datetime.now(TZ)
    hour_start = now.replace(minute=0, second=0, microsecond=0)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)

    games = data.get("games", [])
    matched = swapped = 0

    # 1. Live games -> "Sports" programmes (these show up under Jellyfin's Programs)
    for game in games:
        ch_id = str(game.get("fixture_name") or game.get("fixture_id"))
        name = clean(game.get("fixture_name", ch_id))
        league = game.get("game_type", "Sports")

        # "Green Bay Packers @ Miami Dolphins" -> two team names, order unknown
        first, _, second = name.partition(" @ ")
        candidates = schedule.get(matchup_key(league, first, second))

        if candidates:
            # A series can have the same teams on several days: take the
            # game closest to right now.
            ev = min(candidates, key=lambda e: abs(e["start"] - now))
            matched += 1
            if nickname(first) != nickname(ev["away"]):
                swapped += 1

            start = ev["start"]
            stop = start + timedelta(hours=GAME_HOURS.get(league, 3))
            title = f"{ev['away']} @ {ev['home']}" if USE_ESPN_TEAM_ORDER else name

            parts = [f"Live {league} game: {ev['away']} at {ev['home']}."]
            if ev["venue"]:
                parts.append(f"Venue: {ev['venue']}.")
            if ev["tv"]:
                parts.append(f"TV: {ev['tv']}.")
            desc = " ".join(parts)
        else:
            print(f"No schedule match for: {league} {name} (using fallback times)")
            start = hour_start
            stop = hour_start + timedelta(hours=GAME_BLOCK_HOURS)
            title = name
            desc = f"Live {league} game: {name}."

        guide.add(
            ch_id, name, game.get("logo", ""),
            start, stop, title, desc, "Sports",
        )

    print(
        f"Matched {matched} of {len(games)} games to the ESPN schedule "
        f"({swapped} had home/away swapped in the feed)."
    )

    # 2. 24/7 network channels -> generic long block, kept out of Programs
    for ch in data.get("channels", []):
        ch_id = str(ch.get(CHANNEL_ID_FIELD) or ch.get("channel_name"))
        name = str(ch.get("channel_name", ch_id))
        guide.add(
            ch_id, name, ch.get("logo", ""),
            midnight, midnight + timedelta(days=LONG_BLOCK_DAYS),
            name, "Continuous 24/7 network broadcast.", "General",
        )

    # 3. Replays -> long block, original game date goes in the description
    for rp in data.get("replays", []):
        ch_id = str(rp.get("fixture_name") or rp.get("fixture_id"))
        name = clean(rp.get("fixture_name", ch_id))
        played = rp.get("date", "")
        desc = f"Replay of {name}" + (f" (played {played})." if played else ".")
        guide.add(
            ch_id, name, rp.get("logo", ""),
            midnight, midnight + timedelta(days=LONG_BLOCK_DAYS),
            name, desc, "Recordings",
        )

    return guide


def write_xml(guide):
    tv = ET.Element("tv", {"generator-info-name": "json2xmltv-sports"})
    tv.extend(guide.channels)      # XMLTV expects all channels first
    tv.extend(guide.programmes)
    ET.indent(tv, space="  ")

    os.makedirs(os.path.dirname(OUTPUT_XML_PATH), exist_ok=True)
    tmp_path = OUTPUT_XML_PATH + ".tmp"
    ET.ElementTree(tv).write(tmp_path, encoding="utf-8", xml_declaration=True)
    os.replace(tmp_path, OUTPUT_XML_PATH)   # atomic, so Jellyfin never reads a half-written file


def main():
    print(f"[{datetime.now(TZ):%Y-%m-%d %H:%M:%S %Z}] Fetching {JSON_URL} ...")
    try:
        data = fetch_json(JSON_URL)
    except Exception as e:
        print(f"Error downloading JSON: {e}")
        return

    # Only ask ESPN about leagues that actually appear in the feed.
    leagues = {g.get("game_type") for g in data.get("games", []) if g.get("game_type")}
    schedule = fetch_schedule(leagues)
    print(f"Loaded {sum(len(v) for v in schedule.values())} scheduled games from ESPN.")

    guide = build_guide(data, schedule)
    write_xml(guide)
    print(
        f"Wrote {len(guide.channels)} channels and {len(guide.programmes)} "
        f"programmes to {OUTPUT_XML_PATH}"
    )


if __name__ == "__main__":
    main()
