# CHUNITHM Discord RPC (hybrid DLL + Python)

A Discord Rich Presence client for CHUNITHM (SDHD 2.50 Mate and 2.47
X-VERSE-X), split into two processes with a hard boundary:

* **`chunirpc_hook.dll`** (injected into `chusanApp.exe`, x86) does **only**
  memory reading, MinHook detours and IPC. No XML, no HTTP, no Discord.
* **`chunirpc.py`** (normal Python) does **only** presentation: `config.ini`,
  `Music.xml` / `Chara.xml`, Zetaraku jackets, the debug window and
  `pypresence`.

The two talk over a local named pipe, `\\.\pipe\chunirpc`, using newline
delimited JSON. The DLL is the server (it pushes), Python is the client (it
reads and auto-reconnects whenever the game launches or closes).

```
chusanApp.exe (32-bit)
  ├─ chunirpc_hook.dll
  │    ├─ state_resolver    mode-name string -> vtable -> transition hook
  │    ├─ pattern_scan      AOB scanner (wildcards) + string/pointer search
  │    ├─ signatures.h      verified chains, mode tables, offsets
  │    ├─ hooks             MinHook detours -> explicit game state
  │    ├─ tracker           safe reads -> Snapshot
  │    └─ pipe server  ──────────────┐  \\.\pipe\chunirpc
                                     │  {"state":"PLAYING_CHART", ...}\n
chunirpc.py                          ▼
  ├─ GameStatePipe (reconnecting reader)
  ├─ config.ini + Music.xml + Chara.xml + Zetaraku jackets
  ├─ debug_state.json  ──►  debug window (--debug)
  └─ pypresence  ──►  Discord
```

## Quick start (double-click)

Copy this folder into your game's `bin` folder as `rpc` (so you end up with
`...\SDHD 2.50\bin\rpc\chunirpc.py`), edit `config.ini` once, then double-click
`Start ChuniRPC.bat`:

* ensures the Python dependencies are installed (only on first run),
* starts `chunirpc.py`, which **injects the DLL by itself**,
* refuses to start a second copy (Discord presence would otherwise fight).

Start the game before or after - the client waits, then hooks it.

```
[*] Starting ChuniRPC...
[*] Auto-inject enabled (chunirpc_inject.exe).
[+] [+] Injected chunirpc_hook.dll into chusanApp.exe (pid 41940)
[+] Connected to \\.\pipe\chunirpc
[>] Browsing: エンドマークに希望と涙を添えて | ＡＮＡＫＩＮ♪ [9.45]
```

The paths in `config.ini` are relative to this folder, so nothing has to be
edited per machine beyond that file. Right-click `Start ChuniRPC.bat` ->
*Send to* -> *Desktop (create shortcut)* if you want a desktop icon.

## State model

The DLL reports the explicit game state; the Python client never guesses.

| `state`          | Source in the game                                   |
|------------------|------------------------------------------------------|
| `IDLE`           | `projGame::Game` in *Advertise* / *Entry*            |
| `BROWSING_MENUS` | `projGame::Play` in any mode except 0x0B/0x0C/0x0D   |
| `PLAYING_CHART`  | `projGame::Play` mode **0x0B = PlayMusic**           |
| `RESULTS`        | `projGame::Play` mode **0x0C = PlayMusicResult** or **0x0D = PlayTotalResult** |

`chunirpc.py` starts the elapsed-time timestamp the moment `PLAYING_CHART`
arrives and clears it in every other state.

## Layout

