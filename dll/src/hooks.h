#pragma once

#include "state.h"

namespace chunirpc::hooks {

// Initializes MinHook and installs every hook whose signature is real.
// Placeholder signatures are logged and skipped; the tracker then derives the
// state from memory instead.
bool Initialize();

void Shutdown();

// True when at least one detour is live.
bool Installed();

// State reported by the last detour that fired (sticky until the next one).
bool LastState(GameState* state, unsigned long long* tick_ms);

// Raw game-mode value from the last detour (sig::kGameMode*), or -1.
int CurrentGameMode();

}  // namespace chunirpc::hooks
