import os
import re
import shutil
import socket
import subprocess
import threading
import traceback
import urllib.error
import urllib.request
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urljoin, urlparse

# ============================================================
# GER TV - update.py
# ============================================================

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

OUTPUT = os.path.join(SCRIPT_DIR, "deutsch.m3u")
BACKUP_OUTPUT = os.path.join(SCRIPT_DIR, "deutsch.m3u.bak")
TEMP_OUTPUT = os.path.join(SCRIPT_DIR, "deutsch.m3u.tmp")

OUTPUT_IOS = os.path.join(SCRIPT_DIR, "deutsch_iphone.m3u")
BACKUP_OUTPUT_IOS = os.path.join(SCRIPT_DIR, "deutsch_iphone.m3u.bak")
TEMP_OUTPUT_IOS = os.path.join(SCRIPT_DIR, "deutsch_iphone.m3u.tmp")


# ============================================================
# QUELLEN
# ============================================================

SOURCES = [
    (
        "Deutschland",
        "https://iptv-org.github.io/iptv/countries/de.m3u",
    ),
    (
        "Bayern",
        "https://iptv-org.github.io/iptv/subdivisions/de-by.m3u",
    ),
    (
        "Berlin",
        "https://iptv-org.github.io/iptv/subdivisions/de-be.m3u",
    ),
    (
        "Brandenburg",
        "https://iptv-org.github.io/iptv/subdivisions/de-bb.m3u",
    ),
    (
        "Hamburg",
        "https://iptv-org.github.io/iptv/subdivisions/de-hh.m3u",
    ),
    (
        "Mecklenburg-Vorpommern",
        "https://iptv-org.github.io/iptv/subdivisions/de-mv.m3u",
    ),
    (
        "Niedersachsen",
        "https://iptv-org.github.io/iptv/subdivisions/de-ni.m3u",
    ),
    (
        "Schleswig-Holstein",
        "https://iptv-org.github.io/iptv/subdivisions/de-sh.m3u",
    ),
    (
        "German TV M3U",
        "https://raw.githubusercontent.com/josxha/german-tv-m3u/main/german-tv.m3u",
    ),
]

FALLBACK_SOURCES = [
    (
        "Kodinerds",
        "https://raw.githubusercontent.com/jnk22/kodinerds-iptv/master/iptv/clean/clean_tv.m3u",
    ),
    (
        "Kodinerds Master-Liste",
        "https://raw.githubusercontent.com/jnk22/kodinerds-iptv/master/iptv/kodi/kodi_tv_main.m3u",
    ),
    (
        "Free-TV/IPTV Deutschland",
        "https://raw.githubusercontent.com/Free-TV/IPTV/master/playlists/playlist_germany.m3u8",
    ),
    (
        "deutsche-iptv-playlist",
        "https://raw.githubusercontent.com/tgru-dev/deutsche-iptv-playlist/main/ip-tv.m3u",
    ),
]

FALLBACK_ENTRIES_CACHE = {}
FALLBACK_SOURCE_ERRORS = {}

SOURCE_PRIORITY = {
    "Deutschland": 1,
    "Bayern": 2,
    "Berlin": 3,
    "Brandenburg": 4,
    "Hamburg": 5,
    "Mecklenburg-Vorpommern": 6,
    "Niedersachsen": 7,
    "Schleswig-Holstein": 8,
    "German TV M3U": 9,
    "Kodinerds": 10,
    "Free-TV/IPTV Deutschland": 11,
    "deutsche-iptv-playlist": 12,
}


# ============================================================
# STREAM-PRIORITÄT
# ============================================================

def get_stream_priority(url):
    url_lower = url.lower()

    # 1. Höchste Priorität (0): Offizielle Mediathek-CDNs von ARD & ZDF
    official_cdns = ["akamaized.net", "ard-mcdn.de", "zdf.de", "daserste.de"]
    if any(cdn in url_lower for cdn in official_cdns):
        if any(tag in url_lower for tag in ["/int/", "_int.", "-int."]):
            return 4
        return 0

    # 2. Hohe Priorität (1): Kodinerds / verifizierte ÖRR-Streams
    if "kodinerds" in url_lower:
        return 1

    # 3. Mittlere Priorität (2): Andere freie Web-Streams / Pluto TV
    if not re.search(r"://\d+\.\d+\.\d+\.\d+", url_lower) and "antik.sk" not in url_lower:
        return 2

    # 4. Niedrigste Priorität (4): IP-Relays oder Testlinks
    return 4


def source_score(entry):
    return SOURCE_PRIORITY.get(entry.get("source", ""), 99)


# ============================================================
# FESTE PRIORITÄT
# ============================================================

