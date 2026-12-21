#!/usr/bin/env python3
"""Convert the sports live-TV JSON feed into an XMLTV guide for Jellyfin.

v2: looks up real game start times from ESPN's public scoreboard and matches
them to the games in the feed by team nickname.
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

GAME_BLOCK_HOURS = 6                  # fallback length when no real start time is found
LONG_BLOCK_DAYS = 2                   # blocks for 24/7 channels and replays

# Which JSON field becomes the XMLTV channel id (must match tvg-id in your M3U).
CHANNEL_ID_FIELD = "channel_name"     # alternative: "epg_key"

# Schedule lookup. Keys must match the feed's "game_type" values.
ESPN_BASE = "https://site.api.espn.com/apis/site/v2/sports"
ESPN_LEAGUES = {
    "NFL": "football/nfl",
    "NBA": "basketball/nba",
    "NHL": "hockey/nhl",
    "MLB": "baseball/mlb",
}
# How long each game is shown in the guide once it starts (hours).
GAME_HOURS = {"NFL": 3.5, "NBA": 3, "NHL": 3, "MLB": 3.5}
# ---------------------------------------------------------------------------


def fmt(dt):
    return dt.astimezone(TZ).strftime(XMLTV_FMT)


def clean(name):
    return str(name).replace("-", " ").strip()


def nickname(team):
    """'Green Bay Packers' -> 'packers'. Last word only, letters only.

    Matching on the nickname survives typos in the city part of the feed
    (for example 'Atlanta0-Falcons' or 'Orleans-Saints').
    """
    last_word = team.strip().split(" ")[-1]
    return re.sub(r"[^a-z]", "", last_word.lower())


class Guide:
    """Collects channels and programmes, skipping duplicate channel ids."""

    def __init__(self):
        self.channels = []
        self.programmes = []
        self._seen = set()

    def add(self, ch_id, name, logo, start, stop, title, desc, category):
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
        self.programmes.append(prog)


def fetch_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_schedule():
    """Return {(league, away_nickname, home_nickname): start_datetime}."""
    schedule = {}
    today = datetime.now(TZ).date()

    for league, path in ESPN_LEAGUES.items():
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
                try:
                    teams = event["competitions"][0]["competitors"]
                    home = next(t for t in teams if t["homeAway"] == "home")
                    away = next(t for t in teams if t["homeAway"] == "away")
                    start = datetime.fromisoformat(event["date"].replace("Z", "+00:00"))
                    key = (
                        league,
                        nickname(away["team"]["displayName"]),
                        nickname(home["team"]["displayName"]),
                    )
                except (KeyError, IndexError, StopIteration, ValueError):
                    continue   # skip any event that isn't shaped the way we expect
                schedule[key] = start

    return schedule


def build_guide(data, schedule):
    guide = Guide()
    now = datetime.now(TZ)
    hour_start = now.replace(minute=0, second=0, microsecond=0)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)

    # 1. Live games -> "Sports" programmes (these show up under Jellyfin's Programs)
    for game in data.get("games", []):
        ch_id = str(game.get("fixture_name") or game.get("fixture_id"))
        name = clean(game.get("fixture_name", ch_id))
        league = game.get("game_type", "Sports")

        # "Green Bay Packers @ Miami Dolphins" -> away, home
        away, _, home = name.partition(" @ ")
        start = schedule.get((league, nickname(away), nickname(home)))

        if start:
            stop = start + timedelta(hours=GAME_HOURS.get(league, 3))
            desc = f"Live {league} game: {name}."
        else:
            print(f"No schedule match for: {league} {name} (using fallback times)")
            start = hour_start
            stop = hour_start + timedelta(hours=GAME_BLOCK_HOURS)
            desc = f"Live {league} game: {name}."

        guide.add(
            ch_id, name, game.get("logo", ""),
            start, stop, name, desc, "Sports",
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

    schedule = fetch_schedule()
    print(f"Loaded {len(schedule)} scheduled games from ESPN.")

    guide = build_guide(data, schedule)
    write_xml(guide)
    print(
        f"Wrote {len(guide.channels)} channels and {len(guide.programmes)} "
        f"programmes to {OUTPUT_XML_PATH}"
    )


if __name__ == "__main__":
    main()
