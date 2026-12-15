# ChuniRPC by BlastoiseVeteran
# 0.3.0, released 2026-12-14

import os
import sys
import time
import json
import atexit
import re
import builtins
import threading
import requests
import subprocess
import configparser
import msvcrt
import xml.etree.ElementTree as ET
from pypresence import Presence

# startup work runs in threads; keep each log line intact
_print_lock = threading.Lock()


def _print(*args, **kwargs):
    with _print_lock:
        builtins.print(*args, **kwargs)


print = _print

# cp1252 consoles choke on japanese, never let that kill the loop
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(errors="replace")
    except Exception:
        pass

CLIENT_ID = "1537573654798274570"

PIPE_NAME = r"\\.\pipe\chunirpc"
PROCESS_NAME = "chusanApp.exe"
HOOK_DLL_NAME = "chunirpc_hook.dll"
INJECTOR_NAME = "chunirpc_inject.exe"

# app assets for default app id
# if you want to override, you can change app id and keys in config.ini
DEFAULT_LARGE_IMAGE = "chunithm"
DEFAULT_CHARA_ASSET = "penguin"

APP_NAME = "ChuniRPC"
APP_VERSION = "0.3.0"

DEFAULT_JACKET_IMAGES_URL = (
    "https://cdn.jsdelivr.net/gh/BlastoiseVeteran/chunirpc-asset-db@main/jacket/{id}.jpg"
)
DEFAULT_CHARA_IMAGES_URL = (
    "https://cdn.jsdelivr.net/gh/BlastoiseVeteran/chunirpc-asset-db@main/chara/{id}.png"
)

# jsdelivr caches new files; raw github doesn't
GAME_IMAGE_URLS = (
    "https://cdn.jsdelivr.net/gh/BlastoiseVeteran/chunirpc-asset-db@main/game/{name}.png",
    "https://raw.githubusercontent.com/BlastoiseVeteran/chunirpc-asset-db/main/game/{name}.png",
)
# canonical game keys; the numeric releases are aliases
GAME_IMAGE_NAMES = {
    "Mate": "Mate",
    "X-VERSE-X": "X-VERSE-X",
}

# activity name per game; unknown versions keep APP_NAME
GAME_NAMES = {
    "Mate": "CHUNITHM Mate",
    "X-VERSE-X": "CHUNITHM X-VERSE-X",
}
VERSION_IMAGE_SIZES = {
    "Mate": 0x1E9E000,
    "X-VERSE-X": 0x1E5E000,
}
# accepted config values; 2.51 is an ICF-only bump with the same exe as 2.50
VERSION_ALIASES = {
    "2.50": "Mate",
    "2.51": "Mate",
    "2.47": "X-VERSE-X",
    "chunithm mate": "Mate",
    "chunithm x-verse-x": "X-VERSE-X",
}


def resolve_version(value):
    """canonical game key from a name or numeric release; None if unknown"""
    text = str(value or "").strip()
    if not text:
        return None
    for key in GAME_NAMES:
        if text.lower() == key.lower():
            return key
    return VERSION_ALIASES.get(text.lower())


def find_game_process_path():
    """full path of the running chusanApp.exe, None if it is not running"""
    try:
        import ctypes
        from ctypes import wintypes

        class PROCESSENTRY32W(ctypes.Structure):
            _fields_ = [
                ("dwSize", wintypes.DWORD),
                ("cntUsage", wintypes.DWORD),
                ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_void_p),
                ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", ctypes.c_long),
                ("dwFlags", wintypes.DWORD),
                ("szExeFile", wintypes.WCHAR * 260),
            ]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
        kernel32.Process32FirstW.restype = wintypes.BOOL
        kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
        kernel32.Process32NextW.restype = wintypes.BOOL
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
        kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL

        snapshot = kernel32.CreateToolhelp32Snapshot(0x00000002, 0)
        if not snapshot or snapshot == ctypes.c_void_p(-1).value:
            return None
        try:
            entry = PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
            more = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
            while more:
                if entry.szExeFile.lower() == PROCESS_NAME.lower():
                    process = kernel32.OpenProcess(0x1000, False, entry.th32ProcessID)
                    if process:
                        try:
                            size = wintypes.DWORD(260)
                            buffer = ctypes.create_unicode_buffer(size.value)
                            if kernel32.QueryFullProcessImageNameW(
                                    process, 0, buffer, ctypes.byref(size)):
                                return buffer.value
                        finally:
                            kernel32.CloseHandle(process)
                more = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
        finally:
            kernel32.CloseHandle(snapshot)
    except Exception:
        return None
    return None


def read_install_version(exe):
    try:
        with open(exe, "rb") as handle:
            head = handle.read(0x400)
        if head[:2] != b"MZ":
            return None
        pe = int.from_bytes(head[0x3C:0x40], "little")
        if head[pe:pe + 4] != b"PE\0\0":
            return None
        opt = pe + 24
        size = int.from_bytes(head[opt + 56:opt + 60], "little")
        for name, expected in VERSION_IMAGE_SIZES.items():
            if size == expected:
                return name
    except Exception:
        pass
    return None


def detect_install_version(base_dir=None):
    """running game's exe size, None when chusanApp.exe is not running"""
    running = find_game_process_path()
    if running and os.path.isfile(running):
        return read_install_version(running)
    return None


def find_game_root(exe):
    """game root with data/A000, game.bat and pxGetHwinfo.exe"""
    current = os.path.dirname(exe)
    for _ in range(4):
        if (os.path.isdir(os.path.join(current, "data", "A000"))
                or os.path.isfile(os.path.join(current, "game.bat"))
                or os.path.isfile(os.path.join(current, "pxGetHwinfo.exe"))):
            return current
        parent = os.path.dirname(current)
        if parent == current:
            break
        current = parent
    return os.path.dirname(os.path.dirname(exe))


def read_segatools_option(bin_dir, root):
    """[vfs] option from segatools.ini, relative paths resolved against its folder"""
    for base in (bin_dir, root):
        path = os.path.join(base, "segatools.ini")
        if not os.path.isfile(path):
            continue
        try:
            parser = configparser.ConfigParser(interpolation=None, strict=False)
            parser.read(path, encoding="utf-8")
            raw = parser.get("vfs", "option", fallback="").strip()
        except Exception:
            continue
        if not raw:
            continue
        if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'":
            raw = raw[1:-1].strip()
        raw = os.path.expandvars(os.path.expanduser(raw))
        if os.path.isabs(raw):
            return os.path.normpath(raw)
        return os.path.normpath(os.path.join(base, raw))
    return None


def resolve_xml_dirs(directories):
    """configured xml_dirs override; empty means auto from the running game"""
    if directories:
        resolved = []
        for directory in directories:
            path = os.path.abspath(directory)
            if path not in resolved:
                resolved.append(path)
        return resolved

    exe = find_game_process_path()
    if not exe or not os.path.isfile(exe):
        return []

    bin_dir = os.path.dirname(exe)
    root = find_game_root(exe)
    option_dir = read_segatools_option(bin_dir, root) or os.path.join(bin_dir, "option")
    resolved = []
    for path in (os.path.join(root, "data", "A000"), option_dir):
        path = os.path.normpath(path)
        if path not in resolved:
            resolved.append(path)
    return resolved


