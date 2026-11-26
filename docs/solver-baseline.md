# 求解器运行基线与复跑入口

整理日期：2026-11-05（Asia/Shanghai），本次未重新运行求解器。原机器环境、数值表、安装失败及实跑命令完整保留在 [历史记录](archive/solver-baseline-history.md)。当前阶段与后续任务见 [开发计划](development-plan.md)。

## 固定版本和来源

| 组件 | 固定版本与来源 |
| --- | --- |
| Linux amd64 PyChrono | 10.0.0，Python 3.12；[依赖锁](../scripts/solvers/chrono-linux-64.lock) |
| Linux ARM64 runtime | Python 3.12.16；[124 项依赖锁](../scripts/solvers/chrono-linux-aarch64.lock)；Chrono 使用下述源码构建 |
| CalculiX | 2.23；[Linux amd64 依赖锁](../scripts/solvers/calculix-linux-64.lock)，ARM64 在统一 runtime 锁中 |
| Gmsh | 4.15.2；[Python 哈希锁](../scripts/solvers/gmsh-requirements.txt)、[Linux amd64 原生库锁](../scripts/solvers/gmsh-native-linux-64.lock) |

求解器与应用 `.venv`、项目库和模型配置隔离。Linux amd64 的 P0 样例在 macOS arm64 的 Podman/Rosetta 用户态运行；该结果不能外推原生服务器性能或全部工程范围。无 GUI 不表示 Gmsh wheel 不需要原生图形链接库，须安装锁定依赖。

## 两台独立服务器的验收范围

以下均为 2026-10-28 的实际记录。两台服务器各自按单机部署和测试，既有 P8.2–P8.4 验收保留；环境、样件和数值按各自证据记录，不推断两机测试矩阵完全相同。

