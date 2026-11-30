#include "log.h"

#include <windows.h>

#include <cstdarg>
#include <cstdio>
#include <iterator>
#include <mutex>
#include <string>

namespace chunirpc {
namespace {

std::mutex g_log_mutex;
FILE* g_log_file = nullptr;
bool g_log_tried = false;

std::wstring LogPath() {
    HMODULE self = nullptr;
    if (!GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
                            reinterpret_cast<LPCWSTR>(&LogInit), &self)) {
        return L"chunirpc_hook.log";
    }

    wchar_t path[MAX_PATH] = {};
    DWORD len = GetModuleFileNameW(self, path, static_cast<DWORD>(std::size(path)));
    if (len == 0 || len >= std::size(path)) {
        return L"chunirpc_hook.log";
    }

    std::wstring full(path, len);
    const std::wstring::size_type slash = full.find_last_of(L"\\/");
    if (slash != std::wstring::npos) {
        full.resize(slash + 1);
    } else {
        full.clear();
    }
    full += L"chunirpc_hook.log";
    return full;
}

}  // namespace

void LogInit() {
    std::lock_guard<std::mutex> lock(g_log_mutex);
    if (g_log_tried) {
        return;
    }
    g_log_tried = true;
    g_log_file = _wfopen(LogPath().c_str(), L"a");
}

void Log(const char* format, ...) {
    if (!format) {
        return;
    }

    char buffer[2048] = {};
    va_list args;
    va_start(args, format);
    _vsnprintf_s(buffer, sizeof(buffer), _TRUNCATE, format, args);
    va_end(args);

    OutputDebugStringA(buffer);
    OutputDebugStringA("\n");

    std::lock_guard<std::mutex> lock(g_log_mutex);
    if (!g_log_tried) {
        // Log() used before LogInit() - open lazily without recursing into the lock.
        g_log_tried = true;
        g_log_file = _wfopen(LogPath().c_str(), L"a");
    }
    if (!g_log_file) {
        return;
    }

    SYSTEMTIME st;
    GetLocalTime(&st);
    std::fprintf(g_log_file, "[%02u:%02u:%02u.%03u] %s\n", st.wHour, st.wMinute, st.wSecond,
                 st.wMilliseconds, buffer);
    std::fflush(g_log_file);
}

}  // namespace chunirpc
