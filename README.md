# Sentry Decision RM27

> 哨兵决策模块 —— RoboMaster RM27 赛季，基于 ROS 2 Jazzy 与 BehaviorTree.CPP v4。

## 项目简介

本仓库是 RM27 哨兵机器人的决策模块，负责汇聚裁判系统、感知、导航等外部信息，通过 2027 Task 层产生决策，并输出导航目标、TaskState、资源兑换等指令。

本项目是旧仓库 `sentry_DecisionMaking` 的重构版本，参考 `navi_minco_bit/src/decision` 的分层设计，在 ROS 2 Jazzy + BehaviorTree.CPP v4 上重新组织代码。详细技术设计见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

当前 2027 第一版决策模型命名为 **UC-1 · 哨兵决策 2027**；Arena 本地策略库 key 为 `uc1_2027`，手动对战时在红方策略中选择该条目即可（1/3/4/6 号队友使用规则书基线）。

## 运行环境

| 项目 | 说明 |
| --- | --- |
| 目标运行环境 | Ubuntu 24.04 + ROS 2 Jazzy |
| 开发宿主 | 若宿主非 Ubuntu 24.04（例如 26.04），通过 Docker 开发与测试 |
| 构建系统 | colcon + ament_cmake |
| 关键依赖 | BehaviorTree.CPP v4、rclcpp、rosbridge（网页面板）、yaml-cpp |

## 快速开始

```bash
# 构建镜像（首次）
docker build -f docker/Dockerfile -t sentry_decision_rm27:jazzy .

# 构建工作区
docker run --rm -v "$PWD":/ws -w /ws --entrypoint /ws/docker/entrypoint.sh sentry_decision_rm27:jazzy build

# 构建并测试
docker run --rm -v "$PWD":/ws -w /ws --entrypoint /ws/docker/entrypoint.sh sentry_decision_rm27:jazzy test

# 运行 2027 Task 层（ROS IO）
docker run --rm -v "$PWD":/ws -w /ws --entrypoint /bin/bash sentry_decision_rm27:jazzy \
  -lc "source /ws/.docker-build/install/setup.bash && ros2 run sentry_decision_bringup task_node"


# 一键运行本地仿真（裁判 + Task 层 + 网页面板）
tools/demo.sh --build # 首次运行需加 --build，后续可直接运行

# 无头模式（不启动网页面板，也不开任何窗口）
tools/demo.sh --headless

# 双仓库联合仿真（额外起真实导航容器，导航窗口默认关闭）
tools/demo.sh --with-nav [--nav-viz] [--gazebo]
xhost +SI:localuser:root # 若遇到 RViz/Gazebo 无法显示，执行此命令允许容器访问宿主 X11
```

完整命令与参数见 [docs/USAGE.md](docs/USAGE.md)；仿真、场景与面板操作见 [docs/SIMULATION.md](docs/SIMULATION.md)。

## 目录结构

```text
sentry_decision_RM27/
├── docs/                      # 项目文档
├── docker/                    # 开发 / 测试容器
├── tools/                     # 宿主测试脚本
├── config/                    # 外置参数（profiles / maps / policies / sim）
├── .github/workflows/         # CI
└── src/
    ├── sentry_decision_core/    # 数据契约、信念、仲裁、日志
    ├── sentry_decision_msgs/    # 对外消息：DecisionState / WorldState
    ├── sentry_interfaces/       # 与 auto-aim 的上位机接口契约
    ├── sentry_decision_io/      # ROS IO 适配器与决策状态发布
    ├── sentry_decision_sim/     # 本地仿真：裁判仿真、场景脚本与伪导航
    ├── sentry_decision_viz/     # 观测：rosbridge 网页面板
    └── sentry_decision_bringup/ # task_node、配置加载与 launch
```

## 文档索引

**使用与操作**（面向使用者）

- [docs/USAGE.md](docs/USAGE.md)：命令速查与各入口参数
- [docs/SIMULATION.md](docs/SIMULATION.md)：仿真、场景脚本、网页面板与场地标定

**设计与契约**（面向开发者）

- [docs/OVERVIEW.md](docs/OVERVIEW.md)：项目概览与设计思路（先读这个）
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)：技术架构设计（单一事实来源）
- [docs/BELIEF.md](docs/BELIEF.md)：信念层（`WorldState`）字段字典与有效性判定
- [docs/INTERFACES.md](docs/INTERFACES.md)：上位机接口契约（auto-aim ↔ 决策）

**流程与记录**（面向协作者）

- [docs/ROADMAP.md](docs/ROADMAP.md)：开发路线图（阶段、顺序、验收）
- [docs/CONVENTIONS.md](docs/CONVENTIONS.md)：代码与文档规范
- [docs/AGENT.md](docs/AGENT.md)：开发者与 AI 协作规范
- [docs/NOTE.md](docs/NOTE.md)：当前 sprint 临时笔记
- [docs/CHANGELOG.md](docs/CHANGELOG.md)：变更日志

## 贡献

提交规范与开发流程见 [docs/AGENT.md](docs/AGENT.md)。

## 许可证

待定。
