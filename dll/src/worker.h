#pragma once

#include <windows.h>

namespace chunirpc {

// Hosts the pipe server and the polling loop. Started from DllMain.
DWORD WINAPI WorkerThreadProc(LPVOID param);

// Signals the worker to leave its loop. Called from DLL_PROCESS_DETACH with
// `process_exiting = true`, which skips unhooking (the process is going away and
// other threads may still be inside a detour).
void RequestStop(bool process_exiting);

}  // namespace chunirpc