STATE_IDLE = "IDLE"
STATE_BROWSING = "BROWSING_MENUS"
STATE_PLAYING = "PLAYING_CHART"
STATE_RESULTS = "RESULTS"

DIFFICULTY_MAP = {
    0: "BASIC", 1: "ADVANCED", 2: "EXPERT",
    3: "MASTER", 4: "ULTIMA", 5: "WORLD'S END"
}

# id 0 used when Chara.xml has no name
DEFAULT_CHARA_NAME = "\u30c1\u30e5\u30a6\u30cb\u30da\u30f3\u30ae\u30f3"
DISCORD_TEXT_LIMIT = 128


def _clip(text, limit=DISCORD_TEXT_LIMIT):
    """discord caps rpc text at 128."""
    if text is None:
        return None
    text = str(text)
    return text if len(text) <= limit else text[:limit - 1] + "\u2026"


def asset_url_available(url):
    try:
        response = requests.head(url, timeout=10, allow_redirects=True)
        if response.status_code == 405:  # some cdns reject head
            response = requests.get(url, timeout=10, stream=True)
            response.close()
        return response.status_code == 200
    except Exception:
        return False


def first_asset_url(templates, **values):
    for template in templates:
        url = template.format(**values)
        if asset_url_available(url):
            return url
    return None


def load_asset_ids(base_url):
    """(ids, reachable); ids=None means no manifest."""
    if not base_url or "{id}" not in base_url:
        return None, True
    try:
        manifest_url = base_url.rsplit("/", 1)[0] + "/manifest.json"
        response = requests.get(manifest_url, timeout=10)
        if response.status_code != 200:
            return None, True  # host up, no manifest
        payload = response.json()
        if not isinstance(payload, dict):
            return None, True
        return {int(key) for key in payload.keys()}, True
    except Exception:
        return None, False

def _first_bool(config, *options, default=False):
    """first existing option; keeps old config keys working."""
    for section, option in options:
        if config.has_option(section, option):
            return config.getboolean(section, option)
    return default


def _split_path_list(raw):
    """comma/semicolon/newline list; quotes keep spaces."""
    if not raw:
        return []

    entries = []
    buffer = []
    quote = None
    for char in raw:
        if quote:
            buffer.append(char)
            if char == quote:
                quote = None
        elif char in "\"'":
            quote = char
            buffer.append(char)
        elif char in ",;\r\n":
            entries.append("".join(buffer))
            buffer = []
        else:
            buffer.append(char)
    entries.append("".join(buffer))

    paths = []
    for entry in entries:
        entry = entry.strip()
        if not entry:
            continue

        tokens = [entry]
        if '"' in entry or "'" in entry:
            tokens = []
            current = []
            inner_quote = None
            for char in entry:
                if inner_quote:
                    current.append(char)
                    if char == inner_quote:
                        inner_quote = None
                elif char in "\"'":
                    inner_quote = char
                    current.append(char)
                elif char.isspace():
                    if current:
                        tokens.append("".join(current))
                        current = []
                else:
                    current.append(char)
            if current:
                tokens.append("".join(current))

        for token in tokens:
            token = token.strip()
            if len(token) >= 2 and token[0] == token[-1] and token[0] in "\"'":
                token = token[1:-1]
            token = token.strip()
            if not token:
                continue
            token = os.path.expandvars(os.path.expanduser(token))
            paths.append(os.path.normpath(token))

    unique = []
    seen = set()
    for path in paths:
        key = path.lower()
        if key not in seen:
            seen.add(key)
            unique.append(path)
    return unique


DEFAULT_CONFIG = """[config]
; Uncomment to force a game version. Accepts game names or numbers, e.g.
; "version=Mate" or "version=2.50". Names are case-insensitive.
; Valid names: Mate, X-VERSE-X
;version=

; Inject chunirpc_hook.dll into chusanApp.exe automatically when the game is
; running but the pipe is not. Requires chunirpc_inject.exe.
; Default: true
auto_inject=true

; Uncomment this to override XML folder auto-detection. Quotes are allowed
; for paths with spaces, and comma/semicolon/newline separations are all allowed.
; Example: xml_dirs=../../data/A000/, ../option
;xml_dirs=

; Uncomment this to override the player name with a custom name.
; Maximum of 16 characters.
;custom_name=ChusanPlayer

; Shows your selected character as the small image. If false, it will show
; Chuni Penguin instead.
; Default: true
charshow=true

; Uncomment this to enable a button that links others to a specified
; game profile. Currently only supports AquaDX.
; Valid options: aquadx
;profile_service=aquadx

; Your user for the specified profile service.
; Example: abcdef makes the RPC button link to https://aquadx.net/u/abcdef
;profile_id=abcdef

; Uncomment this to change the application ID.
;client_id=1234567890

; Uncomment this to change the image database used for song jackets.
; {id} will be filled with the song ID.
; Alternatively, you can provide an asset key from your Discord application
; or link to a static image.
;jacket_images_url=https://example.com/song/{id}.png

; Uncomment this to change the image database used for character images.
; {id} will be filled with the character ID.
; Alternatively, you can provide an asset key from your Discord application
; or link to a static image.
;chara_images_url=https://example.com/char/{id}.png

; Uncomment this to override the fallback art (menus / missing jackets).
; Accepts a URL or a Discord application asset key.
;fallback_image_url=

[debug]
; Set state field to show what song you're hovering over in the menus,
; as well as change the big image key to the jacket.
; Default: false
debug_menu_song=false

; Enable debug window. Shows what info is being read by ChuniRPC every
; x milliseconds. Press enter to pause/unpause.
; Default: false
debug_window=false
; Change the number of milliseconds between reads.
; Default: 2000
debug_windowsec=2000
; Enable logging mode. Appends the next read instead of overwriting.
; Default: false
debug_windowlog=false

; Set small image tooltip to show your current character's name.
; The big image tooltip shows your name+rating instead.
; Default: false
debug_charname=false
"""


# the old hardcoded default; empty now means auto-detect from the running game
LEGACY_XML_DIRS_DEFAULT = "../../data/A000/, ../option"

# Older configs used these keys. On sync their value is copied to the current
# key (first entry) before the old line is dropped.
CONFIG_KEY_ALIASES = {
    ("config", "charshow"): (
        ("config", "charshow"),
        ("config", "showchar"),
        ("debug", "debug_charshow"),
        ("debug", "charshow"),
    ),
    ("debug", "debug_charname"): (
        ("debug", "debug_charname"),
        ("debug", "debug_charshow"),
    ),
}

_CONFIG_SECTION_RE = re.compile(r"^\s*\[([^\]]+)\]\s*$")
_CONFIG_KEY_RE = re.compile(r"^\s*([A-Za-z0-9_]+)\s*=\s*(.*?)\s*$")
_CONFIG_COMMENTED_KEY_RE = re.compile(r"^\s*;\s*([A-Za-z0-9_]+)\s*=\s*(.*?)\s*$")


