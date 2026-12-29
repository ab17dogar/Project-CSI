cmake_minimum_required(VERSION 3.16)

set(PROJECT_NAME Raytracer)
project(${PROJECT_NAME} 
        VERSION 0.1.0
        LANGUAGES CXX)

set ( CMAKE_CXX_STANDARD 20 )

## Asset handling removed to simplify configuration.
## This CMakeLists now focuses on building the project sources only.
## If you need to install or copy assets, add explicit install/copy rules.


set(RAYTRACER_CORE_HEADERS
    src/3rdParty/tinyxml2/tinyxml2.h
    src/3rdParty/ObjLoader/OBJ_Loader.h
    src/engine/aabb.h
    src/engine/gaussian_field.h
    src/engine/bvh_node.h
    src/engine/camera.h
    src/engine/config.h
    src/engine/hittable.h
    src/engine/sphere.h
    src/engine/triangle.h
    src/engine/material.h
    src/engine/emissive.h
    src/engine/lambertian.h
    src/engine/metal.h
    src/engine/sun.h
    src/engine/mesh.h
    src/engine/hittable_list.h
    src/engine/world.h
    src/engine/render_runner.h
    src/engine/factories/factory_methods.h
    src/engine/perlin.h
    src/engine/noise_texture.h
    src/engine/quad.h
    src/engine/translate.h
    src/engine/rotate_y.h
    src/engine/isotropic.h
    src/engine/constant_medium.h
    src/engine/onb.h
    src/engine/ggx_material.h
    src/engine/pbr_material.h
    src/engine/dielectric.h
    src/engine/sss_material.h
    src/engine/microfacet.h
    src/engine/sampling.h
    src/engine/bvh.h
    src/engine/light.h
    src/engine/light_sampler.h
    src/engine/integrator.h
    src/engine/hdri_environment.h
    src/util/vec3.h
    src/util/image_io.h
    src/eval/metrics.h
    src/eval/progressive.h
    src/util/ray.h
    src/defs.h
)

set(RAYTRACER_CORE_SOURCES
    src/3rdParty/tinyxml2/tinyxml2.cpp
    src/engine/aabb.cpp
    src/engine/gaussian_field.cpp
    src/engine/transport.cpp
    src/engine/bvh_node.cpp
    src/engine/camera.cpp
    src/engine/config.cpp
    src/engine/shpere.cpp
    src/engine/bvh.cpp
    src/engine/light.cpp
    src/engine/integrator.cpp
    src/engine/pbr_material.cpp
    src/engine/hittable_list.cpp
    src/engine/triangle.cpp
    src/engine/lambertian.cpp
    src/engine/metal.cpp
    src/engine/emissive.cpp
    src/engine/dielectric.cpp
    src/engine/hdri_environment.cpp
    src/engine/oidn_denoiser.cpp
    src/engine/gltf_loader.cpp
    src/engine/sun.cpp
    src/engine/mesh.cpp
    src/engine/hittable_list.cpp
    src/engine/world.cpp
    src/engine/render_runner.cpp
    src/engine/factories/factory_methods.cpp
    src/util/vec3.cpp
    src/util/image_io.cpp
    src/eval/metrics.cpp
    src/eval/progressive.cpp
    src/util/logging.cpp
    src/3rdParty/stb_image_write.cpp
    src/3rdParty/stb_image_impl.cpp
)

set(RAYTRACER_CLI_SOURCES
    src/main.cpp
)

## Try to find system-installed GLM; optionally build bundled GLM when requested
option(USE_BUNDLED_GLM "When ON, build the bundled GLM in src/3rdParty/glm-master if system GLM is not found" OFF)

find_package(glm CONFIG QUIET)
if(TARGET glm::glm)
    message(STATUS "Found system GLM (glm::glm)")
else()
    if(USE_BUNDLED_GLM)
        message(STATUS "Using bundled GLM subdirectory (USE_BUNDLED_GLM=ON)")
        add_subdirectory(src/3rdParty/glm-master ${CMAKE_BINARY_DIR}/glm)
    else()
        message(FATAL_ERROR "GLM not found. Install system GLM (e.g. libglm-dev) or re-run CMake with -DUSE_BUNDLED_GLM=ON to build the bundled copy.")
    endif()
