#pragma once

#include <cstddef>
#include <cstdint>
#include <string>
#include <vector>

namespace chunirpc::mem {

struct ModuleRange {
    std::uintptr_t base = 0;
    std::size_t size = 0;

    bool valid() const { return base != 0 && size != 0; }
    std::uintptr_t end() const { return base + size; }
};

// The host process image (chusanApp.exe) - the DLL is injected *into* it.
ModuleRange MainModule();

// True when [address, address + size) can be read without faulting.
bool IsReadable(std::uintptr_t address, std::size_t size);

// Safe reads against the current process. Never throw, never fault the game.
bool ReadRaw(std::uintptr_t address, void* out, std::size_t size);
bool ReadU32(std::uintptr_t address, std::uint32_t* out);
bool ReadI32(std::uintptr_t address, std::int32_t* out);
bool ReadBytes(std::uintptr_t address, std::size_t size, std::string* out);

// Classic multilevel pointer walk, matching the old pymem code:
//   addr = *(uint32*)slot
//   for (offset : offsets[0 .. n-2]) addr = *(uint32*)(addr + offset)
//   return addr + offsets[n-1]
// Returns 0 if any step fails a sanity check.
std::uintptr_t FollowChain(std::uintptr_t slot, const std::vector<std::uint32_t>& offsets);

// A cheap plausibility check for user-mode pointers in a 32-bit process.
bool IsPlausiblePointer(std::uint32_t value);

// True when the page holding `address` is committed and executable.
bool IsExecutable(std::uintptr_t address);

}  // namespace chunirpc::mem
