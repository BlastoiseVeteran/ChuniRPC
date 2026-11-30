// chunirpc_hook - CHUNITHM Mate memory tracker + named pipe state server.
//
// The DLL only reads game memory, installs MinHook detours and pushes JSON
// snapshots over \\.\pipe\chunirpc. XML parsing, HTTP and Discord stay in
// chunirpc.py.

#include <windows.h>

#include "worker.h"

namespace {

HANDLE g_worker_thread = nullptr;

}  // namespace

extern "C" __declspec(dllexport) const char* ChuniRpcHookVersion() {
    return CHUNIRPC_HOOK_VERSION;
}

BOOL APIENTRY DllMain(HMODULE module, DWORD reason, LPVOID /*reserved*/) {
    switch (reason) {
        case DLL_PROCESS_ATTACH: {
            DisableThreadLibraryCalls(module);
            // DllMain must stay short: the pipe server, hooks and scanning all
            // happen on the worker thread.
            g_worker_thread = CreateThread(nullptr, 0, &chunirpc::WorkerThreadProc, nullptr, 0,
                                           nullptr);
            break;
        }

        case DLL_PROCESS_DETACH: {
            chunirpc::RequestStop(true);
            if (g_worker_thread) {
                // Bounded wait - never hold the loader lock longer than needed.
                WaitForSingleObject(g_worker_thread, 2000);
                CloseHandle(g_worker_thread);
                g_worker_thread = nullptr;
            }
            break;
        }

        default:
            break;
    }
    return TRUE;
}
