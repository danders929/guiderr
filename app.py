import os
import json
import urllib.request
import xml.etree.ElementTree as ET
from xml.dom import minidom
from datetime import datetime, timezone, timedelta

# --- CONFIGURATION ---
JSON_URL = os.environ.get("JSON_URL", "https://example.com")
OUTPUT_XML_PATH = "/var/www/localhost/htdocs/xmltv.xml"
OUTPUT_M3U_PATH = "/var/www/localhost/htdocs/playlist.m3u"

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
    m3u_lines = ["#EXTM3U"]

    # ----------------------------------------------------
    # 1. PROCESS DYNAMIC LIVE MATCHES ("games") -> Map to Programs
    # ----------------------------------------------------
    games = json_data.get("games", [])
    for game in games:
        ch_id = str(game.get("fixture_id"))
        ch_name = str(game.get("fixture_name")).replace("-", " ")
        game_type = str(game.get("game_type", "Sports"))
        logo_url = game.get("logo", "")
        
        # Resolve stream endpoint
        stream_url = game.get("secure_url") or game.get("stream_url", "")
        if stream_url.startswith("/") and game.get("cdn_url"):
            stream_url = game.get("cdn_url") + stream_url

        # Generate Base Channel Node
        ch_el = ET.SubElement(tv, "channel", {"id": ch_id})
        name_el = ET.SubElement(ch_el, "display-name")
        name_el.text = f"{game_type}: {ch_name}"
        if logo_url:
            ET.SubElement(ch_el, "icon", {"src": logo_url})

        # Calculate time windows (Default 4 hour standard block)
        ts_start = game.get("timestamp")
        start_xml = to_xmltv_time(ts_start)
        try:
            stop_epoch = int(ts_start) + 14400  
            stop_xml = datetime.fromtimestamp(stop_epoch, tz=timezone.utc).strftime("%Y%m%d%H%M%S +0000")
        except:
            stop_xml = (datetime.now(timezone.utc) + timedelta(hours=4)).strftime("%Y%m%d%H%M%S +0000")

        # Generate Programme Block (Linked explicitly as a Guide Program Event)
        prog_el = ET.SubElement(tv, "programme", {"channel": ch_id, "start": start_xml, "stop": stop_xml})
        
        title_el = ET.SubElement(prog_el, "title", {"lang": "en"})
        title_el.text = ch_name
        
        desc_el = ET.SubElement(prog_el, "desc", {"lang": "en"})
        desc_el.text = f"Live event matchup: {ch_name}. League: {game_type} Event Broadcast."
        
        # Crucial Categories to force Jellyfin to sort these into the "Programs/Sports" section
        cat_el1 = ET.SubElement(prog_el, "category", {"lang": "en"})
        cat_el1.text = "Sports"
        cat_el2 = ET.SubElement(prog_el, "category", {"lang": "en"})
        cat_el2.text = "Sports talk"

        # Generate dynamic live match M3U lines
        m3u_lines.append(f'#EXTINF:-1 tvg-id="{ch_id}" tvg-logo="{logo_url}" tvg-name="{game_type}: {ch_name}" group-title="Live Sports Events", {ch_name}')
        m3u_lines.append(stream_url)

    # ----------------------------------------------------
    # 2. PROCESS 24/7 LINEAR STREAMS ("channels")
    # ----------------------------------------------------
    channels = json_data.get("channels", [])
    for ch in channels:
        ch_id = str(ch.get("channel_id"))
        ch_name = str(ch.get("channel_name"))
        group = str(ch.get("channel_group", "Linear TV"))
        logo_url = ch.get("logo", "")
        
        stream_url = ch.get("secure_url") or ch.get("stream_url", "")
        if stream_url.startswith("/") and ch.get("cdn_url"):
            stream_url = ch.get("cdn_url") + stream_url

        ch_el = ET.SubElement(tv, "channel", {"id": ch_id})
        name_el = ET.SubElement(ch_el, "display-name")
        name_el.text = ch_name
        if logo_url:
            ET.SubElement(ch_el, "icon", {"src": logo_url})

        # Fallback filler schedules for linear content (24h loop chunk blocks)
        start_xml = datetime.now(timezone.utc).strftime("%Y%m%d000000 +0000")
        stop_xml = (datetime.now(timezone.utc) + timedelta(days=1)).strftime("%Y%m%d000000 +0000")

        prog_el = ET.SubElement(tv, "programme", {"channel": ch_id, "start": start_xml, "stop": stop_xml})
        title_el = ET.SubElement(prog_el, "title", {"lang": "en"})
        title_el.text = f"{ch_name} Programming"
        desc_el = ET.SubElement(prog_el, "desc", {"lang": "en"})
        desc_el.text = f"Continuous 24/7 network feed from {ch_name}."
        cat_el = ET.SubElement(prog_el, "category", {"lang": "en"})
        cat_el.text = "General Entertainment"

        m3u_lines.append(f'#EXTINF:-1 tvg-id="{ch_id}" tvg-logo="{logo_url}" tvg-name="{ch_name}" group-title="{group}", {ch_name}')
        m3u_lines.append(stream_url)

    # ----------------------------------------------------
    # 3. EXPORT RESETS AND SAVE DATA
    # ----------------------------------------------------
    os.makedirs(os.path.dirname(OUTPUT_XML_PATH), exist_ok=True)

    # Save XML TV Guide
    rough_xml = ET.tostring(tv, encoding="utf-8")
    pretty_xml = minidom.parseString(rough_xml).toprettyxml(indent="  ")
    with open(OUTPUT_XML_PATH, "w", encoding="utf-8") as f:
        f.write(pretty_xml)

    # Save M3U Playlist
    with open(OUTPUT_M3U_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(m3u_lines))

    print(f"[{datetime.now()}] Successfully updated XMLTV ({len(games) + len(channels)} items) and M3U files.")

if __name__ == "__main__":
    download_and_convert()
