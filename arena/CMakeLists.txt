cmake_minimum_required(VERSION 3.16)
project(sentry_arena_bridge LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

find_package(yaml-cpp REQUIRED)

set(CORE "${CMAKE_CURRENT_SOURCE_DIR}/../src/sentry_decision_core")
set(BRINGUP "${CMAKE_CURRENT_SOURCE_DIR}/../src/sentry_decision_bringup")

add_executable(sentry_arena_bridge
  bridge/main.cpp
  bridge/arena_io.cpp
  ${CORE}/src/action_dispatcher.cpp
  ${CORE}/src/action_factory.cpp
  ${CORE}/src/logging.cpp
  ${CORE}/src/nav_goal_tracker.cpp
  ${CORE}/src/referee_protocol.cpp
  ${CORE}/src/resource_controller.cpp
  ${CORE}/src/safety_supervisor.cpp
  ${CORE}/src/task_factory.cpp
  ${CORE}/src/task_policy.cpp
  ${CORE}/src/task_runner.cpp
  ${CORE}/src/task_runtime.cpp
  ${CORE}/src/utility_task_policy.cpp
  ${CORE}/src/world_model.cpp
  ${CORE}/src/tasks/heal_task.cpp
  ${CORE}/src/tasks/navigate_task.cpp
  ${CORE}/src/tasks/outpost_task.cpp
  ${CORE}/src/tasks/resource_task.cpp
  ${CORE}/src/tasks/respawn_task.cpp
  ${CORE}/src/tasks/scan_task.cpp
  ${BRINGUP}/src/config_loader.cpp
)

target_include_directories(sentry_arena_bridge PRIVATE
  ${CMAKE_CURRENT_SOURCE_DIR}/bridge
  ${CORE}/include
  ${BRINGUP}/include
)

target_link_libraries(sentry_arena_bridge PRIVATE yaml-cpp)
target_compile_options(sentry_arena_bridge PRIVATE -Wall -Wextra -Wpedantic)
