set(RAYX_STATIC_LIB ON)
set(RAYX_BUILD_RAYX_CLI NO)
set(RAYX_BUILD_RAYX_UI NO)
# The Python extension installs its optical data below the package on every OS.
set(RAYX_CUSTOM_DATA_DIR "share/RAYX" CACHE STRING "RAYX package data directory")

add_subdirectory(rayx)
add_subdirectory(nanobind)