#pragma once

#include <cstddef>
#include <cstdint>
#include <cstring>
#include <vector>

// ---------------------------------------------------------------------------
// Signatures for chusanApp.exe.
//
// Verified against:
//   SDHD 2.50 (CHUNITHM Mate)     sha256 510ea682...663b3f0d
//   SDHD 2.47 (CHUNITHM X-VERSE-X) sha256 a1a38f13...8bad8b7c5
//
// The state machine hooks (see state_resolver.cpp) need no per-version data:
// every `earth::StateMachine<T>` instantiation compiles to identical code, so
// the class is found through its mode-name string and validated against the
// shared transition prologue.
//
// The pointer chains do differ per version, hence the Profile table below.
// Patterns are scanned first; the fallback RVA is only used if a pattern does
// not match (and can be zero to disable a field).
// ---------------------------------------------------------------------------
namespace chunirpc::sig {

// --- pointer chains -------------------------------------------------------

struct FieldSignature {
    const char* name;
    const char* pattern;                 // AOB resolving to the static pointer slot
    std::uint32_t fallback_rva;          // 0 => no fallback (field disabled)
    std::vector<std::uint32_t> offsets;  // chain walked from the slot
    int slot_disp_offset;                // -1 => match is the slot, >=0 => abs32 at match+off
};

struct Profile {
    const char* version;
    std::uint32_t image_size;  // SizeOfImage of chusanApp.exe, used to auto-detect
    FieldSignature chart;      // song_id at +0, diff_id at +4
    FieldSignature name;       // char* to a NUL-terminated name
    FieldSignature rating;     // int, scaled by 100
    FieldSignature chara;      // int character id (0 = default penguin)
    bool scan_player_block = false;  // rating lives in the player block array
};

inline constexpr std::uint32_t kSongIdOffset = 0x00;
inline constexpr std::uint32_t kDiffIdOffset = 0x04;
inline constexpr std::size_t kPlayerNameBytes = 32;

// 2.47+ player block array: the live profile block (level, rating, character)
// sits somewhere in this range off the rating singleton's parent.
inline constexpr std::uint32_t kPlayerBlockStart = 0x180;
inline constexpr std::uint32_t kPlayerBlockEnd = 0x400;
inline constexpr std::uint32_t kPlayerLevelOffset = 0x1A0;
inline constexpr std::uint32_t kPlayerCharaOffset = 0x1B8;
inline constexpr std::uint32_t kPlayerBlockNameOffset = 0x184;  // char* to the live name

// `if (g == 0) g = new(...)` singleton that creates the chart/profile root.
//   CMP dword ptr [g],0 ; JNZ ... ; PUSH <size> ; CALL ... ; ADD ESP,4 ;
//   MOV [EBP-x],EAX
inline constexpr char kChartPattern[] =
    "83 3D ?? ?? ?? ?? 00 75 ?? 68 D4 00 00 00 E8 ?? ?? ?? ?? 83 C4 04 89 45 F0";

// Same shape for the rating singleton in projView::System's constructor.
inline constexpr char kRatingPattern[] =
    "83 3D ?? ?? ?? ?? 00 75 ?? 68 B8 00 00 00 E8 ?? ?? ?? ?? 83 C4 04 89 45 EC";

// --- SDHD 2.50 (CHUNITHM Mate) -------------------------------------------
inline const Profile kProfileSDHD250{
    "SDHD2.50",
    0x1E9E000u,
    {"chart", kChartPattern, 0x018A0B80u, {0x3C, 0x04, 0x1AC, 0x1D8}, 2},
    {"player_name", kChartPattern, 0x018A0B80u, {0x3C, 0x04, 0x224, 0x184, 0x00}, 2},
    {"rating", kRatingPattern, 0x018B96D4u, {0x90, 0x1C, 0x04, 0x224, 0x1A8}, 2},
    {"chara_id", kChartPattern, 0x018A0B80u, {0x3C, 0x04, 0x224, 0x1B8}, 2},
    false,
};

// --- SDHD 2.47 (CHUNITHM X-VERSE-X) --------------------------------------
// Name still comes from the static profile pointer (0x01C74D44, +0x128).
// The rating is NOT on that copy: it's the live player block under the rating
// singleton (0x01C78E6C), same shape as 2.50 but index +0x21C instead of
// +0x224. Level sits at +0x1A0, rating at +0x1A8, character at +0x1B8.
inline const Profile kProfileSDHD247{
    "SDHD2.47",
    0x1E5E000u,
    {"chart", kChartPattern, 0x0186037Cu, {0x3C, 0x04, 0x1AC, 0x1D8}, 2},
    {"player_name", nullptr, 0x01874D44u, {0x128, 0x00}, -1},
    {"rating", kRatingPattern, 0x01878E6Cu, {0x90, 0x1C, 0x04, 0x21C, 0x1A8}, 2},
    {"chara_id", kChartPattern, 0x0186037Cu, {0x3C, 0x04, 0x1AC, 0x1E0}, 2},
    true,
};

// Combo is only telemetry now and the 2.50 slot is invalid; kept disabled.
inline const FieldSignature kComboChain{"combo", nullptr, 0u, {}, -1};

// Picks the chain table from `version=` in config.ini. Returns nullptr for an
// unknown value so the caller can fall back to image-size detection.
inline const Profile* FindProfile(const char* version) {
    if (version == nullptr || version[0] == '\0') {
        return nullptr;
    }
    if (std::strstr(version, "2.47") != nullptr || std::strstr(version, "X-VERSE") != nullptr) {
        return &kProfileSDHD247;
    }
    if (std::strstr(version, "2.50") != nullptr || std::strstr(version, "2.51") != nullptr ||
        std::strstr(version, "Mate") != nullptr) {
        return &kProfileSDHD250;
    }
    return nullptr;
}

// Auto-detects by the host image size, so one DLL build works in every
// supported install without touching config.ini.
inline const Profile& ProfileForImageSize(std::uint32_t image_size) {
    if (image_size == kProfileSDHD247.image_size) {
        return kProfileSDHD247;
    }
    return kProfileSDHD250;
}

// --- state machine resolution --------------------------------------------

// Mode-name strings stored by each class constructor (unique in both images).
inline constexpr char kPlayModeAnchor[] = "PlayModeSelect";
inline constexpr char kGameModeAnchor[] = "CheckContinue";

// Shared `earth::StateMachine<T>::transition()` prologue; only the JL
// displacement is relative.
inline constexpr char kTransitionPrologue[] =
    "56 8B F1 83 7E 14 00 7C ?? 8B 06 57 FF 50 18 8B 46 14 8B CE 89 46 10";

// earth::StateMachine<T> layout: +0x10 current state, +0x14 requested state.
inline constexpr std::uint32_t kCurrentStateOffset = 0x10;
inline constexpr std::uint32_t kNextStateOffset = 0x14;
inline constexpr int kTransitionVtableSlot = 7;

// projGame::Game modes: Advertise, Entry, Play, CheckContinue.
inline constexpr int kGameModeAdvertise = 0;
inline constexpr int kGameModeEntry = 1;
inline constexpr int kGameModePlay = 2;
inline constexpr int kGameModeCheckContinue = 3;

// projGame::Play modes: 6 PlaySelect, 0x0B PlayMusic, 0x0C PlayMusicResult,
// 0x0D PlayTotalResult (see the README table for all 17).
inline constexpr int kPlayModeSelect = 0x06;
inline constexpr int kPlayMusic = 0x0B;
inline constexpr int kPlayMusicResult = 0x0C;
inline constexpr int kPlayTotalResult = 0x0D;
inline constexpr int kPlayModeCount = 17;

}  // namespace chunirpc::sig