endif()

# PNG support: try to find libpng and link it for real PNG output
find_package(PNG REQUIRED)

# OIDN support: Intel Open Image Denoise for AI denoising
# Install via: brew install open-image-denoise
find_package(OpenImageDenoise QUIET)
if(OpenImageDenoise_FOUND)
    message(STATUS "Found OIDN: ${OpenImageDenoise_VERSION}")
    set(USE_OIDN TRUE)
else()
    message(STATUS "OIDN not found - using fallback denoiser")
    set(USE_OIDN FALSE)
endif()

# Its loop over the Gaussians of a mixture says that it may be vectorized ("omp simd"; this does not use OpenMP).
if(NOT MSVC)
  set_source_files_properties(src/engine/gaussian_field.cpp PROPERTIES COMPILE_OPTIONS "-fopenmp-simd")
endif()

add_library(raytracer_core
        ${RAYTRACER_CORE_HEADERS}
        ${RAYTRACER_CORE_SOURCES}
)

target_include_directories(raytracer_core
    PUBLIC
        ${CMAKE_SOURCE_DIR}/src
)

# Some GLM features in gtx/* are experimental and require this define
# to be present before including those headers. Keep it on the core library
# so every consumer (CLI, UI, tests) inherits it automatically.
target_compile_definitions(raytracer_core PRIVATE GLM_ENABLE_EXPERIMENTAL)

# Add OIDN define if available
if(USE_OIDN)
    target_compile_definitions(raytracer_core PUBLIC USE_OIDN)
endif()

find_package(Threads REQUIRED)

# Link libraries needed by the rendering core.
target_link_libraries(raytracer_core
    PUBLIC
        glm::glm
        PNG::PNG
        Threads::Threads
)

# Link OIDN if available
if(USE_OIDN)
    target_link_libraries(raytracer_core PUBLIC OpenImageDenoise)
endif()

add_executable(${PROJECT_NAME}
        ${RAYTRACER_CLI_SOURCES}
)

target_link_libraries(${PROJECT_NAME}
    PRIVATE
        raytracer_core
)


# ==========================================
# Correctness test suite (ctest)
# ==========================================
option(RAYTRACER_BUILD_TESTS "Build the correctness test suite" ON)
if(RAYTRACER_BUILD_TESTS)
    enable_testing()
    add_executable(raytracer_tests
        tests/test_main.cpp
        tests/test_sampling.cpp
        tests/test_bsdf.cpp
        tests/test_lights.cpp
        tests/test_integrator.cpp
        tests/test_bvh.cpp
        tests/test_eval.cpp
        tests/test_gaussians.cpp
        tests/test_gaussian_estimators.cpp
        tests/test_transport.cpp
    )
    target_compile_definitions(raytracer_tests PRIVATE RAYTRACER_SOURCE_DIR="${CMAKE_SOURCE_DIR}")
    target_include_directories(raytracer_tests PRIVATE ${CMAKE_SOURCE_DIR}/src ${CMAKE_SOURCE_DIR}/tests)
    target_link_libraries(raytracer_tests PRIVATE raytracer_core)
    # Independent shards, so `ctest -j` runs the suite in parallel.
    foreach(shard RANGE 0 3)
        add_test(NAME correctness_${shard} COMMAND raytracer_tests --shard ${shard}/4)
        set_tests_properties(correctness_${shard} PROPERTIES TIMEOUT 1800)
    endforeach()
endif()

# Image comparison tool (MSE / relMSE / FLIP against a reference)
add_executable(rt_compare tools/rt_compare.cpp)
target_link_libraries(rt_compare PRIVATE raytracer_core)

# Itemized light transport inside a capture (benchmarks/light_bounds.py)
add_executable(light_transport tools/light_transport.cpp)
target_link_libraries(light_transport PRIVATE raytracer_core)

