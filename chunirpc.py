# ChuniRPC by BlastoiseVeteran
# Version 0.1.0, released YYYY-MM-DD
# Read the README for more info.

import os
import sys
import time
import json
import atexit
import threading
import requests
import subprocess
import configparser
import msvcrt
import xml.etree.ElementTree as ET
from pypresence import Presence

# A console that cannot encode Japanese must never break the update loop (e.g.
# `python chunirpc.py > log.txt` on an English Windows install).
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(errors="replace")
    except Exception:
        pass

# --- CONFIGURATION ---
CLIENT_ID = "1537573654798274570"

# State server hosted by chunirpc_hook.dll (injected into chusanApp.exe).
PIPE_NAME = r"\\.\pipe\chunirpc"
PROCESS_NAME = "chusanApp.exe"
HOOK_DLL_NAME = "chunirpc_hook.dll"
INJECTOR_NAME = "chunirpc_inject.exe"

# Discord application asset keys used when no URL is available. Upload the
# images as "chunithm" and "penguin" in the Discord developer portal.
DEFAULT_LARGE_IMAGE = "chunithm"
DEFAULT_CHARA_ASSET = "penguin"

APP_NAME = "ChuniRPC"
APP_VERSION = "0.1.0"

# Built-in image databases, used when the config keys are commented out.
DEFAULT_JACKET_IMAGES_URL = (
    "https://cdn.jsdelivr.net/gh/BlastoiseVeteran/chunirpc-asset-db@main/jacket/{id}.jpg"
)
DEFAULT_CHARA_IMAGES_URL = (
    "https://cdn.jsdelivr.net/gh/BlastoiseVeteran/chunirpc-asset-db@main/chara/{id}.png"
)

# Menu / no-jacket large image for a supported version. jsDelivr caches newly
# pushed files for a while, so the raw GitHub URL is the fallback.
GAME_IMAGE_URLS = (
    "https://cdn.jsdelivr.net/gh/BlastoiseVeteran/chunirpc-asset-db@main/game/{version}.png",
    "https://raw.githubusercontent.com/BlastoiseVeteran/chunirpc-asset-db/main/game/{version}.png",
)

# Game name shown in the large image tooltip. Only versions the DLL supports
# have an entry; anything else omits the game name from the tooltip.
GAME_NAMES = {
    "2.50": "CHUNITHM Mate",
    "2.47": "CHUNITHM X-VERSE-X",
}

# States reported by the DLL.
STATE_IDLE = "IDLE"
STATE_BROWSING = "BROWSING_MENUS"
STATE_PLAYING = "PLAYING_CHART"
STATE_RESULTS = "RESULTS"

DIFFICULTY_MAP = {
    0: "BASIC", 1: "ADVANCED", 2: "EXPERT",
    3: "MASTER", 4: "ULTIMA", 5: "WORLD'S END"
}

# Id 0 is the default character; this is its name when the XML db has no entry.
DEFAULT_CHARA_NAME = "\u30c1\u30e5\u30a6\u30cb\u30da\u30f3\u30ae\u30f3"  # ãƒãƒ¥ã‚¦ãƒ‹ãƒšãƒ³ã‚®ãƒ³
DISCORD_TEXT_LIMIT = 128


def _clip(text, limit=DISCORD_TEXT_LIMIT):
    """Discord rejects/truncates details, state and tooltips past 128 chars."""
    if text is None:
        return None
    text = str(text)
    return text if len(text) <= limit else text[:limit - 1] + "\u2026"


def asset_url_available(url):
    """True when Discord will be able to fetch the image right now."""
    try:
        response = requests.head(url, timeout=10, allow_redirects=True)
        if response.status_code == 405:  # HEAD not allowed
            response = requests.get(url, timeout=10, stream=True)
            response.close()
        return response.status_code == 200
    except Exception:
        return False


def first_asset_url(templates, **values):
    """First template that resolves to an existing file, or None."""
    for template in templates:
        url = template.format(**values)
        if asset_url_available(url):
            return url
    return None


