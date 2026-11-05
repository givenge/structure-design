# 求解器 2026-10-16 至 2026-10-28 原始环境与验收

归档日期：2026-11-05（Asia/Shanghai）。来源：`docs/solver-baseline.md`。以下保留原日期、结论、失败和未验收状态，只调整 Markdown 相对链接；其中的“当前”“下一步”和运行状态均指记录当时。

现行入口见 [文档索引](../README.md) 与 [开发计划](../development-plan.md)。代码、命令和 `.artifacts/` 路径仍相对仓库根目录；归档不代表重新验收或取消未完成任务。

# P0 求解器基线

更新：2026-10-19（Asia/Shanghai）。**固定 Chrono 10.0.0、Gmsh 4.15.2 与 CalculiX 2.23 已在 Linux amd64 用户态、CPU、无显示/无 GPU 设备条件下真实运行并通过基本算例。P0.5/P0.6 的基本环境与算例门槛已验收。**

当前环境在 macOS arm64 上通过 Podman / Rosetta 执行 Linux amd64；它证明该 Linux 用户态依赖和基本计算可运行，**不代表原生 x86_64 目标服务器、性能或 P5/P6 全部工程数值门槛已验收**。没有把这些技术样例接入应用分析接口，也没有修改应用 `.venv`、项目库或模型配置。

当前没有运行中的求解任务或容器；本轮启动的 Podman VM 已关闭。下一步可按开发计划推进领域/装配/分析接入，P5/P6 仍须单独完成关节、小角度摆、悬臂、网格收敛和载荷映射等验收。

## 2026-10-28 ARM64 Neoverse-N1 源码版 Chrono

这是 P8.1 公有 Ubuntu 24.04 ARM64 主机的单独验收，不覆盖上述 Linux amd64 或历史 macOS 结果。主机为 Oracle Cloud Neoverse-N1、4 vCPU、Ubuntu 24.04、glibc 2.39；CPU 不支持 SVE。

