# Best-effort artifact copy used by the POST_BUILD steps.
#
# The destination DLL/EXE can be locked while the game is running. In that case
# the new build is staged as "<name>.next" and chunirpc_inject.exe swaps it in
# on the next game launch, so a rebuild does not force a manual copy.
if(NOT DEFINED src OR NOT DEFINED dst)
    return()
endif()

execute_process(
    COMMAND "${CMAKE_COMMAND}" -E copy_if_different "${src}" "${dst}"
    RESULT_VARIABLE copy_result
    OUTPUT_QUIET
    ERROR_QUIET
)

if(copy_result EQUAL 0)
    return()
endif()

execute_process(
    COMMAND "${CMAKE_COMMAND}" -E copy_if_different "${src}" "${dst}.next"
    RESULT_VARIABLE stage_result
    OUTPUT_QUIET
    ERROR_QUIET
)

if(stage_result EQUAL 0)
    message(STATUS "[!] ${dst} is in use - staged as .next (applied on next game start)")
else()
    message(STATUS "[!] Could not update ${dst} (file in use) - close the game and rebuild")
endif()