```
bin/rpc/
├─ chunirpc.py              Python client (config, XML, jackets, Discord)
├─ Start ChuniRPC.bat       double-click launcher (installs deps, runs client)
├─ requirements.txt         requests + pypresence
├─ configexample.ini        default config copied to config.ini on first run
├─ chunirpc_hook.dll        built DLL (copied here by CMake)
├─ chunirpc_inject.exe      x86 injector used by the client
├─ chunirpc_hook.log        DLL log (runtime, ignored)
├─ config.ini               your settings (runtime, ignored)
├─ debug_state.json         debug window snapshot (runtime, ignored)
└─ dll/                     DLL source
   ├─ CMakeLists.txt
   ├─ build.bat
   ├─ tools/inject_main.cpp  injector source
   ├─ cmake/copy_optional.cmake
   ├─ src/
   │  ├─ dllmain.cpp        DllMain + worker thread start
   │  ├─ worker.cpp         poll loop + push-on-change
   │  ├─ state_resolver.*   vtable/transition resolver (content anchored)
   │  ├─ pattern_scan.*     AOB, string and pointer scanners
   │  ├─ signatures.h       verified signatures, chains and mode tables
   │  ├─ hooks.*            MinHook detours on the state machines
   │  ├─ tracker.*          safe reads + derived-state fallback
   │  ├─ pipe_server.*      \\.\pipe\chunirpc server (multi-client)
   │  ├─ state.*            Snapshot + JSON serialisation
   │  ├─ memory.*           ReadProcessMemory helpers, pointer chains
   │  └─ log.*
   └─ third_party/
      ├─ minhook/           vendored MinHook 1.3.4
      └─ nlohmann/json.hpp  vendored nlohmann/json 3.11.3
```

## 1. Build the DLL

Requirements: Visual Studio 2019/2022 with **Desktop development with C++**.
CMake is bundled with Visual Studio (or install it separately).

```bat
cd dll
build.bat
```

or manually:

```bat
cmake -S . -B build -G "Visual Studio 17 2022" -A Win32
cmake --build build --config Release
```

`-A Win32` is mandatory: `chusanApp.exe` is a 32-bit process. The post-build
step copies `chunirpc_hook.dll` and `chunirpc_inject.exe` to `bin/rpc/`.

Double-clicking `build.bat` pauses at the end with a "Build complete" summary;
from a shell, pass any argument (`build.bat --no-pause`) to skip the pause.

## 2. Load the DLL

Nothing in the game loads the DLL by itself, so it must be injected into
`chusanApp.exe` (32-bit). You do **not** need to edit any launcher: the Python
client handles it.

**Automatic (default).** Whenever the pipe is missing, `chunirpc.py` runs the
bundled x86 injector (every 2.5 s; a no-op if the DLL is already there):

```
[*] Auto-inject enabled (chunirpc_inject.exe).
[*] chusanApp.exe is not running yet - will inject as soon as it starts.
[+] [+] Injected chunirpc_hook.dll into chusanApp.exe (pid 38208)
[+] Connected to \\.\pipe\chunirpc
```

Order does not matter - start the script first, the game first, or both at
once. If the game is still booting, the injector returns "still starting" and
retries until the renderer is up (so MinHook never suspends a thread inside the
loader). Hooks are live about a second after that; the pipe follows immediately.

Set `auto_inject=false` in `config.ini` if you prefer to inject yourself.

**Manual / launcher integration (optional).**

```bat
chunirpc_inject.exe chusanApp.exe chunirpc_hook.dll
```

Add `--wait` if you want it to block until the game appears (useful inside your
own launcher script):

```bat
start "ChuniRPC Inject" /min chunirpc_inject.exe --wait=120 chusanApp.exe chunirpc_hook.dll
```

If the game is running, the copy step of `build.bat` cannot overwrite
`chunirpc_hook.dll`; the build stages the new file as `chunirpc_hook.dll.next`
and prints a warning. `chunirpc_inject.exe` swaps it into place the next time it
injects (i.e. on the next game launch), so no manual copy is needed - just
restart the game.

A healthy start looks like:

```
chunirpc_hook 0.1.0 starting
[core] host module at 0x00400000 (size 0x1E9E000)
[resolve] 'PlayModeSelect': vtable 0x01929E48, transition 0x00DF46F0 (thunk 0x00458DDC)
[hook] play: hooked transition 0x00DF46F0 (vtable 0x01929E48)
[resolve] 'CheckContinue': vtable 0x01924B2C, transition 0x00DD0470 (thunk 0x0044A6D8)
[hook] game: hooked transition 0x00DD0470 (vtable 0x01924B2C)
[hook] 2 state machine hook(s) enabled
[pipe] named pipe server started
[state] IDLE (song=0 diff=0 chara=0 rating=0 src=hooks)
```

Later transitions are logged as `[state] play mode 6 -> 11` etc., which is the
easiest way to confirm the hook is alive.

## 3. Run the Python client

Either double-click **`Start ChuniRPC.bat`**, or:

```bat
pip install requests pypresence
python chunirpc.py
```

`pymem` is no longer required (or used). The script reconnects on its own:

```
[*] Waiting for chunirpc_hook.dll on \\.\pipe\chunirpc ...
[+] Connected to \\.\pipe\chunirpc
[>] Playing: Garakuta Doll Play - sasakure.UK | MASTER [14+] | ANAKIN [8.91]
[!] Game closed (pipe disconnected). Waiting for it to reopen...
```

## Pipe protocol

The DLL sends one JSON object per line:

```json
{"v":1,"seq":42,"ts":1795936494171,"state":"PLAYING_CHART","state_source":"hooks",
 "song_id":242,"diff_id":3,"chara_id":null,"combo":0,"rating":8.91,"rating_raw":891,
 "player_name":"ＡＮＡＫＩＮ♪","dll":"0.1.0"}
```

* Unknown values are `null`, never `0`.
* `rating` is already divided by 100 (`rating_raw` is the raw integer).
* A snapshot is pushed **when any tracked value or the state changes**, plus a
  heartbeat every 5 seconds, plus one immediately when a client connects.
* `state_source` is `hooks` when the state machines resolved, otherwise
  `derived` (IDLE / BROWSING_MENUS from the song pointer only).

## Character icons