FIXED_CHANNELS = [
    (
        "Das Erste",
        [{"ids": ["daserste.de"], "names": ["das erste"]}],
    ),
    (
        "ZDF",
        [{"ids": ["zdf.de"], "names": ["zdf"]}],
    ),
    (
        "ZDFinfo",
        [{"ids": ["zdfinfo.de"], "names": ["zdfinfo", "zdf info"]}],
    ),
    (
        "ZDFneo",
        [{"ids": ["zdfneo.de"], "names": ["zdfneo", "zdf neo"]}],
    ),
    (
        "ONE HD",
        [{"ids": ["one.de"], "names": ["one hd"]}],
    ),
    (
        "3sat",
        [{"ids": ["3sat.de"], "names": ["3sat"]}],
    ),
    (
        "kabel eins",
        [{"ids": ["kabeleins.de"], "names": ["kabel eins"]}],
    ),
    (
        "ProSieben",
        [{"ids": ["prosieben.de"], "names": ["prosieben"]}],
    ),
    (
        "RTL",
        [{"ids": ["rtl.de"], "names": ["rtl"]}],
    ),
    (
        "Sat.1",
        [{"ids": ["sat1.de"], "names": ["sat 1", "sat.1"]}],
    ),
    (
        "VOX",
        [{"ids": ["vox.de"], "names": ["vox"]}],
    ),
    (
        "RTL Zwei",
        [{"ids": ["rtlzwei.de"], "names": ["rtl zwei", "rtl2", "rtl ii"]}],
    ),
    (
        "Super RTL",
        [{"ids": ["superrtl.de"], "names": ["super rtl"]}],
    ),
    (
        "NITRO",
        [{"ids": ["nitro.de"], "names": ["nitro"]}],
    ),
    (
        "VOXup",
        [{"ids": ["voxup.de"], "names": ["voxup", "vox up"]}],
    ),
    (
        "ProSieben MAXX",
        [{"ids": ["prosiebenmaxx.de"], "names": ["prosieben maxx"]}],
    ),
    (
        "kabel eins Doku",
        [{"ids": ["kabeleinsdoku.de"], "names": ["kabel eins doku", "kabel1 doku"]}],
    ),
    (
        "TELE 5",
        [{"ids": ["tele5.de"], "names": ["tele 5", "tele5"]}],
    ),
    (
        "DMAX",
        [{"ids": ["dmax.de"], "names": ["dmax"]}],
    ),
    (
        "sixx",
        [{"ids": ["sixx.de"], "names": ["sixx"]}],
    ),
    (
        "Sat.1 Gold",
        [{"ids": ["sat1gold.de"], "names": ["sat 1 gold", "sat.1 gold"]}],
    ),
    (
        "ARD-alpha",
        [{"ids": ["ardalpha.de", "ard-alpha.de"], "names": ["ard alpha", "ard-alpha"]}],
    ),
    (
        "Phoenix",
        [{"ids": ["phoenix.de"], "names": ["phoenix"]}],
    ),
    (
        "ARTE",
        [{"ids": ["arte.de", "artedeutsch.de"], "names": ["arte"]}],
    ),
    (
        "Tagesschau24",
        [{"ids": ["tagesschau24.de"], "names": ["tagesschau24", "tagesschau 24"]}],
    ),
    (
        "MDR Fernsehen",
        [
            {
                "ids": [
                    "mdrfernsehen.de@sachsen",
                    "mdrfernsehen.de@sachsenanhalt",
                    "mdrfernsehen.de@thuringen",
                    "mdrfernsehen.de@thueringen",
                ],
                "names": [
                    "mdr sachsen",
                    "mdr sachsen anhalt",
                    "mdr thüringen",
                    "mdr thueringen",
                ],
            },
            {
                "ids": ["mdrfernsehen.de"],
                "names": ["mdr fernsehen"],
            },
        ],
    ),
    (
        "NDR Niedersachsen",
        [
            {
                "ids": ["ndrfernsehen.de@niedersachsen"],
                "names": ["ndr niedersachsen", "ndr niedersachsen hd"],
            },
            {
                "ids": ["ndrfernsehen.de@hamburg"],
                "names": ["ndr hamburg"],
            },
            {
                "ids": ["ndrfernsehen.de"],
                "names": ["ndr fernsehen", "ndr"],
            },
        ],
    ),
    (
        "Noa 4 Hamburg",
        [{"ids": ["noa4hamburg.de"], "names": ["noa4 hamburg", "noa4 hh"]}],
    ),
    (
        "Hamburg 1",
        [{"ids": ["hamburg1.de"], "names": ["hamburg 1", "hamburg1"]}],
    ),
    (
        "Radio Weser TV Bremen",
        [{"ids": ["radiowesertvbremen.de"], "names": ["radio weser tv bremen", "radio weser tv"]}],
    ),
    (
        "Radio Bremen Fernsehen",
        [{"ids": ["radiobremenfernsehen.de"], "names": ["radio bremen fernsehen", "radio bremen tv"]}],
    ),
    (
        "WDR Fernsehen",
        [
            {
                "ids": [
                    "wdrfernsehen.de@koln",
                    "wdrfernsehen.de@koeln",
                    "wdr.de",
                ],
                "names": ["wdr fernsehen"],
            }
        ],
    ),
    (
        "SWR Fernsehen Rheinland-Pfalz",
        [{"ids": ["swrfernsehenrheinlandpfalz.de"], "names": ["swr fernsehen rheinland pfalz"]}],
    ),
    (
        "hr-fernsehen",
        [{"ids": ["hrfernsehen.de"], "names": ["hr fernsehen", "hr-fernsehen"]}],
    ),
    (
        "SR Fernsehen",
        [{"ids": ["srfernsehen.de"], "names": ["sr fernsehen"]}],
    ),
    (
        "rbb Fernsehen",
        [{"ids": ["rbbfernsehen.de"], "names": ["rbb fernsehen"]}],
    ),
    (
        "Oberpfalz TV",
        [{"ids": ["oberpfalztv.de", "oberpfalz tv.de"], "names": ["oberpfalz tv", "oberpfalztv"]}],
    ),
    (
        "BR Fernsehen Nord",
        [{"ids": ["brfernsehen.de@nord"], "names": ["br fernsehen nord"]}],
    ),
    (
        "München TV",
        [{"ids": ["munchentv.de", "munchen tv.de"], "names": ["muenchen tv", "münchen tv", "münchen.tv"]}],
    ),
    (
        "Nachrichten 360",
        [{"ids": ["nachrichten360.de"], "names": ["nachrichten 360"]}],
    ),
    (
        "SPIEGEL TV",
        [{"ids": [], "names": ["spiegel tv"]}],
    ),
    (
        "N24 Doku",
        [{"ids": ["n24doku.de"], "names": ["n24 doku", "n24doku"]}],
    ),
    (
        "WELT",
        [{"ids": ["welt.de"], "names": ["welt"]}],
    ),
    (
        "RT DE",
        [{"ids": ["rtde.de", "rtdeutsch.de"], "names": ["rt de", "rt deutsch"]}],
    ),
    (
        "DokuSat",
        [{"ids": [], "names": ["dokusat"]}],
    ),
    (
        "Authentic History",
        [{"ids": [], "names": ["authentic history"]}],
    ),
    (
        "Bibel TV",
        [{"ids": ["bibeltv.de"], "names": ["bibel tv", "bibeltv"]}],
    ),
    (
        "EWTN",
        [{"ids": ["ewtn.de"], "names": ["ewtn"]}],
    ),
    (
        "K-TV",
        [{"ids": ["k-tv.de", "ktv.de"], "names": ["k tv", "k-tv"]}],
    ),
    (
        "Terra Mater WILD",
        [{"ids": ["terramaterwild.de"], "names": ["terra mater wild"]}],
    ),
    (
        "Welt der Wunder",
        [{"ids": ["weltderwunder.de"], "names": ["welt der wunder"]}],
    ),
    (
        "Rakuten TV Action Movies Germany",
        [{"ids": ["rakutentvactionmovies.es@germany"], "names": ["rakuten tv action movies germany"]}],
    ),
    (
        "Rakuten TV Comedy Movies Germany",
        [{"ids": ["rakutentvcomedymovies.es@germany"], "names": ["rakuten tv comedy movies germany"]}],
    ),
    (
        "Rakuten TV Drama Movies Germany",
        [{"ids": ["rakutentvdramamovies.es@germany"], "names": ["rakuten tv drama movies germany"]}],
    ),
    (
        "Rakuten TV Family Movies Germany",
        [{"ids": ["rakutentvfamilymovies.es@germany"], "names": ["rakuten tv family movies germany"]}],
    ),
    (
        "Rakuten TV Top Movies Germany",
        [{"ids": ["rakutentvtopmovies.es@germany"], "names": ["rakuten tv top movies germany"]}],
    ),
]

