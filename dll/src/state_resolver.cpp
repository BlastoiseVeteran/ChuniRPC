#include "state_resolver.h"

#include <cstddef>

#include "log.h"
#include "memory.h"
#include "pattern_scan.h"
#include "signatures.h"

namespace chunirpc::resolve {
namespace {

constexpr int kBackscanBytes = 0x100;  // constructor writes the vtable just before the name array
constexpr int kMaxJumpHops = 4;

bool IsVtableCandidate(const mem::ModuleRange& module, std::uint32_t address) {
    if (!mem::IsPlausiblePointer(address) || (address & 3) != 0) {
        return false;
    }

    // A state-machine vtable starts with the per-class update override, and all
    // following slots are code pointers inside the module (or null terminator).
    for (int slot = 0; slot < 8; ++slot) {
        std::uint32_t entry = 0;
        if (!mem::ReadU32(static_cast<std::uintptr_t>(address) + slot * 4, &entry)) {
            return false;
        }
        if (slot == 0 && entry == 0) {
            return false;
        }
        if (entry != 0 && (entry < module.base || entry >= module.end())) {
            return false;
        }
    }
    return true;
}

}  // namespace

std::uint32_t FollowJumpThunk(std::uint32_t address) {
    for (int hop = 0; hop < kMaxJumpHops; ++hop) {
        std::uint8_t opcode = 0;
        if (!mem::ReadRaw(address, &opcode, sizeof(opcode)) || opcode != 0xE9) {
            break;
        }
        std::int32_t displacement = 0;
        if (!mem::ReadRaw(static_cast<std::uintptr_t>(address) + 1, &displacement,
                          sizeof(displacement))) {
            break;
        }
        const std::uint32_t next =
            static_cast<std::uint32_t>(static_cast<std::int64_t>(address) + 5 + displacement);
        if (next == address) {
            break;
        }
        address = next;
    }
    return address;
}

std::uint32_t VtableSlot(std::uint32_t vtable, int slot) {
    std::uint32_t value = 0;
    if (!mem::ReadU32(static_cast<std::uintptr_t>(vtable) + static_cast<std::size_t>(slot) * 4,
                      &value)) {
        return 0;
    }
    return value;
}

bool ResolveStateMachine(const char* mode_anchor, StateMachineTarget* out) {
    return ResolveStateMachine(mem::MainModule(), mode_anchor, out);
}

bool ResolveStateMachine(const mem::ModuleRange& module, const char* mode_anchor,
                         StateMachineTarget* out) {
    if (!mode_anchor || !out) {
        return false;
    }
    *out = StateMachineTarget{};

    const std::uintptr_t text = scan::FindString(module, mode_anchor);
    if (text == 0) {
        Log("[resolve] '%s': mode-name string not found", mode_anchor);
        return false;
    }

    const std::uintptr_t reference = scan::FindPointerRef(module, text);
    if (reference == 0) {
        Log("[resolve] '%s': no constructor references 0x%08X", mode_anchor,
            static_cast<unsigned>(text));
        return false;
    }

    // The constructor stores `MOV dword ptr [reg], <vtable>` a little before it
    // builds the mode-name array.
    for (int delta = 0; delta <= kBackscanBytes; ++delta) {
        const std::uintptr_t candidate = reference - static_cast<std::uintptr_t>(delta);
        if (candidate + 6 > reference) {
            continue;
        }

        std::uint8_t opcode = 0;
        std::uint8_t modrm = 0;
        if (!mem::ReadRaw(candidate, &opcode, sizeof(opcode)) || opcode != 0xC7) {
            continue;
        }
        if (!mem::ReadRaw(candidate + 1, &modrm, sizeof(modrm)) || modrm == 0xC7) {
            continue;  // C7 C7 is not a valid `mov r/m32, imm32`
        }

        std::uint32_t immediate = 0;
        if (!mem::ReadRaw(candidate + 2, &immediate, sizeof(immediate))) {
            continue;
        }
        if (!IsVtableCandidate(module, immediate)) {
            continue;
        }

        const std::uint32_t thunk = VtableSlot(immediate, sig::kTransitionVtableSlot);
        if (thunk == 0) {
            continue;
        }
        const std::uint32_t transition = FollowJumpThunk(thunk);

        // Sanity-check the resolved body against the shared transition prologue.
        if (!scan::MatchAt(transition, sig::kTransitionPrologue)) {
            Log("[resolve] '%s': vtable 0x%08X slot %d -> 0x%08X is not a transition function",
                mode_anchor, static_cast<unsigned>(immediate), sig::kTransitionVtableSlot,
                static_cast<unsigned>(transition));
            continue;
        }

        out->vtable = immediate;
        out->transition = transition;
        Log("[resolve] '%s': vtable 0x%08X, transition 0x%08X (thunk 0x%08X)", mode_anchor,
            static_cast<unsigned>(immediate), static_cast<unsigned>(transition),
            static_cast<unsigned>(thunk));
        return true;
    }

    Log("[resolve] '%s': no vtable found near 0x%08X", mode_anchor,
        static_cast<unsigned>(reference));
    return false;
}

}  // namespace chunirpc::resolve
