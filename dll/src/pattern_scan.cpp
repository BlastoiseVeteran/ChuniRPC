#include "pattern_scan.h"

#include <windows.h>

#include <cstring>
#include <string>

namespace chunirpc::scan {
namespace {

int HexValue(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

bool Skippable(char c) {
    return c == ' ' || c == '\t' || c == '\r' || c == '\n';
}

bool ReadableProtection(DWORD protect) {
    if (protect & (PAGE_NOACCESS | PAGE_GUARD)) {
        return false;
    }
    switch (protect & 0xFF) {
        case PAGE_READONLY:
        case PAGE_READWRITE:
        case PAGE_WRITECOPY:
        case PAGE_EXECUTE_READ:
        case PAGE_EXECUTE_READWRITE:
        case PAGE_EXECUTE_WRITECOPY:
            return true;
        default:
            return false;
    }
}

// Calls fn(start, size) for every committed readable region inside `range`.
// Stops early when fn returns true.
template <typename Fn>
void ForEachRegion(const mem::ModuleRange& range, Fn&& fn) {
    if (!range.valid()) {
        return;
    }

    const std::uintptr_t module_end = range.end();
    std::uintptr_t cursor = range.base;

    while (cursor < module_end) {
        MEMORY_BASIC_INFORMATION mbi = {};
        if (VirtualQuery(reinterpret_cast<LPCVOID>(cursor), &mbi, sizeof(mbi)) == 0) {
            break;
        }

        const std::uintptr_t region_base = reinterpret_cast<std::uintptr_t>(mbi.BaseAddress);
        const std::uintptr_t region_end = region_base + mbi.RegionSize;

        if (mbi.State == MEM_COMMIT && ReadableProtection(mbi.Protect)) {
            const std::uintptr_t start = region_base > range.base ? region_base : range.base;
            const std::uintptr_t stop = region_end < module_end ? region_end : module_end;
            if (stop > start && fn(start, static_cast<std::size_t>(stop - start))) {
                return;
            }
        }

        if (region_end <= cursor) {
            break;
        }
        cursor = region_end;
    }
}

bool FindInBuffer(const std::uint8_t* data, std::size_t size, const Pattern& pattern,
                  std::size_t* hit_offset) {
    if (!data || !hit_offset || size < pattern.length() || pattern.length() == 0) {
        return false;
    }

    const std::size_t limit = size - pattern.length();
    const std::size_t first_probe = pattern.first_fixed;

    for (std::size_t offset = 0; offset <= limit; ++offset) {
        if (data[offset + first_probe] != pattern.bytes[pattern.first_fixed]) {
            continue;
        }

        std::size_t i = 0;
        for (; i < pattern.length(); ++i) {
            if (pattern.mask[i] != 0 && data[offset + i] != pattern.bytes[i]) {
                break;
            }
        }
        if (i == pattern.length()) {
            *hit_offset = offset;
            return true;
        }
    }
    return false;
}

}  // namespace

Pattern Parse(const char* text) {
    Pattern pattern;
    if (!text) {
        return pattern;
    }

    const char* cursor = text;
    while (*cursor) {
        while (Skippable(*cursor)) {
            ++cursor;
        }
        if (!*cursor) {
            break;
        }

        if (*cursor == '?') {
            pattern.bytes.push_back(0);
            pattern.mask.push_back(0x00);
            ++cursor;
            if (*cursor == '?') {
                ++cursor;  // consume the second '?' of "??"
            }
            continue;
        }

        const int high = HexValue(*cursor);
        if (high < 0) {
            return Pattern{};
        }
        ++cursor;

        const int low = HexValue(*cursor);
        if (low < 0) {
            return Pattern{};
        }
        ++cursor;

        pattern.bytes.push_back(static_cast<std::uint8_t>((high << 4) | low));
        pattern.mask.push_back(0xFF);
    }

    for (std::size_t i = 0; i < pattern.mask.size(); ++i) {
        if (pattern.mask[i] != 0) {
            pattern.first_fixed = i;
            pattern.has_fixed = true;
            break;
        }
    }

    if (!pattern.has_fixed) {
        pattern.bytes.clear();
        pattern.mask.clear();
    }
    return pattern;
}

bool HasFixedBytes(const char* text) {
    return Parse(text).valid();
}

std::uintptr_t Find(const mem::ModuleRange& range, const char* text) {
    const Pattern pattern = Parse(text);
    if (!pattern.valid()) {
        return 0;
    }

    std::uintptr_t result = 0;
    ForEachRegion(range, [&](std::uintptr_t start, std::size_t size) {
        const auto* bytes = reinterpret_cast<const std::uint8_t*>(start);
        std::size_t hit = 0;
        if (FindInBuffer(bytes, size, pattern, &hit)) {
            result = start + hit;
            return true;
        }
        return false;
    });
    return result;
}

bool MatchAt(std::uintptr_t address, const char* text) {
    const Pattern pattern = Parse(text);
    if (!pattern.valid() || address == 0) {
        return false;
    }

    std::vector<std::uint8_t> actual(pattern.length(), 0);
    if (!mem::ReadRaw(address, actual.data(), actual.size())) {
        return false;
    }

    for (std::size_t i = 0; i < pattern.length(); ++i) {
        if (pattern.mask[i] != 0 && actual[i] != pattern.bytes[i]) {
            return false;
        }
    }
    return true;
}

std::uintptr_t FindString(const mem::ModuleRange& range, const char* text,
                          std::size_t* out_length) {
    if (!text || !*text) {
        return 0;
    }

    const std::size_t length = std::strlen(text);
    if (out_length) {
        *out_length = length;
    }

    std::uintptr_t result = 0;
    ForEachRegion(range, [&](std::uintptr_t start, std::size_t size) {
        if (size <= length) {
            return false;
        }

        const char* base = reinterpret_cast<const char*>(start);
        const std::size_t limit = size - length;
        for (std::size_t i = 0; i <= limit; ++i) {
            const char* hit = static_cast<const char*>(
                std::memchr(base + i, text[0], limit - i + 1));
            if (!hit) {
                break;
            }
            if (std::memcmp(hit, text, length) == 0) {
                result = reinterpret_cast<std::uintptr_t>(hit);
                return true;
            }
            i = static_cast<std::size_t>(hit - base);
        }
        return false;
    });
    return result;
}

std::uintptr_t FindPointerRef(const mem::ModuleRange& range, std::uintptr_t target) {
    const std::uint8_t needle[4] = {
        static_cast<std::uint8_t>(target & 0xFF),
        static_cast<std::uint8_t>((target >> 8) & 0xFF),
        static_cast<std::uint8_t>((target >> 16) & 0xFF),
        static_cast<std::uint8_t>((target >> 24) & 0xFF),
    };

    std::uintptr_t result = 0;
    ForEachRegion(range, [&](std::uintptr_t start, std::size_t size) {
        if (size < 4) {
            return false;
        }
        const std::uint8_t* bytes = reinterpret_cast<const std::uint8_t*>(start);
        for (std::size_t i = 0; i + 4 <= size; ++i) {
            if (bytes[i] == needle[0] && bytes[i + 1] == needle[1] &&
                bytes[i + 2] == needle[2] && bytes[i + 3] == needle[3]) {
                result = start + i;
                return true;
            }
        }
        return false;
    });
    return result;
}

}  // namespace chunirpc::scan