def load_asset_ids(base_url):
    """Returns (ids, reachable).

    `ids` is the set of hosted ids, or None when there is no manifest (in which
    case every id is assumed to exist). `reachable` is False when the host could
    not be contacted at all, which lets the caller use the Discord application
    assets instead of dead URLs while GitHub/CDN is down.
    """
    if not base_url or "{id}" not in base_url:
        return None, True
    try:
        manifest_url = base_url.rsplit("/", 1)[0] + "/manifest.json"
        response = requests.get(manifest_url, timeout=10)
        if response.status_code != 200:
            return None, True  # host answered, just no manifest
        payload = response.json()
        if not isinstance(payload, dict):
            return None, True
        return {int(key) for key in payload.keys()}, True
    except Exception:
        return None, False

def _first_bool(config, *options, default=False):
    """First option that exists wins; keeps old config keys working."""
    for section, option in options:
        if config.has_option(section, option):
            return config.getboolean(section, option)
    return default


def _split_path_list(raw):
    """Split a config directory list into normalised paths.

    Commas, semicolons and newlines separate entries (Windows PATH style).
    Entries may be quoted, so spaces and separators inside them are kept, and
    both `"C:\\dir"` and `'C:\\dir'` work. Relative, absolute, `~` and
    `%VAR%` paths are all accepted.
    """
    if not raw:
        return []

    # Split on separators that are not inside quotes.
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

        # `"C:\a b" "D:\c"` on one line: split the quoted tokens apart.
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

    # Drop duplicates (case-insensitive on Windows) but keep the order.
    unique = []
    seen = set()
    for path in paths:
        key = path.lower()
        if key not in seen:
            seen.add(key)
            unique.append(path)
    return unique


DEFAULT_CONFIG = """[config]
; The CHUNITHM version. Selects the memory-chain table in chunirpc_hook.dll.
; Valid options: 2.50, 2.47
version=2.50

; Inject chunirpc_hook.dll into chusanApp.exe automatically when the game is
; running but the pipe is not. Requires chunirpc_inject.exe.
; Default: true
auto_inject=true

; Comma-, semicolon- or newline-separated list of directories to search for
; .xml/Option files. Quotes are allowed for paths with spaces.
; Default: ../../data/A000/, ../option
xml_dirs=../../data/A000/, ../option

; Uncomment this to override the name in the large image tooltip with
; a custom name. Maximum of 16 characters.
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

[debug]
; Set state field to show what song you're hovering over in the menus,
; as well as change the big image key to the jacket.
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
debug_charname=false
"""


def load_config():
    config_path = "config.ini"
    
    if not os.path.exists(config_path):
        try:
            # Ship configexample.ini next to the script: copying it keeps the
            # template and the generated config in sync.
            template_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                         "configexample.ini")
            if os.path.exists(template_path):
                with open(template_path, "r", encoding="utf-8") as src:
                    default_text = src.read()
            else:
                default_text = DEFAULT_CONFIG

            with open(config_path, "w", encoding="utf-8") as f:
                f.write(default_text)
            print("[*] Created default config.ini file.")
        except Exception as e:
            print(f"[!] Error creating config.ini: {e}")

    config = configparser.ConfigParser(interpolation=None)
    config.read(config_path, encoding="utf-8")
    
    return {
        "version": config.get("config", "version", fallback="2.50"),
        "custom_name_enabled": config.has_option("config", "custom_name"),
        "custom_name": config.get("config", "custom_name", fallback="Guest"),
        "profile_button_enabled": config.has_option("config", "profile_service"),
        "profile_service": config.get("config", "profile_service", fallback="aquadx"),
        "profile_id": config.get("config", "profile_id", fallback=""),
        "xml_dirs": _split_path_list(config.get("config", "xml_dirs",
                                                   fallback="../../data/A000/, ../option")),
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
        # The character replaces the penguin on the small image (tooltips are
        # untouched). Older configs used debug_charshow for both the image and
        # the tooltips, so it is honoured for the image too.
        "charshow": _first_bool(config,
                                ("config", "charshow"),
                                ("config", "showchar"),
                                ("debug", "debug_charshow"),
                                ("debug", "charshow"),
                                default=True),
        # Character name in the small tooltip and name+rating on the big image.
        # Older configs called this debug_charshow.
        "debug_charname": _first_bool(config,
                                      ("debug", "debug_charname"),
                                      ("debug", "debug_charshow"),
                                      default=False)
    }