def _config_items(template):
    """splits the default config into sections, keys and verbatim lines"""
    items = []
    section = None
    for line in template.splitlines():
        match = _CONFIG_SECTION_RE.match(line)
        if match:
            section = match.group(1).strip().lower()
            items.append(("section", section, None, None))
            continue

        if line.lstrip().startswith(";"):
            match = _CONFIG_COMMENTED_KEY_RE.match(line)
            if match:
                items.append(("optional", section, match.group(1).lower(), match.group(2)))
            else:
                items.append(("raw", None, None, line))
            continue

        if not line.strip():
            items.append(("raw", None, None, line))
            continue

        match = _CONFIG_KEY_RE.match(line)
        if match and section is not None:
            items.append(("key", section, match.group(1).lower(), match.group(2)))
        else:
            items.append(("raw", None, None, line))
    return items


def _read_config_values(path):
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    with open(path, "r", encoding="utf-8") as handle:
        parser.read_file(handle)

    values = {}
    for section in parser.sections():
        for key, value in parser._sections.get(section, {}).items():
            if key != "__name__":
                values[(section.lower(), key.lower())] = value
    return values


def _pick_config_value(section, key, default, values):
    for source in CONFIG_KEY_ALIASES.get((section, key), ((section, key),)):
        if source in values:
            return values[source]
    return default


def sync_config(path="config.ini", template=DEFAULT_CONFIG):
    """rewrites config.ini from the template, keeping known values"""
    with open(path, "r", encoding="utf-8") as handle:
        old_text = handle.read()

    values = _read_config_values(path)
    items = _config_items(template)

    lines = []
    added = []
    for kind, section, key, value in items:
        if kind == "section":
            lines.append(f"[{section}]")
        elif kind == "raw":
            lines.append(value)
        elif kind == "key":
            aliases = CONFIG_KEY_ALIASES.get((section, key), ((section, key),))
            if (section, key) not in values and not any(source in values for source in aliases):
                added.append(key)
            current = _pick_config_value(section, key, value, values)
            if (section, key) == ("config", "xml_dirs") \
                    and current.strip() == LEGACY_XML_DIRS_DEFAULT:
                current = ""
            lines.append(f"{key}={current}")
        elif kind == "optional":
            if (section, key) in values:
                current = values[(section, key)]
                if (section, key) == ("config", "xml_dirs") \
                        and current.strip() == LEGACY_XML_DIRS_DEFAULT:
                    current = ""
                if (section, key) in (("config", "version"), ("config", "xml_dirs")) \
                        and not current.strip():
                    lines.append(f";{key}={value}")
                else:
                    lines.append(f"{key}={current}")
            else:
                # keep the commented-out line and its default
                lines.append(f";{key}={value}")

    template_keys = {(section, key) for kind, section, key, _ in items
                     if kind in ("key", "optional")}
    alias_keys = {source for sources in CONFIG_KEY_ALIASES.values() for source in sources}
    removed = sorted(f"{section}.{key}" for section, key in values
                     if (section, key) not in template_keys and (section, key) not in alias_keys)

    new_text = "\n".join(lines).rstrip("\n") + "\n"
    if new_text == old_text:
        return False

    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(new_text)

    notes = []
    if added:
        notes.append("added: " + ", ".join(dict.fromkeys(added)))
    if removed:
        notes.append("removed: " + ", ".join(removed))
    suffix = " (" + "; ".join(notes) + ")" if notes else ""
    print(f"[*] Updated config.ini{suffix}")
    return True


def load_config():
    config_path = "config.ini"
    
    if not os.path.exists(config_path):
        try:
            with open(config_path, "w", encoding="utf-8", newline="\n") as f:
                f.write(DEFAULT_CONFIG)
            print("[*] Created default config.ini file.")
        except Exception as e:
            print(f"[!] Error creating config.ini: {e}")
    else:
        try:
            sync_config(config_path)
        except Exception as e:
            print(f"[!] Could not update config.ini: {e}")

    config = configparser.ConfigParser(interpolation=None)
    config.read(config_path, encoding="utf-8")
    
    return {
        "version": config.get("config", "version", fallback=""),
        "custom_name_enabled": config.has_option("config", "custom_name"),
        "custom_name": config.get("config", "custom_name", fallback="Guest"),
        "profile_button_enabled": config.has_option("config", "profile_service"),
        "profile_service": config.get("config", "profile_service", fallback="aquadx"),
        "profile_id": config.get("config", "profile_id", fallback=""),
        "xml_dirs": _split_path_list(
            "" if config.get("config", "xml_dirs", fallback="").strip() == LEGACY_XML_DIRS_DEFAULT
            else config.get("config", "xml_dirs", fallback="")),
        "auto_inject": config.getboolean("config", "auto_inject", fallback=True),
        "client_id": config.get("config", "client_id", fallback=CLIENT_ID),
        "fallback_image_url": config.get("config", "fallback_image_url", fallback=""),
        "jacket_images_url": config.get("config", "jacket_images_url",
                                        fallback=DEFAULT_JACKET_IMAGES_URL),
        "chara_images_url": config.get("config", "chara_images_url",
                                       fallback=DEFAULT_CHARA_IMAGES_URL),
        "debug_menu_song": config.getboolean("debug", "debug_menu_song", fallback=False),
        "debug_window": config.getboolean("debug", "debug_window", fallback=False),
        "debug_windowsec": config.getint("debug", "debug_windowsec", fallback=2000),
        "debug_windowlog": config.getboolean("debug", "debug_windowlog", fallback=False),
        # legacy debug_charshow drove image+tooltips; still honored
        "charshow": _first_bool(config,
                                ("config", "charshow"),
                                ("config", "showchar"),
                                ("debug", "debug_charshow"),
                                ("debug", "charshow"),
                                default=True),
        # old name: debug_charshow
        "debug_charname": _first_bool(config,
                                      ("debug", "debug_charname"),
                                      ("debug", "debug_charshow"),
                                      default=False)
    }

# arcade-songs' own dataset first; github mirror only if the cdn fails
ZETARAKU_DATABASE_URLS = (
    "https://dp4p6x0xfi5o9.cloudfront.net/chunithm/data.json",
    "https://raw.githubusercontent.com/BlastoiseVeteran/arcade-songs-fetch/master/data/chunithm/data.json",
)