# ============================================================
# WIKIMEDIA LOGOS (Öffentlich-rechtliche Sender)
# ============================================================

CUSTOM_LOGOS = {
    "daserste.de": "https://thumb.wikimedia.org/wikipedia/commons/thumb/4/4a/Das_Erste_HD_Logo.svg/330px-Das_Erste_HD_Logo.svg.png",
}


# ============================================================
# AUSSCHLÜSSE
# ============================================================

EXCLUDE_IDS = {
    "oneadria.hr",
    "zeeone.de",
}

EXCLUDE_NAME_WORDS = [
    "shopping",
    "teleshopping",
    "home shopping",
    "qvc",
    "hse",
    "1-2-3 tv",
    "123 tv",
    "erotik",
    "xxx",
    "adult",
    "porn",
]

EXCLUDE_URL_PARTS = [
    "viamotionhsi.netplus.ch",
    "/live/hls/int/",
    "/int/master.m3u8",
]


# ============================================================
# NORMALISIERUNG
# ============================================================

def normalize(value):
    value = value.lower()
    replacements = {
        "ä": "ae",
        "ö": "oe",
        "ü": "ue",
        "ß": "ss",
    }
    for old, new in replacements.items():
        value = value.replace(old, new)

    value = re.sub(r"[^a-z0-9@]+", " ", value)
    return " ".join(value.split())


def normalize_tvg_id(tvg_id):
    value = tvg_id.strip().lower()
    value = re.sub(r"@(hd|sd|fhd|uhd|4k)$", "", value)
    return value


def get_attribute(info, attribute):
    match = re.search(rf'{re.escape(attribute)}="([^"]*)"', info, re.IGNORECASE)
    if match:
        return match.group(1).strip()
    return ""


# ============================================================
# STREAM-HEALTH-CHECK
# ============================================================

HEALTHCHECK_TIMEOUT = 8
HEALTHCHECK_WORKERS = 12
HEALTHCHECK_READ_BYTES = 64 * 1024
HLS_MAX_BYTES = 2 * 1024 * 1024

STREAM_HEALTH_CACHE = {}
STREAM_HEALTH_LOCK = threading.Lock()


def get_host_port(url):
    parsed = urlparse(url)
    if not parsed.hostname:
        raise RuntimeError("Kein Host in URL")

    if parsed.port:
        port = parsed.port
    elif parsed.scheme in ("http", "ws"):
        port = 80
    elif parsed.scheme in ("https", "wss"):
        port = 443
    elif parsed.scheme == "rtsp":
        port = 554
    elif parsed.scheme == "rtmp":
        port = 1935
    elif parsed.scheme == "tcp":
        raise RuntimeError("TCP-URL ohne Port")
    else:
        raise RuntimeError(f"Nicht unterstütztes Protokoll: {parsed.scheme}")

    return parsed.hostname, port


def check_tcp(url):
    host, port = get_host_port(url)
    with socket.create_connection((host, port), timeout=HEALTHCHECK_TIMEOUT):
        return True


def http_read(url, max_bytes=HEALTHCHECK_READ_BYTES):
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131 Safari/537.36"
            ),
            "Accept": (
                "application/vnd.apple.mpegurl,"
                "application/x-mpegURL,"
                "video/*,*/*"
            ),
            "Connection": "close",
        },
    )

    with urllib.request.urlopen(request, timeout=HEALTHCHECK_TIMEOUT) as response:
        status = response.getcode()
        if status < 200 or status >= 400:
            raise RuntimeError(f"HTTP Status {status}")

        data = response.read(max_bytes)
        if not data:
            raise RuntimeError("Leere HTTP-Antwort")

        return response, data


def looks_like_hls(url, response, data):
    lower_url = url.lower()
    content_type = response.headers.get("Content-Type", "").lower()

    if ".m3u8" in lower_url:
        return True
    if b"#EXT-X-STREAM-INF:" in data:
        return True
    if "mpegurl" in content_type or "m3u" in content_type:
        return True
    return b"#EXTM3U" in data


def hls_first_uri(playlist_url, data):
    text = data.decode("utf-8", errors="replace")
    lines = [line.strip() for line in text.splitlines() if line.strip()]

    for index, line in enumerate(lines):
        if line.startswith("#EXT-X-STREAM-INF:"):
            for candidate in lines[index + 1 :]:
                if not candidate.startswith("#"):
                    return urljoin(playlist_url, candidate)

    for index, line in enumerate(lines):
        if line.startswith("#EXTINF:"):
            for candidate in lines[index + 1 :]:
                if not candidate.startswith("#"):
                    return urljoin(playlist_url, candidate)

    for line in lines:
        if not line.startswith("#"):
            return urljoin(playlist_url, line)

    raise RuntimeError("Keine HLS-URI gefunden")


def check_hls(playlist_url, playlist_data):
    if b"#EXTM3U" not in playlist_data:
        raise RuntimeError("Keine gültige HLS-Playlist")

    child_url = hls_first_uri(playlist_url, playlist_data)

    if ".m3u8" in child_url.lower():
        child_response, child_data = http_read(child_url, max_bytes=HLS_MAX_BYTES)
        if not looks_like_hls(child_url, child_response, child_data):
            raise RuntimeError("Ungültige HLS Media-Playlist")
        segment_url = hls_first_uri(child_url, child_data)
    else:
        segment_url = child_url

    _, segment_data = http_read(segment_url, max_bytes=HEALTHCHECK_READ_BYTES)
    if not segment_data:
        raise RuntimeError("Erstes Stream-Segment ist leer")

    return {
        "type": "hls",
        "playlist": playlist_url,
        "segment": segment_url,
        "bytes": len(segment_data),
    }


def check_http_stream(url):
    response, data = http_read(url)
    if looks_like_hls(url, response, data):
        return check_hls(url, data)

    if len(data) < 4:
        raise RuntimeError("Zu wenig Nutzdaten")

    return {
        "type": "http",
        "status": response.getcode(),
        "bytes": len(data),
    }


def check_non_http_stream(url):
    check_tcp(url)
    return {
        "type": urlparse(url).scheme.lower(),
        "tcp": True,
    }


