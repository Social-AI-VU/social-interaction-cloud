# Builds LocalVQE as one folder of libraries that can be loaded on any machine with the same platform.
cmake_minimum_required(VERSION 3.20)
project(sic_localvqe_native LANGUAGES C CXX)

# To update LocalVQE: change this commit, and the version in pyproject.toml.
set(LOCALVQE_COMMIT cf5bac96b3b1b49d6b0ca2ca2d75534785fc038c CACHE STRING "Commit of https://github.com/localai-org/LocalVQE")

set(LOCALVQE_BUILD_SHARED ON CACHE BOOL "" FORCE)
# Leave out everything that a clean machine may not have (an OpenMP runtime) or that the CPU models do not use.
foreach(option GGML_OPENMP GGML_METAL GGML_BLAS GGML_ACCELERATE)
    set(${option} OFF CACHE BOOL "" FORCE)
endforeach()
# Windows: do not depend on the Visual C++ Redistributable
set(CMAKE_MSVC_RUNTIME_LIBRARY MultiThreaded)
# Linux and macOS: the libraries find each other in their own folder
set(CMAKE_BUILD_WITH_INSTALL_RPATH ON)
if(APPLE)
    set(CMAKE_INSTALL_RPATH "@loader_path")
else()
    set(CMAKE_INSTALL_RPATH "$ORIGIN")
endif()

include(FetchContent)
FetchContent_Declare(localvqe
    GIT_REPOSITORY https://github.com/localai-org/LocalVQE.git
    GIT_TAG ${LOCALVQE_COMMIT}
    SOURCE_SUBDIR ggml)
FetchContent_MakeAvailable(localvqe)

# Versioned libraries are symbolic links, and a wheel cannot contain those
foreach(target localvqe_shared ggml ggml-base)
    set_property(TARGET ${target} PROPERTY VERSION)
    set_property(TARGET ${target} PROPERTY SOVERSION)
endforeach()

set(package_dir sic_localvqe_native)
install(FILES $<TARGET_FILE:localvqe_shared> DESTINATION ${package_dir} COMPONENT python)
# x86 has a library for each generation of CPUs, and LocalVQE picks one when it starts. On ARM it is all one library.
install(CODE "
    file(GLOB_RECURSE libraries \"${CMAKE_BINARY_DIR}/bin/*ggml*.dll\" \"${CMAKE_BINARY_DIR}/bin/*ggml*.so\"
                                \"${CMAKE_BINARY_DIR}/bin/*ggml*.dylib\")
    if(libraries)
        file(INSTALL \${libraries} DESTINATION \"\${CMAKE_INSTALL_PREFIX}/${package_dir}\")
    endif()
" COMPONENT python)
install(FILES ${localvqe_SOURCE_DIR}/LICENSE DESTINATION ${package_dir}/licenses RENAME LocalVQE.txt COMPONENT python)
install(FILES ${localvqe_SOURCE_DIR}/ggml/vendor/ggml/LICENSE DESTINATION ${package_dir}/licenses RENAME ggml.txt
        COMPONENT python)
