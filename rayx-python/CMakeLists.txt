cmake_minimum_required(VERSION 3.25.2)

project(rayx-python)
if(APPLE AND NOT DEFINED OpenMP_ROOT AND NOT DEFINED ENV{OpenMP_ROOT})
  # Homebrew's keg-only libomp is outside Apple Clang's search path.
  find_program(RAYX_BREW brew)
  if(RAYX_BREW)
    execute_process(COMMAND "${RAYX_BREW}" --prefix libomp
                    OUTPUT_VARIABLE OpenMP_ROOT OUTPUT_STRIP_TRAILING_WHITESPACE
                    ERROR_QUIET)
  endif()
endif()
add_subdirectory(extern EXCLUDE_FROM_ALL)
add_subdirectory(rayx)


