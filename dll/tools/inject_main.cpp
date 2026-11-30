// chunirpc_inject - tiny x86 injector (CreateRemoteThread + LoadLibraryW).
//
// Must be 32-bit: chusanApp.exe is a 32-bit process, so LoadLibraryW has to be
// resolved in the target's 32-bit kernel32.
//
// usage: chunirpc_inject.exe <process-name|pid> <absolute-dll-path>
//
// exit codes: 0 injected, 2 already loaded, 3 process not found,
//             4 open failed, 5 remote thread failed, 6 LoadLibrary returned 0,
//             1 bad usage.

#include <windows.h>
#include <tlhelp32.h>

#include <cstdio>
#include <cstring>
#include <cwchar>
#include <string>

namespace {

struct ModuleHit {
    DWORD pid = 0;
    std::wstring exe_path;
};

bool FindProcessByName(const wchar_t* name, ModuleHit* out) {
    HANDLE snapshot = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    if (snapshot == INVALID_HANDLE_VALUE) {
        return false;
    }

    PROCESSENTRY32W entry = {};
    entry.dwSize = sizeof(entry);
    bool found = false;
    if (Process32FirstW(snapshot, &entry)) {
        do {
            if (_wcsicmp(entry.szExeFile, name) == 0) {
                out->pid = entry.th32ProcessID;
                out->exe_path = entry.szExeFile;
                found = true;
                break;
            }
        } while (Process32NextW(snapshot, &entry));
    }
    CloseHandle(snapshot);
    return found;
}

bool FindProcessById(DWORD pid, ModuleHit* out) {
    HANDLE snapshot = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    if (snapshot == INVALID_HANDLE_VALUE) {
        return false;
    }
    PROCESSENTRY32W entry = {};
    entry.dwSize = sizeof(entry);
    bool found = false;
    if (Process32FirstW(snapshot, &entry)) {
        do {
            if (entry.th32ProcessID == pid) {
                out->pid = pid;
                out->exe_path = entry.szExeFile;
                found = true;
                break;
            }
        } while (Process32NextW(snapshot, &entry));
    }
    CloseHandle(snapshot);
    return found;
}

DWORD FindRemoteModule(DWORD pid, const wchar_t* module_name) {
    HANDLE snapshot = CreateToolhelp32Snapshot(TH32CS_SNAPMODULE | TH32CS_SNAPMODULE32, pid);
    if (snapshot == INVALID_HANDLE_VALUE) {
        return 0;
    }

    MODULEENTRY32W entry = {};
    entry.dwSize = sizeof(entry);
    DWORD base = 0;
    if (Module32FirstW(snapshot, &entry)) {
        do {
            if (_wcsicmp(entry.szModule, module_name) == 0) {
                base = static_cast<DWORD>(reinterpret_cast<DWORD_PTR>(entry.modBaseAddr));
                break;
            }
        } while (Module32NextW(snapshot, &entry));
    }
    CloseHandle(snapshot);
    return base;
}

bool IsModuleLoaded(DWORD pid, const wchar_t* dll_name) {
    return FindRemoteModule(pid, dll_name) != 0;
}

const wchar_t* BaseName(const wchar_t* path) {
    const wchar_t* slash = wcsrchr(path, L'\\');
    return slash ? slash + 1 : path;
}

// build.bat stages a locked update as "<dll>.next". Apply it while the game is
// running but the DLL is not loaded yet (i.e. right before injecting).
void ApplyStagedUpdate(const wchar_t* dll_path) {
    std::wstring staged(dll_path);
    staged += L".next";
    if (GetFileAttributesW(staged.c_str()) == INVALID_FILE_ATTRIBUTES) {
        return;
    }
    if (MoveFileExW(staged.c_str(), dll_path, MOVEFILE_REPLACE_EXISTING)) {
        std::printf("[+] Applied staged DLL update\n");
    } else {
        std::printf("[!] could not apply staged update (%lu)\n", GetLastError());
    }
}

}  // namespace