- Project Chrono 官方 Linux-aarch64 PyChrono 10.0.0 build `_1198` 与 `_1197` 均在导入时触发 SIGILL。GDB 定位到 `libChrono_core.so` 的静态初始化及 SVE 指令 `cntd`；这两个二进制不能用于该 Neoverse-N1 CPU。仓库的其他 ARM64 数值/接口验证改用官方 Chrono **10.0.0 tag** 源码 `9faf13dd8f1128dd75ed233a9627027b0422c3f7`。
- [chrono-linux-aarch64.lock](../../scripts/solvers/chrono-linux-aarch64.lock) 固定 124 个带 SHA-256 的 conda-forge/Linux-aarch64 包，包含 Python 3.12.16、NumPy 2.5.4、Gmsh/Python-Gmsh 4.15.2、CalculiX 2.23、Eigen、SWIG 4.4.1 和运行时依赖；不安装不兼容的 conda `chrono` 二进制。`micromamba create --no-rc -p /opt/structure-design/solvers/arm64/runtime --file scripts/solvers/chrono-linux-aarch64.lock` 在 Ubuntu 主机真实安装成功；之后 `micromamba list --json` 的124项 URL+SHA256 与锁逐项一致。
- Chrono 源码配置为 Python bindings、`CH_USE_SIMD=OFF`、`-mcpu=neoverse-n1`，CMake/GCC 13.3.0，目标 Python 3.12.16、NumPy 2.5.4。实际 `cmake --build --parallel 2` 编译 core、FEA 和 robot wrappers 后安装到 `runtime` 前缀。私有 `share/chrono/structure-design-build.json` 绑定 Chrono 10.0.0、build `source-neoverse-n1-9faf13dd8f11`、CPU、SIMD设置及源码 revision；worker 仅在 Linux aarch64/Python 3.12 且 manifest 完全匹配时接受该 build。Python 模块需通过 `PYTHONPATH=$PREFIX/share/chrono/python` 发现，原生库需将 `$PREFIX/lib` 放入 `LD_LIBRARY_PATH`。
- 真实力/力矩基线：2 kg 刚体受6 N、1 N·m作用1 s；粗/细步长的位移相对解析误差0.10%/0.05%，速度/加速度及角速度/角加速度误差低于 `2e-12`，步长减半的位移变化0.050%。四连杆/曲柄滑块末端位置误差分别 `1.4814e-7 m`、`4.3595e-8 m`；粗细步长变化 `1.2640e-5`、`4.9581e-6`。过约束机构与奇异 toggle 均被约束残差诊断拒绝。脚本入口为 `chrono_baseline.py` 和 `chrono_mechanism_baseline.py`。
- 同一 runtime 前缀的无显示 Gmsh 4.15.2→CalculiX 2.23 拉杆样例通过：1011 nodes /444 C3D10，最小 scaled Jacobian `0.9999999999998902`；伸长误差 `4.99999999e-8`，应力误差 `5.1630e-14`，反力平衡误差 `9.99999983e-9`。入口为 `gmsh_calculix_baseline.py`。
- 应用层隔离 TestClient 使用真实 CAD、同一修订及真实子进程完成两种分析：CNC 100×60×20 mm 毛坯设计版本4的 Chrono 动力 API 完成11 samples /0.05 s；同版 CalculiX API 完成2644 nodes /1361 elements，力平衡误差 `1.0353e-8`，下载保护 field 81,188 bytes，SHA-256 `f628dcfcb0d9cb9fc39fc8a08acde9c96d55d5b417b5f06cac7af9668174862a`。账号、项目、CAD文件、分析结果均在临时目录，TestClient 关闭后目录删除。以带1°拔模的模板外壳直接选取侧壁时，面映射/薄壁网格检查如实失败；该失败不计为求解器错误或通过。
- `structure-design.service` 现通过 `/etc/systemd/system/structure-design.service.d/solver-runtime.conf` 使用该锁定前缀；当前进程环境已核实 Chrono/静力 Python、CalculiX、模块/原生库路径、线程上限及 `DISPLAY` 移除设置，既有 HTTPS 来源白名单保留。以 `ubuntu` 用户和同一环境从正式 checkout 跑隔离 API：Chrono 同版分析6个时点，CalculiX 完成1,480 nodes /747 C3D10，保护 field 下载46,660 bytes。公开 health/HTTPS 与允许来源返回200，外部来源403。项目数据目录为0700、模型配置为0600。
- 公开项目库备份由当前脚本再次校验并恢复到新目录，SQLite `integrity_check=ok`，恢复副本与正式库的 project/user/version 记录数相同；备份及正式数据都位于根卷 `/dev/sda1`。该主机仍没有独立挂载的数据卷，因此 P8.1 继续未勾选，health `production_validated=false`。

## 2026-10-19 实际环境与完成证据

- 复用了 2026-10-18 已安装的 Chrono 环境和容器卷，未重新下载 2 GB 依赖。2026-10-18 结果和安装日志仍保留，本节全部数值来自 2026-10-19 新运行。
- Debian bookworm-slim amd64，固定镜像 `docker.io/library/debian@sha256:a4672c0cb26fbdde88e38fa2dfb6c681942306680e41e4378b28770b6e79ee91`；glibc 2.36、Python 3.12.15。底层为 arm64 Linux VM 内核 `6.16.10-200.fc42.aarch64`，Rosetta 转译用户态，`platform.machine()` 返回 `x86_64`。
- VM 4 CPU / 2 GiB；本轮容器限制 2 CPU / 1.5 GiB。运行时使用 `--network none`，`DISPLAY` 不存在，`CUDA_VISIBLE_DEVICES=''`、`NVIDIA_VISIBLE_DEVICES=void`，实际 `/dev/nvidia*`、`/dev/dri/*` 设备清单为空。没有启动 GUI 或 GPU 计算。
- 环境位于 Podman 命名卷 `structure-design-solvers-20261018`，容器路径 `/solver/chrono`、`/solver/calculix`、`/solver/gmsh`、`/solver/gmsh-native`；只挂载求解器脚本和证据目录，没有挂载项目数据或模型凭据。
- 最终两套样例容器内耗时分别为 0.588 s / 0.527 s，不含 VM 启动和安装；最大子进程 RSS 138,620 KiB、容器内存峰值 247,226,368 字节。它们仅是该小样例的本机转译运行记录，不用于容量承诺。
- 本轮结束宿主剩余空间 4,447,084,544 字节；`.artifacts/solvers` 约 189 MiB，**不含命名卷中约 5 GiB 的 Chrono 环境**。VM 文件系统剩余空间不等于宿主可用空间，后续大安装前须重新检查宿主。

