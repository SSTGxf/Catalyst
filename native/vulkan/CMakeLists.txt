cmake_minimum_required(VERSION 3.20)
project(catalyst_vk_probe LANGUAGES CXX)
find_package(Vulkan REQUIRED COMPONENTS glslc)
add_executable(catalyst_vk_probe probe.cpp)
target_compile_features(catalyst_vk_probe PRIVATE cxx_std_17)
target_link_libraries(catalyst_vk_probe PRIVATE Vulkan::Vulkan)
add_custom_command(OUTPUT "${CMAKE_CURRENT_BINARY_DIR}/probe.spv"
    COMMAND Vulkan::glslc --target-env=vulkan1.0 -O "${CMAKE_CURRENT_SOURCE_DIR}/probe.comp" -o "${CMAKE_CURRENT_BINARY_DIR}/probe.spv"
    DEPENDS probe.comp VERBATIM)
add_custom_target(probe_shader ALL DEPENDS "${CMAKE_CURRENT_BINARY_DIR}/probe.spv")
add_dependencies(catalyst_vk_probe probe_shader)