# --- DATABASE FETCHERS ---
# The first URL is the dataset the arcade-songs site itself loads; it is
# generated from the complete upstream database (including collab/delisted
# songs). The GitHub mirror is used if the CDN cannot be reached.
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
            # `songId` is the display key - "(WE) Title" for WORLD'S END - while
            # the game's Music.xml only has the plain title, so index every
            # variant we can derive.
            keys = {song.get("songId"), song.get("title")}
            for key in list(keys):
                if key and key.startswith("(WE) "):
                    keys.add(key[5:])
            for key in keys:
                if key and (overwrite or key not in zeta_db):
                    zeta_db[key] = url

        songs = data.get("songs", [])
        # Standard charts first so a WORLD'S END arrangement of the same title
        # does not replace the normal jacket.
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
                                # WORLD'S END type kanji (【両】, 【狂】, ...). The
                                # std entry carries id -1 / "Invalid" when unused.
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
                                                    # WORLD'S END shows text like "ï¼Ÿ" or kanji.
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

# --- DLL INJECTION ---
class DllInjector:
    """Injects chunirpc_hook.dll with the bundled x86 injector.

    The game can be started any way you like (shortcut, launch.bat, frontend):
    as soon as the pipe is missing and chusanApp.exe exists, this runs
    chunirpc_inject.exe, which is a no-op if the DLL is already loaded.
    """

    ALREADY_LOADED = 2
    NOT_RUNNING = 3
    BOOTING = 7

    def __init__(self, enabled=True, interval=2.5):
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

    def poll(self):
        """Called from the main loop while the pipe is disconnected."""
        if not self.enabled:
            return

        now = time.monotonic()
        if now < self._next_attempt:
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
            pass  # already loaded, or the game is still booting - just retry
        elif code == self.NOT_RUNNING:
            if self._last_code != self.NOT_RUNNING:
                print(f"[*] {PROCESS_NAME} is not running yet - will inject as soon as it starts.")
        else:
            if self._last_code != code:
                print(f"[!] Auto-inject failed ({code}): {output or 'no output'}")
        self._last_code = code

# --- STATE PIPE CLIENT ---
class GameStatePipe:
    """Reads newline-delimited JSON snapshots pushed by chunirpc_hook.dll.

    The DLL owns the pipe server, so this side simply connects, consumes the
    stream, and reconnects whenever the game (and therefore the pipe) goes
    away. `latest()` returns None while disconnected or when the stream goes
    stale, which the RPC loop treats as "game closed".
    """

    def __init__(self, pipe_name=PIPE_NAME, reconnect_delay=2.0, stale_after=15.0):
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
        """Newest snapshot dict, or None when disconnected/stale."""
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
                # Named pipes are opened like files; blocking reads are fine in
                # this dedicated thread.
                with open(self.pipe_name, "rb", buffering=0) as pipe:
                    connected_now = True
                    self._mark_connected()
                    print(f"[+] Connected to {self.pipe_name}")

                    while not self._stop.is_set():
                        raw = pipe.readline()
                        if not raw:
                            break  # server closed the pipe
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

# --- HELPERS ---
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

    # Generic fallback for other services
    return [{"label": f"{service.capitalize()} Profile", "url": f"https://{service}.net/u/{profile_id}"}]

# --- SINGLE INSTANCE ---
def acquire_single_instance():
    """Keeps a second launcher from fighting over Discord presence.

    Returns a handle on success, False when another ChuniRPC main process is
    already running, and None when the guard could not be created.
    """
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