def check_stream_health(url):
    if not url:
        return False

    with STREAM_HEALTH_LOCK:
        cached = STREAM_HEALTH_CACHE.get(url)

    if cached is not None:
        return cached

    try:
        parsed = urlparse(url)
        scheme = parsed.scheme.lower()

        if scheme in ("http", "https"):
            check_http_stream(url)
        elif scheme in ("rtsp", "rtmp", "tcp", "ws", "wss"):
            check_non_http_stream(url)
        else:
            raise RuntimeError(f"Nicht unterstütztes Protokoll: {scheme}")

        result = True
    except Exception as error:
        print(f"      DOWN: {url} -> {error}")
        result = False

    with STREAM_HEALTH_LOCK:
        STREAM_HEALTH_CACHE[url] = result

    return result


def load_fallback_source(source_name, url):
    if source_name in FALLBACK_ENTRIES_CACHE:
        return FALLBACK_ENTRIES_CACHE[source_name]

    if source_name in FALLBACK_SOURCE_ERRORS:
        return []

    try:
        print(f"    Lade Fallback-Quelle {source_name} ...")
        text = download(url)

        if "#EXTM3U" not in text[:4096]:
            raise RuntimeError("Keine gültige M3U-Datei (#EXTM3U fehlt)")

        entries = parse_m3u(text, source_name)
        if not entries:
            raise RuntimeError("Keine M3U-Einträge gefunden")

        FALLBACK_ENTRIES_CACHE[source_name] = entries
        print(f"      OK: {len(entries)} Einträge")
        return entries
    except Exception as error:
        FALLBACK_SOURCE_ERRORS[source_name] = str(error)
        print(f"      FEHLER: {error}")
        return []


def find_healthy_fallback_matches(source_entries, variant):
    try:
        matches = find_variant_matches(source_entries, variant)
    except Exception as error:
        print(f"      MATCH-FEHLER: {error}")
        return []

    matches = [
        entry
        for entry in matches
        if isinstance(entry, dict) and entry.get("url") and not excluded(entry)
    ]

    if not matches:
        return []

    matches.sort(key=selection_score)
    healthy = []

    for entry in matches:
        try:
            if check_stream_health(entry.get("url", "")):
                healthy.append(entry)
        except Exception as error:
            print(f"      DOWN: {entry.get('url', '')} -> {error}")

    healthy.sort(key=selection_score)
    return healthy


def build_fixed_with_fallbacks(entries):
    result, used_ids, missing = build_fixed(entries)
    if not missing:
        return result, used_ids, missing

    definitions_by_name = OrderedDict(FIXED_CHANNELS)
    missing_set = set(missing)

    print()
    print("==========================================")
    print("FALLBACK-QUELLEN")
    print("==========================================")
    print(f"Fehlende Fixed-Sender: {len(missing_set)}")

    selected_by_name = {entry.get("display_name") for entry in result}
    new_missing = []

    for display_name in missing:
        if display_name in selected_by_name:
            continue

        definition = definitions_by_name.get(display_name)
        if definition is None:
            new_missing.append(display_name)
            continue

        variants = definition
        selected = None
        selected_variant = None

        for variant_number, variant in enumerate(variants, start=1):
            for source_name, source_url in FALLBACK_SOURCES:
                source_entries = load_fallback_source(source_name, source_url)
                if not source_entries:
                    continue

                fallback_candidates = find_healthy_fallback_matches(
                    source_entries, variant
                )

                if fallback_candidates:
                    fallback_candidates.sort(key=selection_score)
                    if len(fallback_candidates) > 0:
                        selected = fallback_candidates[0]
                        selected_variant = variant_number
                        break

            if selected is not None:
                break

        if selected is None:
            new_missing.append(display_name)
            continue

        base_id = normalize_tvg_id(selected.get("tvg_id", ""))
        if base_id and base_id in used_ids:
            new_missing.append(display_name)
            continue

        selected["category"] = "00 Priorität"
        selected["priority"] = len(result) + 1
        selected["display_name"] = display_name
        selected["matched_variant"] = selected_variant

        result.append(selected)

        if base_id:
            used_ids.add(base_id)

        print(
            f"    Fallback OK: {display_name} -> {selected['source']} "
            f"(Variante {selected_variant})"
        )

    return result, used_ids, new_missing


# ============================================================
# DOWNLOAD & PARSER
# ============================================================

def download(url):
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131 Safari/537.36"
            )
        },
    )

    with urllib.request.urlopen(request, timeout=60) as response:
        data = response.read()

    if not data:
        raise RuntimeError("Leere Antwort")

    return data.decode("utf-8", errors="replace")


def parse_m3u(text, source):
    lines = text.splitlines()
    entries = []
    i = 0

    while i < len(lines):
        line = lines[i].strip()
        if not line.startswith("#EXTINF:"):
            i += 1
            continue

        if i + 1 >= len(lines):
            break

        url = lines[i + 1].strip()
        if not url or url.startswith("#"):
            i += 2
            continue

        match = re.search(r",(.+)$", line)
        name = match.group(1).strip() if match else ""

        entry = {
            "info": line,
            "name": name,
            "tvg_id": get_attribute(line, "tvg-id"),
            "tvg_name": get_attribute(line, "tvg-name"),
            "tvg_logo": get_attribute(line, "tvg-logo"),
            "language": get_attribute(line, "tvg-language"),
            "country": get_attribute(line, "tvg-country"),
            "group": get_attribute(line, "group-title"),
            "source": source,
            "url": url,
        }

        entries.append(entry)
        i += 2

    return entries


def excluded(entry):
    tvg_id = normalize_tvg_id(entry.get("tvg_id", ""))
    if tvg_id in EXCLUDE_IDS:
        return True

    url = entry.get("url", "").lower()

    # 1. Rohe IP-Adressen (z. B. http://5.180.164.197:8080/...) vollständig sperren
    if re.search(r"://\d+\.\d+\.\d+\.\d+", url):
        return True

    # 2. Statische URL-Ausschlüsse
    for blocked in EXCLUDE_URL_PARTS:
        if blocked.lower() in url:
            return True

    # 3. Internationale ARD/ZDF Feeds sperren
    is_public = any(net in url for net in ["ard", "daserste", "zdf"])
    has_int = any(m in url for m in ["/int/", "/int.", "_int.", "-int.", "_int/"])
    if is_public and has_int:
        return True

    return False