def load_zetaraku_database():
    print("[*] Fetching automated jacket database from arcade-songs.zetaraku.dev...")
    data = None
    for url in ZETARAKU_DATABASE_URLS:
        try:
            r = requests.get(url, timeout=30)
            if r.status_code != 200:
                print(f"[!] {url} returned HTTP {r.status_code}")
                continue
            payload = r.json()
            if payload.get("songs"):
                data = payload
                break
        except Exception as e:
            print(f"[!] {url} failed: {e}")

    if not data:
        print("[!] Could not load the automated jacket database.")
        return {}

    try:
        zeta_db = {}

        def index_song(song, overwrite):
            image_name = song.get("imageName")
            if not image_name:
                return

            url = f"https://dp4p6x0xfi5o9.cloudfront.net/chunithm/img/cover/{image_name}"
            # Music.xml only has the plain title, so index WE variants too
            keys = {song.get("songId"), song.get("title")}
            for key in list(keys):
                if key and key.startswith("(WE) "):
                    keys.add(key[5:])
            for key in keys:
                if key and (overwrite or key not in zeta_db):
                    zeta_db[key] = url

        songs = data.get("songs", [])
        # std first; a WE arrangement must not replace the normal jacket
        for song in songs:
            if not str(song.get("songId", "")).startswith("(WE) "):
                index_song(song, True)
        for song in songs:
            if str(song.get("songId", "")).startswith("(WE) "):
                index_song(song, False)

        print(f"[+] Loaded {len(zeta_db)} jacket URLs from automated database "
              f"({len(songs)} songs).")
        return zeta_db

    except Exception as e:
        print(f"[!] Fatal error parsing database: {e}")
        return {}

# generated next to the script; delete it to force a full xml rescan
XML_CACHE_FILE = "xml_cache.json"
XML_CACHE_VERSION = 1
XML_CACHE_TTL = 7 * 24 * 60 * 60


def _dir_mtime(path):
    try:
        return os.stat(path).st_mtime_ns
    except OSError:
        return 0


def _xml_cache_stamp(directories):
    """cheap sentinel: xml roots plus their immediate version/music folders"""
    stamp = []
    for directory in directories:
        root = os.path.abspath(directory)
        paths = [root]
        try:
            with os.scandir(root) as entries:
                for entry in entries:
                    if entry.is_dir():
                        paths.append(entry.path)
                        paths.append(os.path.join(entry.path, "music"))
                        paths.append(os.path.join(entry.path, "chara"))
        except OSError:
            pass
        for path in paths:
            stamp.append([path, _dir_mtime(path)])
    return stamp


def _xml_cache_path():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), XML_CACHE_FILE)


def _load_xml_cache(stamp):
    try:
        with open(_xml_cache_path(), "r", encoding="utf-8") as handle:
            data = json.load(handle)
        if data.get("version") != XML_CACHE_VERSION or data.get("stamp") != stamp:
            return None
        if time.time() - float(data.get("built", 0)) > XML_CACHE_TTL:
            return None
        songs = {}
        for key, value in data["songs"].items():
            levels = value.get("levels")
            if isinstance(levels, dict):
                value["levels"] = {int(level): text for level, text in levels.items()}
            songs[int(key)] = value
        chara = {int(key): value for key, value in data["chara"].items()}
        return songs, chara
    except Exception:
        return None


def _save_xml_cache(stamp, songs, chara):
    payload = {
        "version": XML_CACHE_VERSION,
        "stamp": stamp,
        "built": int(time.time()),
        "songs": songs,
        "chara": chara,
    }
    path = _xml_cache_path()
    try:
        temporary = path + ".tmp"
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, separators=(",", ":"))
        os.replace(temporary, path)
    except Exception as e:
        print(f"[!] Could not write XML cache: {e}")


def load_song_database(directories):
    song_db = {}
    count = 0
    for directory in directories:
        if not os.path.exists(directory):
            continue
        print(f"[*] Scanning '{directory}' for Music.xml files...")
        for root_dir, _, files in os.walk(directory):
            for file in files:
                if file.lower() == "music.xml":
                    file_path = os.path.join(root_dir, file)
                    try:
                        tree = ET.parse(file_path)
                        root = tree.getroot()
                        if root.tag == "MusicData":
                            name_elem = root.find("name")
                            artist_elem = root.find("artistName")
                            if name_elem is not None:
                                song_id = int(name_elem.find("id").text)
                                title = name_elem.find("str").text or "Unknown Track"
                                artist = artist_elem.find("str").text if artist_elem is not None else "Unknown Artist"
                                # WE type kanji; std entries use id -1 / "Invalid"
                                we_tag = ""
                                we_tag_elem = root.find("worldsEndTagName")
                                if we_tag_elem is not None:
                                    tag_id_elem = we_tag_elem.find("id")
                                    tag_str_elem = we_tag_elem.find("str")
                                    if tag_str_elem is not None and tag_str_elem.text:
                                        tag = tag_str_elem.text.strip()
                                        tag_id_text = (tag_id_elem.text or "").strip() \
                                            if tag_id_elem is not None else ""
                                        if tag and tag.lower() != "invalid" \
                                                and not tag_id_text.startswith("-"):
                                            we_tag = tag
                                
                                levels = {}
                                fumens = root.find("fumens")
                                if fumens is not None:
                                    for fumen in fumens.findall("MusicFumenData"):
                                        type_elem = fumen.find("type")
                                        if type_elem is not None:
                                            diff_id_elem = type_elem.find("id")
                                            if diff_id_elem is not None and diff_id_elem.text.isdigit():
                                                d_id = int(diff_id_elem.text)
                                                level_elem = fumen.find("level")
                                                level_dec_elem = fumen.find("levelDecimal")

                                                level_text = (level_elem.text or "").strip() if level_elem is not None else ""
                                                if level_text and not level_text.isdigit():
                                                    # WE levels are text, not numbers
                                                    levels[d_id] = level_text
                                                elif level_text.isdigit() and int(level_text) > 0:
                                                    lvl = level_text
                                                    lvl_dec = int(level_dec_elem.text) if (level_dec_elem is not None and level_dec_elem.text.isdigit()) else 0
                                                    if lvl_dec >= 50:
                                                        lvl += "+"
                                                    levels[d_id] = lvl

                                song_db[song_id] = {"title": title, "artist": artist, "levels": levels,
                                                    "we_tag": we_tag or None}
                                count += 1
                    except Exception:
                        continue
    print(f"[+] Loaded {count} local XML charts into the database.")
    return song_db

def load_chara_database(directories):
    chara_db = {}
    count = 0
    for directory in directories:
        if not os.path.exists(directory):
            continue
        print(f"[*] Scanning '{directory}' for Chara.xml files...")
        for root_dir, _, files in os.walk(directory):
            for file in files:
                if file.lower() == "chara.xml":
                    file_path = os.path.join(root_dir, file)
                    try:
                        tree = ET.parse(file_path)
                        root = tree.getroot()
                        if root.tag == "CharaData":
                            name_elem = root.find("name")
                            img_elem = root.find("defaultImages")
                            if name_elem is not None:
                                id_node = name_elem.find("id")
                                str_node = name_elem.find("str")
                                if id_node is not None and id_node.text:
                                    c_id = int(id_node.text.strip())
                                    name_str = str_node.text.strip() if (str_node is not None and str_node.text) else "Unknown Character"
                                    img_str = img_elem.find("str").text.strip() if (img_elem is not None and img_elem.find("str") is not None and img_elem.find("str").text) else ""
                                    chara_db[c_id] = {"name": name_str, "image": img_str}
                                    count += 1
                    except Exception:
                        continue
    print(f"[+] Loaded {count} local XML characters into the database.")
    return chara_db