# --- DEBUG STUFF ---
def _process_alive(pid):
    """True while a process with this PID still exists (Windows)."""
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
    # 5 = Purple/Magenta Background, F = Bright White Text
    os.system('color 5F')
    
    config = configparser.ConfigParser()
    config.read("config.ini", encoding="utf-8")
    sleep_sec = config.getint("debug", "debug_windowsec", fallback=2000) / 1000.0
    debug_windowlog = config.getboolean("debug", "debug_windowlog", fallback=False)
    
    # Set title, omitting "Overwrite Mode" entirely
    base_title = "ChuniRPC Debug (Logging Mode)" if debug_windowlog else "ChuniRPC Debug"
    os.system(f'title {base_title}')
    
    paused = False
    while True:
        # Close with the main client: if its process is gone, this window is useless.
        if parent_pid is not None and not _process_alive(parent_pid):
            break

        # Check for Enter key to pause/unpause
        if msvcrt.kbhit():
            key = msvcrt.getch()
            if key in (b'\r', b'\n'):
                paused = not paused
                os.system(f'title {base_title} {"[Paused]" if paused else ""}'.strip())
        
        if not paused:
            try:
                with open("debug_state.json", "r", encoding="utf-8") as f:
                    data = json.load(f)
                
                # Clear the screen if logging mode is disabled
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

