#pragma once

#include <cstdint>
#include <string>

namespace chunirpc {

enum class GameState {
    Unknown = 0,
    Idle,
    BrowsingMenus,
    PlayingChart,
    Results,
};

// Wire name pushed over the pipe ("IDLE", "BROWSING_MENUS", ...).
const char* StateName(GameState state);

struct Snapshot {
    GameState state = GameState::Unknown;
    bool from_hooks = false;  // state came from a MinHook detour, not the fallback

    std::int32_t song_id = 0;
    std::int32_t diff_id = 0;
    std::int32_t chara_id = 0;
    std::int32_t combo = 0;

    bool has_rating = false;
    std::int32_t rating_raw = 0;  // rating * 100

    std::string player_name;  // UTF-8, empty when unknown

    // combo is deliberately excluded: it changes on every note and would make
    // the DLL push a snapshot at poll rate for no benefit.
    bool operator==(const Snapshot& other) const;
    bool operator!=(const Snapshot& other) const { return !(*this == other); }
};

// One newline-delimited JSON object (no trailing newline).
std::string SnapshotToJson(const Snapshot& snapshot, std::uint64_t seq);

}  // namespace chunirpc
