#include "hooks.h"

#include <windows.h>

#include <atomic>
#include <cstdint>

#include <MinHook.h>

#include "log.h"
#include "memory.h"
#include "signatures.h"
#include "state_resolver.h"

namespace chunirpc::hooks {
namespace {

// `earth::StateMachine<T>::transition()` is __thiscall (this in ECX), which
// __fastcall reproduces for a single pointer argument on x86/MSVC.
using TransitionFn = void(__fastcall*)(void* self);

std::atomic<int> g_play_mode{-1};
std::atomic<int> g_game_mode{-1};
std::atomic<bool> g_initialized{false};
std::atomic<bool> g_installed{false};
std::atomic<unsigned long long> g_tick{0};

std::uint32_t g_play_vtable = 0;
std::uint32_t g_game_vtable = 0;
TransitionFn g_original_play = nullptr;
TransitionFn g_original_game = nullptr;

int ReadStateField(void* self, std::uint32_t offset) {
    const auto* bytes = static_cast<const std::uint8_t*>(self);
    return *reinterpret_cast<const int*>(bytes + offset);
}

void Publish(std::atomic<int>& slot, int mode, const char* machine) {
    const int previous = slot.exchange(mode, std::memory_order_relaxed);
    g_tick.store(GetTickCount64(), std::memory_order_relaxed);
    if (previous != mode) {
        Log("[state] %s mode %d -> %d", machine, previous, mode);
    }
}

void __fastcall Detour_PlayTransition(void* self) {
    if (self && *reinterpret_cast<const std::uint32_t*>(self) == g_play_vtable) {
        const int next = ReadStateField(self, sig::kNextStateOffset);
        const int current = ReadStateField(self, sig::kCurrentStateOffset);

        // Transition runs every frame; it only acts when a new state is queued.
        // Reading `current` otherwise keeps us in sync if the hook was injected
        // mid-session.
        if (next >= 0 && next < sig::kPlayModeCount) {
            Publish(g_play_mode, next, "play");
        } else if (current >= 0 && current < sig::kPlayModeCount) {
            Publish(g_play_mode, current, "play");
        }
    }
    if (g_original_play) {
        g_original_play(self);
    }
}

void __fastcall Detour_GameTransition(void* self) {
    if (self && *reinterpret_cast<const std::uint32_t*>(self) == g_game_vtable) {
        const int next = ReadStateField(self, sig::kNextStateOffset);
        const int current = ReadStateField(self, sig::kCurrentStateOffset);

        if (next >= sig::kGameModeAdvertise && next <= sig::kGameModeCheckContinue) {
            Publish(g_game_mode, next, "game");
        } else if (current >= sig::kGameModeAdvertise && current <= sig::kGameModeCheckContinue) {
            Publish(g_game_mode, current, "game");
        }
    }
    if (g_original_game) {
        g_original_game(self);
    }
}

struct BoundMachine {
    const char* name;
    const char* anchor;
    std::atomic<int>* mode;
    std::uint32_t* vtable;
    TransitionFn* original;
    LPVOID detour;
};

BoundMachine g_machines[] = {
    {"play", sig::kPlayModeAnchor, &g_play_mode, &g_play_vtable, &g_original_play,
     reinterpret_cast<LPVOID>(&Detour_PlayTransition)},
    {"game", sig::kGameModeAnchor, &g_game_mode, &g_game_vtable, &g_original_game,
     reinterpret_cast<LPVOID>(&Detour_GameTransition)},
};

GameState MapToGameState(int game, int play, bool* known) {
    *known = true;

    if (game == sig::kGameModeAdvertise || game == sig::kGameModeEntry) {
        return GameState::Idle;  // attract / card entry
    }
    if (game == sig::kGameModeCheckContinue) {
        return GameState::BrowsingMenus;
    }

    if (play >= 0) {
        if (play == sig::kPlayMusic) {
            return GameState::PlayingChart;
        }
        if (play == sig::kPlayMusicResult || play == sig::kPlayTotalResult) {
            return GameState::Results;
        }
        return GameState::BrowsingMenus;  // select / menus / tutorial / map ...
    }

    if (game == sig::kGameModePlay) {
        // Inside the Play scene but its sub-state machine has not been observed
        // yet - the next Play transition fills this in.
        return GameState::BrowsingMenus;
    }

    *known = false;
    return GameState::Unknown;
}

}  // namespace

bool Initialize() {
    bool expected = false;
    if (!g_initialized.compare_exchange_strong(expected, true)) {
        return g_installed.load();
    }

    const MH_STATUS init_status = MH_Initialize();
    if (init_status != MH_OK) {
        Log("[hook] MH_Initialize failed: %s", MH_StatusToString(init_status));
        g_initialized.store(false);
        return false;
    }

    int created = 0;
    for (BoundMachine& machine : g_machines) {
        resolve::StateMachineTarget target;
        if (!resolve::ResolveStateMachine(machine.anchor, &target)) {
            Log("[hook] %s: state machine not resolved, skipping", machine.name);
            continue;
        }

        const MH_STATUS status = MH_CreateHook(reinterpret_cast<LPVOID>(target.transition),
                                               machine.detour,
                                               reinterpret_cast<LPVOID*>(machine.original));
        if (status != MH_OK) {
            Log("[hook] %s: MH_CreateHook failed at 0x%08X: %s", machine.name,
                static_cast<unsigned>(target.transition), MH_StatusToString(status));
            continue;
        }

        machine.mode->store(-1, std::memory_order_relaxed);
        *machine.vtable = target.vtable;
        Log("[hook] %s: hooked transition 0x%08X (vtable 0x%08X)", machine.name,
            static_cast<unsigned>(target.transition), static_cast<unsigned>(target.vtable));
        ++created;
    }

    if (created > 0 && MH_EnableHook(MH_ALL_HOOKS) == MH_OK) {
        g_installed.store(true);
        Log("[hook] %d state machine hook(s) enabled", created);
    } else {
        Log("[hook] no state machine hooks installed - falling back to pointer heuristics");
    }

    return g_installed.load();
}

void Shutdown() {
    if (!g_initialized.load()) {
        return;
    }
    MH_DisableHook(MH_ALL_HOOKS);
    MH_Uninitialize();
    g_installed.store(false);
    g_initialized.store(false);
    Log("[hook] MinHook shut down");
}

bool Installed() {
    return g_installed.load();
}

int CurrentGameMode() {
    return g_game_mode.load(std::memory_order_relaxed);
}

bool LastState(GameState* state, unsigned long long* tick_ms) {
    bool known = false;
    const GameState mapped = MapToGameState(g_game_mode.load(std::memory_order_relaxed),
                                           g_play_mode.load(std::memory_order_relaxed), &known);
    if (!known) {
        return false;
    }

    if (state) {
        *state = mapped;
    }
    if (tick_ms) {
        *tick_ms = g_tick.load(std::memory_order_relaxed);
    }
    return true;
}

}  // namespace chunirpc::hooks