| 服务器 | 已有验收与证据 |
| --- | --- |
| Debian 12 x86_64，20 CPU、31.16 GiB RAM | 真实 CAD/Chrono/CalculiX、五任务双槽、取消/超时/进程故障及恢复、四工艺综合交付、1/2/5 项目负载曲线；独立 `/dev/sda2` 数据卷的迁移、备份与新目录恢复已验证。见 [任务与恢复记录](archive/validation-delivery.md#2026-10-28p81-linux-静力求解与私有备份恢复p82-计算槽和进程故障部分)、[独立卷与负载曲线](archive/validation-delivery.md#2026-10-28p81-测试机数据卷重建p84-综合负载曲线)。 |
| Ubuntu 24.04 ARM64，Neoverse-N1，4 vCPU、约24 GiB RAM | 源码版 runtime、HTTPS/来源校验、实际服务用户环境下真实 CAD/Chrono/CalculiX API、正式库备份及新目录恢复已验证；正式库和备份仍在根卷，独立持久卷验收待完成。见 [ARM64 部署与恢复记录](archive/validation-delivery.md#2026-10-28p81-arm64-systemd-runtime-部署独立数据卷仍缺)。 |

## ARM64 Neoverse-N1 构建约束

- 官方 Linux-aarch64 PyChrono 10.0.0 `_1198`/`_1197` 在该无 SVE CPU 上导入触发 SIGILL，不能用于此目标；采用 Chrono 10.0.0 tag 源码 revision `9faf13dd8f1128dd75ed233a9627027b0422c3f7`。
- 先用 ARM64 锁创建 runtime，再编译 Python bindings：`CH_USE_SIMD=OFF`、`-mcpu=neoverse-n1`；当时工具链为 CMake/GCC 13.3.0、Python 3.12.16、NumPy 2.5.4。完整配置和当日结果见 [ARM64 来源记录](archive/solver-baseline-history.md#2026-10-28-arm64-neoverse-n1-源码版-chrono)。
- worker 核对 Linux aarch64/Python 3.12，以及 runtime 内 `share/chrono/structure-design-build.json` 的版本、build `source-neoverse-n1-9faf13dd8f11`、CPU、SIMD 和 revision；通过 `PYTHONPATH` 指向 runtime 的 `share/chrono/python`，通过 `LD_LIBRARY_PATH` 指向其 `lib`。
- ARM64 服务器的 P8.1 仍缺独立挂载的持久数据卷，`production_validated=false`。解除条件是为该服务器提供独立卷并验收迁移、备份和新目录恢复；根卷上的恢复不能替代独立磁盘故障恢复。见 [最后部署与阻塞证据](archive/validation-delivery.md#2026-10-28p81-arm64-systemd-runtime-部署独立数据卷仍缺)。本次未重新检查远端状态。

## 验收入口

- [恒力/恒力矩](../scripts/solvers/chrono_baseline.py)、[机构基线](../scripts/solvers/chrono_mechanism_baseline.py)、[Gmsh/CalculiX 拉杆](../scripts/solvers/gmsh_calculix_baseline.py)。SI 拉杆、材料和边界定义见 [原样例说明](archive/solver-baseline-history.md#真实静力算例与验收结果)。
- 仅脚本自检：`python3 -m unittest discover -s scripts/solvers -p 'test_*.py' -v`；不替代真实数值验收。应用后端测试统一使用 `sh scripts/test-backend.sh ...`。
- 同版项目、几何、材料、单位/坐标、工况与结果均须校验；失败或未支持条件保持失败/未验证。数值门槛与已验收范围见 [开发计划 P5/P6](development-plan.md#p5-机构与动力学依赖-p23p05p06)。

以下命令沿用原已验收环境；复跑前核对命名卷、镜像、脚本、证据目录、磁盘空间及当前运行状态。历史记录中的“VM 已关闭”不是实时状态查询。

## Linux amd64 复跑和重建

复用本机命名卷时，在仓库根运行以下命令；两个 `rerun` 输出必须不存在。完成后关闭本轮启动的 VM。脚本、证据目录和命名卷映射与实际验收相同；不需要网络或 GPU。

```sh
podman machine start podman-machine-default
podman run --rm --platform linux/amd64 --network none --cpus 2 --memory 1536m \
  -v structure-design-solvers-20261018:/solver \
  -v "$PWD/scripts/solvers:/scripts:ro" \
  -v "$PWD/.artifacts/solvers/linux:/evidence" \
  docker.io/library/debian@sha256:a4672c0cb26fbdde88e38fa2dfb6c681942306680e41e4378b28770b6e79ee91 \
  /bin/sh -ec '
    env -u DISPLAY CUDA_VISIBLE_DEVICES="" NVIDIA_VISIBLE_DEVICES=void OMP_NUM_THREADS=1 \
      /solver/chrono/bin/python /scripts/chrono_baseline.py --output /evidence/chrono-rerun.json
    env -u DISPLAY CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 \
      LD_LIBRARY_PATH=/solver/calculix/lib:/solver/gmsh-native/lib \
      /solver/gmsh/bin/python /scripts/gmsh_calculix_baseline.py \
      --ccx /solver/calculix/bin/ccx --output /evidence/tensile-rerun
  '
podman machine stop podman-machine-default
```

全新 Linux 环境使用 [原环境记录](archive/solver-baseline-history.md#实际环境与固定来源) 固定哈希的 **Linux micromamba 2.9.0**，把脚本映射到 `/scripts`、专用卷映射到 `/solver` 后安装。不要使用 macOS micromamba 二进制；镜像需 glibc≥2.34，声明充足的宿主磁盘空间。网络若需要组织 CA，向 micromamba 的 `--ssl-verify` 和 pip 的 `--cert` 传入受信 CA 文件，不关闭 TLS 校验。

```sh
micromamba create --no-rc --root-prefix /solver/mamba --prefix /solver/chrono \
  --file /scripts/chrono-linux-64.lock -y
micromamba create --no-rc --root-prefix /solver/mamba --prefix /solver/calculix \
  --file /scripts/calculix-linux-64.lock -y
micromamba create --no-rc --root-prefix /solver/mamba --prefix /solver/gmsh-native \
  --file /scripts/gmsh-native-linux-64.lock -y
/solver/chrono/bin/python -m venv /solver/gmsh
/solver/gmsh/bin/python -m pip install --require-hashes --no-deps --no-cache-dir \
  -r /scripts/gmsh-requirements.txt
```

Chrono 环境由 2026-10-18 按同一锁真实创建；2026-10-19 逐项核对安装记录并重跑。CalculiX/Gmsh/其原生库按上述锁在 2026-10-19 真实安装并运行；不是只有 dry-run 的环境。

## 2026-11-18 P8.5圆杆数值补证

按[冻结工况](p85-dynamics-acceptance.md)新增[保留输出判据](../scripts/solvers/chrono_pendulum_baseline.py)与定向自测；实际Service/Store→CAD/STEP→当前worker在上述ARM64隔离runtime完成1/.5ms两次物理摆运行，全部角度/角速度误差与峰值减半变化≤2%，1001/2001采样和生产输出schema/roster通过。源码、环境、两输入/输出、原失败与清理见[完整验收](../.artifacts/p85-pendulum-20261118/README.md)。不是P8.5真实模型闭环或完整部署通过。

本机Podman VM现可启动，但原 `structure-design-solvers-20261018` 命名卷和锁定Debian镜像已不存在；上方复跑命令需先恢复相应锁定环境才能用，不声称旧卷仍当前可用。本轮只启动探测后关闭VM，没有重建solver包。ARM临时脚本/数据在原结果下载后已清理，服务/配置未修改。

本子阶段日常自检仅选 `test_pendulum_baseline.py`；共享worker变更映射到现有baseline与新判据两个边界。CI与本地选择器用solver_tests明确目标，未知helper须补映射，空目标拒绝执行。真实求解仍须显式按本工况验收，自测不替代数值证据。