def is_geo_blocked(entry):
    text = normalize(
        entry.get("info", "") + " " + entry.get("name", "") + " " + entry.get("tvg_name", "")
    )
    return "geo blocked" in text or "geoblocked" in text


def is_hd(entry):
    text = normalize(
        entry.get("info", "") + " " + entry.get("name", "") + " " + entry.get("tvg_name", "")
    )
    words = set(text.split())
    return (
        "hd" in words
        or "fhd" in words
        or "uhd" in words
        or "4k" in words
        or "1080p" in words
        or "1080i" in words
        or "720p" in words
    )


def stream_score(entry):
    geo = is_geo_blocked(entry)
    hd = is_hd(entry)

    if hd and not geo:
        return 0
    if not hd and not geo:
        return 1
    if hd and geo:
        return 2
    return 3


def selection_score(entry):
    url = entry.get("url", "")
    return (
        get_stream_priority(url),  # 1. Offizielles CDN sticht Playlist-Herkunft
        source_score(entry),       # 2. Bevorzugte Playlists
        stream_score(entry),       # 3. HD vs. SD / Geo-blocked
    )


# ============================================================
# MATCHING LOGIK
# ============================================================

def id_matches(entry, ids):
    entry_id = normalize_tvg_id(entry.get("tvg_id", ""))
    if not entry_id:
        return False

    for channel_id in ids:
        target = normalize_tvg_id(channel_id)
        if entry_id == target:
            return True

    return False


def name_matches(entry, names):
    entry_name = normalize(entry.get("name", ""))
    tvg_name = normalize(entry.get("tvg_name", ""))
    values = [value for value in (entry_name, tvg_name) if value]

    for candidate in names:
        target = normalize(candidate)
        if target in values:
            return True

    safe_partial = [
        "zdf info",
        "zdf neo",
        "sat 1 gold",
        "kabel eins doku",
        "kabel1 doku",
        "prosieben maxx",
        "rtl zwei",
        "radio bremen fernsehen",
        "radio bremen tv",
        "radio weser tv",
        "radio weser tv bremen",
        "swr fernsehen rheinland pfalz",
        "br fernsehen nord",
        "terra mater wild",
        "authentic history",
        "nachrichten 360",
        "oberpfalz tv",
        "muenchen tv",
        "noa4 hamburg",
        "ndr niedersachsen",
        "ndr hamburg",
        "ndr fernsehen",
        "welt der wunder",
        "spiegel tv",
        "dokusat",
    ]

    for candidate in names:
        target = normalize(candidate)
        if target not in safe_partial:
            continue
        for value in values:
            if target in value:
                return True

    return False


def matches_definition(entry, definition):
    ids = definition.get("ids", [])
    names = definition.get("names", [])

    if id_matches(entry, ids):
        return True
    if name_matches(entry, names):
        return True
    return False


def find_variant_matches(entries, variant):
    return [entry for entry in entries if matches_definition(entry, variant)]


def build_fixed(entries):
    result = []
    used_ids = set()
    missing = []

    for priority_number, definition in enumerate(FIXED_CHANNELS, start=1):
        display_name = definition[0]
        variants = definition[1]

        selected = None
        selected_variant = None

        for variant_number, variant in enumerate(variants, start=1):
            matches = find_variant_matches(entries, variant)
            matches = [
                entry
                for entry in matches
                if normalize_tvg_id(entry.get("tvg_id", "")) not in used_ids
            ]

            if not matches:
                continue

            matches.sort(key=selection_score)
            if matches:
                selected = matches[0]
                selected_variant = variant_number
                break

        if selected is None:
            missing.append(display_name)
            continue

        base_id = normalize_tvg_id(selected.get("tvg_id", ""))

        selected["category"] = "00 Priorität"
        selected["priority"] = priority_number
        selected["display_name"] = display_name
        selected["matched_variant"] = selected_variant

        result.append(selected)

        if base_id:
            used_ids.add(base_id)

    return result, used_ids, missing


# ============================================================
# KATEGORIE & SORTIERUNG
# ============================================================

def get_category(entry):
    text = normalize(entry.get("name", "") + " " + entry.get("tvg_name", ""))

    if "rakuten tv" in text:
        return "09 Rakuten TV"

    regional_words = [
        "ndr niedersachsen",
        "ndr hamburg",
        "noa4",
        "hamburg 1",
        "hamburg1",
        "radio weser",
        "weser tv",
        "radio bremen",
        "oberpfalz tv",
        "oberpfalztv",
        "muenchen tv",
        "munchen tv",
        "br fernsehen nord",
        "swr fernsehen rheinland pfalz",
    ]
    if any(word in text for word in regional_words):
        return "02 Regional"

    third_words = [
        "ndr",
        "wdr",
        "swr",
        "mdr",
        "hr fernsehen",
        "rbb",
        "sr fernsehen",
        "br fernsehen",
    ]
    if any(word in text for word in third_words):
        return "03 Dritte Programme"

    news_words = [
        "welt",
        "n tv",
        "ntv",
        "euronews",
        "nachrichten",
        "news",
        "rt de",
        "rt deutsch",
    ]
    if any(word in text for word in news_words):
        return "04 Nachrichten"

    documentary_words = [
        "doku",
        "dokumentation",
        "history",
        "wissen",
        "science",
        "spiegel tv",
        "authentic history",
    ]
    if any(word in text for word in documentary_words):
        return "05 Dokumentation & Wissen"

    children_words = ["kika", "kinder", "kids", "junior"]
    if any(word in text for word in children_words):
        return "06 Kinder"

    religion_words = ["bibel tv", "bibeltv", "ewtn", "k tv", "erf"]
    if any(word in text for word in religion_words):
        return "07 Religion"

    if "sport" in text:
        return "08 Sport"

    return "10 Weitere deutsche Sender"


def deduplicate(entries):
    result = OrderedDict()
    for entry in entries:
        tvg_id = normalize_tvg_id(entry.get("tvg_id", ""))
        if not tvg_id:
            continue

        if tvg_id not in result:
            result[tvg_id] = entry
            continue

        existing = result[tvg_id]
        if selection_score(entry) < selection_score(existing):
            result[tvg_id] = entry

    return list(result.values())


def sort_rest(entries):
    for entry in entries:
        entry["category"] = get_category(entry)

    entries.sort(
        key=lambda entry: (
            normalize(entry.get("name", "")),
            normalize(entry.get("tvg_id", "")),
        )
    )
    return entries


