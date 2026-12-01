#include "worker.h"

#include <atomic>
#include <cstdio>
#include <cstring>
#include <mutex>
#include <string>

#include "hooks.h"
#include "log.h"
#include "memory.h"
#include "pipe_server.h"
#include "signatures.h"
#include "state.h"
#include "tracker.h"

namespace chunirpc {
namespace {

constexpr DWORD kPollIntervalMs = 100;      // value sampling
constexpr ULONGLONG kHeartbeatMs = 5000;    // idle keepalive so clients see liveness
constexpr ULONGLONG kResolveIntervalMs = 5000;

std::atomic<bool> g_stop{false};
std::atomic<bool> g_process_exiting{false};

std::mutex g_latest_mutex;
std::string g_latest_json;

// config.ini lives next to the DLL (bin\rpc), so the injected DLL and the
// Python client agree on which game version's chains to use.
std::string ReadConfiguredVersion() {
    HMODULE self = nullptr;
    if (!GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS |
                                GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
                            reinterpret_cast<LPCWSTR>(&ReadConfiguredVersion), &self)) {
        return {};
    }

    wchar_t path[MAX_PATH] = {};
    const DWORD length = GetModuleFileNameW(self, path, MAX_PATH);
    if (length == 0 || length >= MAX_PATH) {
        return {};
    }

    std::wstring file(path, length);
    const std::wstring::size_type slash = file.find_last_of(L"\\/");
    if (slash == std::wstring::npos) {
        return {};
    }
    file.resize(slash + 1);
    file += L"config.ini";

    FILE* handle = _wfopen(file.c_str(), L"r");
    if (handle == nullptr) {
        return {};
    }

    std::string version;
    char line[512] = {};
    while (std::fgets(line, sizeof(line), handle) != nullptr) {
        const char* cursor = line;
        while (*cursor == ' ' || *cursor == '\t') {
            ++cursor;
        }
        if (std::strncmp(cursor, "version=", 8) == 0) {
            version = cursor + 8;
            while (!version.empty() && (version.back() == '\r' || version.back() == '\n' ||
                                        version.back() == ' ' || version.back() == '\t')) {
                version.pop_back();
            }
            break;
        }
    }
    std::fclose(handle);
    return version;
}

std::string LatestJson() {
    std::lock_guard<std::mutex> lock(g_latest_mutex);
    return g_latest_json;
}

void StoreLatest(const std::string& json) {
    std::lock_guard<std::mutex> lock(g_latest_mutex);
    g_latest_json = json;
}

}  // namespace

DWORD WINAPI WorkerThreadProc(LPVOID /*param*/) {
    LogInit();
    Log("chunirpc_hook %s starting", CHUNIRPC_HOOK_VERSION);

    const mem::ModuleRange module = mem::MainModule();
    if (!module.valid()) {
        Log("[core] could not locate the host module - is this injected into chusanApp.exe?");
    } else {
        Log("[core] host module at 0x%08X (size 0x%X)", static_cast<unsigned>(module.base),
            static_cast<unsigned>(module.size));
    }

    hooks::Initialize();

    // config.ini belongs to the install this DLL was copied from. if that
    // doesn't match the host image, trust the size (covers a DLL from another
    // install being injected into the wrong game).
    const std::string version = ReadConfiguredVersion();
    const sig::Profile* configured = sig::FindProfile(version.c_str());
    const sig::Profile* detected = module.valid()
        ? &sig::ProfileForImageSize(static_cast<std::uint32_t>(module.size))
        : nullptr;

    const sig::Profile* picked = configured;
    if (configured != nullptr && detected != nullptr &&
        configured->image_size != module.size && detected->image_size == module.size) {
        Log("[core] config version '%s' is for another build; using %s", version.c_str(),
            detected->version);
        picked = detected;
    }
    if (picked == nullptr) {
        picked = detected != nullptr ? detected : &sig::kProfileSDHD250;
    }
    const sig::Profile& profile = *picked;
    Log("[core] signature profile %s (config version '%s'%s)", profile.version,
        version.empty() ? "?" : version.c_str(), picked == configured ? "" : ", detected");

    Tracker tracker(module, profile);
    tracker.ResolveSignatures();

    PipeServer pipe;
    pipe.SetInitialSnapshot(&LatestJson);
    if (!pipe.Start(L"\\\\.\\pipe\\chunirpc")) {
        Log("[pipe] server unavailable - the Python client will not see any state");
    }

    Snapshot previous;
    bool have_previous = false;
    std::uint64_t sequence = 0;
    ULONGLONG last_push = 0;
    ULONGLONG last_resolve = GetTickCount64();

    while (!g_stop.load(std::memory_order_relaxed)) {
        const Snapshot snapshot = tracker.Sample();
        const ULONGLONG now = GetTickCount64();
        const bool changed = !have_previous || snapshot != previous;

        if (changed || now - last_push >= kHeartbeatMs) {
            ++sequence;
            const std::string json = SnapshotToJson(snapshot, sequence);
            StoreLatest(json);
            pipe.Broadcast(json);

            if (!have_previous || snapshot.state != previous.state) {
                Log("[state] %s (song=%d diff=%d chara=%d rating=%d src=%s)", StateName(snapshot.state),
                    snapshot.song_id, snapshot.diff_id, snapshot.chara_id, snapshot.rating_raw,
                    snapshot.from_hooks ? "hooks" : "derived");
            }

            previous = snapshot;
            have_previous = true;
            last_push = now;
        }

        if (now - last_resolve >= kResolveIntervalMs) {
            tracker.ResolveSignatures();
            last_resolve = now;
        }

        Sleep(kPollIntervalMs);
    }

    pipe.Stop();
    if (g_process_exiting.load()) {
        // Leave MinHook's trampolines alive: the process is exiting and the game
        // may still be running code that is currently inside a detour.
        Log("[hook] process exiting - detours left installed");
    } else {
        hooks::Shutdown();
    }
    Log("chunirpc_hook worker stopped");
    return 0;
}

void RequestStop(bool process_exiting) {
    g_process_exiting.store(process_exiting, std::memory_order_relaxed);
    g_stop.store(true, std::memory_order_relaxed);
}

}  // namespace chunirpc
