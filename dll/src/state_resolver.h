#pragma once

#include <cstdint>

#include "memory.h"

namespace chunirpc::resolve {

struct StateMachineTarget {
    std::uint32_t vtable = 0;      // runtime VA of `earth::StateMachine<T>` vtable
    std::uint32_t transition = 0;  // runtime VA of `StateMachine<T>::transition()`

    bool ok() const { return vtable != 0 && transition != 0; }
};

// Resolves a state machine class through a unique mode-name string:
//   1. find "PlayModeSelect" / "CheckContinue" in the image,
//   2. find the constructor that stores a pointer to it,
//   3. walk back to the `MOV [reg], <vtable>` that precedes it,
//   4. read vtable slot 7 and follow its jump thunk.
//
// This works across versions because every `earth::StateMachine<T>`
// instantiation compiles to identical machine code - only the embedded data
// (vtable, mode-name pointers) differs, and those are what we follow.
bool ResolveStateMachine(const char* mode_anchor, StateMachineTarget* out);

// Same, against an explicit module range (used by the offline test harness).
bool ResolveStateMachine(const mem::ModuleRange& module, const char* mode_anchor,
                         StateMachineTarget* out);

// Follows `JMP rel32` thunks until a real function body is reached.
std::uint32_t FollowJumpThunk(std::uint32_t address);

// Reads one dword from a vtable.
std::uint32_t VtableSlot(std::uint32_t vtable, int slot);

}  // namespace chunirpc::resolve