def clean_info(entry, category):
    info = entry.get("info", "")

    # Alte Attribute und Namensteil bereinigen
    info = re.sub(r'\s+tvg-chno="[^"]*"', "", info, flags=re.IGNORECASE)
    info = re.sub(r'\s+group-title="[^"]*"', "", info, flags=re.IGNORECASE)
    info = re.sub(r'\s+tvg-id="[^"]*"', "", info, flags=re.IGNORECASE)
    info = re.sub(r'\s+tvg-logo="[^"]*"', "", info, flags=re.IGNORECASE)
    info = re.sub(r",.*$", "", info)

    tvg_id = entry.get("tvg_id", "")
    if tvg_id:
        tvg_id = normalize_tvg_id(tvg_id)

    # Prüfen, ob für die tvg-id ein Wikimedia-Logo hinterlegt ist
    base_id = tvg_id.split("@")[0] if tvg_id else ""
    logo_url = CUSTOM_LOGOS.get(tvg_id) or CUSTOM_LOGOS.get(base_id) or entry.get("tvg_logo", "")

    logo_attr = f' tvg-logo="{logo_url}"' if logo_url else ""
    base_info = re.sub(r"^#EXTINF:[-\d]*", "#EXTINF:-1", info)

    return f'{base_info} tvg-id="{tvg_id}"{logo_attr} group-title="{category}",{entry.get("name", "")}'


# ============================================================
# M3U ERSTELLEN
# ============================================================

def build_m3u(entries):
    output_win = [
        '#EXTM3U x-tvg-url="https://epgshare01.online"',
        "# https://bit.ly/4i8SlfS",
        "",
        "# ==================================================",
        "# GER TV - Deutsche TV-Liste (WINDOWS KODI VERSION)",
        "# ==================================================",
        "",
    ]

    output_ios = [
        '#EXTM3U x-tvg-url="https://epgshare01.online"',
        "# Short URL for IP-TV Player/TV https://bit.ly/4i8SlfS",
        "",
        "# ==================================================",
        "# GER TV - Deutsche TV-Liste (IPHONE & GOTV VERSION)",
        "# ==================================================",
        "",
    ]

    current_category = None

    adaptive_channels = [
        "daserste.de",
        "zdf.de",
        "zdfinfo.de",
        "zdfneo.de",
        "one.de",
        "3sat.de",
        "phoenix.de",
        "tagesschau24.de",
        "arte.de",
        "mdrfernsehen.de",
        "ndrfernsehen.de",
        "wdrfernsehen.de",
        "swrfernsehenrheinlandpfalz.de",
        "hrfernsehen.de",
        "srfernsehen.de",
        "rbbfernsehen.de",
        "brfernsehen.de",
    ]

    for entry in entries:
        category = entry.get("category", "")
        if category != current_category:
            output_win.append(f"\n# ===== {category} =====\n")
            output_ios.append(f"\n# ===== {category} =====\n")
            current_category = category

        info_line = clean_info(entry, category)
        url = entry.get("url", "")
        if not url:
            continue

        name = entry.get("name", "").lower()
        url_lower = url.lower()
        id_lower = entry.get("tvg_id", "").lower()
        logo_lower = entry.get("tvg_logo", "").lower()

        # 1. Pluto TV & Skynews User-Agent Fix
        if (
            any(x in name or x in id_lower for x in ["pluto", "sky news", "skynews"])
            or "plu-" in url_lower
            or "images.pluto.tv" in logo_lower
        ):
            output_win.append(info_line)
            output_win.append(
                f"{url}|User-Agent=Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) AppleWebKit/605.1.15"
            )
            output_ios.append(info_line)
            output_ios.append(url)

        # 2. Mediatheken HLS/DASH Buffer Engine
        elif any(x in id_lower for x in adaptive_channels):
            output_win.append(info_line)
            output_win.append("#KODIPROP:inputstream=inputstream.adaptive")
            output_win.append("#KODIPROP:inputstream.adaptive.manifest_type=hls")
            output_win.append(url)

            output_ios.append(info_line)
            output_ios.append(url)

        # 3. Multicast-Fix (udp:// und rtp://)
        elif url_lower.startswith("udp://") and not url_lower.startswith("udp://@"):
            fixed_url = url.replace("udp://", "udp://@", 1).replace("UDP://", "udp://@", 1)
            output_win.append(info_line)
            output_win.append(fixed_url)
            output_ios.append(info_line)
            output_ios.append(fixed_url)

        elif url_lower.startswith("rtp://") and not url_lower.startswith("rtp://@"):
            fixed_url = url.replace("rtp://", "rtp://@", 1).replace("RTP://", "rtp://@", 1)
            output_win.append(info_line)
            output_win.append(fixed_url)
            output_ios.append(info_line)
            output_ios.append(fixed_url)

        # 4. Standard
        else:
            output_win.append(info_line)
            output_win.append(url)
            output_ios.append(info_line)
            output_ios.append(url)

    content_win = "\n".join(output_win) + "\n"
    content_ios = "\n".join(output_ios) + "\n"

    return content_win, content_ios


def safe_write(content_win, content_ios):
    with open(TEMP_OUTPUT, "w", encoding="utf-8") as file:
        file.write(content_win)

    if os.path.exists(OUTPUT):
        if os.path.exists(BACKUP_OUTPUT):
            try:
                os.remove(BACKUP_OUTPUT)
            except OSError:
                pass
        os.replace(OUTPUT, BACKUP_OUTPUT)

    os.replace(TEMP_OUTPUT, OUTPUT)

    with open(TEMP_OUTPUT_IOS, "w", encoding="utf-8") as file:
        file.write(content_ios)

    if os.path.exists(OUTPUT_IOS):
        if os.path.exists(BACKUP_OUTPUT_IOS):
            try:
                os.remove(BACKUP_OUTPUT_IOS)
            except OSError:
                pass
        os.replace(OUTPUT_IOS, BACKUP_OUTPUT_IOS)

    os.replace(TEMP_OUTPUT_IOS, OUTPUT_IOS)

    print("-> Dateisystem: Beide M3U-Dateien wurden physikalisch geschrieben!")
    print(f"   Windows: {OUTPUT} ({os.path.getsize(OUTPUT)} Bytes)")
    print(f"   iPhone : {OUTPUT_IOS} ({os.path.getsize(OUTPUT_IOS)} Bytes)")


def stage_ios_in_github_actions():
    if os.environ.get("GITHUB_ACTIONS", "").lower() != "true":
        return

    try:
        subprocess.run(
            ["git", "add", "--", OUTPUT_IOS],
            cwd=SCRIPT_DIR,
            check=True,
        )
        print("-> GitHub Actions: deutsch_iphone.m3u für Commit vorgemerkt.")
    except (OSError, subprocess.CalledProcessError) as error:
        raise RuntimeError(
            f"deutsch_iphone.m3u konnte nicht mit git add vorgemerkt werden: {error}"
        ) from error