| 组件 | 固定来源 / 构建 | 本轮核验 |
|---|---|---|
| PyChrono 10.0.0 | Project Chrono 官方 release，`linux-64/pychrono-10.0.0-py312h98ab86c_0.conda`，SHA256 `d119dbcf4c43ff54798a56e2bcdf458d58a2ad1e4af8dea781bb9d1d334a82b0` | 133 包安装记录的 SHA256 与 [chrono-linux-64.lock](../../scripts/solvers/chrono-linux-64.lock) 逐项一致；真实计算通过 |
| CalculiX 2.23 | conda-forge，`linux-64/calculix-2.23-pl5321h92dc11e_8.conda`，SHA256 `b0295e07a4a697ed510cd17e3f1451be00ffd7c28312aec201e7e4773abd7836` | 11 包安装记录与 [calculix-linux-64.lock](../../scripts/solvers/calculix-linux-64.lock) 一致；横幅 2.23，构建时间 `Mon Sep 28 09:16:29 2026` |
| Gmsh 4.15.2 | 官方 PyPI，manylinux_2_24_x86_64 wheel，SHA256 `4076a948ce22625330d1413d4982e22b5c69fc2f0f7951f5df64c778cf54108c` | 按 [gmsh-requirements.txt](../../scripts/solvers/gmsh-requirements.txt) 使用 `--require-hashes --no-deps` 安装；真实生成二阶四面体 |
| Gmsh 原生链接库 | conda-forge Linux 33 包，压缩包合计 14,576,103 字节 | 与新增 [gmsh-native-linux-64.lock](../../scripts/solvers/gmsh-native-linux-64.lock) 一致；包含 GL/GLU、Xft、fontconfig 及传递依赖 |

首次 Linux Gmsh 导入真实失败，报告缺少 `libXft.so.2`；`ldd` 进一步确认 `libfontconfig.so.1` 也缺失。无 GUI 不等于 wheel 不依赖图形链接库。本轮增加完整独立原生依赖锁后重跑通过，运行静力时不再借用 Chrono 的图形库。失败日志保留在 `.artifacts/solvers/linux/static-run-20261019.log`、`gmsh-dependencies-20261019.log`；安装证据为 `static-install-20261019.log`、`gmsh-native-install-20261019.log`。

### 当日真实动力结果

入口：[chrono_baseline.py](../../scripts/solvers/chrono_baseline.py)。自由刚体质量 2 kg，局部 z 惯量 0.5 kg·m²，恒力 6 N、恒力矩 1 N·m，无重力、无碰撞，运行 1 s。实际调用 PyChrono core 求解，未用解析公式生成轨迹。

| 检查 | 解析预期 | dt=0.001 s | dt=0.0005 s |
|---|---:|---:|---:|
| x 位移 / m | 1.5 | 1.501499999999989 | 1.5007500000000122 |
| x 速度 / (m/s) | 3 | 3.0000000000000027 | 3.000000000000058 |
| x 加速度 / (m/s²) | 3 | 3.0000000000001137 | 3.0000000000001137 |
| z 角速度 / (rad/s) | 2 | 1.9999999999993388 | 1.9999999999967686 |
| z 角加速度 / (rad/s²) | 2 | 2.0000000000000027 | 1.999999999999782 |

粗/细步长最大相对误差为 0.1% / 0.05%，均低于 1%；步长减半最大相对变化约 0.049975%，低于 2%。这只是自由刚体恒力/恒力矩基本验收；关节、闭环、小角度摆、接触等不在本次范围内。

### 当日真实网格与静力结果

