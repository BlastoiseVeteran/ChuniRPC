#pragma once

#include <cstdint>

#include "memory.h"
#include "signatures.h"
#include "state.h"

namespace chunirpc {

// Reads the live game values and turns them into a Snapshot.
//
// The explicit state comes from the `earth::StateMachine` transition hooks
// (projGame::Game and projGame::Play). If those signatures cannot be resolved,
// the tracker degrades to IDLE / BROWSING_MENUS from song id alone - it never
// guesses PLAYING_CHART from the combo counter any more.
class Tracker {
public:
    explicit Tracker(mem::ModuleRange module, const sig::Profile& profile);

    // Resolves the static pointer slots. Cheap when nothing is configured, so
    // it is safe to call periodically.
    void ResolveSignatures();

    Snapshot Sample();

    const mem::ModuleRange& module() const { return module_; }

private:
    std::uintptr_t ResolveSlot(const sig::FieldSignature& field) const;

    mem::ModuleRange module_;
    const sig::Profile& profile_;
    std::uintptr_t chart_slot_ = 0;
    std::uintptr_t name_slot_ = 0;
    std::uintptr_t rating_slot_ = 0;
    std::uintptr_t chara_slot_ = 0;
    std::uintptr_t combo_slot_ = 0;

    // Last known-good values. The chart/profile object is rebuilt when a chart
    // starts, so the pointer chains can read zero for a few seconds right when
    // the state machine says PLAYING_CHART. Carrying the previous values keeps
    // the presence correct for the whole song.
    std::int32_t latched_song_ = 0;
    std::int32_t latched_diff_ = 0;
    std::int32_t latched_rating_ = 0;
    bool has_latched_rating_ = false;
    std::int32_t latched_chara_ = 0;
    std::string latched_name_;
    bool logged_player_block_ = false;
    GameState last_dump_state_ = GameState::Unknown;

    bool logged_chart_ = false;
    bool logged_name_ = false;
    bool logged_rating_ = false;
    bool logged_chara_ = false;
};

}  // namespace chunirpc
