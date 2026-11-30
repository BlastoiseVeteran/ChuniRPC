#pragma once

#include <cstddef>
#include <cstdint>
#include <vector>

#include "memory.h"

namespace chunirpc::scan {

struct Pattern {
    std::vector<std::uint8_t> bytes;
    std::vector<std::uint8_t> mask;  // 0xFF = fixed byte, 0x00 = wildcard
    std::size_t first_fixed = 0;
    bool has_fixed = false;

    bool valid() const { return !bytes.empty(); }
    std::size_t length() const { return bytes.size(); }
};

// Parses "4A 8B ?? 12 ?" style signatures.
Pattern Parse(const char* text);

// False for null / all-wildcard signatures (placeholders must never match).
bool HasFixedBytes(const char* text);

// Scans the committed, readable regions of `range` and returns the first match.
// Returns 0 when the pattern is invalid, has no fixed bytes, or does not match.
std::uintptr_t Find(const mem::ModuleRange& range, const char* text);

// True when `pattern` matches at exactly `address`.
bool MatchAt(std::uintptr_t address, const char* text);

// Finds a NUL-terminated ASCII string inside the module (used as a content
// anchor for classes whose code is byte-identical across instantiations).
std::uintptr_t FindString(const mem::ModuleRange& range, const char* text,
                          std::size_t* out_length = nullptr);

// Finds a 4-byte little-endian reference to `target` anywhere in the module.
// Used to locate the constructor that stores a mode-name pointer.
std::uintptr_t FindPointerRef(const mem::ModuleRange& range, std::uintptr_t target);

}  // namespace chunirpc::scan
