import os
import json
import urllib.request
import xml.etree.ElementTree as ET
from xml.dom import minidom
from datetime import datetime, timezone, timedelta

# --- CONFIGURATION ---
JSON_URL = os.environ.get("JSON_URL", "https://example.com")
OUTPUT_XML_PATH = "/var/www/localhost/htdocs/xmltv.xml"

def to_xmltv_time(ts_str):
    try:
        dt = datetime.fromtimestamp(int(ts_str), tz=timezone.utc)
        return dt.strftime("%Y%m%d%H%M%S +0000")
    except Exception:
        return datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S +0000")

def download_and_convert():
    print(f"[{datetime.now()}] Fetching live TV JSON from {JSON_URL}...")
    try:
        req = urllib.request.Request(JSON_URL, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req) as response:
            json_data = json.loads(response.read().decode())
    except Exception as e:
        print(f"Error downloading JSON stream data: {e}")
        return

    tv = ET.Element("tv", {"generator-info-name": "json2xmltv-sports"})

    # ----------------------------------------------------
    # 1. PROCESS DYNAMIC LIVE MATCHES ("games") -> Map to Programs Row
    # ----------------------------------------------------
    games = json_data.get("games", [])
    for game in games:
        # Match provider M3U tvg-id format (Dashes or numeric match layout)
        ch_id = str(game.get("fixture_name", game.get("fixture_id")))
        ch_name = str(game.get("fixture_name")).replace("-", " ")
        game_type = str(game.get("game_type", "Sports"))
        logo_url = game.get("logo", "")

        ch_el = ET.SubElement(tv, "channel", {"id": ch_id})
        name_el = ET.SubElement(ch_el, "display-name")
        name_el.text = ch_name
        if logo_url:
            ET.SubElement(ch_el, "icon", {"src": logo_url})

        # Dynamic timed guide grid block (Standard 4 hours)
        ts_start = game.get("timestamp")
        start_xml = to_xmltv_time(ts_start)
        try:
            stop_epoch = int(ts_start) + 14400  
            stop_xml = datetime.fromtimestamp(stop_epoch, tz=timezone.utc).strftime("%Y%m%d%H%M%S +0000")
        except:
            stop_xml = (datetime.now(timezone.utc) + timedelta(hours=4)).strftime("%Y%m%d%H%M%S +0000")

        prog_el = ET.SubElement(tv, "programme", {"channel": ch_id, "start": start_xml, "stop": stop_xml})
        title_el = ET.SubElement(prog_el, "title", {"lang": "en"})
        title_el.text = ch_name
        
        desc_el = ET.SubElement(prog_el, "desc", {"lang": "en"})
        desc_el.text = f"Live event matchup: {ch_name}. League: {game_type} Event Broadcast."
        
        # This explicit 'Sports' category targets Jellyfin's structural "Programs" collection
        cat_el = ET.SubElement(prog_el, "category", {"lang": "en"})
        cat_el.text = "Sports"

    # ----------------------------------------------------
    # 2. PROCESS 24/7 NETWORK FEEDS ("channels") -> Keep Out of Programs
    # ----------------------------------------------------
    channels = json_data.get("channels", [])
    for ch in channels:
        ch_id = str(ch.get("channel_name", ch.get("channel_id")))
        ch_name = str(ch.get("channel_name"))
        logo_url = ch.get("logo", "")

        ch_el = ET.SubElement(tv, "channel", {"id": ch_id})
        name_el = ET.SubElement(ch_el, "display-name")
        name_el.text = ch_name
        if logo_url:
            ET.SubElement(ch_el, "icon", {"src": logo_url})

        # Long duration generic block so Jellyfin leaves it on the normal Channel rows
        start_xml = datetime.now(timezone.utc).strftime("%Y%m%d000000 +0000")
        stop_xml = (datetime.now(timezone.utc) + timedelta(days=2)).strftime("%Y%m%d000000 +0000")

        prog_el = ET.SubElement(tv, "programme", {"channel": ch_id, "start": start_xml, "stop": stop_xml})
        title_el = ET.SubElement(prog_el, "title", {"lang": "en"})
        title_el.text = "Live Network Feed"
        
        desc_el = ET.SubElement(prog_el, "desc", {"lang": "en"})
        desc_el.text = f"Continuous 24/7 network broadcasting stream."
        
        # Safe structural categorization
        cat_el = ET.SubElement(prog_el, "category", {"lang": "en"})
        cat_el.text = "General"

    # ----------------------------------------------------
    # 3. PROCESS REPLAY VIDEOS ("replays") -> Keep Out of Programs
    # ----------------------------------------------------
    replays = json_data.get("replays", [])
    for replay in replays:
        ch_id = str(replay.get("title", replay.get("replay_id")))
        ch_name = str(replay.get("title")).replace("-", " ")
        logo_url = replay.get("logo", "")

        ch_el = ET.SubElement(tv, "channel", {"id": ch_id})
        name_el = ET.SubElement(ch_el, "display-name")
        name_el.text = ch_name
        if logo_url:
            ET.SubElement(ch_el, "icon", {"src": logo_url})

        start_xml = datetime.now(timezone.utc).strftime("%Y%m%d000000 +0000")
        stop_xml = (datetime.now(timezone.utc) + timedelta(days=2)).strftime("%Y%m%d000000 +0000")

        prog_el = ET.SubElement(tv, "programme", {"channel": ch_id, "start": start_xml, "stop": stop_xml})
        title_el = ET.SubElement(prog_el, "title", {"lang": "en"})
        title_el.text = "Event Replay"

        desc_el = ET.SubElement(prog_el, "desc", {"lang": "en"})
        desc_el.text = f"Archived replay video stream."

        cat_el = ET.SubElement(prog_el, "category", {"lang": "en"})
        cat_el.text = "Recording Feed"

    # ----------------------------------------------------
    # 4. SAVE XML DATA
    # ----------------------------------------------------
    os.makedirs(os.path.dirname(OUTPUT_XML_PATH), exist_ok=True)
    rough_xml = ET.tostring(tv, encoding="utf-8")
    pretty_xml = minidom.parseString(rough_xml).toprettyxml(indent="  ")
    with open(OUTPUT_XML_PATH, "w", encoding="utf-8") as f:
        f.write(pretty_xml)

    print(f"[{datetime.now()}] Successfully updated XMLTV file.")

if __name__ == "__main__":
    download_and_convert()
