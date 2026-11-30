#include "tracker.h"

#include <windows.h>

#include <string>
#include <utility>

#include "hooks.h"
#include "log.h"
#include "pattern_scan.h"

namespace chunirpc {
namespace {

std::string WideToUtf8(const std::wstring& wide) {
    if (wide.empty()) {
        return {};
    }
    const int size = WideCharToMultiByte(CP_UTF8, 0, wide.c_str(), static_cast<int>(wide.size()),
                                         nullptr, 0, nullptr, nullptr);
    if (size <= 0) {
        return {};
    }
    std::string out(static_cast<std::size_t>(size), '\0');
    WideCharToMultiByte(CP_UTF8, 0, wide.c_str(), static_cast<int>(wide.size()), &out[0], size,
                        nullptr, nullptr);
    return out;
}

std::string DecodeToUtf8(const std::string& raw, UINT code_page, DWORD flags, std::wstring* wide_out) {
    if (raw.empty()) {
        return {};
    }
    const int wide_len = MultiByteToWideChar(code_page, flags, raw.c_str(),
                                             static_cast<int>(raw.size()), nullptr, 0);
    if (wide_len <= 0) {
        return {};
    }
    std::wstring wide(static_cast<std::size_t>(wide_len), L'\0');
    MultiByteToWideChar(code_page, flags, raw.c_str(), static_cast<int>(raw.size()), &wide[0],
                        wide_len);
    if (wide_out) {
        *wide_out = wide;
    }
    return WideToUtf8(wide);
}

// Rejects the glyph/pointer garbage the profile chain can point at before a
// player logs in (e.g. "ï¾€ãƒ½â–¬hâŒ‚[â–¬"): box drawing, private-use and control
// characters never appear in a real CHUNITHM name.
bool LooksLikeName(const std::wstring& wide) {
    if (wide.empty()) {
        return false;
    }
    for (const wchar_t wc : wide) {
        if (wc < 0x20 || wc == 0x7F) {
            return false;
        }
        if (wc >= 0x2500 && wc <= 0x257F) {  // box drawing
            return false;
        }
        if (wc >= 0xE000 && wc <= 0xF8FF) {  // private use
            return false;
        }
        if (wc == 0xFFFD || wc >= 0xFFF0) {  // replacement / specials
            return false;
        }
    }
    return true;
}

// The game name field is fixed-width, NUL padded, and may be UTF-8 or Shift-JIS.
std::string ReadPlayerName(std::uintptr_t address) {
    std::string raw;
    if (address == 0 || !mem::ReadBytes(address, sig::kPlayerNameBytes, &raw)) {
        return {};
    }

    const std::string::size_type nul = raw.find('\0');
    if (nul != std::string::npos) {
        raw.resize(nul);
    }

    while (!raw.empty() && (raw.back() == ' ' || raw.back() == '\t' || raw.back() == '\r' ||
                            raw.back() == '\n')) {
        raw.pop_back();
    }
    if (raw.empty()) {
        return {};
    }

    std::wstring wide;
    std::string decoded = DecodeToUtf8(raw, CP_UTF8, MB_ERR_INVALID_CHARS, &wide);
    if (decoded.empty() || !LooksLikeName(wide)) {
        decoded = DecodeToUtf8(raw, 932, 0, &wide);  // Shift-JIS
    }
    if (decoded.empty() || !LooksLikeName(wide)) {
        return {};
    }
    return decoded;
}

bool IsValidSongId(std::int32_t song_id) {
    return song_id > 0 && song_id <= 99999;
}

}  // namespace

Tracker::Tracker(mem::ModuleRange module, const sig::Profile& profile)
    : module_(module), profile_(profile) {}

std::uintptr_t Tracker::ResolveSlot(const sig::FieldSignature& field) const {
    if (scan::HasFixedBytes(field.pattern)) {
        const std::uintptr_t hit = scan::Find(module_, field.pattern);
        if (hit != 0) {
            if (field.slot_disp_offset >= 0) {
                std::uint32_t absolute = 0;
                if (mem::ReadU32(hit + static_cast<std::size_t>(field.slot_disp_offset),
                                 &absolute) &&
                    mem::IsPlausiblePointer(absolute)) {
                    return absolute;
                }
            } else {
                return hit;
            }
        }
    }

    if (!module_.valid() || field.fallback_rva == 0) {
        return 0;
    }
    return module_.base + field.fallback_rva;
}

void Tracker::ResolveSignatures() {
    const std::uintptr_t chart = ResolveSlot(profile_.chart);
    const std::uintptr_t name = ResolveSlot(profile_.name);
    const std::uintptr_t rating = ResolveSlot(profile_.rating);
    const std::uintptr_t chara = ResolveSlot(profile_.chara);
    const std::uintptr_t combo = ResolveSlot(sig::kComboChain);

    if (!logged_chart_ && chart != 0) {
        Log("[sig] chart slot -> 0x%08X", static_cast<unsigned>(chart));
        logged_chart_ = true;
    }
    if (!logged_name_ && name != 0) {
        Log("[sig] player_name slot -> 0x%08X", static_cast<unsigned>(name));
        logged_name_ = true;
    }
    if (!logged_rating_ && rating != 0) {
        Log("[sig] rating slot -> 0x%08X", static_cast<unsigned>(rating));
        logged_rating_ = true;
    }
    if (!logged_chara_ && chara != 0) {
        Log("[sig] chara slot -> 0x%08X", static_cast<unsigned>(chara));
        logged_chara_ = true;
    }

    chart_slot_ = chart;
    name_slot_ = name;
    rating_slot_ = rating;
    chara_slot_ = chara;
    combo_slot_ = combo;
}

Snapshot Tracker::Sample() {
    Snapshot snapshot;

    const std::uintptr_t chart = mem::FollowChain(chart_slot_, profile_.chart.offsets);
    if (chart != 0) {
        std::int32_t song_id = 0;
        std::int32_t diff_id = 0;
        if (mem::ReadI32(chart + sig::kSongIdOffset, &song_id) && IsValidSongId(song_id)) {
            snapshot.song_id = song_id;
        }
        if (mem::ReadI32(chart + sig::kDiffIdOffset, &diff_id) && diff_id >= 0 && diff_id <= 5) {
            snapshot.diff_id = diff_id;
        }
    }

    const std::uintptr_t combo = mem::FollowChain(combo_slot_, sig::kComboChain.offsets);
    if (combo != 0) {
        std::int32_t combo_count = 0;
        if (mem::ReadI32(combo, &combo_count) && combo_count >= 0) {
            snapshot.combo = combo_count;
        }
    }

    // State: hooks win, pointers are only a coarse fallback.
    GameState hooked = GameState::Unknown;
    unsigned long long tick = 0;
    if (hooks::LastState(&hooked, &tick)) {
        snapshot.state = hooked;
        snapshot.from_hooks = true;
    } else {
        // Without the state-machine hooks we cannot know whether a chart is
        // running, so never claim PLAYING_CHART here.
        snapshot.state =
            IsValidSongId(snapshot.song_id) ? GameState::BrowsingMenus : GameState::Idle;
    }

    // Profile fields only exist once a card is in. The attract loop can point
    // the chains at unrelated UI memory that decodes as garbage, so the name is
    // the validity gate: no sane name means no profile, and rating/chara are
    // not reported either.
    //
    // AIME card entry is IDLE as well, but that is exactly when the profile
    // starts loading, so IDLE reads are allowed there and skipped during the
    // attract loop.
    const bool card_entry = hooks::CurrentGameMode() == sig::kGameModeEntry;
    if (snapshot.state != GameState::Idle || card_entry) {
        const std::uintptr_t name = mem::FollowChain(name_slot_, profile_.name.offsets);
        if (name != 0) {
            snapshot.player_name = ReadPlayerName(name);
        }

        if (!snapshot.player_name.empty()) {
            const std::uintptr_t rating =
                mem::FollowChain(rating_slot_, profile_.rating.offsets);
            if (rating != 0) {
                std::int32_t raw = 0;
                if (mem::ReadI32(rating, &raw) && raw >= 0 && raw <= 1000000) {
                    snapshot.rating_raw = raw;
                    snapshot.has_rating = true;
                }
            }

            const std::uintptr_t chara = mem::FollowChain(chara_slot_, profile_.chara.offsets);
            if (chara != 0) {
                std::int32_t chara_id = 0;
                // 0 is the default penguin and is a valid id.
                if (mem::ReadI32(chara, &chara_id) && chara_id >= 0 && chara_id <= 99999) {
                    snapshot.chara_id = chara_id;
                    if (chara_id > 0) {
                        latched_chara_ = chara_id;
                    }
                }
            }
        }
    }

    // The chart/profile objects are reallocated when a chart starts, so the
    // chains can read nothing for a moment exactly when we need them. Carry the
    // last good values through PLAYING_CHART/RESULTS, but only for a real
    // logged-in session: during the attract demo the same modes run with no
    // player attached, and latching there would claim you are playing a demo.
    //
    // IDLE means the title screen / card entry: whatever we had belongs to the
    // previous card, so drop it before the (empty) profile is latched again.
    if (snapshot.state == GameState::Idle) {
        latched_song_ = 0;
        latched_diff_ = 0;
        latched_name_.clear();
        latched_rating_ = 0;
        has_latched_rating_ = false;
        latched_chara_ = 0;
    }

    if (!snapshot.player_name.empty()) {
        latched_name_ = snapshot.player_name;
    } else if (!latched_name_.empty()) {
        snapshot.player_name = latched_name_;
    }

    if (snapshot.has_rating) {
        latched_rating_ = snapshot.rating_raw;
        has_latched_rating_ = true;
    } else if (has_latched_rating_) {
        snapshot.rating_raw = latched_rating_;
        snapshot.has_rating = true;
    }

    // The chart/profile object is rebuilt when a chart starts and the chara
    // field reads zero for the whole song; keep the last real id so the small
    // image does not fall back to the penguin mid-chart.
    if (snapshot.chara_id <= 0 && latched_chara_ > 0) {
        snapshot.chara_id = latched_chara_;
    }

    const bool in_chart = snapshot.state == GameState::PlayingChart ||
                          snapshot.state == GameState::Results;
    const bool profile_known = snapshot.has_rating && !snapshot.player_name.empty();

    if (IsValidSongId(snapshot.song_id)) {
        if (profile_known) {
            latched_song_ = snapshot.song_id;
            latched_diff_ = snapshot.diff_id;
        }
    } else if (in_chart && profile_known && IsValidSongId(latched_song_)) {
        snapshot.song_id = latched_song_;
        snapshot.diff_id = latched_diff_;
    }

    return snapshot;
}

}  // namespace chunirpc
