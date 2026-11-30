#include "state.h"

#include <chrono>

#include <nlohmann/json.hpp>

namespace chunirpc {
namespace {

std::int64_t NowEpochMillis() {
    using namespace std::chrono;
    return duration_cast<milliseconds>(system_clock::now().time_since_epoch()).count();
}

void PutOptionalInt(nlohmann::json& out, const char* key, std::int32_t value) {
    if (value > 0) {
        out[key] = value;
    } else {
        out[key] = nullptr;
    }
}

}  // namespace

const char* StateName(GameState state) {
    switch (state) {
        case GameState::Idle:
            return "IDLE";
        case GameState::BrowsingMenus:
            return "BROWSING_MENUS";
        case GameState::PlayingChart:
            return "PLAYING_CHART";
        case GameState::Results:
            return "RESULTS";
        case GameState::Unknown:
        default:
            return "UNKNOWN";
    }
}

bool Snapshot::operator==(const Snapshot& other) const {
    return state == other.state && from_hooks == other.from_hooks && song_id == other.song_id &&
           diff_id == other.diff_id && chara_id == other.chara_id && has_rating == other.has_rating &&
           rating_raw == other.rating_raw && player_name == other.player_name;
}

std::string SnapshotToJson(const Snapshot& snapshot, std::uint64_t seq) {
    nlohmann::json out;
    out["v"] = 1;
    out["seq"] = seq;
    out["ts"] = NowEpochMillis();
    out["state"] = StateName(snapshot.state);
    out["state_source"] = snapshot.from_hooks ? "hooks" : "derived";

    PutOptionalInt(out, "song_id", snapshot.song_id);
    PutOptionalInt(out, "diff_id", snapshot.song_id > 0 ? snapshot.diff_id : 0);
    PutOptionalInt(out, "chara_id", snapshot.chara_id);
    out["combo"] = snapshot.combo;

    if (snapshot.has_rating) {
        out["rating"] = static_cast<double>(snapshot.rating_raw) / 100.0;
        out["rating_raw"] = snapshot.rating_raw;
    } else {
        out["rating"] = nullptr;
        out["rating_raw"] = nullptr;
    }

    if (!snapshot.player_name.empty()) {
        out["player_name"] = snapshot.player_name;
    } else {
        out["player_name"] = nullptr;
    }

    out["dll"] = CHUNIRPC_HOOK_VERSION;
    return out.dump();
}

}  // namespace chunirpc