# --- MAIN RPC CLIENT ---
def main():
    # Intercept debug window process spawn
    if len(sys.argv) > 1 and sys.argv[1] == "--debug":
        parent_pid = None
        if len(sys.argv) > 2 and sys.argv[2].isdigit():
            parent_pid = int(sys.argv[2])
        run_debug_window(parent_pid)
        return

    # Only one main instance: a second copy would fight over Discord presence.
    instance_guard = acquire_single_instance()
    if instance_guard is False:
        print("[!] ChuniRPC is already running in another window.")
        time.sleep(2)
        return

    # 1 = Dark Blue Background, E = Light Yellow Text
    os.system('color 1E')
    os.system('title ChuniRPC Main Log')

    config = load_config()
    zeta_db = load_zetaraku_database()
    
    # Spawn the separate debug window if enabled in config
    if config.get("debug_window", False):
        print("[*] Launching Debug Window...")
        debug_window = subprocess.Popen(
            [sys.executable, sys.argv[0], "--debug", str(os.getpid())],
            creationflags=subprocess.CREATE_NEW_CONSOLE)
        atexit.register(_stop_process, debug_window)
    
    # Retrieve the XML directories from the config (with a fallback just in case)
    user_xml_dirs = config.get("xml_dirs") or _split_path_list("../../data/A000/, ../option")
    song_db = load_song_database(user_xml_dirs)
    chara_db = load_chara_database(user_xml_dirs)
    
    print("[*] Connecting to Discord...")
    client_id = str(config.get("client_id") or CLIENT_ID)
    rpc = Presence(client_id)
    while True:
        try:
            rpc.connect()
            print("[+] Connected to Discord RPC.")
            break
        except Exception:
            print("[!] Discord not detected. Retrying in 5 seconds...")
            time.sleep(5)

    chara_template = str(config.get("chara_images_url") or "")
    jacket_template = str(config.get("jacket_images_url") or "")

    chara_icon_ids, chara_assets_ok = load_asset_ids(chara_template)
    jacket_icon_ids, jacket_assets_ok = load_asset_ids(jacket_template)
    if chara_icon_ids is not None:
        print(f"[+] Character icon manifest: {len(chara_icon_ids)} ids.")
    if jacket_icon_ids is not None:
        print(f"[+] Jacket manifest: {len(jacket_icon_ids)} ids.")
    if not (chara_assets_ok and jacket_assets_ok):
        print("[!] Asset host unreachable - using the Discord application assets.")

    version = str(config.get("version") or "").strip()
    game_name = GAME_NAMES.get(version)

    # Menus / no jacket: show the version artwork from the asset DB. A custom
    # fallback_image_url always wins; if the artwork is not reachable (host
    # down, file not uploaded yet) the "chunithm" application asset is used
    # and retried once a minute below.
    configured_fallback = str(config.get("fallback_image_url") or "")
    game_image_missing = False
    if configured_fallback:
        fallback_image = configured_fallback
    else:
        game_image = first_asset_url(GAME_IMAGE_URLS, version=version) if game_name else None
        if game_image:
            fallback_image = game_image
        else:
            fallback_image = DEFAULT_LARGE_IMAGE
            game_image_missing = bool(game_name)

    injector = DllInjector(enabled=config.get("auto_inject", True))
    if injector.enabled:
        print(f"[*] Auto-inject enabled ({INJECTOR_NAME}).")
    elif config.get("auto_inject", True) and injector.missing:
        print(f"[!] {INJECTOR_NAME} is missing; inject {HOOK_DLL_NAME} manually.")

    profile_buttons = build_profile_buttons(config)
    profile_url = profile_buttons[0]["url"] if profile_buttons else ""
    if profile_buttons:
        print(f"[+] Profile button: {profile_buttons[0]['label']} -> {profile_url}")

    print(f"[*] Large image tooltip: {game_name or 'game name omitted (unsupported version)'}")
    print(f"[*] Menu image: {fallback_image}")

    print(f"[*] Waiting for chunirpc_hook.dll on {PIPE_NAME} ...")
    bridge = GameStatePipe()
    bridge.start()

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
    next_discord_attempt = 0.0
    next_asset_check = 0.0

    while True:
        # Discord restarts are common; rebuild the RPC socket instead of
        # failing every update until the script is restarted.
        if rpc is None and time.monotonic() >= next_discord_attempt:
            try:
                candidate = Presence(client_id)
                candidate.connect()
                rpc = candidate
                last_key = None
                print("[+] Reconnected to Discord RPC.")
            except Exception:
                next_discord_attempt = time.monotonic() + 5.0

        # While the asset host is down, retry it once a minute so images come
        # back on their own when GitHub/CDN recovers.
        if (not chara_assets_ok or not jacket_assets_ok or game_image_missing) \
                and time.monotonic() >= next_asset_check:
            next_asset_check = time.monotonic() + 60.0
            chara_icon_ids, chara_assets_ok = load_asset_ids(chara_template)
            jacket_icon_ids, jacket_assets_ok = load_asset_ids(jacket_template)
            if chara_assets_ok and jacket_assets_ok:
                print("[+] Asset host reachable again.")
            if game_image_missing:
                game_image = first_asset_url(GAME_IMAGE_URLS, version=version)
                if game_image:
                    fallback_image = game_image
                    game_image_missing = False
                    print("[+] Version artwork available again.")

        snapshot = bridge.latest()

        # No DLL / game closed: drop the presence and go back to waiting.
        if snapshot is None:
            injector.poll()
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
            time.sleep(0.5)
            continue

        was_connected = True

        try:
            # --- STATE FROM THE DLL ---
            state = str(snapshot.get("state") or STATE_IDLE).upper()
            if state not in (STATE_IDLE, STATE_BROWSING, STATE_PLAYING, STATE_RESULTS):
                state = STATE_IDLE

            song_id = _as_int(snapshot.get("song_id"))
            diff_id = _as_int(snapshot.get("diff_id"))
            chara_raw = snapshot.get("chara_id")
            chara_id = _as_int(chara_raw)
            chara_known = chara_raw is not None

            # The game destroys and rebuilds its UI objects when a chart starts,
            # so the pointer chains read nothing right when PLAYING_CHART
            # arrives - sometimes for the whole song. Carry the chart that was
            # selected in the menus, but forget it once we are back to IDLE so
            # the attract demo never inherits it.
            if state == STATE_IDLE and song_id <= 0:
                last_chart = None
            elif song_id > 0:
                last_chart = (song_id, diff_id)
            elif state in (STATE_PLAYING, STATE_RESULTS) and last_chart:
                song_id, diff_id = last_chart

            # A playing/results state without a song is meaningless - show menus.
            if state != STATE_IDLE and song_id <= 0:
                state = STATE_IDLE

            # IDLE is the title screen / card entry: never carry the previous
            # account's name, rating or character into a new card.
            if state == STATE_IDLE:
                last_name = None
                last_rating = None
                last_chara_id = None

            # The profile object is rebuilt with the chart too; keep the last
            # character through PLAYING/RESULTS (id 0 is the default penguin and
            # is a legitimate value, so only >0 is latched).
            if chara_id > 0:
                last_chara_id = chara_id
            elif state in (STATE_PLAYING, STATE_RESULTS) and last_chara_id:
                chara_id = last_chara_id
                chara_known = True

            # Retrieve Player Name (config override still wins)
            read_name = str(snapshot.get("player_name") or "").strip()
            if config.get("custom_name_enabled", False):
                # Hard limit of 16 characters applied here
                player_name = str(config.get("custom_name", "Guest"))[:16]
            else:
                player_name = read_name

            # Keep the last real name/rating: they also vanish with the object.
            if player_name:
                last_name = player_name
            elif last_name:
                player_name = last_name
            else:
                player_name = "Guest"

            # A card has been read when the game (or custom_name) gave a name.
            # Until then there is no profile to show: no small image/tooltip.
            profile_known = bool(config.get("custom_name_enabled")) or bool(read_name) \
                or bool(last_name)

            # Rating arrives as a float (8.91); 0.00 is valid for a new account,
            # and null means the game could not read a profile at all.
            rating = snapshot.get("rating")
            if isinstance(rating, (int, float)):
                last_rating = float(rating)
            elif last_rating is not None:
                rating = last_rating

            player_rating = f"{float(rating):.2f}" if isinstance(rating, (int, float)) else "0.00"

            tooltip_text = f"{player_name} [{player_rating}]"

            # The elapsed timer starts the moment the DLL reports PLAYING_CHART.
            if state == STATE_PLAYING:
                if last_state != STATE_PLAYING or song_start_time is None or timer_song_id != song_id:
                    song_start_time = int(time.time())
                    timer_song_id = song_id
            else:
                song_start_time = None
                timer_song_id = None

            # --- DATABASE LOOKUPS ---
            # id 0 is the default character (penguin), so it is a valid lookup.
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
                # WORLD'S END shows the WE type kanji (worldsEndTagName), then
                # any explicit level text, then a fullwidth question mark.
                level_str = song_info.get("we_tag") if diff_id == 5 else None
                if not level_str:
                    level_str = levels.get(diff_id)
                if not level_str:
                    level_str = "\uff1f" if diff_id == 5 else "?"
            else:
                level_str = "\uff1f" if diff_id == 5 else "?"

            # 1) Zetaraku database (by title, world's-end keys included),
            # 2) the hosted asset DB (by song id), 3) the "chunithm" asset.
            jacket_url = zeta_db.get(song_title) if song_title else None
            if not jacket_url and jacket_assets_ok and jacket_template and song_id > 0 and (
                    jacket_icon_ids is None or song_id in jacket_icon_ids):
                jacket_url = jacket_template.replace("{id}", str(song_id))
            final_jacket_url = jacket_url if jacket_url else fallback_image

            # --- DEBUG WINDOW STATE EXPORT ---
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
            # ---------------------------------

            # Version -> game name for the large image tooltip. An unsupported
            # version leaves the game name out entirely.
            game_name = GAME_NAMES.get(str(config.get("version") or "").strip())

            if config.get("debug_charname", False) and profile_known:
                large_text = f"{tooltip_text} | {game_name}" if game_name else tooltip_text
            else:
                large_text = game_name

            rpc_kwargs = {"large_image": fallback_image, "name": APP_NAME}
            if large_text:
                rpc_kwargs["large_text"] = large_text

            # No card/profile yet: leave the small image and tooltip empty
            # instead of showing "Guest [0.00]" and the penguin.
            if profile_known:
                # charshow only swaps the small image (character instead of the
                # penguin); the tooltips are unaffected. debug_charname puts the
                # character name on the small tooltip and moves name+rating to
                # the big one.
                chara_image_url = str(config.get("chara_images_url") or "")
                chara_portrait = None
                if config.get("charshow", True) and chara_known:
                    # Portrait only when the id is hosted and the host is up;
                    # otherwise the Discord "penguin" asset (also covers a game
                    # update whose character has not been generated yet).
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

            # Only touch Discord when something actually changed. The portrait
            # is part of the key because it changes when the asset host recovers.
            key = (
                state, song_id, diff_id, chara_known, chara_id, tooltip_text,
                song_title, final_jacket_url, rpc_kwargs.get("small_image"),
                rpc_kwargs.get("small_text"), rpc_kwargs.get("large_text"),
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
                    # Too long: drop the artist, then clip the title if needed.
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

            # Discord caps every one of these at 128 characters.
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