# ============================================================
# HAUPTPROGRAMM
# ============================================================

# ============================================================
# SD: separate selection from all original source candidates
# ============================================================
SD_MAX_HEIGHT = 600
SD_WORKERS = 16
OUTPUT_SD = os.path.join(SCRIPT_DIR, 'deutschSD.m3u')
TEMP_OUTPUT_SD = OUTPUT_SD + '.tmp'
BACKUP_OUTPUT_SD = OUTPUT_SD + '.bak'


def sd_attributes(line):
    return {k: v.strip('"') for k, v in re.findall(
        r'([A-Z0-9-]+)=("[^"]*"|[^,]+)', line.split(':', 1)[1])}


def sd_read(url):
    response, data = http_read(url, max_bytes=HLS_MAX_BYTES + 1)
    if len(data) > HLS_MAX_BYTES or not data.lstrip().startswith(b'#EXTM3U'):
        raise ValueError('Not a complete HLS playlist')
    return response.geturl(), data.decode('utf-8-sig', errors='replace').splitlines()


def sd_variants(url):
    base, lines = sd_read(url)
    external_audio = set()
    for line in lines:
        if line.startswith('#EXT-X-MEDIA:'):
            a = sd_attributes(line)
            if a.get('TYPE') == 'AUDIO' and a.get('URI'):
                external_audio.add(a.get('GROUP-ID'))
    result = []
    for i, line in enumerate(lines[:-1]):
        if not line.startswith('#EXT-X-STREAM-INF:'):
            continue
        a = sd_attributes(line)
        resolution = re.fullmatch(r'(\d+)x(\d+)', a.get('RESOLUTION', ''))
        if not resolution or a.get('AUDIO') in external_audio:
            continue
        height = int(resolution.group(2))
        bandwidth = int(a.get('BANDWIDTH', '0'))
        uri = lines[i+1].strip()
        if not (0 < height <= SD_MAX_HEIGHT and bandwidth > 0 and uri and not uri.startswith('#')):
            continue
        child = urljoin(base, uri)
        if urlparse(child).scheme not in ('http', 'https') or excluded({'url': child}):
            continue
        result.append((bandwidth, height, child))
    return sorted(result)


def sd_check_media(url):
    base, lines = sd_read(url)
    if any(line.startswith(('#EXT-X-STREAM-INF:', '#EXT-X-KEY:')) and not line.startswith('#EXT-X-KEY:METHOD=NONE') for line in lines):
        return False
    for i, line in enumerate(lines[:-1]):
        if line.startswith('#EXTINF:'):
            for uri in lines[i+1:]:
                uri = uri.strip()
                if uri and not uri.startswith('#'):
                    segment = urljoin(base, uri)
                    if urlparse(segment).scheme not in ('http', 'https'):
                        return False
                    _, data = http_read(segment, max_bytes=4096)
                    return bool(data)
    return False


def sd_candidates(entry, pool):
    channel_id = normalize_tvg_id(entry.get('tvg_id', ''))
    # Match exact normalized IDs; use exact names only when IDs are missing.
    names = {normalize(entry.get(k, '')) for k in ('name', 'tvg_name', 'display_name')} - {''}
    candidates = [entry]
    for other in pool:
        oid = normalize_tvg_id(other.get('tvg_id', ''))
        onames = {normalize(other.get(k, '')) for k in ('name', 'tvg_name')} - {''}
        if (channel_id and oid == channel_id) or (not (channel_id and oid) and names & onames):
            candidates.append(other)
    unique = {}
    for candidate in sorted(candidates, key=selection_score):
        url = candidate.get('url', '')
        if urlparse(url).scheme in ('http', 'https') and not excluded(candidate) and '|' not in url:
            unique.setdefault(url, candidate)
    return list(unique.values())


def sd_select(entry, candidates):
    options = []
    for candidate in candidates:
        try:
            for bandwidth, height, url in sd_variants(candidate['url']):
                options.append((bandwidth, height, selection_score(candidate), url, candidate))
        except Exception:
            continue
    for bandwidth, height, _, url, candidate in sorted(options, key=lambda x: x[:4]):
        try:
            if sd_check_media(url):
                chosen = dict(entry, url=url)
                return chosen, height, bandwidth, candidate.get('source', '')
        except Exception:
            continue
    return None


def build_sd(entries, pool):
    print('\n==========================================\nSD STREAM SELECTION (max. 600p)\n==========================================')
    results = {}
    with ThreadPoolExecutor(max_workers=SD_WORKERS) as executor:
        futures = {executor.submit(sd_select, entry, sd_candidates(entry, pool)): i
                   for i, entry in enumerate(entries)}
        for future in as_completed(futures):
            i = futures[future]
            result = future.result()
            results[i] = result
            name = entries[i].get('name', '')
            if result:
                _, height, bandwidth, source = result
                print(f'  SD OK: {name} -> {height}p / {bandwidth / 1000:.0f} kbit/s [{source}]')
            else:
                print(f'  SD FALLBACK: {name} -> Originalstream (Aufloesung nicht begrenzt)')
    output = ['#EXTM3U x-tvg-url="https://epgshare01.online"', '# GER TV - Low bandwidth (prefer max. 600p; original stream fallback)']
    category = None
    count = 0
    fallback_count = 0
    for i, original in enumerate(entries):
        result = results.get(i)
        if result:
            entry, height, bandwidth, source = result
            note = f'# SD: {height}p / {bandwidth / 1000:.0f} kbit/s'
            count += 1
        else:
            entry = original
            note = '# SD FALLBACK: Originalstream (Aufloesung nicht begrenzt)'
            fallback_count += 1
        if entry.get('category', '') != category:
            category = entry.get('category', '')
            output.append(f'\n# ===== {category} =====\n')
        # Use the same native URL handling as the iPhone playlist.
        url = entry['url']
        if url.lower().startswith(('udp://', 'rtp://')) and not url.lower().startswith(('udp://@', 'rtp://@')):
            url = url[:6].lower() + '@' + url[6:]
        output.extend([note, clean_info(entry, category), url])
    print(f'SD: {count} optimiert, {fallback_count} Originalstreams, {len(entries)} Sender gesamt')
    if not entries:
        print('SD: no channels; existing SD file left untouched')
        return False
    with open(TEMP_OUTPUT_SD, 'w', encoding='utf-8') as file:
        file.write('\n'.join(output) + '\n')
    if os.path.exists(OUTPUT_SD):
        shutil.copy2(OUTPUT_SD, BACKUP_OUTPUT_SD)
    os.replace(TEMP_OUTPUT_SD, OUTPUT_SD)
    if os.environ.get('GITHUB_ACTIONS', '').lower() == 'true':
        subprocess.run(['git', 'add', '--', OUTPUT_SD], cwd=SCRIPT_DIR, check=True)
    print(f'SD: {OUTPUT_SD} ({os.path.getsize(OUTPUT_SD)} bytes)')
    return True