A 128x128 PNG portrait for every character (`chara/<id>.png`, plus
`chara/manifest.json` with the names), generated from the game's own
`data/A000/ddsImage/ddsImage<id>/CHU_UI_Character_*_02.dds` textures, is
published at
[`BlastoiseVeteran/chunirpc-asset-db`](https://github.com/BlastoiseVeteran/chunirpc-asset-db).
The client uses that database by default; the two `*_images_url` keys only
need to be set to override it:

```ini
;jacket_images_url=https://example.com/song/{id}.png
;chara_images_url=https://example.com/char/{id}.png
```

Song jackets are resolved in this order:

1. the [arcade-songs](https://arcade-songs.zetaraku.dev/chunithm/) dataset
   (matched by title, includes delisted/collab tracks),
2. the hosted set (`jacket/{id}.jpg`, 256x256, generated from every installed
   version, matched by song id),
3. the `chunithm` Discord application asset.

Character portraits fall back to the `penguin` application asset. In menus (and
whenever a chart has no jacket) the large image is `game/<version>.png` from the
same repository (`game/2.50.png`, `game/2.47.png`, ...), with the `chunithm`
application asset as the fallback when that file is missing or the host is down.
Discord resolves external image URLs server-side, so the images must be
publicly hosted (localhost will not work).

Fallbacks:

* `charshow=true` (default) shows the selected character on the small image.
  The small image and its tooltip stay hidden until a card/profile has been
  read (so the AIME entry screen never shows "Guest [0.00]"), and the penguin
  is used when the id has no portrait yet, when it is the default character,
  or when the asset host is unreachable. The last known character is kept
  through chart/map transitions, when the game rebuilds its objects.
* `debug_charname=true` puts the character name on the small image tooltip and
  `Name [rating] | CHUNITHM <version>` on the large image tooltip.


## Game versions

The DLL picks its pointer-chain table from `version=` in `config.ini`:

| `version` | Game | Status |
|-----------|------|--------|
| `2.50` | CHUNITHM Mate | verified |
| `2.47` | CHUNITHM X-VERSE-X | verified |

The state-machine hooks are version-agnostic: they locate each class through its
mode-name string (`PlayModeSelect`, `CheckContinue`) and validate the shared
transition prologue, so PLAYING_CHART / RESULTS / menus work on both builds with
no per-version data.

The DLL also **auto-detects the version by the host image size** (`0x1E9E000`
Mate, `0x1E5E000` X-VERSE-X), so one build works in any supported install
without touching `config.ini`; `version=` is only a fallback. Adding a new
version means adding one entry to the profile table in `signatures.h`. The
service logs `[core] signature profile ...` at startup.

**Status:** both versions are fully verified. X-VERSE-X (2.47) uses the chart
chain at `0x01C6037C` for the song and character (`chara` at chart `+0x1E0`),
and the profile static pointer at `0x01C74D44` for the name (`+0x128`) and
rating (`+0x1A8`).

The `version=` value is authoritative (see `FindProfile`); the image size is
only used when it names no known version.

## Discord application name

The `Playing <name>` header is normally the Discord **application** name, and
Discord caches it: renaming the app in the Developer Portal can keep showing the
old name for a long time. The client sends the activity name `ChuniRPC`
explicitly, so the header follows `APP_NAME` in `chunirpc.py` instead of the
cached registry entry.

The large image tooltip is set by the client using the `version=` value:

| `version` | Large image tooltip |
|-----------|---------------------|
| `2.50` | `CHUNITHM Mate` |
| `2.47` | `CHUNITHM X-VERSE-X` |
| anything else | no game name (the tooltip is empty, or `Name [rating]` with `debug_charname=true`) |

With `debug_charname=true` the tooltip becomes `Name [rating] | CHUNITHM Mate`
(or just `Name [rating]` for an unsupported version). `client_id` selects the
Discord application (default: the ChuniRPC app):

```ini
;client_id=1234567890
```

## Development

The whole program (client, DLL source, injector, docs) lives in this
repository. Runtime output is ignored via `.gitignore`:

```bat
git status
git add -A
git commit -m "..."
```

## Reverse engineering notes (SDHD 2.50)

Target: `chusanApp.exe`, PE32, **image base `0x00400000`**, `DllCharacteristics`
= 0 (fixed base, no `.reloc`), sha256
`510ea682a052ffaa6ef66331da2353d518c7125771a92d172215c972663b3f0d`.

### Pointer chains

| Field | Static VA | Chain | Status |
|-------|-----------|-------|--------|
| song / diff | `0x01CA0B80` | `[0x3C,0x04,0x1AC,0x1D8]`, diff at `+0x04` | verified |
| player name | `0x01CA0B80` | `[0x3C,0x04,0x224,0x184,0x00]` (char* at `+0x184`) | verified |
| rating | `0x01CB96D4` | `[0x90,0x1C,0x04,0x224]` + `0x1A8` | verified |
| chara id | `0x01CA0B80` | `[0x3C,0x04,0x224]` + `0x1B8` | verified |
| combo | `0x02229100` (from RVA `0x1E29100`) | `[0x20,0x08,0x00]` | **invalid / obsolete** |

Both static slots are lazily-created singletons and are `0` in the file image,
so the AOBs are anchored on the constructor that allocates them:

```
chart/name  (0x0054E703)  83 3D ?? ?? ?? ?? 00 75 ?? 68 D4 00 00 00 E8 ?? ?? ?? ?? 83 C4 04 89 45 F0
rating      (0x00AE4B42)  83 3D ?? ?? ?? ?? 00 75 ?? 68 B8 00 00 00 E8 ?? ?? ?? ?? 83 C4 04 89 45 EC
```

The absolute address sits at pattern offset **2** (`slot_disp_offset = 2`).
Both patterns were scanned across the whole image and match exactly once.

**Chara id was broken in the original script.** RVA `0x18C54` lands at
`0x00418C54`, inside `.text` (jump-table bytes) with zero xrefs, so that chain
could never resolve. The id actually lives in the player-profile object the
name/rating chains already reach: `+0x1B8` holds the selected character id
(`21520 = chara021520 = モコ` at the time of the scan; a copy also sits at
`+0x1BC`). Id `0` is the default penguin and is valid.

**Combo is invalid**: `0x01E29100` lands at `0x02229100` inside `.00cfg`
(read-only CFG data), with zero xrefs, and it is no longer needed now that the
state comes from the state machine. It stays disabled rather than returning
garbage.

### Scene / state machine

Both `projGame::Game` (scene level) and `projGame::Play` (gameplay level) are
`earth::StateMachine<T>` objects. The transition code is identical for every
instantiation, which is why an AOB cannot distinguish them:

* `projGame::Play::vftable` = `0x01929E48`, transition thunk `0x00458DDC`,
  body `0x00DF46F0`
* `projGame::Game::vftable` = `0x01924B2C`, transition thunk `0x0044A6D8`,
  body `0x00DD0470`
* `earth::StateMachine<T>` layout: current state `+0x10`, requested state
  `+0x14` (`-1` = none), transition = vtable slot 7 (offset `0x1C`).
  The transition function is called every frame and only commits when
  `+0x14 >= 0`.

The resolver (`state_resolver.cpp`) therefore works by content:

1. find the class's unique mode-name string (`"PlayModeSelect"`,
   `"CheckContinue"`) in the image,
2. find the constructor that stores a pointer to it,
3. walk back to the `MOV dword ptr [reg], <vtable>` immediately before it,
4. validate the vtable shape, read slot 7, follow the `JMP` thunk,
5. verify the body against the shared transition prologue
   (`56 8B F1 83 7E 14 00 7C ?? 8B 06 57 FF 50 18 ...`, only the `JL`
   displacement is wildcarded).

The detours then filter on `*(uint32_t*)this == vtable`, so even if MSVC ever
merges two transition bodies the wrong class cannot report a state.

Mode tables recovered from the constructors:

```
projGame::Game (FUN_00dcff90): 0 Advertise, 1 Entry, 2 Play, 3 CheckContinue
projGame::Play (FUN_00df40a0): 0 PlayModeSelect, 1 PlayContinueBonus,
  2 PlayTutorial, 3 PlayCourseSelect, 4 PlayMapSelect, 5 PlayTicket,
  6 PlaySelect, 7 PlayCourseReady, 8 PlayLinkedVerseSelect, 9 PlayLinkedVerse,
  10 PlayNetBattle, 11 PlayMusic, 12 PlayMusicResult, 13 PlayTotalResult,
  14 PlayUserBox, 15 PlayMateGarden, 16 PlayGameOver
```

### Runtime verification checklist

Static analysis cannot prove the last two steps, so check them in-game:

1. Inject and read `chunirpc_hook.log`. The four `[resolve]`/`[hook]` lines
   must report the addresses above. If the anchors are found but the prologue
   check fails, the layout changed and `kTransitionPrologue` needs updating.
2. Enter song select: `[state] play mode X -> 6` (PlaySelect) and
   `state_source` becomes `hooks`.
3. Start a chart: `[state] play mode 6 -> 11`; the JSON must switch to
   `PLAYING_CHART` immediately, before the first note.
4. Finish: `11 -> 12` (or `13`) and the JSON must say `RESULTS`.
5. Back out to the attract loop: `[state] game mode 2 -> 0` and the JSON must
   say `IDLE`.
6. Character: `chara_id` should match the selected character's
   `data/A000/chara/charaNNNNNN/Chara.xml` (`21520 = モコ` in the reference
   session). Id 0 is the default penguin and is valid.

## Configuration (`config.ini`)

Parsed only by the Python client:

| Key | Meaning |
|-----|---------|
| `version` | `2.50` / `2.47`; selects the chain table and the large image tooltip |
| `custom_name` | Overrides the name read from memory (max 16 chars) |
| `charshow` | Show the selected character on the small image instead of the penguin (default `true`); tooltips are unaffected |
| `profile_service` / `profile_id` | Optional AquaDX profile button |
| `xml_dirs` | Comma/semicolon/newline-separated `Music.xml` / `Chara.xml` search paths; quotes, `~`, `%VAR%`, relative and absolute paths all work |
| `auto_inject` | Inject `chunirpc_hook.dll` when the game is up (default `true`) |
| `chara_images_url` | Overrides the portrait URL template with `{id}` (default: the hosted asset DB) |
| `jacket_images_url` | Overrides the jacket URL template with `{id}` (default: the hosted asset DB) |
| `fallback_image_url` | Overrides the menu / no-jacket large image. Empty uses `game/<version>.png` from the asset DB, then the `chunithm` Discord asset |
| `debug_menu_song` | Show the hovered song in menus (and its jacket) |
| `debug_window` | Spawn the separate debug console |
| `debug_windowsec` | Debug refresh interval in ms |
| `debug_windowlog` | Append instead of clearing the debug console |
| `debug_charname` | Character name on the small tooltip, `Name [rating] \| CHUNITHM <version>` on the large one |

## RPC mapping

| State | `details` | `state` | Timestamp |
|-------|-----------|---------|-----------|
| `IDLE` | `In Menus` | - | none |
| `BROWSING_MENUS` | `In Menus` | `Title - Artist` (only with `debug_menu_song`) | none |
| `PLAYING_CHART` | `Playing Title - Artist` | `MASTER [14+]` | starts immediately |
| `RESULTS` | `Viewing Results` | `Title - MASTER [14+]` | none |

Presence elements:

| Element | Content |
|---------|---------|
| Large image | jacket, or `game/<version>.png` from the asset DB in menus / when a jacket is missing (falls back to the `chunithm` asset); tooltip `CHUNITHM Mate` / `CHUNITHM X-VERSE-X`, or `Name [rating] \| CHUNITHM <version>` with `debug_charname=true` (no game name for an unsupported `version`) |
| Small image | character portrait when `charshow=true` (penguin otherwise); hidden until a card/profile is read; tooltip `Name [rating]`, or the character name with `debug_charname=true` |

Difficulty and level stay in the `state` line while a chart is running
(`MASTER [14+]`), exactly like the original script. Overlong titles are
truncated in the details line (artist dropped first) but the difficulty line is
never touched. In menus, `state` is `Title - Artist` when `debug_menu_song=true`,
otherwise empty. The character lookup treats id 0 as the default penguin,
matching the game's Chara.xml.

Jackets come from the arcade-songs dataset (matched by title), then the hosted
per-id set, then the `chunithm` asset. `debug_state.json` mirrors the live
snapshot for the debug window and is valid JSON.

## Troubleshooting

* **Stuck on `Waiting for chunirpc_hook.dll on \\.\pipe\chunirpc`** - the DLL is
  not inside the game. Confirm the auto-inject lines above appear; if you see
  `[!] chunirpc_inject.exe is missing`, rebuild the DLL. Check
  `chunirpc_hook.log` - if it does not exist, the DLL never ran.
* **`[resolve] ... not found`** - the game build is not SDHD 2.50 (or the binary
  was modified). Update the anchors/prologue in `signatures.h`.
* **Presence is `IDLE` during the attract demo** - expected: the demo runs the
  same Play modes without a logged-in player, so no song/name exists.
* **State stays `BROWSING_MENUS` while playing** - the Play hook did not
  install; the log will show `play: state machine not resolved`.
* **`RESULTS` never appears** - same as above; `RESULTS` only comes from
  `PlayMusicResult` / `PlayTotalResult`.
* **Presence clears while playing** - no snapshot for 15 seconds; the Python
  client treats that as "game closed".
