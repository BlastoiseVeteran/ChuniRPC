cmake_minimum_required(VERSION 3.16)
cmake_policy(SET CMP0091 NEW)   # let us pick the MSVC runtime explicitly

project(chunirpc_hook VERSION 0.1.0 LANGUAGES C CXX)

# chusanApp.exe is a 32-bit process, so the DLL must be x86 too.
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

# ---------------------------------------------------------------------------
# MinHook (vendored, static)
# ---------------------------------------------------------------------------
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

# ---------------------------------------------------------------------------
# chunirpc_hook.dll
# ---------------------------------------------------------------------------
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

# /MT keeps the CRT inside the DLL so we never link against the game's CRT.
set_target_properties(chunirpc_hook PROPERTIES MSVC_RUNTIME_LIBRARY "MultiThreaded")
target_compile_options(chunirpc_hook PRIVATE /W3 /EHsc /utf-8)

target_link_libraries(chunirpc_hook PRIVATE minhook psapi)

set_target_properties(chunirpc_hook PROPERTIES
    OUTPUT_NAME "chunirpc_hook"
    PREFIX ""
    SUFFIX ".dll"
)

# Drop the finished DLL next to the Python client (bin/rpc/) as well. The copy
# is best-effort: while the game is running the DLL is locked, and a rebuild
# should still succeed (close the game to pick up the new build).
add_custom_command(TARGET chunirpc_hook POST_BUILD
    COMMAND ${CMAKE_COMMAND}
        -Dsrc=$<TARGET_FILE:chunirpc_hook>
        -Ddst=${CMAKE_CURRENT_SOURCE_DIR}/../chunirpc_hook.dll
        -P ${CMAKE_CURRENT_SOURCE_DIR}/cmake/copy_optional.cmake
    COMMENT "Copying chunirpc_hook.dll to bin/rpc/"
)

# ---------------------------------------------------------------------------
# chunirpc_inject.exe - x86 loader so the Python client can inject the DLL
# ---------------------------------------------------------------------------
add_executable(chunirpc_inject tools/inject_main.cpp)
target_compile_definitions(chunirpc_inject PRIVATE WIN32_LEAN_AND_MEAN NOMINMAX)
target_compile_options(chunirpc_inject PRIVATE /W3 /utf-8)
set_target_properties(chunirpc_inject PROPERTIES
    MSVC_RUNTIME_LIBRARY "MultiThreaded"
    OUTPUT_NAME "chunirpc_inject"
    SUFFIX ".exe"
    LINK_FLAGS "/SUBSYSTEM:CONSOLE /DYNAMICBASE:NO"
)

add_custom_command(TARGET chunirpc_inject POST_BUILD
    COMMAND ${CMAKE_COMMAND}
        -Dsrc=$<TARGET_FILE:chunirpc_inject>
        -Ddst=${CMAKE_CURRENT_SOURCE_DIR}/../chunirpc_inject.exe
        -P ${CMAKE_CURRENT_SOURCE_DIR}/cmake/copy_optional.cmake
    COMMENT "Copying chunirpc_inject.exe to bin/rpc/"
)
