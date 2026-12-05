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
    // the chains at unrelated UI memory that decodes as garbage.
    //
    // AIME card entry is IDLE as well, but that is exactly when the profile
    // starts loading, so IDLE reads are allowed there and skipped during the
    // attract loop.
    const bool card_entry = hooks::CurrentGameMode() == sig::kGameModeEntry;
    if (snapshot.state != GameState::Idle || card_entry) {
        // 2.47 keeps the live profile - including the guest default - in a
        // player block under the rating singleton. The static login copy keeps
        // the last card, so it cannot be used after a guest entry.
        std::uintptr_t block = 0;
        std::int32_t block_level = 0;
        std::int32_t block_rating = 0;
        std::int32_t block_chara = 0;
        if (profile_.scan_player_block && profile_.rating.offsets.size() >= 2) {
            const std::uint32_t index =
                profile_.rating.offsets[profile_.rating.offsets.size() - 2];
            std::vector<std::uint32_t> prefix(profile_.rating.offsets.begin(),
                                              profile_.rating.offsets.end() - 2);
            prefix.push_back(0);
            const std::uintptr_t parent = mem::FollowChain(rating_slot_, prefix);
            std::uint32_t candidate = 0;
            if (parent != 0 && mem::ReadU32(parent + index, &candidate) &&
                mem::IsPlausiblePointer(candidate) &&
                mem::ReadI32(candidate + sig::kPlayerLevelOffset, &block_level) &&
                block_level >= 1 && block_level <= 100 &&
                mem::ReadI32(candidate + profile_.rating.offsets.back(), &block_rating) &&
                block_rating >= 0 && block_rating <= 100000 &&
                mem::ReadI32(candidate + sig::kPlayerCharaOffset, &block_chara) &&
                block_chara >= 0 && block_chara <= 99999) {
                block = candidate;
            }
        }

        const std::uintptr_t name = mem::FollowChain(name_slot_, profile_.name.offsets);
        if (name != 0) {
            snapshot.player_name = ReadPlayerName(name);
        }
        if (block != 0) {
            std::uint32_t name_ptr = 0;
            if (mem::ReadU32(block + sig::kPlayerBlockNameOffset, &name_ptr) &&
                mem::IsPlausiblePointer(name_ptr)) {
                const std::string live_name = ReadPlayerName(name_ptr);
                if (!live_name.empty()) {
                    snapshot.player_name = live_name;
                }
            }
        }

        // A valid live block wins: guest entries read as 0/0/0 while the login
        // copy still holds the previous card's name and rating.
        if (block != 0) {
            snapshot.chara_id = block_chara;
            latched_chara_ = block_chara;
            snapshot.rating_raw = block_rating;
            snapshot.has_rating = true;
            if (!logged_player_block_) {
                Log("[rate] player block level=%d rating=%d chara=%d", block_level, block_rating,
                    block_chara);
                logged_player_block_ = true;
            }
        } else if (!snapshot.player_name.empty()) {
            // Login copy: the name is the validity gate. Card entry is often
            // half-loaded, and reading a zero here latches it and makes the
            // delta guard reject the real rating a moment later.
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

            const std::uintptr_t rating = mem::FollowChain(rating_slot_, profile_.rating.offsets);
            if (rating != 0) {
                std::int32_t raw = 0;
                const bool sane = mem::ReadI32(rating, &raw) && raw >= 0 && raw <= 100000;
                const int delta = raw - latched_rating_;
                if (sane && (!has_latched_rating_ || (delta >= -500 && delta <= 500))) {
                    snapshot.rating_raw = raw;
                    snapshot.has_rating = true;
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
        if (has_latched_rating_ && snapshot.rating_raw != latched_rating_) {
            Log("[rate] %d -> %d", latched_rating_, snapshot.rating_raw);
        }
        latched_rating_ = snapshot.rating_raw;
        has_latched_rating_ = true;
    } else if (has_latched_rating_) {
        snapshot.rating_raw = latched_rating_;
        snapshot.has_rating = true;
    }

    if (profile_.scan_player_block && snapshot.state != last_dump_state_) {
        last_dump_state_ = snapshot.state;
        std::uint32_t profile_ptr = 0;
        std::uint32_t root_ptr = 0;
        if (name_slot_ != 0) {
            mem::ReadU32(name_slot_, &profile_ptr);
        }
        if (rating_slot_ != 0) {
            mem::ReadU32(rating_slot_, &root_ptr);
        }
        Log("[dbg] state=%s mode=%d login=0x%X ratingroot=0x%X name='%s'", StateName(snapshot.state),
            hooks::CurrentGameMode(), profile_ptr, root_ptr, snapshot.player_name.c_str());

        std::vector<std::uint32_t> prefix(profile_.rating.offsets.begin(),
                                          profile_.rating.offsets.end() - 2);
        prefix.push_back(0);
        const std::uintptr_t parent = mem::FollowChain(rating_slot_, prefix);
        if (parent != 0) {
            const std::uint32_t index = profile_.rating.offsets[profile_.rating.offsets.size() - 2];
            std::uint32_t live = 0;
            if (mem::ReadU32(parent + index, &live) && mem::IsPlausiblePointer(live)) {
                std::uint32_t name_ptr = 0;
                std::int32_t level = 0;
                std::int32_t rating = 0;
                std::int32_t chara = 0;
                mem::ReadU32(live + sig::kPlayerBlockNameOffset, &name_ptr);
                mem::ReadI32(live + sig::kPlayerLevelOffset, &level);
                mem::ReadI32(live + profile_.rating.offsets.back(), &rating);
                mem::ReadI32(live + sig::kPlayerCharaOffset, &chara);
                Log("[dbg] live +0x%X 0x%X level=%d rating=%d chara=%d name='%s'", index, live,
                    level, rating, chara,
                    mem::IsPlausiblePointer(name_ptr) ? ReadPlayerName(name_ptr).c_str() : "");
            }
            for (std::uint32_t offset = sig::kPlayerBlockStart;
                 offset <= sig::kPlayerBlockEnd; offset += 4) {
                std::uint32_t block = 0;
                if (!mem::ReadU32(parent + offset, &block) ||
                    !mem::IsPlausiblePointer(block)) {
                    continue;
                }
                std::int32_t level = 0;
                std::int32_t rating = 0;
                std::int32_t chara = 0;
                if (!mem::ReadI32(block + sig::kPlayerLevelOffset, &level) ||
                    !mem::ReadI32(block + profile_.rating.offsets.back(), &rating) ||
                    !mem::ReadI32(block + sig::kPlayerCharaOffset, &chara)) {
                    continue;
                }
                if (level < 0 || level > 100 || rating < 0 || rating > 100000) {
                    continue;
                }
                if (level == 0 && chara == 0) {
                    continue;
                }
                if (offset != index) {
                    Log("[dbg] block +0x%X 0x%X level=%d rating=%d chara=%d", offset, block, level,
                        rating, chara);
                }
            }
        }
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