int wmain(int argc, wchar_t** argv) {
    int index = 1;
    bool wait_for_process = false;
    bool ready_only = false;
    DWORD wait_seconds = 120;

    if (index < argc && wcscmp(argv[index], L"--wait") == 0) {
        wait_for_process = true;
        ++index;
    } else if (index < argc && wcsncmp(argv[index], L"--wait=", 7) == 0) {
        wait_for_process = true;
        wait_seconds = static_cast<DWORD>(_wtoi(argv[index] + 7));
        ++index;
    } else if (index < argc && wcscmp(argv[index], L"--ready") == 0) {
        ready_only = true;
        ++index;
    }

    if (argc - index < 2) {
        std::printf(
            "usage: chunirpc_inject.exe [--wait[=seconds] | --ready] <process-name|pid> <dll-path>\n"
            "  --wait   block until the process exists (default 120s), then inject\n"
            "  --ready  skip (exit 7) while the game is still booting; retry later\n");
        return 1;
    }

    const wchar_t* target_arg = argv[index];
    const wchar_t* dll_arg = argv[index + 1];
    const bool by_pid = (target_arg[0] >= L'0' && target_arg[0] <= L'9');

    ModuleHit target;
    bool found = by_pid ? FindProcessById(static_cast<DWORD>(_wtoi(target_arg)), &target)
                        : FindProcessByName(target_arg, &target);

    if (!found && wait_for_process) {
        const ULONGLONG deadline = GetTickCount64() + static_cast<ULONGLONG>(wait_seconds) * 1000;
        std::printf("[*] waiting for %ls to start (up to %lus)...\n", target_arg, wait_seconds);
        while (!found && GetTickCount64() < deadline) {
            Sleep(200);
            found = by_pid ? FindProcessById(static_cast<DWORD>(_wtoi(target_arg)), &target)
                           : FindProcessByName(target_arg, &target);
        }
        if (found) {
            // Wait for the renderer: the game has finished loader/CRT init by
            // then, so MinHook's thread suspension cannot catch a thread that is
            // still inside the loader. Falls back to a short fixed delay.
            const ULONGLONG renderer_deadline = GetTickCount64() + 20000;
            bool renderer_ready = false;
            while (GetTickCount64() < renderer_deadline) {
                if (FindRemoteModule(target.pid, L"d3d9.dll") != 0 ||
                    FindRemoteModule(target.pid, L"cgD3D9.dll") != 0) {
                    renderer_ready = true;
                    break;
                }
                Sleep(150);
            }
            if (!renderer_ready) {
                std::printf("[*] renderer not seen yet - injecting anyway\n");
            }
            Sleep(500);
        }
    }

    if (!found || target.pid == 0) {
        std::printf("[!] process not found: %ls\n", target_arg);
        return 3;
    }

    // --ready: do not inject while the game is still booting. The renderer being
    // loaded (or the process being older than 8s) means loader/CRT init is done,
    // so MinHook cannot suspend a thread that is still inside the loader.
    if (ready_only) {
        bool ready = FindRemoteModule(target.pid, L"d3d9.dll") != 0 ||
                     FindRemoteModule(target.pid, L"cgD3D9.dll") != 0;
        if (!ready) {
            HANDLE probe = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, target.pid);
            if (probe) {
                FILETIME created_ft = {};
                FILETIME exited_ft = {};
                FILETIME kernel_ft = {};
                FILETIME user_ft = {};
                if (GetProcessTimes(probe, &created_ft, &exited_ft, &kernel_ft, &user_ft)) {
                    ULARGE_INTEGER created;
                    created.LowPart = created_ft.dwLowDateTime;
                    created.HighPart = created_ft.dwHighDateTime;
                    FILETIME now_ft = {};
                    GetSystemTimeAsFileTime(&now_ft);
                    ULARGE_INTEGER now;
                    now.LowPart = now_ft.dwLowDateTime;
                    now.HighPart = now_ft.dwHighDateTime;
                    ready = (now.QuadPart - created.QuadPart) > 8ULL * 10000000ULL;
                } else {
                    ready = true;
                }
                CloseHandle(probe);
            } else {
                ready = true;
            }
        }
        if (!ready) {
            std::printf("[*] %ls is still starting\n", target.exe_path.c_str());
            return 7;
        }
    }

    wchar_t full_dll[MAX_PATH] = {};
    if (_wfullpath(full_dll, dll_arg, MAX_PATH) == nullptr) {
        std::printf("[!] invalid DLL path: %ls\n", dll_arg);
        return 1;
    }

    const wchar_t* dll_name = BaseName(full_dll);
    if (IsModuleLoaded(target.pid, dll_name)) {
        std::printf("[=] %ls is already loaded in pid %lu\n", dll_name, target.pid);
        return 2;
    }

    // The DLL is not in the target yet, so an update staged by build.bat can be
    // swapped into place before we load it.
    ApplyStagedUpdate(full_dll);

    HANDLE process = OpenProcess(
        PROCESS_CREATE_THREAD | PROCESS_QUERY_INFORMATION | PROCESS_VM_OPERATION | PROCESS_VM_WRITE,
        FALSE, target.pid);
    if (!process) {
        std::printf("[!] OpenProcess(%lu) failed: %lu\n", target.pid, GetLastError());
        return 4;
    }

    // Resolve LoadLibraryW in the *target's* kernel32 (ASLR-safe).
    const DWORD remote_kernel32 = FindRemoteModule(target.pid, L"kernel32.dll");
    HMODULE local_kernel32 = GetModuleHandleW(L"kernel32.dll");
    const auto local_load = reinterpret_cast<DWORD_PTR>(
        GetProcAddress(local_kernel32, "LoadLibraryW"));
    if (remote_kernel32 == 0 || local_load == 0) {
        std::printf("[!] could not resolve kernel32/LoadLibraryW\n");
        CloseHandle(process);
        return 5;
    }
    const DWORD_PTR remote_load =
        remote_kernel32 + (local_load - reinterpret_cast<DWORD_PTR>(local_kernel32));

    const SIZE_T bytes = (wcslen(full_dll) + 1) * sizeof(wchar_t);
    void* remote_memory = VirtualAllocEx(process, nullptr, bytes, MEM_COMMIT | MEM_RESERVE,
                                         PAGE_READWRITE);
    if (!remote_memory) {
        std::printf("[!] VirtualAllocEx failed: %lu\n", GetLastError());
        CloseHandle(process);
        return 5;
    }

    SIZE_T written = 0;
    if (!WriteProcessMemory(process, remote_memory, full_dll, bytes, &written) ||
        written != bytes) {
        std::printf("[!] WriteProcessMemory failed: %lu\n", GetLastError());
        VirtualFreeEx(process, remote_memory, 0, MEM_RELEASE);
        CloseHandle(process);
        return 5;
    }

    HANDLE thread = CreateRemoteThread(
        process, nullptr, 0,
        reinterpret_cast<LPTHREAD_START_ROUTINE>(remote_load), remote_memory, 0, nullptr);
    if (!thread) {
        std::printf("[!] CreateRemoteThread failed: %lu\n", GetLastError());
        VirtualFreeEx(process, remote_memory, 0, MEM_RELEASE);
        CloseHandle(process);
        return 5;
    }

    WaitForSingleObject(thread, 15000);
    DWORD result = 0;
    GetExitCodeThread(thread, &result);

    CloseHandle(thread);
    VirtualFreeEx(process, remote_memory, 0, MEM_RELEASE);
    CloseHandle(process);

    if (result == 0) {
        std::printf("[!] LoadLibraryW failed in pid %lu (wrong architecture or missing deps?)\n",
                    target.pid);
        return 6;
    }

    std::printf("[+] Injected %ls into %ls (pid %lu)\n", dll_name,
                target.exe_path.c_str(), target.pid);
    return 0;
}