入口：[gmsh_calculix_baseline.py](../../scripts/solvers/gmsh_calculix_baseline.py)。沿用下方历史记录的 SI 拉杆几何、E=210 GPa、ν=0.3、1 MPa 压力和允许泊松收缩的对称边界。Linux 本轮实际网格为 **998 节点、433 个 C3D10 单元**；与 macOS 历史网格计数不同，未硬编码为同一网格。最小 scaled Jacobian 为 0.9999999999998089；已校验每个单元全部 4 个积分点的应力输出完整、无重复。

| 检查 | 解析预期 | 真实结果 | 相对误差（比例） |
|---|---:|---:|---:|
| 端面伸长 | 4.761904761904762e−7 m | 均值 4.7619050000000004e−7 m | 最大节点 4.9999999918171056e−8 |
| 单轴应力 | σxx=1e6 Pa，其余分量 0 | σxx 均值 1e6 Pa | 全分量最大 5.069887e−14 |
| 支承反力 | (−100, 0, 0) N | (−99.99999999999999, −3.58e−15, −1.27e−16) N | 平衡 1.4656048535231667e−16 |

全部低于 1% 基本门槛。输出包含真实 `.msh`、`.inp`、`.dat`、`.frd` 与 CalculiX 日志；恒应变基本算例不替代悬臂、三级网格或奇异应力验收。

### 证据路径和实际命令

所有新证据位于 `.artifacts/solvers/linux/`：

- `acceptance-20261019-complete.log`：完整执行返回 0，随后关闭 VM。
- `environment-20261019-complete.json`：177 包安装记录哈希核对、平台、设备、限制、耗时及内存。
- `chrono-result-20261019-complete.json`、`chrono-run-20261019-complete.log`：真实动力数值。
- `tensile-20261019-complete/`、`static-run-20261019-complete.log`：网格、静力文件及数值。
- `sha256-20261019.txt`：以上最终证据和校验脚本的 SHA256 清单。

实际执行命令（已存在输出时会拒绝覆盖）：

```sh
python3 .artifacts/solvers/linux/run-container.py --offline \
  /solver/chrono/bin/python /evidence/verify-linux-20261019-complete.py
python3 -m unittest discover -s scripts/solvers -p 'test_*.py' -v
```

真实验收退出 0；独立脚本自检 **6 项通过，0.032 s**。自检不替代上面的真实计算。验证清单可执行：

```sh
(cd .artifacts/solvers/linux && shasum -a 256 -c sha256-20261019.txt)
```

### 复跑和重建 Linux 环境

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

全新 Linux 环境使用下方历史记录固定哈希的 **Linux micromamba 2.9.0**，把脚本映射到 `/scripts`、专用卷映射到 `/solver` 后安装。不要使用 macOS micromamba 二进制；镜像需 glibc≥2.34，声明充足的宿主磁盘空间。网络若需要组织 CA，向 micromamba 的 `--ssl-verify` 和 pip 的 `--cert` 传入受信 CA 文件，不关闭 TLS 校验。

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

Chrono 环境由 2026-10-18 按同一锁真实创建；本轮逐项核对安装记录并重跑。CalculiX/Gmsh/其原生库按上述锁在 2026-10-19 真实安装并运行；不是只有 dry-run 的环境。

## 2026-10-16 历史记录（保留当日状态）

以下阻塞、环境数量与结果均为 2026-10-16 当时的记录。Chrono 和 Linux 未验收的旧结论已由上方 2026-10-19 真实证据解除，不改写或伪造旧验证日期。

更新：2026-10-16。**已实跑 macOS arm64 的 Gmsh 4.15.2 → CalculiX 2.23 拉杆静力算例；Chrono 和目标 Linux 运行环境仍未验收。P0.5/P0.6 不能整体勾选。**

本次只新增独立技术样例、依赖锁和本文档，没有接入应用分析接口，也没有修改应用 `.venv`。算例不读取项目库或模型凭据。当前没有运行中的求解任务。

### 实际环境与固定来源

