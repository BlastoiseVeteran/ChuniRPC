# ChuniRPC
![License - GPLv3](https://img.shields.io/badge/License-GPLv3-blue?style=flat)

A highly-customizable Discord Rich Presence client for CHUNITHM / chusan.

(Note: This currently **does not support Discord Phoenix.** Support via the Social
SDK or something else will happen in the near future.)

<p>
	<img src="img/001.png" height="207"/>
	<img src="img/002.png" height="207"/>
</p>

`chunirpc_inject.exe` injects `chunirpc_hook.dll` into chusanApp to read memory,
then `chunirpc.py` prettifies it with local+remote data and sends it off to
Discord. **You do not need to modify your install whatsoever!**

## Table of contents
- [Supported versions](#supported-versions)
- [Usage](#usage)
- [Building](#building)
- [Injection](#injection)
- [About](#about)
- [Disclaimers](#disclaimers)
- [Credits](#credits)
- [Licensing](#licensing)

## Supported versions
- Mate (2.50, 2.51)
- X-VERSE-X (2.47)

Versions are picked up automatically from `chusanApp.exe`. `version=` in `config.ini`
is optional and accepts either the game name or the number. It's only needed to
force a table when a build isn't recognized, or when a patch changed the image size.

Other builds may work if their chains match an existing one, albeit likely half
broken. If there's a specific version you'd like to see official support for, open
up an issue with [REQUEST] at the beginning and let me know.

## Usage
Extract this folder (ideally into your `bin` folder, i.e. `\bin\rpc\chunirpc.py`),
and run `Start ChuniRPC.bat` once. On first boot, it will install dependencies if
necessary, and generate `config.ini`. It searches for the chusanApp process to
inject, so you can run it before or after the game is open.

If you update ChuniRPC, and an older `config.ini` exists, it will be migrated over to
the new version while retaining your settings.

XML paths are found automatically relative to `chusanApp.exe`'s location, however you
can override them via `xml_dirs=` in `config.ini` if necessary.
Local XML scans are cached in `xml_cache.json`; if you need to forcefully refresh
the cache, delete it and it will regenerate on next launch.

## Building
Requires VS 2019/2022 with C++ (and CMake if not in PATH).

You can run `dll\build.bat` or build manually from `dll`:

```bat
cmake -S . -B build -G "Visual Studio 17 2022" -A Win32
cmake --build build --config Release
```

The DLL and injector end up in `build\Release\`. Copy them next to
`chunirpc.py`.

## Injection
If the pipe is missing, `chunirpc.py` runs `chunirpc_inject.exe` every 2.5s
until the DLL is loaded. While the game is booting the injector returns "still
starting" and retries, so MinHook never suspends a thread inside the loader.

Manual:

```bat
chunirpc_inject.exe chusanApp.exe chunirpc_hook.dll
```

`--wait` blocks until the game appears:

```bat
start "ChuniRPC Inject" /min chunirpc_inject.exe --wait=120 chusanApp.exe chunirpc_hook.dll
```

### Pipe protocol
The DLL sends one JSON object per line:

```json
{"v":1,"seq":42,"ts":1795936494171,"state":"PLAYING_CHART","state_source":"hooks",
 "song_id":123,"diff_id":3,"chara_id":null,"combo":0,"rating":4.56,"rating_raw":456,
 "player_name":"PENGUIN","dll":"0.2.0"}
```

* Unknown values are always `null`, never `0`.
* `rating` is already divided by 100 (`rating_raw` is just the raw integer).
* A snapshot is pushed when any tracked value or the state changes, plus a
  heartbeat every 5 seconds, plus one immediately when a client connects.
* `state_source` is `hooks` when the state machines resolved, otherwise
  `derived` (IDLE / BROWSING_MENUS from the song pointer only).

## About
This was mostly started as a quick summer project, and scope creep + long nights spent
in Cheat Engine ended up getting the better of me. So, I took a break from developing this
for a few months and came back. I plan to support this for as long as I feasibly can.

## Disclaimers
**This project is not affiliated with or endorsed by SEGA.**

Development of ChuniRPC was partially assisted with DeepSeek.
Human-written PRs are welcome and highly encouraged!

## Credits
Thank you to [Zetaraku's arcade-songs](https://github.com/zetaraku/arcade-songs) database for providing the main source of jacket art.

## Licensing
Distributed under the [GPLv3 license.](LICENSE)