def main():
    print()
    print("==========================================")
    print("GER TV - UPDATE")
    print("==========================================")
    print()

    all_entries = []
    successful_sources = 0

    # 1. Hauptquellen laden
    for source_name, url in SOURCES:
        try:
            print(f"Lade {source_name} ...")
            text = download(url)
            entries = parse_m3u(text, source_name)

            if not entries:
                raise RuntimeError("Keine M3U-Einträge gefunden.")

            print(f"  OK: {len(entries)} Einträge")
            all_entries.extend(entries)
            successful_sources += 1
        except Exception as error:
            print(f"  FEHLER: {error}")

    # 2. Fallback-Quellen für Rest laden
    print()
    print("Lade verbleibende Fallback-Quellen für die Rest-Liste ...")
    all_fallback_candidates = []

    for source_name, source_url in FALLBACK_SOURCES:
        fb_entries = load_fallback_source(source_name, source_url)
        if fb_entries:
            clean_fb = [e for e in fb_entries if not excluded(e)]
            all_fallback_candidates.extend(clean_fb)

    # 3. Multithreading Health-Check
    healthy_fallback_entries = []
    if all_fallback_candidates:
        print()
        print("==========================================")
        print("GLOBALER HEALTH-CHECK (FALLBACK QUELLEN)")
        print("==========================================")

        with ThreadPoolExecutor(max_workers=32) as executor:
            future_to_entry = {
                executor.submit(check_stream_health, entry.get("url", "")): entry
                for entry in all_fallback_candidates
            }

            for future in as_completed(future_to_entry):
                if future.result():
                    healthy_fallback_entries.append(future_to_entry[future])

        print(
            f"  -> Erreichbar: {len(healthy_fallback_entries)} von {len(all_fallback_candidates)}"
        )
        all_entries.extend(healthy_fallback_entries)

    print()
    print("Erfolgreiche Hauptquellen:", successful_sources, "/", len(SOURCES))
    print("Erfolgreiche Fallback-Streams integriert:", len(healthy_fallback_entries))
    print("Insgesamt geladen:", len(all_entries))

    # Statistik
    source_counts = OrderedDict()
    for entry in all_entries:
        source = entry["source"]
        source_counts[source] = source_counts.get(source, 0) + 1

    print()
    print("==========================================")
    print("QUELLEN")
    print("==========================================")
    for source, count in source_counts.items():
        print(f"{source}: {count} Einträge")

    if successful_sources == 0:
        raise RuntimeError("Keine Quelle konnte geladen werden.")

    if len(all_entries) < 50:
        raise RuntimeError(f"Ungewöhnlich wenige Einträge geladen: {len(all_entries)}")

    # Ausschlüsse
    before_filter = len(all_entries)
    filtered = [entry for entry in all_entries if not excluded(entry)]
    excluded_count = before_filter - len(filtered)

    print()
    print("Ausgeschlossen:", excluded_count)
    print("Nach Ausschlüssen:", len(filtered))

    # Fixed-Sender aufbauen
    fixed, used_ids, missing = build_fixed_with_fallbacks(filtered)

    # Rest deduplizieren und alphabetisch sortieren
    rest = [
        entry
        for entry in filtered
        if normalize_tvg_id(entry.get("tvg_id", "")) not in used_ids
    ]
    rest = deduplicate(rest)
    rest = sort_rest(rest)

    # Rakuten an das Ende
    non_rakuten_rest = []
    rakuten_rest = []

    for entry in rest:
        text = normalize(entry.get("name", "") + " " + entry.get("tvg_name", ""))
        if "rakuten tv" in text:
            rakuten_rest.append(entry)
        else:
            non_rakuten_rest.append(entry)

    rest = non_rakuten_rest + rakuten_rest
    entries = fixed + rest

    if len(entries) < 20:
        raise RuntimeError(f"Nach Verarbeitung zu wenige Sender: {len(entries)}")

    # M3U erzeugen und schreiben
    content_win, content_ios = build_m3u(entries)
    safe_write(content_win, content_ios)
    stage_ios_in_github_actions()

    # SD selection also sees candidates rejected by the normal health check.
    sd_pool = filtered + all_fallback_candidates
    build_sd(entries, sd_pool)

    # Übersicht
    print()
    print("==========================================")
    print("FIXED / PRIORITÄT")
    print("==========================================")

    for number, entry in enumerate(fixed, start=1):
        hd = "HD" if is_hd(entry) else "SD"
        geo = "GEO" if is_geo_blocked(entry) else "OK"
        fallback = ""
        if entry.get("matched_variant", 1) > 1:
            fallback = f" FALLBACK#{entry['matched_variant']}"

        print(
            f"{number:02d}. {entry['display_name']} [{hd}/{geo}]{fallback} "
            f"[{entry['tvg_id']}] Quelle: {entry['source']}"
        )

    if missing:
        print()
        print("==========================================")
        print("NICHT GEFUNDENE PRIORITÄTS-SENDER")
        print("==========================================")
        for name in missing:
            print(f"- {name}")

    print()
    print("==========================================")
    print("ERGEBNIS")
    print("==========================================")
    print("Gesamt:", len(entries))
    print("Priorität:", len(fixed))
    print("Rest:", len(rest))
    print()
    print("Datei Windows:", OUTPUT)
    print("Datei iPhone: ", OUTPUT_IOS)
    print()


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print()
        print("==========================================")
        print("UPDATE FEHLGESCHLAGEN")
        print("==========================================")
        print(f"{type(error).__name__}: {error}")
        traceback.print_exc()
        print()
        print("Die vorhandenen M3U-Dateien wurden NICHT überschrieben.")

        if os.path.exists(TEMP_OUTPUT):
            try:
                os.remove(TEMP_OUTPUT)
            except OSError:
                pass

        if os.path.exists(TEMP_OUTPUT_IOS):
            try:
                os.remove(TEMP_OUTPUT_IOS)
            except OSError:
                pass

        raise SystemExit(1)
