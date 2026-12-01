cmake_minimum_required(VERSION 3.16)
cmake_policy(SET CMP0091 NEW)

project(chunirpc_hook VERSION 0.1.0 LANGUAGES C CXX)

if(NOT MSVC)
    message(FATAL_ERROR "chunirpc_hook must be built with MSVC (Visual Studio 2019/2022).")
endif()
if(NOT CMAKE_SIZEOF_VOID_P EQUAL 4)
    message(FATAL_ERROR
        "chunirpc_hook must be built as Win32/x86 (32-bit).\n"
        "Re-run CMake with:  cmake -S . -B build -G \"Visual Studio 17 2022\" -A Win32")
endif()

set(CMAKE_C_STANDARD 99)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

set(MINHOOK_DIR "${CMAKE_CURRENT_SOURCE_DIR}/third_party/minhook")

# --- MinHook (vendored, static) ---
add_library(minhook STATIC
    "${MINHOOK_DIR}/src/buffer.c"
    "${MINHOOK_DIR}/src/hook.c"
    "${MINHOOK_DIR}/src/trampoline.c"
    "${MINHOOK_DIR}/src/hde/hde32.c"
    "${MINHOOK_DIR}/src/hde/hde64.c"
)
target_include_directories(minhook PUBLIC
    "${MINHOOK_DIR}/include"
    "${MINHOOK_DIR}/src"
)
set_target_properties(minhook PROPERTIES MSVC_RUNTIME_LIBRARY "MultiThreaded")

# --- chunirpc_hook.dll ---
add_library(chunirpc_hook SHARED
    src/dllmain.cpp
    src/hooks.cpp
    src/log.cpp
    src/memory.cpp
    src/pattern_scan.cpp
    src/pipe_server.cpp
    src/state.cpp
    src/state_resolver.cpp
    src/tracker.cpp
    src/worker.cpp
)

target_include_directories(chunirpc_hook PRIVATE
    "${CMAKE_CURRENT_SOURCE_DIR}/src"
    "${CMAKE_CURRENT_SOURCE_DIR}/third_party"
)

target_compile_definitions(chunirpc_hook PRIVATE
    MH_STATIC
    WIN32_LEAN_AND_MEAN
    NOMINMAX
    _CRT_SECURE_NO_WARNINGS
    CHUNIRPC_HOOK_VERSION="${PROJECT_VERSION}"
)

# /MT keeps the CRT inside the DLL so we never link against chusanApp's CRT.
set_target_properties(chunirpc_hook PROPERTIES MSVC_RUNTIME_LIBRARY "MultiThreaded")
target_compile_options(chunirpc_hook PRIVATE /W3 /EHsc /utf-8)

target_link_libraries(chunirpc_hook PRIVATE minhook psapi)

set_target_properties(chunirpc_hook PROPERTIES
    OUTPUT_NAME "chunirpc_hook"
    PREFIX ""
    SUFFIX ".dll"
)

# --- chunirpc_inject.exe ---
add_executable(chunirpc_inject tools/inject_main.cpp)
target_compile_definitions(chunirpc_inject PRIVATE WIN32_LEAN_AND_MEAN NOMINMAX)
target_compile_options(chunirpc_inject PRIVATE /W3 /utf-8)
set_target_properties(chunirpc_inject PROPERTIES
    MSVC_RUNTIME_LIBRARY "MultiThreaded"
    OUTPUT_NAME "chunirpc_inject"
    SUFFIX ".exe"
    LINK_FLAGS "/SUBSYSTEM:CONSOLE /DYNAMICBASE:NO"
)