# Install rules: binary + assets (source assets directory)
install(TARGETS ${PROJECT_NAME} rt_compare RUNTIME DESTINATION bin)
install(DIRECTORY ${CMAKE_SOURCE_DIR}/assets DESTINATION share/${PROJECT_NAME})

# Convenience target: install into a staging directory under the build tree
add_custom_target(install-staging
    COMMAND ${CMAKE_COMMAND} --install ${CMAKE_BINARY_DIR} --prefix ${CMAKE_BINARY_DIR}/staging
    COMMENT "Installing to staging directory: ${CMAKE_BINARY_DIR}/staging"
)

set(CPACK_PROJECT_NAME ${PROJECT_NAME})
set(CPACK_PROJECT_VERSION ${PROJECT_VERSION})
include(CPack)

# ==========================================
# UI Dependencies (GLFW + ImGui)
# ==========================================
# The GUI depends on the glfw and imgui git submodules. A clone without
# `git submodule update --init` still builds the core library and CLI.
option(RAYTRACER_BUILD_GUI "Build the interactive ImGui front-end" ON)
if(RAYTRACER_BUILD_GUI AND NOT (EXISTS "${CMAKE_SOURCE_DIR}/src/3rdParty/glfw/CMakeLists.txt"
                               AND EXISTS "${CMAKE_SOURCE_DIR}/src/3rdParty/imgui/imgui.cpp"))
    message(WARNING "glfw/imgui submodules missing - skipping RaytracerGUI. "
                    "Run `git submodule update --init` to build it.")
    set(RAYTRACER_BUILD_GUI OFF)
endif()

if(RAYTRACER_BUILD_GUI)
# 1. GLFW
set(GLFW_BUILD_EXAMPLES OFF CACHE BOOL "" FORCE)
set(GLFW_BUILD_TESTS OFF CACHE BOOL "" FORCE)
set(GLFW_BUILD_DOCS OFF CACHE BOOL "" FORCE)
set(GLFW_INSTALL OFF CACHE BOOL "" FORCE)
set(GLFW_BUILD_WAYLAND OFF CACHE BOOL "" FORCE)
add_subdirectory(src/3rdParty/glfw)

# 2. Dear ImGui
# ImGui is header-only + sources, no CMakeLists by default usually, but we build our lib from it.
set(imgui_SOURCE_DIR "${CMAKE_SOURCE_DIR}/src/3rdParty/imgui")

# Define ImGui Library Target
# imgui doesn't provide a CMake target by default easily, so we build one.
add_library(imgui_lib STATIC
    ${imgui_SOURCE_DIR}/imgui.cpp
    ${imgui_SOURCE_DIR}/imgui_draw.cpp
    ${imgui_SOURCE_DIR}/imgui_tables.cpp
    ${imgui_SOURCE_DIR}/imgui_widgets.cpp
    ${imgui_SOURCE_DIR}/imgui_demo.cpp
    ${imgui_SOURCE_DIR}/backends/imgui_impl_glfw.cpp
    ${imgui_SOURCE_DIR}/backends/imgui_impl_opengl3.cpp
)
target_include_directories(imgui_lib PUBLIC 
    ${imgui_SOURCE_DIR}
    ${imgui_SOURCE_DIR}/backends
)
target_link_libraries(imgui_lib PUBLIC glfw)

# ==========================================
# RaytracerGUI Executable
# ==========================================
add_executable(RaytracerGUI
    src/gui/main.cpp
    src/gui/gui_application.cpp
    src/gui/gl_texture.cpp
)

target_include_directories(RaytracerGUI PRIVATE src)
target_link_libraries(RaytracerGUI
    PRIVATE
        raytracer_core
        imgui_lib
        glfw
)

# Mac/Linux specific linking
if(APPLE)
    target_link_libraries(RaytracerGUI PRIVATE "-framework OpenGL -framework Cocoa -framework IOKit -framework CoreVideo")
elseif(UNIX)
    target_link_libraries(RaytracerGUI PRIVATE GL)
endif()
endif() # RAYTRACER_BUILD_GUI