def load_cached_databases(directories):
    """songs + characters from xml_cache.json, None when it is missing/stale"""
    cached = _load_xml_cache(_xml_cache_stamp(directories))
    if not cached:
        return None
    songs, chara = cached
    print(f"[+] Loaded {len(songs)} charts and {len(chara)} characters from cache.")
    return songs, chara


def load_local_databases(directories):
    """songs + characters, from xml_cache.json when the folders look unchanged"""
    cached = load_cached_databases(directories)
    if cached:
        return cached

    songs = load_song_database(directories)
    chara = load_chara_database(directories)
    _save_xml_cache(_xml_cache_stamp(directories), songs, chara)
    return songs, chara

class DllInjector:
    """runs the bundled injector when the pipe is missing."""

    ALREADY_LOADED = 2
    NOT_RUNNING = 3
    BOOTING = 7

    def __init__(self, enabled=True, interval=1.0):
        base_dir = os.path.dirname(os.path.abspath(__file__))
        self.exe_path = os.path.join(base_dir, INJECTOR_NAME)
        self.dll_path = os.path.join(base_dir, HOOK_DLL_NAME)
        self.interval = interval
        self._next_attempt = 0.0
        self._last_code = None
        self.enabled = bool(enabled)
        self.missing = False

        if self.enabled and not (os.path.exists(self.exe_path) and os.path.exists(self.dll_path)):
            self.enabled = False
            self.missing = True

    def poll(self, force=False):
        if not self.enabled:
            return

        now = time.monotonic()
        if not force and now < self._next_attempt:
            return
        self._next_attempt = now + self.interval

        try:
            result = subprocess.run(
                [self.exe_path, "--ready", PROCESS_NAME, self.dll_path],
                capture_output=True, text=True, timeout=15,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except Exception as e:
            if self._last_code != "error":
                print(f"[!] Auto-inject failed: {e}")
                self._last_code = "error"
            return

        code = result.returncode
        output = (result.stdout or "").strip()

        if code == 0:
            print(f"[+] {output or 'Injected ' + HOOK_DLL_NAME}")
        elif code in (self.ALREADY_LOADED, self.BOOTING):
            pass  # already loaded or still booting
        elif code == self.NOT_RUNNING:
            if self._last_code != self.NOT_RUNNING:
                print(f"[*] {PROCESS_NAME} is not running yet - will inject as soon as it starts.")
        else:
            if self._last_code != code:
                print(f"[!] Auto-inject failed ({code}): {output or 'no output'}")
        self._last_code = code

class GameStatePipe:
    """reads the dll\'s newline json and reconnects on its own."""

    def __init__(self, pipe_name=PIPE_NAME, reconnect_delay=0.5, stale_after=15.0):
        self.pipe_name = pipe_name
        self.reconnect_delay = reconnect_delay
        self.stale_after = stale_after

        self._lock = threading.Lock()
        self._snapshot = None
        self._connected = False
        self._last_rx = 0.0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._reader, name="chunirpc-pipe", daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()

    @property
    def connected(self):
        with self._lock:
            return self._connected and (time.monotonic() - self._last_rx) <= self.stale_after

    def latest(self):
        with self._lock:
            if not self._connected:
                return None
            if time.monotonic() - self._last_rx > self.stale_after:
                return None
            return dict(self._snapshot) if self._snapshot else None

    def _reader(self):
        while not self._stop.is_set():
            connected_now = False
            try:
                with open(self.pipe_name, "rb", buffering=0) as pipe:
                    connected_now = True
                    self._mark_connected()
                    print(f"[+] Connected to {self.pipe_name}")

                    while not self._stop.is_set():
                        raw = pipe.readline()
                        if not raw:
                            break
                        self._handle_line(raw)
            except (FileNotFoundError, OSError):
                pass
            finally:
                if connected_now or self._is_connected():
                    self._mark_disconnected()
                    print("[!] Game closed (pipe disconnected). Waiting for it to reopen...")
                self._stop.wait(self.reconnect_delay)

    def _handle_line(self, raw):
        try:
            payload = json.loads(raw.decode("utf-8", errors="replace"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return
        if not isinstance(payload, dict):
            return

        with self._lock:
            self._snapshot = payload
            self._last_rx = time.monotonic()
            self._connected = True

    def _mark_connected(self):
        with self._lock:
            self._connected = True
            self._last_rx = time.monotonic()

    def _mark_disconnected(self):
        with self._lock:
            self._connected = False
            self._snapshot = None

    def _is_connected(self):
        with self._lock:
            return self._connected

def _as_int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default

def build_profile_buttons(config):
    if not config.get("profile_button_enabled", False):
        return None

    service = str(config.get("profile_service") or "aquadx").lower()
    profile_id = config.get("profile_id", "")
    if not profile_id:
        return None

    if service == "aquadx":
        return [{"label": "AquaDX Profile", "url": f"https://aquadx.net/u/{profile_id}"}]

    return [{"label": f"{service.capitalize()} Profile", "url": f"https://{service}.net/u/{profile_id}"}]

def acquire_single_instance():
    """handle, False if already running, None if unavailable."""
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.CreateMutexW.restype = wintypes.HANDLE

        handle = kernel32.CreateMutexW(None, False, "Local\\ChuniRPC.SingleInstance")
        if not handle:
            return None
        if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
            kernel32.CloseHandle(handle)
            return False
        return handle
    except Exception:
        return None

def _process_alive(pid):
    try:
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        handle = kernel32.OpenProcess(0x00100000, False, int(pid))  # SYNCHRONIZE
        if not handle:
            return False
        try:
            kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
            kernel32.WaitForSingleObject.restype = ctypes.c_ulong
            return kernel32.WaitForSingleObject(handle, 0) == 0x102  # WAIT_TIMEOUT
        finally:
            kernel32.CloseHandle(ctypes.c_void_p(handle))
    except Exception:
        return True

def _stop_process(proc):
    try:
        if proc is not None and proc.poll() is None:
            proc.terminate()
    except Exception:
        pass

def run_debug_window(parent_pid=None):
    # 5f: purple bg, white text
    os.system('color 5F')
    
    config = configparser.ConfigParser()
    config.read("config.ini", encoding="utf-8")
    sleep_sec = config.getint("debug", "debug_windowsec", fallback=2000) / 1000.0
    debug_windowlog = config.getboolean("debug", "debug_windowlog", fallback=False)
    
    base_title = f"Debug - ChuniRPC v{APP_VERSION}" + (" (Logging Mode)" if debug_windowlog else "")
    os.system(f'title {base_title}')
    
    paused = False
    while True:
        if parent_pid is not None and not _process_alive(parent_pid):
            break

        if msvcrt.kbhit():
            key = msvcrt.getch()
            if key in (b'\r', b'\n'):
                paused = not paused
                os.system(f'title {base_title} {"[Paused]" if paused else ""}'.strip())
        
        if not paused:
            try:
                with open("debug_state.json", "r", encoding="utf-8") as f:
                    data = json.load(f)
                
                if not debug_windowlog:
                    os.system('cls')
                    
                print(f"Name: {data.get('name')}")
                print(f"    Overridden by cfg?: {data.get('overridden')}")
                print(f"Rating: {data.get('rating')}")
                print(f"Game/Menu Status: {data.get('status')}")
                print(f"Character ID: {data.get('chara_id')}")
                print(f"Character Name: {data.get('chara_name')}")  
                print(f"Character URL: {data.get('chara_url')}")
                print(f"Song ID: {data.get('song_id')}")
                print(f"Song Name: {data.get('song_name')}")
                print(f"Song Artist: {data.get('song_artist')}")
                print(f"Jacket URL: {data.get('jacket_url')}\n")
            except Exception:
                pass 
        
        time.sleep(sleep_sec)

def main():
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    if len(sys.argv) > 1 and sys.argv[1] == "--debug":
        parent_pid = None
        if len(sys.argv) > 2 and sys.argv[2].isdigit():
            parent_pid = int(sys.argv[2])
        run_debug_window(parent_pid)
        return

    instance_guard = acquire_single_instance()
    if instance_guard is False:
        print("[!] ChuniRPC is already running in another window.")
        time.sleep(2)
        return

    # 1e: dark blue bg, yellow text
    os.system('color 1E')
    os.system(f'title Main Log - ChuniRPC v{APP_VERSION}')

    config = load_config()
    raw_xml_dirs = config.get("xml_dirs") or []
    user_xml_dirs = resolve_xml_dirs(raw_xml_dirs)
    print(f"[*] XML dirs: {', '.join(user_xml_dirs) or 'auto (waiting for chusanApp.exe)'}")
    for directory in user_xml_dirs:
        if not os.path.isdir(directory):
            print(f"[!] XML dir not found: {directory}")
    chara_template = str(config.get("chara_images_url") or "")
    jacket_template = str(config.get("jacket_images_url") or "")

    configured_version = str(config.get("version") or "").strip()
    version = resolve_version(configured_version)
    game_process = find_game_process_path()
    detected_version = read_install_version(game_process) if (
        game_process and os.path.isfile(game_process)) else None
    if detected_version:
        if version is None:
            version = detected_version
        elif VERSION_IMAGE_SIZES.get(version) != VERSION_IMAGE_SIZES.get(detected_version):
            print(f"[!] config version '{configured_version}' does not match this install; "
                  f"using {detected_version}")
            version = detected_version
    game_name = GAME_NAMES.get(version)
    game_image_name = GAME_IMAGE_NAMES.get(version)
    configured_fallback = str(config.get("fallback_image_url") or "")

    if config.get("debug_window", False):
        print("[*] Launching Debug Window...")
        debug_window = subprocess.Popen(
            [sys.executable, sys.argv[0], "--debug", str(os.getpid())],
            creationflags=subprocess.CREATE_NEW_CONSOLE)
        atexit.register(_stop_process, debug_window)

    if configured_fallback:
        initial_fallback = configured_fallback
    elif game_image_name:
        initial_fallback = GAME_IMAGE_URLS[0].format(name=game_image_name)
    else:
        initial_fallback = DEFAULT_LARGE_IMAGE

    activity_name = game_name or APP_NAME
    client_id = str(config.get("client_id") or CLIENT_ID)
    runtime = {
        "version": version,
        "game_exe": game_process,
        "game_name": game_name,
        "game_image_name": game_image_name,
        "activity_name": activity_name,
        "fallback_image": initial_fallback,
        "game_image_missing": False,
        "xml_dirs": user_xml_dirs,
        "xml_generation": 0,
        "song_db": {},
        "chara_db": {},
        "zeta_db": {},
        "chara_icon_ids": None,
        "chara_assets_ok": True,
        "jacket_icon_ids": None,
        "jacket_assets_ok": True,
        "asset_retry_running": False,
        "manifest_pending": 2,
    }
    manifest_lock = threading.Lock()

    injector = DllInjector(enabled=config.get("auto_inject", True))
    if injector.enabled:
        print(f"[*] Auto-inject enabled ({INJECTOR_NAME}).")
    elif config.get("auto_inject", True) and injector.missing:
        print(f"[!] {INJECTOR_NAME} is missing; inject {HOOK_DLL_NAME} manually.")

    profile_buttons = build_profile_buttons(config)
    profile_url = profile_buttons[0]["url"] if profile_buttons else ""
    if profile_buttons:
        print(f"[+] Profile button: {profile_buttons[0]['label']} -> {profile_url}")

    print(f"[*] Activity name: {activity_name}")
    print(f"[*] Large image tooltip: {APP_NAME} {APP_VERSION}")
    print(f"[*] Menu image: {initial_fallback}")

    print(f"[*] Waiting for chunirpc_hook.dll on {PIPE_NAME} ...")
    bridge = GameStatePipe()
    bridge.start()

    def start_xml_load(directories):
        runtime["xml_generation"] += 1
        generation = runtime["xml_generation"]
        cached = load_cached_databases(directories)
        if cached:
            runtime["song_db"], runtime["chara_db"] = cached
            return

        def worker():
            try:
                songs, chara = load_local_databases(directories)
                if runtime["xml_generation"] == generation:
                    runtime["song_db"] = songs
                    runtime["chara_db"] = chara
            except Exception as error:
                print(f"[!] XML load failed: {error}")

        threading.Thread(target=worker, daemon=True).start()

    def load_zeta_worker():
        try:
            runtime["zeta_db"] = load_zetaraku_database()
        except Exception as error:
            print(f"[!] Jacket database failed: {error}")

    def load_manifest_worker(kind, template):
        try:
            ids, ok = load_asset_ids(template)
        except Exception:
            ids, ok = None, False
        runtime[f"{kind}_icon_ids"] = ids
        runtime[f"{kind}_assets_ok"] = ok
        if ids is not None:
            label = "Character icon" if kind == "chara" else "Jacket"
            print(f"[+] {label} manifest: {len(ids)} ids.")
        with manifest_lock:
            runtime["manifest_pending"] -= 1
            if runtime["manifest_pending"] == 0 and not (
                    runtime["chara_assets_ok"] and runtime["jacket_assets_ok"]):
                print("[!] Asset host unreachable - using the Discord application assets.")

    def check_menu_art(name):
        url = first_asset_url(GAME_IMAGE_URLS, name=name)
        if configured_fallback or runtime["game_image_name"] != name:
            return
        if url:
            if runtime["fallback_image"] != url:
                runtime["fallback_image"] = url
                print(f"[*] Menu image: {url}")
        else:
            runtime["fallback_image"] = DEFAULT_LARGE_IMAGE
            runtime["game_image_missing"] = True
            print(f"[!] Version artwork unavailable - using {DEFAULT_LARGE_IMAGE}.")

    def refresh_assets():
        try:
            chara_ids, chara_ok = load_asset_ids(chara_template)
            jacket_ids, jacket_ok = load_asset_ids(jacket_template)
            runtime["chara_icon_ids"] = chara_ids
            runtime["chara_assets_ok"] = chara_ok
            runtime["jacket_icon_ids"] = jacket_ids
            runtime["jacket_assets_ok"] = jacket_ok
            if chara_ok and jacket_ok:
                print("[+] Asset host reachable again.")
            if runtime["game_image_missing"] and runtime["game_image_name"]:
                url = first_asset_url(GAME_IMAGE_URLS, name=runtime["game_image_name"])
                if url:
                    runtime["fallback_image"] = url
                    runtime["game_image_missing"] = False
                    print("[+] Version artwork available again.")
        finally:
            runtime["asset_retry_running"] = False

    def apply_version(detected):
        current = runtime["version"]
        if current is not None and VERSION_IMAGE_SIZES.get(current) == VERSION_IMAGE_SIZES.get(detected):
            return False
        if current is not None and configured_version:
            print(f"[!] config version '{configured_version}' does not match this install; "
                  f"using {detected}")
        runtime["version"] = detected
        runtime["game_name"] = GAME_NAMES.get(detected)
        runtime["game_image_name"] = GAME_IMAGE_NAMES.get(detected)
        runtime["activity_name"] = runtime["game_name"] or APP_NAME
        print(f"[*] Activity name: {runtime['activity_name']}")
        if not configured_fallback:
            if runtime["game_image_name"]:
                url = GAME_IMAGE_URLS[0].format(name=runtime["game_image_name"])
                runtime["fallback_image"] = url
                runtime["game_image_missing"] = False
                print(f"[*] Menu image: {url}")
                threading.Thread(target=check_menu_art,
                                 args=(runtime["game_image_name"],), daemon=True).start()
            else:
                runtime["fallback_image"] = DEFAULT_LARGE_IMAGE
                print(f"[*] Menu image: {DEFAULT_LARGE_IMAGE}")
        return True

    def handle_process_path(exe):
        changed = False
        runtime["game_exe"] = exe
        detected = read_install_version(exe)
        if detected:
            changed = apply_version(detected)
        resolved = resolve_xml_dirs(raw_xml_dirs)
        if resolved != runtime["xml_dirs"]:
            runtime["xml_dirs"] = resolved
            print(f"[*] XML dirs: {', '.join(resolved)}")
            start_xml_load(resolved)
        return changed

    start_xml_load(user_xml_dirs)
    threading.Thread(target=load_zeta_worker, daemon=True).start()
    threading.Thread(target=load_manifest_worker, args=("chara", chara_template), daemon=True).start()
    threading.Thread(target=load_manifest_worker, args=("jacket", jacket_template), daemon=True).start()
    if not configured_fallback and game_image_name:
        threading.Thread(target=check_menu_art, args=(game_image_name,), daemon=True).start()

    last_key = None
    last_state = None
    last_debug_json = None
    song_start_time = None
    timer_song_id = None
    was_connected = False
    last_chart = None
    last_name = None
    last_rating = None
    last_chara_id = None
    rpc = None
    next_discord_attempt = 0.0
    next_asset_check = 0.0
    next_version_check = 0.0
    discord_attempted = False
    discord_connected = False

    while True:
        if runtime["version"] is None and time.monotonic() >= next_version_check:
            next_version_check = time.monotonic() + 1.0
            exe = find_game_process_path()
            if exe and handle_process_path(exe):
                last_key = None

        # discord restarts; rebuild the socket
        if rpc is None and time.monotonic() >= next_discord_attempt:
            try:
                if not discord_attempted:
                    print("[*] Connecting to Discord...")
                candidate = Presence(client_id)
                candidate.connect()
                rpc = candidate
                last_key = None
                print("[+] Reconnected to Discord RPC." if discord_connected
                      else "[+] Connected to Discord RPC.")
                discord_connected = True
                discord_attempted = True
            except Exception:
                if not discord_attempted:
                    print("[!] Discord not detected. Retrying in 5 seconds...")
                discord_attempted = True
                next_discord_attempt = time.monotonic() + 5.0

        # retry images once a minute
        if (not runtime["chara_assets_ok"] or not runtime["jacket_assets_ok"]
                or runtime["game_image_missing"]) and time.monotonic() >= next_asset_check \
                and not runtime["asset_retry_running"]:
            next_asset_check = time.monotonic() + 60.0
            runtime["asset_retry_running"] = True
            threading.Thread(target=refresh_assets, daemon=True).start()

        snapshot = bridge.latest()

        if snapshot is None:
            exe = find_game_process_path()
            if exe:
                if runtime["game_exe"] != exe:
                    runtime["game_exe"] = exe
                    print(f"[*] Found {PROCESS_NAME} at {exe}")
                    if handle_process_path(exe):
                        last_key = None
                    injector.poll(force=True)
                else:
                    injector.poll()
            else:
                runtime["game_exe"] = None
            if was_connected:
                print("[!] No game state. Clearing Discord presence.")
                try:
                    rpc.clear()
                except Exception:
                    pass
                was_connected = False
                last_key = None
                last_state = None
                song_start_time = None
                timer_song_id = None
                last_chart = None
                last_name = None
                last_rating = None
                last_chara_id = None
            time.sleep(0.25)
            continue

        was_connected = True

        try:
            song_db = runtime["song_db"]
            chara_db = runtime["chara_db"]
            zeta_db = runtime["zeta_db"]
            fallback_image = runtime["fallback_image"]
            activity_name = runtime["activity_name"]
            chara_icon_ids = runtime["chara_icon_ids"]
            chara_assets_ok = runtime["chara_assets_ok"]
            jacket_icon_ids = runtime["jacket_icon_ids"]
            jacket_assets_ok = runtime["jacket_assets_ok"]
            state = str(snapshot.get("state") or STATE_IDLE).upper()
            if state not in (STATE_IDLE, STATE_BROWSING, STATE_PLAYING, STATE_RESULTS):
                state = STATE_IDLE

            song_id = _as_int(snapshot.get("song_id"))
            diff_id = _as_int(snapshot.get("diff_id"))
            chara_raw = snapshot.get("chara_id")
            chara_id = _as_int(chara_raw)
            chara_known = chara_raw is not None

            # chart object is rebuilt on play; carry the menu pick until idle
            if state == STATE_IDLE and song_id <= 0:
                last_chart = None
            elif song_id > 0:
                last_chart = (song_id, diff_id)
            elif state in (STATE_PLAYING, STATE_RESULTS) and last_chart:
                song_id, diff_id = last_chart

            if state != STATE_IDLE and song_id <= 0:
                state = STATE_IDLE

            # idle = card entry; don't leak prev player
            if state == STATE_IDLE:
                last_name = None
                last_rating = None
                last_chara_id = None

            read_name = str(snapshot.get("player_name") or "").strip()
            # a different name means a new session: drop the previous card's
            # chara/rating instead of carrying them into a guest (or back)
            if read_name and read_name != last_name:
                last_rating = None
                last_chara_id = None

            if config.get("custom_name_enabled", False):
                player_name = str(config.get("custom_name", "Guest"))[:16]
            else:
                player_name = read_name

            # name/rating also vanish with object
            if player_name:
                last_name = player_name
            elif last_name:
                player_name = last_name
            else:
                player_name = "Guest"

            # chara chain goes blank mid-chart; keep last id
            if chara_id > 0:
                last_chara_id = chara_id
            elif state in (STATE_PLAYING, STATE_RESULTS) and last_chara_id:
                chara_id = last_chara_id
                chara_known = True

            # no card yet: leave small slot empty
            profile_known = bool(config.get("custom_name_enabled")) or bool(read_name) \
                or bool(last_name)

            # 0.00 is a valid rating, null ACTUALLY means no rating
            rating = snapshot.get("rating")
            if isinstance(rating, (int, float)):
                last_rating = float(rating)
            elif last_rating is not None:
                rating = last_rating

            player_rating = f"{float(rating):.2f}" if isinstance(rating, (int, float)) else "0.00"

            tooltip_text = f"{player_name} [{player_rating}]"

            if state == STATE_PLAYING:
                if last_state != STATE_PLAYING or song_start_time is None or timer_song_id != song_id:
                    song_start_time = int(time.time())
                    timer_song_id = song_id
            else:
                song_start_time = None
                timer_song_id = None

            # id 0 is the penguin, still a valid lookup
            chara_info = chara_db.get(chara_id)
            chara_name_rpc = chara_info["name"] if chara_info else "Unknown Character"
            chara_name_debug = chara_info["name"] if chara_info else None

            song_info = song_db.get(song_id)
            if song_info:
                song_title = song_info.get("title")
                song_artist = song_info.get("artist")
            else:
                song_title = f"Song #{song_id}" if song_id > 0 else None
                song_artist = "CHUNITHM" if song_id > 0 else None

            diff_name = DIFFICULTY_MAP.get(diff_id, "PLAYING")
            if song_info:
                levels = song_info.get("levels", {})
                # WE has no numeric level; use the kanji tag
                level_str = song_info.get("we_tag") if diff_id == 5 else None
                if not level_str:
                    level_str = levels.get(diff_id) or levels.get(str(diff_id))
                if not level_str:
                    level_str = "\uff1f" if diff_id == 5 else "?"
            else:
                level_str = "\uff1f" if diff_id == 5 else "?"

            # zetaraku by title, then hosted by id, then fallback art
            jacket_url = zeta_db.get(song_title) if song_title else None
            if not jacket_url and jacket_assets_ok and jacket_template and song_id > 0 and (
                    jacket_icon_ids is None or song_id in jacket_icon_ids):
                jacket_url = jacket_template.replace("{id}", str(song_id))
            final_jacket_url = jacket_url if jacket_url else fallback_image

            if config.get("debug_window", False):
                debug_data = {
                    "name": player_name,
                    "overridden": "Yes" if config.get("custom_name_enabled") else "No",
                    "rating": player_rating,
                    "status": state,
                    "chara_id": chara_id if chara_known else None,
                    "chara_name": chara_name_debug,
                    "chara_url": None,
                    "song_id": song_id if song_id > 0 else None,
                    "song_name": song_title,
                    "song_artist": song_artist,
                    "jacket_url": final_jacket_url,
                }
                serialized = json.dumps(debug_data, ensure_ascii=False)
                if serialized != last_debug_json:
                    last_debug_json = serialized
                    try:
                        with open("debug_state.json", "w", encoding="utf-8") as f:
                            f.write(serialized)
                    except Exception:
                        pass

            # header is the game; tooltip names the client
            tool_text = f"{APP_NAME} {APP_VERSION}"

            if config.get("debug_charname", False) and profile_known:
                large_text = f"{tooltip_text} | {tool_text}"
            else:
                large_text = tool_text

            rpc_kwargs = {"large_image": fallback_image, "name": activity_name}
            if large_text:
                rpc_kwargs["large_text"] = large_text

            if profile_known:
                # charshow swaps the image; debug_charname moves name+rating to the tooltip
                chara_image_url = str(config.get("chara_images_url") or "")
                chara_portrait = None
                if config.get("charshow", True) and chara_known:
                    # portrait only when hosted; else the penguin asset
                    hosted = (chara_icon_ids is None or chara_id in chara_icon_ids)
                    if chara_image_url and chara_assets_ok and hosted:
                        chara_portrait = chara_image_url.replace("{id}", str(chara_id))

                rpc_kwargs["small_image"] = chara_portrait or DEFAULT_CHARA_ASSET

                if config.get("debug_charname", False):
                    rpc_kwargs["small_text"] = chara_name_rpc if chara_known else DEFAULT_CHARA_NAME
                else:
                    rpc_kwargs["small_text"] = tooltip_text

            if profile_buttons:
                rpc_kwargs["buttons"] = profile_buttons

            # portrait is in the key because the host can recover
            key = (
                state, song_id, diff_id, chara_known, chara_id, tooltip_text,
                song_title, diff_name, level_str, final_jacket_url,
                rpc_kwargs.get("name"), rpc_kwargs.get("large_image"),
                rpc_kwargs.get("small_image"), rpc_kwargs.get("small_text"),
                rpc_kwargs.get("large_text"),
            )
            if key == last_key:
                time.sleep(0.2)
                continue

            if state == STATE_IDLE:
                print(f"[>] Navigating Menus | {tooltip_text}")
                rpc_kwargs["details"] = "In Menus"

            elif state == STATE_BROWSING:
                print(f"[>] Browsing: {song_title} - {song_artist} | {tooltip_text}")
                rpc_kwargs["details"] = "In Menus"
                if config.get("debug_menu_song", False):
                    rpc_kwargs["state"] = f"{song_title} - {song_artist}"
                    if jacket_url:
                        rpc_kwargs["large_image"] = jacket_url

            elif state == STATE_PLAYING:
                print(f"[>] Playing: {song_title} - {song_artist} | {diff_name} [{level_str}] | {tooltip_text}")
                details = f"Playing {song_title} - {song_artist}"
                if len(details) > DISCORD_TEXT_LIMIT:
                    # drop artist first, then clip the title
                    details = f"Playing {song_title}"
                rpc_kwargs["details"] = _clip(details)
                rpc_kwargs["state"] = f"{diff_name} [{level_str}]"
                rpc_kwargs["start"] = song_start_time
                if jacket_url:
                    rpc_kwargs["large_image"] = jacket_url

            else:  # STATE_RESULTS
                print(f"[>] Results: {song_title} - {diff_name} [{level_str}] | {tooltip_text}")
                rpc_kwargs["details"] = "Viewing Results"
                rpc_kwargs["state"] = f"{song_title} - {diff_name} [{level_str}]"
                if jacket_url:
                    rpc_kwargs["large_image"] = jacket_url

            for field in ("details", "state", "large_text", "small_text"):
                if field in rpc_kwargs:
                    rpc_kwargs[field] = _clip(rpc_kwargs[field])

            if rpc is None:
                time.sleep(0.2)
                continue

            try:
                rpc.update(**rpc_kwargs)
                last_key = key
                last_state = state
            except Exception as e:
                print(f"[!] Discord update failed: {e}")
                try:
                    rpc.close()
                except Exception:
                    pass
                rpc = None
                next_discord_attempt = time.monotonic() + 5.0
                last_key = None

        except Exception as e:
            print(f"[!] RPC/Loop Runtime Error: {e}")

        time.sleep(0.2)

if __name__ == "__main__":
    main()