- 宿主：macOS 27.0 / arm64；Gmsh 独立环境为 Python 3.13.3。本机实测支持该组合，不推断其他 Python 版本不兼容。
- 未发现 Docker、Conda、系统 `ccx` 或 `gmsh`；已有 Podman，但其 VM 为停止状态、4 CPU / 2 GiB 内存。本轮没有启动或修改 VM。
- 所有新增运行依赖在 `.artifacts/solvers/`；环境和运行产物约 159 MiB（依赖元数据可能随解析缓存变化）。没有全局安装。

| 组件 | 固定构建与来源 | SHA256 / 状态 |
|---|---|---|
| Gmsh 4.15.2 | [官方 PyPI](https://pypi.org/project/gmsh/4.15.2/)；macOS arm64 wheel，36,427,761 字节 | `f6649b3e59f49272e7ee8ab282ecb4d1a6e0d627e86cf3e3b1a83fd07417e4f8`；实跑 |
| Gmsh 4.15.2 | 官方 manylinux_2_24_x86_64 wheel | `4076a948ce22625330d1413d4982e22b5c69fc2f0f7951f5df64c778cf54108c`；仅固定来源，Linux 未实跑 |
| CalculiX 2.23 | [conda-forge 分发](https://anaconda.org/conda-forge/calculix)，`osx-arm64/calculix-2.23-pl5321h33a25c5_3.conda`，2,924,196 字节 | `23168b864c9d21fb0151cb8b9466063aa407005e8b7ec942e9fffd103b83cb20`；实跑 |
| PyChrono 10.0.0 | [Project Chrono 官方 release channel](https://anaconda.org/projectchrono/pychrono)，`linux-64/pychrono-10.0.0-py312h98ab86c_0.conda`，532,769,029 字节 | `d119dbcf4c43ff54798a56e2bcdf458d58a2ad1e4af8dea781bb9d1d334a82b0`；依赖解析，运行未验收 |

CalculiX 上游：[2.23 安装说明](https://www.dhondt.de/ccx_2.23.README.INSTALL)、[源码](https://www.dhondt.de/ccx_2.23.src.tar.bz2)。本轮 macOS 使用 conda-forge 构建，不能称为上游提供的 macOS 二进制。真实输出横幅为 `CalculiX Version 2.23`，编译日期为 `Fri Apr 24 17:56:05 UTC 2026`。

- [gmsh-requirements.txt](../../scripts/solvers/gmsh-requirements.txt)：固定上述两个 wheel 的哈希。安装时使用 `--require-hashes`。
- [calculix-osx-arm64.lock](../../scripts/solvers/calculix-osx-arm64.lock)：11 个原生依赖的完整 URL + SHA256；实际总下载 9,224,336 字节。
- [chrono-linux-64.lock](../../scripts/solvers/chrono-linux-64.lock)：固定 Python 3.12.15、release build 及 133 个依赖的完整 URL + SHA256。**这是解析结果锁，尚非通过运行验收的环境。**

### 真实静力算例与验收结果

入口：[gmsh_calculix_baseline.py](../../scripts/solvers/gmsh_calculix_baseline.py)。无 GUI，Gmsh 和 CalculiX 均使用一个计算线程，执行命令明确移除 `DISPLAY`。

- 几何：长 0.1 m，截面 0.01 m × 0.01 m 的矩形杆。
- 材料：本解析验证专用，E = 210 GPa，ν = 0.3；没有冒充带来源牌号的产品材料数据。
- 约束：x=0 面仅固定 UX；y=0 和 z=0 对称面分别固定 UY / UZ，允许泊松收缩。此边界具有均匀单轴应力解析解，不是全端面三向夹紧的杆。
- 载荷：x=0.1 m 端面施加向外 1 MPa 法向压力（CalculiX 输入负压力），合力 100 N。伸长没有被预设为位移边界。
- Gmsh 实际生成 1,011 个节点、444 个 C3D10 单元；由 Gmsh 的 Abaqus writer 转换边节点顺序。全部单元 `minSJ` 为正，最小值约 0.999999999999912。此检查检测倒置/退化，不代表已完成全面网格质量或收敛评估。
- 脚本调用真实 `ccx`，检查返回码、2.23 横幅、完成标志、错误标志和结果完整性，再读取 `.dat` 数值。缺失依赖或结果、非有限值、误差越界均非零退出。

2026-10-16 最终本代理运行目录：`.artifacts/solvers/tensile-20261016-b/`。其中保留 `bar.msh`、`bar.inp`、`bar.dat`、`bar.frd`、`ccx.log`、`result.json`。

| 检查 | 解析预期 | 真实求解输出 | 相对误差（比例，非百分数） |
|---|---:|---:|---:|
| 端面伸长 | 4.761904761904762e−7 m | 均值 4.761905e−7 m | 最大节点误差 4.9999999918171056e−8 |
| 单轴应力 | σxx=1e6 Pa，其余分量为 0 | σxx 均值 1e6 Pa | 全分量最大归一误差 4.811744e−14 |
| 支承反力 | (−100, 0, 0) N | (−99.99999999999999, −2.08e−15, −1.07e−14) N | 三分量平衡误差 1.7907850095681005e−16 |

三个检查均低于 1% 门槛。显示精度下 σxx 与预期相等，不声称浮点计算完全无误差。本算例是恒应变基本验证；尚未做悬臂、三级网格、薄板、奇异应力或动力载荷映射验收。

复跑（在仓库根目录；输出目录必须不存在）：

```sh
env -u DISPLAY .artifacts/solvers/gmsh-venv/bin/python \
  scripts/solvers/gmsh_calculix_baseline.py \
  --ccx .artifacts/solvers/calculix/bin/ccx \
  --output .artifacts/solvers/tensile-rerun
```

`--mesh-only` 可单独检验真实 Gmsh 网格；报告明确写 `static_solver: not_run`、`static_baseline_passed: false`。本轮独立网格执行结果保存在 `.artifacts/solvers/mesh-20261016/`，不算静力通过证据。

### 重建本机隔离环境

下列命令针对 macOS arm64。`uv` 使用本机已有工具；也可在新 venv 中用 pip 执行同一个含哈希 requirements。不要向应用 `.venv` 安装求解依赖。

```sh
uv venv --python /opt/homebrew/bin/python3 .artifacts/solvers/gmsh-venv
uv pip install --python .artifacts/solvers/gmsh-venv/bin/python \
  --require-hashes --no-deps -r scripts/solvers/gmsh-requirements.txt
```

本次引导器为 micromamba 2.9.0，来自 conda-forge 官方包；仅抽取到项目隔离目录：

```sh
mkdir -p .artifacts/solvers
curl -fL https://api.anaconda.org/download/conda-forge/micromamba/2.9.0/osx-arm64/micromamba-2.9.0-0.tar.bz2 \
  -o .artifacts/solvers/micromamba-2.9.0-osx-arm64.tar.bz2
printf '%s  %s\n' '500f5074feb8d02c4296ef9921c3650ed2874171805a9fbb8fbb53896433646b' \
  '.artifacts/solvers/micromamba-2.9.0-osx-arm64.tar.bz2' | shasum -a 256 -c -
tar -xjf .artifacts/solvers/micromamba-2.9.0-osx-arm64.tar.bz2 -C .artifacts/solvers bin/micromamba
.artifacts/solvers/bin/micromamba create --no-rc \
  --root-prefix .artifacts/solvers/mamba --prefix .artifacts/solvers/calculix \
  --file scripts/solvers/calculix-osx-arm64.lock -y
```

本轮实际验证了上述 lock 的创建安装；随后又以新前缀执行 `create --file … --dry-run --json`，`success=true`、`dry_run=true`、11 个包。Gmsh 含哈希 requirements 也已实际重新安装验证。

### Chrono 阻塞与下一步

入口：[chrono_baseline.py](../../scripts/solvers/chrono_baseline.py)。已按照 [Chrono 10.0.0 的真实接口](https://github.com/projectchrono/chrono/blob/10.0.0/src/chrono/physics/ChBody.h) 编写自由刚体恒力/恒力矩样例，使用 `AddAccumulator`、`EmptyAccumulator`、`AccumulateForce`、`AccumulateTorque`。脚本拟检查 F=ma、τ=Iα、速度、位置及时间步减半；**本轮没有运行这些动力计算，没有产生动力通过结果。**

实际阻塞：

1. 所选官方 release build 是 Linux x86_64 / Python 3.12，声明 glibc≥2.34；当前宿主是 macOS arm64，唯一已有 VM 停止。
2. 即使样例只使用 CPU core，该分发包仍声明 CUDA 12.8、MKL、OpenMPI 等依赖。实际解析为 133 包，总压缩下载量 **2,035,996,847 字节**；仅 PyChrono 和 cuBLAS 两项已约 1 GB。宿主剩余磁盘约 15 GiB、现有 VM 内存 2 GiB，不在本轮启动/扩容 VM 或下载整套运行依赖。
3. 解析成功不能证明无 GPU、无显示环境导入或求解成功。完整传递依赖已经固定；Linux 的实际解压占用、启动和数值检查仍待执行。

已在宿主上用 micromamba `--platform linux-64` 进行跨平台**仅解析**，并对产出的 explicit lock 再次执行 dry-run：`success=true`、`dry_run=true`、133 个包；证据位于 `.artifacts/solvers/chrono-linux-dry-run.json`、`.artifacts/solvers/chrono-lock-check.json`。没有下载 Chrono/CUDA 二进制。

下一条可执行动作：在具有足够磁盘/内存的 **Linux x86_64、glibc≥2.34** 主机，把仓库放入独立工作目录，使用 Linux 版 micromamba 按锁安装，再以移除 `DISPLAY`、隐藏 GPU 的条件运行样例。不得用本机 macOS 引导器替代 Linux 引导器。

```sh
mkdir -p .artifacts/solvers
curl -fL https://api.anaconda.org/download/conda-forge/micromamba/2.9.0/linux-64/micromamba-2.9.0-0.tar.bz2 \
  -o .artifacts/solvers/micromamba-2.9.0-linux-64.tar.bz2
printf '%s  %s\n' '8761c382127e6363bd9e0a2451aa3ef90d071a79133f736e2f759a3bf13040dd' \
  '.artifacts/solvers/micromamba-2.9.0-linux-64.tar.bz2' | sha256sum -c -
tar -xjf .artifacts/solvers/micromamba-2.9.0-linux-64.tar.bz2 -C .artifacts/solvers bin/micromamba
.artifacts/solvers/bin/micromamba create --no-rc \
  --root-prefix .artifacts/solvers/mamba --prefix .artifacts/solvers/chrono \
  --file scripts/solvers/chrono-linux-64.lock --dry-run
# 在该 Linux 环境确认资源充足后执行真实安装：
.artifacts/solvers/bin/micromamba create --no-rc \
  --root-prefix .artifacts/solvers/mamba --prefix .artifacts/solvers/chrono \
  --file scripts/solvers/chrono-linux-64.lock -y
env -u DISPLAY CUDA_VISIBLE_DEVICES='' OMP_NUM_THREADS=1 \
  .artifacts/solvers/chrono/bin/python scripts/solvers/chrono_baseline.py \
  --output .artifacts/solvers/chrono-result.json
```

在没有 GPU 的 Linux 主机通过真实求解后，保存系统/包版本、实际内存/磁盘、日志及结果，再更新 P0.5/P0.6；隐藏 GPU 的环境变量本身不能证明所有依赖均无需驱动。还须在目标 Linux 上复验 Gmsh/CalculiX，才能声明目标部署环境通过。

### 本轮检查记录

```sh
python3 -m unittest discover -s scripts/solvers -p 'test_*.py' -v
```

结果：5 项通过，最近一次 0.033 s。覆盖 C3D10 输入、DAT 解析、缺失/非有限结果、位移/应力/三分量反力门槛和缺少 `ccx` 时的非零退出。它们是脚本自检，不能代替真实求解证据。

```sh
python3 scripts/solvers/chrono_baseline.py --output .artifacts/solvers/chrono-20261016.json
```

结果：退出 1，明确报告缺少指定 Linux x86_64 / Python 3.12 环境；没有生成通过结果文件。P0.5/P0.6 仍保留未验收状态。
