#pragma once

namespace chunirpc {

// Opens chunirpc_hook.log next to the DLL. Safe to call more than once.
void LogInit();

// printf-style logging. Writes to the log file and to the debugger.
void Log(const char* format, ...);

}  // namespace chunirpc
