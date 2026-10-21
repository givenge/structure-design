# CAD 内核验证与能力边界

调研日期：2026-10-15。实现入口为 `backend/app/cad.py::build_geometry(project, output_dir)`，遵循 [当前开发契约](contract.md)。

## 选择与依据

首期采用 **CadQuery + OCP + OCCT**，在 Python CAD 计算进程中构建 B-rep，业务 API 只传入和接收版本化 JSON。暂不编写 C++ 扩展：当前圆角盒、布尔切除、柱和筋已经有可用绑定，应先测量实际瓶颈。

| 层 | 用途 | 上游许可 / 安装方式 |
|---|---|---|
| CadQuery | 参数化草图、拉伸、倒圆、布尔运算、STEP/STL I/O | Apache-2.0；pip 或 conda |
| OCP | Python 到 OCCT 的薄绑定 | Apache-2.0；PyPI 原生 wheel / conda；源码构建需 pywrap、CMake 和匹配工具链 |
| OCCT | 精确曲面、B-rep 拓扑、几何布尔与交换文件 | LGPL-2.1 + Open CASCADE exception；也有商业许可路径 |

CadQuery 2.8.0 的 PyPI 元数据要求 Python >=3.11，并要求 `cadquery-ocp>=7.9.3.1,<8.0`。OCP 官方说明自己不增加 OCCT 没有的工程功能；原生构建复杂，上游也不建议从源码生成绑定作为常规安装方式。当前目标机器可使用 macOS arm64 wheel，避免自行编译 OCCT。

发布二进制时，需要保留 CadQuery/OCP 的许可与通知，并单独履行 OCCT 的 LGPL 义务；Apache 许可没有覆盖底层 OCCT。静态链接、自定义内核和商业分发前需要复核实际发行包与第三方许可。这里的技术选择不是法律结论。

## 官方资料

