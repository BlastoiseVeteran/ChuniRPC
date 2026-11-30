#include "memory.h"

#include <windows.h>
#include <psapi.h>

namespace chunirpc::mem {
namespace {

DWORD ReadableProtection(DWORD protect) {
    if (protect & (PAGE_NOACCESS | PAGE_GUARD)) {
        return 0;
    }
    switch (protect & 0xFF) {
        case PAGE_READONLY:
        case PAGE_READWRITE:
        case PAGE_WRITECOPY:
        case PAGE_EXECUTE_READ:
        case PAGE_EXECUTE_READWRITE:
        case PAGE_EXECUTE_WRITECOPY:
            return protect;
        default:
            return 0;
    }
}

}  // namespace

ModuleRange MainModule() {
    ModuleRange range;
    HMODULE module = GetModuleHandleW(nullptr);
    if (!module) {
        return range;
    }

    range.base = reinterpret_cast<std::uintptr_t>(module);

    MODULEINFO info = {};
    if (GetModuleInformation(GetCurrentProcess(), module, &info, sizeof(info))) {
        range.size = static_cast<std::size_t>(info.SizeOfImage);
    }
    return range;
}

bool IsPlausiblePointer(std::uint32_t value) {
    // chusanApp.exe is LARGE_ADDRESS_AWARE, so heap blocks (and the player
    // name string) can sit above 2 GB. Only the unmappable top 64 KB is out.
    return value >= 0x00010000u && value < 0xFFFF0000u;
}

bool IsExecutable(std::uintptr_t address) {
    if (!IsPlausiblePointer(static_cast<std::uint32_t>(address))) {
        return false;
    }
    MEMORY_BASIC_INFORMATION mbi = {};
    if (VirtualQuery(reinterpret_cast<LPCVOID>(address), &mbi, sizeof(mbi)) == 0) {
        return false;
    }
    if (mbi.State != MEM_COMMIT) {
        return false;
    }
    switch (mbi.Protect & 0xFF) {
        case PAGE_EXECUTE:
        case PAGE_EXECUTE_READ:
        case PAGE_EXECUTE_READWRITE:
        case PAGE_EXECUTE_WRITECOPY:
            return true;
        default:
            return false;
    }
}

bool IsReadable(std::uintptr_t address, std::size_t size) {
    if (address == 0 || size == 0) {
        return false;
    }
    if (!IsPlausiblePointer(static_cast<std::uint32_t>(address))) {
        return false;
    }

    const std::uintptr_t last = address + size - 1;
    if (last < address) {
        return false;  // overflow
    }

    std::uintptr_t cursor = address;
    while (cursor <= last) {
        MEMORY_BASIC_INFORMATION mbi = {};
        if (VirtualQuery(reinterpret_cast<LPCVOID>(cursor), &mbi, sizeof(mbi)) == 0) {
            return false;
        }
        if (mbi.State != MEM_COMMIT || ReadableProtection(mbi.Protect) == 0) {
            return false;
        }

        const std::uintptr_t region_end =
            reinterpret_cast<std::uintptr_t>(mbi.BaseAddress) + mbi.RegionSize;
        if (region_end <= cursor) {
            return false;
        }
        cursor = region_end;
    }
    return true;
}

bool ReadRaw(std::uintptr_t address, void* out, std::size_t size) {
    if (!out || size == 0) {
        return false;
    }
    if (!IsReadable(address, size)) {
        return false;
    }

    SIZE_T read = 0;
    return ReadProcessMemory(GetCurrentProcess(), reinterpret_cast<LPCVOID>(address), out, size,
                             &read) != FALSE &&
           read == size;
}

bool ReadU32(std::uintptr_t address, std::uint32_t* out) {
    return out && ReadRaw(address, out, sizeof(*out));
}

bool ReadI32(std::uintptr_t address, std::int32_t* out) {
    return out && ReadRaw(address, out, sizeof(*out));
}

bool ReadBytes(std::uintptr_t address, std::size_t size, std::string* out) {
    if (!out || size == 0) {
        return false;
    }
    out->assign(size, '\0');
    if (!ReadRaw(address, &(*out)[0], size)) {
        out->clear();
        return false;
    }
    return true;
}

std::uintptr_t FollowChain(std::uintptr_t slot, const std::vector<std::uint32_t>& offsets) {
    if (slot == 0 || offsets.empty()) {
        return 0;
    }

    std::uint32_t first = 0;
    if (!ReadU32(slot, &first) || !IsPlausiblePointer(first)) {
        return 0;
    }

    std::uintptr_t address = first;
    for (std::size_t i = 0; i + 1 < offsets.size(); ++i) {
        std::uint32_t next = 0;
        if (!ReadU32(address + offsets[i], &next) || !IsPlausiblePointer(next)) {
            return 0;
        }
        address = next;
    }

    const std::uintptr_t target = address + offsets.back();
    if (!IsPlausiblePointer(static_cast<std::uint32_t>(target))) {
        return 0;
    }
    return target;
}

}  // namespace chunirpc::mem