- [CadQuery 安装源文档](https://github.com/CadQuery/cadquery/blob/master/doc/installation.rst)：pip/conda、虚拟环境、复杂原生依赖与 Python 兼容说明。在线 ReadTheDocs 本次请求返回 403，改为阅读同一官方仓库源文档。
- [CadQuery 2.8.0 发布元数据](https://pypi.org/pypi/cadquery/2.8.0/json)：本次固定版本的 Python 要求。
- [CadQuery 导入导出源文档](https://github.com/CadQuery/cadquery/blob/master/doc/importexport.rst)：STEP、STL、DXF、SVG 与参数化信息边界。
- [CadQuery LICENSE](https://github.com/CadQuery/cadquery/blob/master/LICENSE)。
- [OCP 官方仓库](https://github.com/CadQuery/OCP)：薄绑定目标、源码生成与构建流程。
- [OCP LICENSE](https://github.com/CadQuery/OCP/blob/master/LICENSE)、[OCP PyPI wheel 元数据](https://pypi.org/pypi/cadquery-ocp/json)。
- [OCCT LGPL-2.1](https://github.com/Open-Cascade-SAS/OCCT/blob/master/LICENSE_LGPL_21.txt)、[OCCT exception](https://github.com/Open-Cascade-SAS/OCCT/blob/master/OCCT_LGPL_EXCEPTION.txt)。

## 可重复的几何管线

1. 校验 schema/单位、唯一 feature ID、支持类型、完整参数、有限数字、DAG 和依赖引用。
2. 按拓扑序生成特征实体。注塑下壳使用用户可设置的正 Z 拔模角，通过外轮廓/内腔的真实放样侧壁实现；内腔从底板上表面开始，并从该高度补偿拔模偏移以保持两侧一致的壁厚方向。
3. 螺丝柱的外圆柱面和盲孔使用同一拔模方向，柱与底板融合；加强筋也以拔模梯形截面拉伸并与底板融合。盖板顶部轮廓匹配壳体顶部，按每个柱的螺钉杆径与盖板孔隙自动生成锥形通孔。
4. 定位销在盖板下方向 -Z 延伸，壳体顶壁上的匹配盲孔从上表面向下切出；孔须完整落在直壁段并保留两侧壁厚，孔不能与柱/筋相交或互相重叠。销仅用于几何定位，未验证配合等级或抗拔力。
5. 可选盖板密封槽以两条闭合圆角矩形轮廓形成环槽并沿 +Z 切入盖板底面；CAD 拒绝穿透盖板或与螺孔/定位销相交的配置。槽型不代表已选定垫圈，压缩量和密封性能未验证。
6. 简单卡扣在盖板下生成悬臂梁和横向挂钩，壳体侧壁切出带间隙的窗口；验证窗口确实切穿受支持的直壁且不与开孔/柱/筋冲突，盖板卡扣与壳体均为有效实体、装配无干涉。横向挂钩与正Z直抽冲突，标记侧抽/倒扣风险。梁挠度、应变、装配力、疲劳和保持力未计算。
7. 盖孔规则核对边缘、孔间距和柱位；装配规则核对螺钉头部覆盖盖孔及基于几何长度的啮合区间。长度只验证几何可达性，不代表螺纹承载/夹紧力/防松验证。前/后壁矩形开孔从下壳切除，并由直抽规则标记为需要侧向机构。
8. 融合或切除后验证非空、B-rep 合法、正体积与单一连通 solid。全部布尔运算结束后，逐个检查声明盲孔区域的材料体积必须不超过 `max(1e-6 mm³, 孔体积 × 1e-9)`；筋或另一根柱填塞孔时返回 `blocked_boss_hole` 并列出相关特征，不静默修改筋或孔。不可靠的构建直接失败，不输出假模型。
9. 矩形内部器件是独立真实 CAD 包络体，仅用于检查和可视化，不计入制造 STEP/STL/BOM。
10. 预览网格直接由这些 B-rep 经 OCCT mesher 和 `tessellate()` 得到，线性/角度离散参数分别为 0.15 mm / 0.15 rad，并显式关闭按边长缩放的相对偏差，不通过手写 Three.js 盒子替代实体。
11. 制造件导出 STEP 与 STL。每次 STEP 导出后立即由 OCCT 重导入，验证 solid 数量、体积相对误差 <= 1e-7（绝对容差 1e-4 mm³）以及包围盒误差 <= 1e-4 mm。验证通过后才移动文件至目标目录。

当前正 Z 直抽检查覆盖壳/盖/筋/柱/定位销的受支持模板特征；有侧壁开孔、卡扣横向挂钩、通用 STEP 或其他未分析特征时报告需侧向机构或尚未分析，不判为直抽通过。壁筋规则仅比较筋厚与壁厚；缩水、翘曲与强度未预测。默认 1°、紧固件、定位销、卡扣与密封槽均为未确认示例，系统不提供材料、紧固件或卡扣标准符合性结论。

所有坐标为 mm，原点是下壳左前下角，X=长、Y=宽、Z=高。内部没有隐式英寸转换；非 mm 数据应在外部输入边界显式转换。总装外高包含下壳高 + 盖间隙 + 盖厚。包围盒通过 OCCT `BRepBndLib.AddOptimal` 禁用三角网格和形状容差膨胀后计算，避免预览网格的离散误差影响工程尺寸与 STEP 回读比较。

器件与制造件、器件两两之间由 OCCT 计算实体最短距离。距离为零时进一步求精确布尔交集体积，写入 `geometry.clearances` 和 `geometry.interferences`，再由规则引擎按用户间隙要求判断。这样能发现名义内腔 AABB 漏掉的圆角墙、螺丝柱和筋处碰撞。制造件之间的刻意连接不作为器件干涉报告。

`GeometryResult` 记录 `design_version`、协议版本、实际内核版本、精确实体属性、拓扑计数、独立预览 mesh、包围盒和诊断。选择与修改使用稳定 `feature_id`；从不将面序号/边序号存为跨版本引用。

进程内有上限为 192 项的 LRU 几何缓存。key 包括 feature ID、类型、完整参数和上游内容 key；组合体的 key 还包含前一步布尔结果的 key。修改 PCB 包络时下壳无需重建；修改下壳尺寸会让依赖它的特征失效。`recomputed_feature_ids` 记录真正执行过生成或布尔重算的特征。缓存不作为持久存储，清空或进程重启后可从 JSON 重建。

## 错误与部署

任务协议使用 `protocol_version: "1"`。几何参数、拓扑、生成或交换文件几何验证失败返回 `geometry_failure`；非预期 Python/文件系统错误返回 `internal_error`。经验性工艺规则由独立规则引擎执行，规则失败与 CAD 内核失败分开记录。失败响应不包含有效实体或可供误用的预览。

推荐以独立进程执行 CAD，避免在 FastAPI 事件循环里直接调用 OCCT。共享进程中的 OCCT 对象和缓存不能作为通用的多线程服务；每个计算进程拥有自己的缓存。生产化还需独立进程超时/内存限额、失败进程重启与远程任务隔离，本次本机实现不证明生产吞吐或任意用户模型的稳定性。Linux 容器部署要使用匹配 Python/架构/glibc 的 wheel；部署到其他环境必须重跑 CAD 集成测试。

## 自动化验收

```bash
PYTHONPATH=backend .venv/bin/pytest backend/tests/test_cad.py -q
```

回归数据：`backend/tests/fixtures/enclosure.json`。覆盖精确实体与预览一致性、两制造件 STEP 回读、STL 二进制三角数量、圆角体解析体积、盲孔柱/筋/开孔体积、壳/筋/柱拔模截面、盖板配孔、参数变化与增量重算、无效尺寸、DAG、未支持特征、失败不覆盖原导出与单位协议。新增筋和另一根柱填塞盲孔的回归，检查缓存复用后的重复失败仍不覆盖有效 STEP。

2026-10-15 本机实际验证环境：

| 项目 | 实测值 |
|---|---|
| 系统 / CPU | macOS 27.0 / arm64 |
| Python | 3.13.3 |
| CadQuery | 2.8.0 |
| OCP Python 包 | cadquery-ocp 7.9.3.1.1（runtime `OCP.__version__`: 7.9.3.1） |
| OCCT 原生内核 | 7.9.3（安装包中 `OCP/.dylibs/libTKernel.7.9.3.dylib`） |
| CAD 集成测试 | **19 passed in 8.70s** |
| 基准制造件 | 2 个有效 solid，下壳 + 平盖；PCB、电池从制造输出排除 |
| 制造件体积 | 98,252.60153515892 mm³ |
| STEP 回读体积 | 98,252.60153515953 mm³ |
| 外部边界 | (0, 0, 0) 至 (150, 100, 42.2) mm |

首次测试发现 CadQuery 默认 `BoundingBox()` 在网格化后将此案例的边界膨胀约 0.002797 mm，造成严格 STEP 回读验证失败。修复为解析 `AddOptimal` 后保持原有容差并通过所有测试，没有通过放宽导出验证掩盖问题。STL 实测为非空二进制文件，文件长度与其三角数量一致；预览顶点、索引和分件体积也经过检查。

独立复查又发现筋与已开孔柱融合后可将孔填死，而最终 B-rep 仍然有效。具体案例是在默认 `(10,10)` 柱处加入 `(8.5,8.5)`、`3×3×9 mm` 的筋：此前 STEP 中声明盲孔的全部 `63.617251235 mm³` 均被材料占据。现已在最终实体增加上述孔体积检查，拒绝该变更并保留有效导出；不再仅凭原始孔参数或 B-rep 有效性认定孔存在。

## 明确未实现

- **STEP 保留可交换的精确实体，不保留此应用的参数化特征历史**。完整可编辑设计以项目 JSON 保存；重新加载 JSON 才能按语义参数继续编辑。当前不承诺导入任意 STEP 后自动恢复设计意图。
- 盖板有螺钉孔、定位销、简单悬臂卡扣和可选密封槽的几何检查；螺纹/攻丝、夹紧力、定位抗拔、垫圈压缩、卡扣弹性/保持力和可靠连接尚未验证。
- 当前注塑模板支持 shell/lid/component/boss/rib/opening/locator/snap_fit；CNC 支持矩形 stock 顶面铣钻，STEP 混装中分配 CNC 的导入实体可加顶面 +Z 圆角 pocket 与 drill/counterbore 并切削进装配 STEP，同时生成同版单件 STEP。钣金支持恒厚矩形平板、四边 90°圆柱弯曲法兰、圆孔/圆角槽，以及有匹配来源 K 因子时生成的毫米 DXF（CUT/BEND_UP/BEND_DOWN）；STEP 钣金件在用户显式给定板长、板宽、板厚和匹配折弯来源后，可用参数化平板替换生成件中的导入 B-rep、生成法兰并输出同版零件 DXF，原始 STEP 源文件仍留存。FDM STL 可选 X/Y/Z 朝上，并检查用户提供的设备包络、参数化壁厚/细节阈值和网格向下表面角度；制造件可下载单件定向 STL，不生成支撑/G-code。导入 CNC 件边缘余量/孔边距、K 因子来源真实性、回弹、成形极限、FDM 任意薄壁、切片器、材料方向性、收缩/翘曲和打印质量仍未验证。通用卡扣家族、任意曲面、独立倒角/圆角特征、侧向 CNC、刀路与加工参数仍未实现，不会静默忽略。
- 已建几何拔模角与正Z直抽边界检查；材料适用拔模角、分型面、模具、缩水、翘曲、熔接线、强度、热性能或公差链仍未验证。B-rep 合法与经验壁厚范围通过，均不表示可生产。
- STL 是离散三角网格；STEP 也不是包含全部公差与工艺要求的制造交付包。基础报告/投影视图不能替代完整工程图。
