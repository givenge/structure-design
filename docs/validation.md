# 当前阶段验证记录

接续与完整任务清单见 [开发计划](development-plan.md#当前接续点)。本页保留 P9.5 生成、传输和公共链的定向证据，以及 P8.1 独立卷的最近记录。已完成的 P9.3、P9.6 和已取消的 P8.5 验收可从 [归档索引](archive/README.md) 追溯。

## 2026-11-25：P9.5 STEP导入严格reader与圆柱椭圆pcurve恢复进入生产

基于[隔离读回证据](#2026-11-25typed-ellipse-step传输审计与隔离读回恢复)，当前生产源码已把严格STEP reader选项限定在`cad._read_step_assembly`的串行上下文：`read.precision.mode=1`、`read.precision.val=1e-12`、`read.surfacecurve.mode=3`，并在finally恢复原OCCT全局设置；`topology.precise_planar_ellipses`现同时恢复平面与圆柱面的ELLIPSE pcurve，按Copy/Modified/来源痕迹核对，非法或退化输入拒绝且不修改原shape。冻结手工候选的复杂几何仍缺当前 `build_geometry`/API 生成证据。完整原生椭圆交线的受限公共链见 [Section 契约](sketch-section-contract.md)。

实际命令与结果：

- `sh scripts/test-backend.sh backend/tests/test_precise_planar_ellipse_guards.py --basetemp .artifacts/p95-production-reader-guard-check-01 -q`：50 passed / 7.06s。覆盖圆柱恢复保材料/来源/原输入、STEPCAF严格参数作用域恢复、单位/装配和几何量。
- `sh scripts/test-backend.sh backend/tests/test_step_import.py backend/tests/test_step_export.py backend/tests/test_precise_planar_ellipse_guards.py backend/tests/test_cad.py --basetemp .artifacts/p95-production-reader-regression-01 -q`：161 passed / 583.70s。覆盖现有STEP导入/导出、单位/层级/名称和常规B-rep回归。
- `sh scripts/test-backend.sh backend/tests/test_precise_planar_ellipse.py --basetemp .artifacts/p95-production-reader-fullpath-01 -q`：10 passed / 7.18s。覆盖真实STEP传输（普通/近圆、单层/嵌套）与near-circle作者草图→真实API→CAD→STEP→图纸→保版本链。
- `PYTHONPATH=. python3 scripts/test_ci_changed_tests.py -q`：49 OK（补充映射后再次49 OK）。新增`test_precise_planar_ellipse_guards.py`与`test_precise_planar_ellipse.py`到cad/topology的共享映射，避免生产改动漏验守卫和真实STEP/API链；`make test-plan`仍被本机Xcode许可未同意阻塞（exit69），因此用隔离后端脚本精确执行。

上述通过不宣称P9.5完成：当前仍缺20°/near-circle冻结复杂样件由当前`build_geometry`/API生成、下载STEP原样读回、材料点/逐边支持及typed消费者全链；平面近圆椭圆的默认 STEP 读回在同一隔离试验仍失败，生产修复只证明了可用导入路径与受控恢复。P9.5 保持 `[ ]`。实现取舍见 [STEP reader 决策笔记](../.agents/notes/implemented/cad/2026-11-25-scope-step-reader-settings.md)。

### 2026-11-25：冻结复杂椭圆样件的生产链缺口审计（只读）

针对下一动作做了只读构造链审计；未生成新候选、未改源码或运行测试。结论是当前`build_geometry`/API **不能生成那两件冻结复杂样件**：20°与near-circle都由artifact专用的5层`exec`探针链构造，先以生产`topology.prism`建正交柱/倾斜椭圆柱，再用artifact代码通过`Geom_Ellipse`精确支线/顶cap交线与7阶B样条pcurve构造，经`BRepFeat_SplitShape`切开工具体，并调用原生`BRepAlgoAPI_Fuse`，之后才用artifact圆柱pcurve恢复器与生产`topology.precise_planar_ellipses`。生产`topology.boolean`不暴露这种预切分、BRep历史唯一后代校验或非破坏性kernel开关。

参数核账：root为半径8 mm、高8 mm圆柱；tool为短半轴8 mm、长半轴`8/cos(a)` mm、倾斜角20°/1e-4 rad、沿法向拉伸2 mm的椭圆柱。固定材料点与体积目标延续上节；20°候选precise/STEP在冻结样本门内，但raw融合有约`2.66e-6 mm³`偏差；near-circle最后融合体本身STEP门失败（体积约`±1.43e-8 mm³`、支持`5.3e-8 mm`），只有冻结STEP在strict reader加精确pcurve恢复后才通过，默认reader失败。审计还确认20°样件冻结时记录的`cad.py`/`topology.py`源码SHA与当前工作树不同，因此旧探针不可当作当前生产版本的可复现测试。

这次审计时的 API 仍拒绝 `curve_type:"ellipse"`。当时 `SketchSectionRequest` / `SketchSectionSource` 无该字段，领域和解析层只接受单圆或四线。此后已通过 [完整原生椭圆后端验收](#2026-11-25p95-typed-ellipse-section-原生解析后端子项) 和 [受限公共 API 验收](#2026-11-25typed-ellipse-公共-api保存重载与真实材料边界)。

复杂样件的精确支线、顶部端盖裁剪与预切分尚缺生产生成入口。原冻结探针使用专用圆柱 pcurve 恢复器。受控圆柱恢复已进入生产 STEP 导入，生成、下载与读回整链仍待验，且通用 `cad._export` 回读容差宽于样件的 `1e-8 mm³/1e-9 mm` 门。复现时从半径 8 mm、高 8 mm 的圆柱和上段给出的两组椭圆柱参数开始，记录当前修订、分割/融合材料、同版原样下载 STEP、独立读回及消费者。旧探针、结果和 SHA 位于 [本机审计目录](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-connected-clip-fuse-current-near-circle-20261125-02/)，该目录缺失时需从保有该快照的工作区取回。

## 2026-11-24：boolean split首修订FDM出口

首次创建 FDM boolean split 的API/CAD集成用例先以1 failed复现：CAD正确生成两个 `split_*` 实体，Service随后才补建对应的 PartDefinition/PartInstance，因此首次计算的 `part_fdm_exports` 为空。原失败命令：

```sh
sh scripts/test-backend.sh backend/tests/test_requirements.py::test_fdm_split_batch_recompute_preserves_material_pose_copies_and_datums --basetemp .artifacts/fdm-split-first-export-pytest-01 -q
```

`backend/app/cad.py`现在在布尔拆分时记录新零件身份；当新身份尚无已同步定义、项目默认工艺为 FDM 且默认材料等级/系列匹配目录时，CAD使用该默认配置生成首版零件STL，并把出口绑定到即将由Service创建的同名定义。既有零件级工艺设置优先级不变。`backend/tests/test_requirements.py`扩展端到端用例，核对两件首版出口的修订号、定义ID、文件大小/SHA、闭合二进制STL和真实HTTP下载字节。

- `sh scripts/test-backend.sh backend/tests/test_requirements.py::test_fdm_split_batch_recompute_preserves_material_pose_copies_and_datums --basetemp .artifacts/fdm-split-first-export-pytest-02 -q`：1 passed / 2.82s。
- `sh scripts/test-backend.sh backend/tests/test_requirements.py::test_fdm_split_history_reactivation_exports_missing_native_roots backend/tests/test_cad.py::test_boolean_consumption_syncs_definitions_and_split_creates_stable_parts --basetemp .artifacts/fdm-split-first-export-pytest-03 -q`：3 passed / 2.80s。
- `make test-plan FILES='backend/app/cad.py backend/tests/test_requirements.py'`：被本机未确认的Xcode license阻塞；上述后端隔离脚本直接完成精确节点验证，未运行全量测试。

初次失败回执保留在 `.artifacts/fdm-split-first-export-pytest-01/`。P4.6 的 split 首修订出口缺口已关闭。原混合任务的冻结复核见 [P8.5 归档](archive/validation-p85-final-20261126.md#2026-11-24fdm-split-首修订出口与原冻结复核)。

## 2026-11-24：near-circle GK参考平面诊断

沿P9.5上次提出的稳定边域积分方向，先对四份既有 near-circle 冻结 B-rep 比较 OCCT `VolumePropertiesGK_s` 的默认参考及 `z=0`、`z=4`、`x=0` 参考平面。只读输入路径为 `typed-ellipse-near-circle-native-integration-20261110-02/` 的原STEP/修复后B-rep快照；新探针在[独立研究目录](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-reference-plane-matrix-20261124-01/)。

实际命令 `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python .artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-reference-plane-matrix-20261124-01/probe.py`：16次 whole-shape GK调用，wall 3.1s；7个探针/生产源码/冻结输入SHA开闭一致，未导入`app.main`，未改产品源码或几何。原始值与全部质量属性见[result.json](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-reference-plane-matrix-20261124-01/result.json)及[报告](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-reference-plane-matrix-20261124-01/report.md)。

四个样例的 `z=0`、`z=4`体积误差分别恒为 `+2.86036e-10`、`+3.71074e-10 mm³`；与解析值均在既有 `1e-8 mm³` 样件预算内。重修复输入上的默认值仍偏约 `−2.3e-7 mm³`，`x=0`参考报告的绝对误差估计最高 `2.15e-6 mm³`。**更正**：首次探针的 `VolumePropertiesGK_s` 参数未请求惯量矩阵计算，因此该轮质心/惯量比较无效；体积结果不受此错误影响。原脚本/结果及更正收据保存在同目录的 `probe-inertia-disabled-01.py`、`result-inertia-disabled-01.json`、`report-inertia-disabled-01.md` 与 `review-correction-01.*`。随后以生产 `topology.volume_properties` 的相同计算选项重跑，正确结果见现存 `result.json`/`report.md`：相对 `z=0`，default最大中心差 `4.12e-9 mm`、惯量差 `2.70e-5 mm⁵`；`x=0`分别 `8.23e-9 mm`、`4.50e-5 mm⁵`；`z=4`分别约 `3.34e-13 mm`、`8.21e-9 mm⁵`。它们仍是同一内核的参考面比较，不是独立真值；`z`参考的误差估计也小于相对解析值的观测差，非严格误差界。因此不据此修改生产属性算法或接受typed Ellipse链。P9.3/P9.5仍 `[ ]`。

## 2026-11-25：typed Ellipse STEP传输审计与隔离读回恢复

继续P9.5 typed Ellipse 审计。所有试验只读冻结原STEP/B-rep或写入新的 `.artifacts/` 目录；未改生产源码、模型库或凭据。

### 原件、冻结候选和当前手工候选

原始下载文件、旧候选precise/STEP与当前源码手工候选的逐边支持和材料检查见[独立审计](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-support-material-audit-20261125-01/report.md)。检查包括有效性、单solid、生产GK体积、材料分类以及4097个均匀边参数样本和pcurve节点/区间中点；这不是全区间误差证书。

| 快照 | GK体积差 | 材料点 | 最大支持样本 | 结论 |
|---|---:|---|---:|---|
| 原下载STEP | `−11.6452733507 mm³` | 侧材点OUT、顶部cap/root点IN、外点OUT | `3.32684e−6 mm` | 原件缺侧材，拒收 |
| 旧20°候选precise B-rep | `−1.364e−12 mm³` | 全部正确 | `5.892e−14 mm` | 冻结样本通过；生成源码SHA已过期 |
| 旧20°候选STEP | `+1.4791e−9 mm³` | 全部正确 | `1.5635e−11 mm` | 冻结样本通过；不证明当前producer |
| 当前源码20°手工profile/native-cylinder候选STEP | `−2.342e−11/+1.479e−9 mm³` | 最终样本点通过 | `1.5633e−11/1.5635e−11 mm` | 最终precise/STEP采样门通过，但该形体仍由artifact手工构造，不是`build_geometry`/API产物 |
| 当前near-circle profile/native-cylinder候选STEP | `−1.4241e−8/+1.4325e−8 mm³` | 侧材点及root内外点通过 | `5.3007e−8 mm` | STEP体积/支持样本失败；precise B-rep体积误差`+4.754e−9 mm³` |

当前near-circle手工候选按解析式判断无顶cap交线；首个clip角公式曾越过`acos`定义域，修正为无交线分支后才完成此次检查。输入与源码SHA均闭合，未导入`app.main`。旧错误尝试均保存在各自 `failed-attempt.json`/`attempt-*.json`，未覆盖。

### STEP转换参数控制

CadQuery 2.8.0 本机实现的 `Shape.exportStep` 支持 `precision_mode` 与 `write_pcurves`。在两个near-circle根候选上分别测试precision mode -1/0/1，读回的体积与支持逐项完全一致；关闭pcurve后支持误差增至`8e−4 mm`左右。把native edge tolerance降至`1e−9/1e−10 mm`也没有影响STEP传输结果。[导出控制报告](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-step-precision-export-controls-20261125-02/report.md)、[edge tolerance控制](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-step-tolerance-export-controls-20261125-01/report.md)。

[OCCT STEP指南](https://github.com/Open-Cascade-SAS/OCCT/blob/master/dox/user_guides/step/step.md)将`write.precision.mode`定义为写入STEP的uncertainty选择，不是曲线转换精度。reader 3D曲线优先在会话精度`1e−9/1e−7 mm`下把圆柱/挤出面支持残差降至约`2.38e−9 mm`并使near-circle体积回到预算内，但平面近圆椭圆pcurve被读成Circle，残差仍约`4e−8 mm`；把`read.maxprecision.mode`强制到`1e−8`至`1e−12 mm`没有额外改善。关闭pcurve、全局降低边容差和简单precision mode均不能修复。

将near-circle的平面Ellipse pcurve单独转换成有理B-spline没有保留edge参数映射；原trim范围转换偏差约`0.128 mm`，拒绝。按原edge参数对所有ellipse-edge面pcurve做1025点插值，导出前支持残差约`3e−11 mm`或更小，但STEP读回仍在`4e−8`至`7.14e−8 mm`失败；这些候选仅用于定位，未进生产。

### 实际STEPCAF导入路径上的隔离恢复

通过生产函数`app.cad._read_step_assembly`读入同一冻结near-circle STEP，显式设置并核对OCCT reader参数；随后对读入形体调用历史artifact中的圆柱解析pcurve恢复，再调用当前生产`topology.precise_planar_ellipses`恢复平面椭圆pcurve。完整回执在[实际导入器探针](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-stepcaf-import-repair-20261125-01/report.md)。原始导入shape在修复前后B-rep字节相同，修复结果有效且为单solid。

| reader设置 | 根样例 | 修复前GK差 / 支持最大值 | 修复后GK差 / 支持最大值 | 采样门 |
|---|---|---:|---:|---|
| 默认 | profile | `−1.4241e−8 mm³ / 5.3007e−8 mm` | `−2.3333e−7 mm³ / 5.3007e−8 mm` | 失败 |
| 默认 | native-cylinder | `+1.4325e−8 mm³ / 5.3007e−8 mm` | `−2.2381e−7 mm³ / 5.3007e−8 mm` | 失败 |
| 会话精度`1e−12 mm`、3D曲线优先 | profile | `−4.7585e−9 mm³ / 4.0000e−8 mm` | `−4.7655e−9 mm³ / 5.0093e−13 mm` | 通过 |
| 会话精度`1e−12 mm`、3D曲线优先 | native-cylinder | `+4.7658e−9 mm³ / 4.0000e−8 mm` | `+4.7539e−9 mm³ / 5.0093e−13 mm` | 通过 |

strict模式下全部材料点分类正确、样本体积误差在`1e−8 mm³`内、样本支持误差在`1e−9 mm`内；默认reader修复改变了GK体积且仍失败，不能用作回退。报告SHA 9/9开闭一致，`app.main`未导入。圆柱恢复器目前只是隔离artifact helper，**尚未合入生产**；也没有以当前`build_geometry`重新生成该20°/near-circle形体、API C、browser或最终下载STEP。故这只证明了候选导入后的恢复方向，不代表P9.5或typed Ellipse链通过。

**下一步**：将strict reader设置限定在串行/可恢复的STEP导入上下文，评估其对现有单位、装配、常规B-rep导入的影响；把解析圆柱pcurve修复按当前`topology.precise_planar_ellipses`的Copy/Modified/来源保护要求实现为生产候选。之后必须通过当前`build_geometry`/API实际生成20°与near-circle样件，验证precise、原样STEP下载/读回、材料、支持和历史回归；全链通过前P9.5保持`[ ]`。

## 2026-11-25：near-circle独立截面积分与属性矩核对

接续本节矩阵诊断，在只读冻结输入上建立独立的双圆投影解析体积积分，并用不同路径的边域分段Gauss-Legendre积分独立核对体积、质心和惯量。探针与结果均在[研究目录](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-edge-domain-volume-20261125-01/)；未改生产CAD/属性算法、输入B-rep或冻结目标。

实际运行命令：

```sh
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python .artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-edge-domain-volume-20261125-01/probe.py
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python .artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-edge-domain-volume-20261125-01/properties.py
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m py_compile .artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-edge-domain-volume-20261125-01/properties.py
```

高精度Decimal解析积分独立得到 `1608.4986386379847630929160782549028994874613534259454495411954867285138502042683 mm³`，距冻结目标 `1.63093e-13 mm³`。对 `r=8 mm, h=8 mm, L=2 mm, θ=0.0001 rad`，沿tool轴坐标`t`将投影圆盘外露面积 `A_out(d)=2r² asin(d/(2r))+d√(r²−d²/4)` 在 `d=sinθ·t` 上积分，并乘投影Jacobian `1/cosθ`；无需调用OCCT质量属性积分。四份冻结B-rep均为有效单solid，探针输入/源码7/7 SHA开闭一致。

独立属性积分将tool外露新月区沿轴向与投影圆盘坐标积分，按精确圆交转换点拆分小边域；根圆柱质量矩解析计算。48/96/192阶结果显示，96阶至192阶最大差为体积0、质心 `9.15e-20 mm`、惯量 `6.94e-17 mm⁵`；96阶属性结果与原生`z=0` GK的四例最大差为体积 `2.86036e-10 mm³`、质心 `1.121e-12 mm`、惯量 `2.236e-8 mm⁵`。属性积分8/8输入/源码SHA稳定。收敛对比属于该冻结样件的数值交叉核对，不是严格误差界或通用OCCT替代方案；不覆盖STEP pcurve支持和20°端盖越界样例。

首次属性矩阵复核还发现2026-11-24参考平面探针没有启用惯量计算；该错误未影响体积数据，相关无效惯量结果已保留并明确撤回。后续矩阵使用与生产相同的惯量计算选项，详见上节更正。near-circle边域探针初次运行因case key重复前缀报`KeyError`，未完成计算，保留在`attempt-01.json`及`attempt-01.stderr.txt`；修正key后重跑成功。20°边域扩展及cap积分结果见下节。以上研究不构成typed Ellipse产品链验收，P9.5仍 `[ ]`。

## 2026-11-25：20°侧向新月区与顶部cap独立体积积分

将near-circle的双圆边域积分扩展到 `r=8 mm, h=8 mm, L=2 mm, θ=20°`。原工具轴向跨过root顶面，不能只累加XY侧向新月区；独立分区将tool-only体积分为互不重叠的两部分：全部轴向上的投影圆盘外侧新月区，以及仍位于root XY圆盘内、但`z>8 mm`的顶部cap区域。工具最低点为`z=1.08823812587 mm`，故无底部cap。顶部cap起始`y0=5.82634116414 mm`，大于最大平移的一半`0.34202014333 mm`，因此cap截面内tool圆盘完全位于root XY圆盘内，分区不重叠。

实际命令：

```sh
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python .artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-edge-domain-volume-20261125-02/probe.py
```

高精度Decimal闭式分区结果：root `1608.4954386379741381 mm³`，侧向新月区 `11.6452731542159425 mm³`，顶部cap `5.9435194275999157 mm³`，union `1626.0842312197899963 mm³`；与此前独立嵌套/闭切片积分冻结目标`1626.0842312197897 mm³`相差`2.9631e-13 mm³`。独立24/48/96/192阶Gauss-Legendre结果与闭式结果最大差约`2.3e-13 mm³`。冻结root/tool operands均为有效单solid，体积与公式各自一致到1e-8 mm³；6个脚本/参考/几何SHA开闭一致，未导入`app.main`。可复现报告与原始回执在[20°研究目录](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-edge-domain-volume-20261125-02/)；首次尝试导入缺失的`mpmath`失败保留于`attempt-01.json`，后改用标准库Decimal完成，无CAD操作。

这验证了该冻结参数下的物理并集体积域分割，并与另一套此前独立推导相符；不验证生产输出B-rep/STEP的曲面支持、pcurve、质心/惯量或任意OCCT输入，不据此接受椭圆链。质心/惯量独立积分与候选属性对照见下一节；P9.5仍 `[ ]`。

## 2026-11-25：20°侧向新月区与顶部cap独立属性矩

以同一root + side crescent + inside-XY top cap域分割计算20°样件的质量、质心和完整中心惯量张量。根圆柱的质量矩解析计算；侧向新月区对轴向和投影圆盘分段积分；cap区先解析积分工具轴向`t`，再用`sine`参数化的Gauss-Legendre对截面积分，使圆盘边缘平滑。脚本对已有`precise.brep`与其STEP roundtrip调用生产相同参数的`VolumePropertiesGK_s`（`eps=1e-12`，请求体积/质心/惯量），只用于与物理域积分做诊断比较。

实际命令：

```sh
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python .artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-edge-domain-volume-20261125-02/properties.py
```

独立积分48/96/192阶的96→192阶差为质量`2.27e-13 mm³`、质心`4.03e-16 mm`、惯量`7.28e-12 mm⁵`。对旧冻结候选的GK差异如下：

| 冻结输出 | GK质量减独立值 (mm³) | 质心最大差 (mm) | 惯量最大差 (mm⁵) |
|---|---:|---:|---:|
| `precise.brep` | +4.04124e-6 | 1.20664e-8 | 1.67093e-4 |
| STEP roundtrip | +3.69247e-6 | 1.09449e-8 | 1.52615e-4 |

这些输出已知体积偏差约4e-6 mm³，超过样件1e-8 mm³预算；属性差异可能来自几何/材料残差，不能据此判定生产GK属性核有误或接受候选。9个脚本/输入SHA开闭一致，未导入`app.main`。完整结果和矩阵在[20°研究目录](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-edge-domain-volume-20261125-02/)。首次`mpmath`导入失败留存在`attempt-01.json`，后续两项探针均用现有环境与Decimal/Numpy完成。

下一步对原始下载STEP、候选precise与STEP roundtrip逐边核验完整pcurve/曲面支持和材料分类，将几何残差与质量属性误差分开；不修改生产算法或勾选P9.5，直到整个 typed Ellipse 链的冻结输入、错误上限、来源与STEP门均成立。

## 2026-11-08：typed Ellipse真实材料仍RED

[候选交接](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-candidate-review-01/api-handoff-05.json)保留原9项的5pass/4fail和后来针对冻结参考的部分PASS。独立解析和点分类发现20°与near-circle实际STEP漏侧材，旧raw Boolean参考同样错误；后者PASS只表示错误参考一致，不表示真实物理通过。

20° `r=8,h=8,L=2`：作者 `t=(z-4-tan(theta)*y)*cos(theta)`、`y0=y+sin(theta)*t`，root圆柱内判据与tool圆盘/长度判据可独立计算。点 `[0,-8.3,2.6]`在tool内、root外，STEP为OUT，缺约11.6452733507mm³。near-circle同样有约5e-5mm内/外裕度的反例点，缺侧材0.0032000000106mm³。完整[数学式](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-candidate-review-01/ellipse-material-review-01/integration-detail.md)、[near-circle](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-candidate-review-01/near-circle-physics-review-01/review.md)、[原生诊断](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-material-independent-01/receipt-revision-01.json)保留输入/输出和SHA；这些探针未访问Store/模型凭据。

NURBS、periodic分段、SameParameter、ND/parallel/OBB/Canonize、approximation开关与CellsBuilder均未达预算，不采用。仅在artifact研究按精确相交平面分域的候选，未改Boolean生产代码。前端1047 assertions/build、纯domain44/native35/protocol23的原shadow记录继续有效，但不能补齐公共材料链。普通Sketch仍a>b+1e-9、fixed-only，native等半轴Ellipse不转Circle，周期seam不提供semantic endpoint。


## 2026-11-09：typed Ellipse原生交线诊断

共享性质修复后的44文件完整回归969/969通过后，继续在artifact-only范围检查 typed Ellipse 材料缺失，保持几何预算 `1e-9 mm`、材料预算 `1e-8 mm³`，未改生产 CAD 代码。

原生参数控制结果：

- [p-curve flags矩阵](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-native-pcurve-controls-01/report.md)：实际命令 `PYTHONPATH=backend .venv/bin/python .artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-native-pcurve-controls-01/probe.py` exit 0、32 controls、2.957s；26组 Fuse 失败，6组产生输出但材料失败，0组全门槛通过。3组输入Brep发生变化，均拒收。
- [圆柱 seam 相位](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-native-root-seam-01/report.md)：实际命令 `PYTHONPATH=backend .venv/bin/python .artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-native-root-seam-01/probe.py` exit 0、16 controls、3.150s；所有输出都复现材料误差，5组输入Brep发生变化，均拒收。

BOPDS数据诊断与曲线替换：

- [BOPDS面-面交线](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-native-bopds-interference-01/report.md)：实际命令 `PYTHONPATH=backend .venv/bin/python .artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-native-bopds-interference-01/probe.py` exit 0、4 routes、0.356s；输入和源码哈希稳定。默认侧交线记录容差为 `5e-6 mm`。7个参数采样点的曲线对两侧面支持残差最大约为：20° `2.05e-7 mm`、near-circle `2.64e-8 mm`；抽样不是全区间误差证明。20°高精度 `IntTools_FaceFace` 产生5条曲线，BOPDS只有4条，其中未匹配参数区间约 `2.66e-8`；near-circle均为2条。此证据提示原生交线构造差异，但不单独证明材料丢失的根因。
- 首次[曲线替换探针](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-native-section-curve-replacement-01/report.md)：实际命令 `PYTHONPATH=backend .venv/bin/python .artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-native-section-curve-replacement-01/probe.py` exit 0、4 routes；在绑定类型适配阶段失败，保留其4条原始异常记录，没有几何操作。
- 修正适配后，[曲线替换复验](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-native-section-curve-replacement-02/report.md)：实际命令 `PYTHONPATH=backend .venv/bin/python .artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-native-section-curve-replacement-02/probe.py` exit 0、4 routes、0.885s。只替换参数范围完全匹配的已有 BOPDS 曲线，20°每个root仍有1条高精度曲线未匹配；near-circle替换2条。四条输出的raw/clean/precise/STEP材料误差均与基线相同，2组native-cylinder输入发生变化，无一通过。

上述探针源码哈希在运行前后和收尾当前一致，`app.main` 未导入，所有进程退出；未启动服务、未访问真实项目库或凭据。完整命令、OCCT逐曲线记录、输入稳定性与体积/点分类见各artifact的 `actual-command.json`、`receipt.json` 和 `result.json`。这些结果不验收 typed Ellipse，P9.3/P9.5仍保持 `[ ]`。下一步从解析式恢复交线全区间和分支，验证 BOPDS 缺失的微小参数区间及其两侧材料分类；全材料预算、内外点和STEP读回门槛通过前不改生产链。


## 2026-11-10：解析交线与正式边覆盖

沿2026-11-09接续，全部操作限于新artifact；没有将typed候选接入生产。物理定义为 `x²+y0²=r²`、`y=y0−s*t`、`z=4+tan(theta)*y0+c*t`、`0≤t≤2`。与root cylinder相减得到 `s*t*(s*t−2*y0)=0`，所以完整理想侧面交线由 `t=0` 基准环和 `y0=s*t/2` 的正/负x两条延伸分支构成；两分支端点均独立核对。

[解析与材料侧](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-analytic-independent-20261110-02/report.md)实际运行：`PYTHONPATH=backend .venv/bin/python .artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-analytic-independent-20261110-02/probe.py` exit0，tool wall1.965s、probe内部0.166s。12站、24个有径向余量的扰动点、48次root/tool原生SolidClassifier全部通过；四输入Brep和源码开闭一致，未导入app.main。没有融合体积或STEP验收。初01只有解析侧判据，不能冒称48次native分类。`pole_bound.py` 的BSpline包装类型假设失败exit1保留；02的summary笔误也保留，正式引用[03凸包界](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-analytic-independent-20261110-02/pole-bound-03-result.json)，命令 `PYTHONPATH=backend .venv/bin/python .artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-analytic-independent-20261110-02/pole_bound_03.py` exit0、3.108s。正权重BSpline控制点给该窄区间整条曲线的物理t界约 `[-6.0000018273e-7,-5.9999984732e-7] mm`，整体在tool起始cap之外，不能补入作为物理修复。

[正式pave/edge覆盖](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-native-pave-coverage-20261110-01/report.md)：`PYTHONPATH=backend .venv/bin/python .artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-native-pave-coverage-20261110-01/probe.py` exit0、四路线，probe1.22458s（含import的shell4.24668s）；同目录 `check.py` exit0，核源码opening/closing/current和窄范围断言。20°负x的物理延伸曲线存在，但 `HasEdge=False`、无pave block；正x生成edge48，覆盖t≈0..2。near-circle只有t≈−6e-7的容差延拓环，两个物理延伸分支均无curve/pave，tool side `PaveBlocksSc`为空。profile输入稳定；native-cylinder的root在Fuse后变动，拒收。此证据解释了为何事后替换BOPDS曲线不能补回缺失正式边，尚不证明补边即可通过完整材料。

## 2026-11-10：精确分支提前拆面候选仍未接受

用native Geom_Ellipse构造两条理想延伸分支，在tool实际EXTRUSION侧面加对应pcurve，先 `BRepFeat_SplitShape` 再Fuse。[01候选](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-exact-split-tool-20261110-01/report.md)的工具输入被改写，原native-cylinder root也变动，拒收。旧结果不覆盖。

[02隔离候选](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-exact-split-tool-20261110-02/report.md)复用native Copy隔离输入，并在另一Copy恢复Cylinder pcurve、最后恢复planar Ellipse pcurve。命令 `PYTHONPATH=backend .venv/bin/python .artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-exact-split-tool-20261110-02/probe.py` exit0、probe2.0903s；四路线原输入与四源码开闭/收尾一致，所有raw/precise/STEP均有效单solid，侧材点IN、root内点IN、外点OUT。结果如下，exit0只表示诊断完成：

| 样件 | raw误差mm³ | 精确pcurve后误差mm³ | 原样STEP误差mm³ | 结论 |
| --- | ---: | ---: | ---: | --- |
| 20° profile | +2.658062e-6 | −2.404695e-7 | −2.403947e-7 | 超1e-8预算 |
| 20° native cylinder | +2.657903e-6 | −2.404640e-7 | −2.388647e-7 | 超1e-8预算 |
| near-circle profile | −7.852123e-9 | +4.754156e-9 | −1.424041e-8 | 内存单项通过，STEP失败 |
| near-circle native cylinder | −7.852123e-9 | +4.754384e-9 | +1.432500e-8 | 内存单项通过，STEP失败 |

20°原漏材约11.645mm³已消除，但微量材料偏差仍失败；near-circle读回后再修Cylinder/planar pcurve反而约−2.3e-7mm³，也拒收。不能合并raw/precise/STEP的不同结果来宣称通过。

[01输出支持独立检查](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-output-support-audit-20261110-01/report.md)：`PYTHONPATH=backend .venv/bin/python .artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-output-support-audit-20261110-01/probe.py` exit0、wrapper3.306536s；四份冻结precise.brep，每Face/Edge257点，范围一致、值有限、输入/源码hash稳定。20°顶面z=8裁剪的EXTRUSION/BSpline支持残差约2.893947e-6mm、Cylinder/ELLIPSE约6.53e-8mm；near-circle Cylinder/ELLIPSE约1.861364e-8mm，均超1e-9几何预算。超预算样本足以拒收；最大样本值不代表全区间上界。Taylor截断界也不等于包含浮点求值与端点修改的完整支持误差界。

下一动作：仅在artifact中按 `x=−r*sin(U), y=r*cos(U)/c²−4*tan(theta), z=8, t=(4−r*tan(theta)*cos(U))/c` 预拆20°真实端盖裁剪交线，并独立核实际trim端点、全部支持和原样STEP；near-circle若方程无有限交线则不添加。候选完整几何/材料/STEP与输入不变性门槛全部通过前，P9.3/P9.5仍 `[ ]`。

## 2026-11-10：精确端盖交线与03候选

[独立端盖解析](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-top-intersection-independent-20261110-01/report.md)：`PYTHONPATH=backend .venv/bin/python .artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-top-intersection-independent-20261110-01/probe.py` exit0、tool wall3.112886s。20°精确弧中心 `(0,−1.4558809370648094,8)`，major+Y半轴9.059794651454354、minor−X半轴8，连续区间 `[5.528216101035568,7.0381545133236045]`；端点 `(±5.4821299363482066,5.142300877492314,8)` 对应tool末cap与root顶面，native距离≤8.88e−16mm、ON分类一致。径向凸二次式证明整条有限弧处于root顶圆内，余量至少0.396086mm。near-circle最小物理t≈3.9992>L，故没有有限顶面交线；两例均无t=0的顶面解。源码/输入hash闭合，未验融合/STEP。

[03预拆候选](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-exact-split-tool-20261110-03/report.md)：`PYTHONPATH=backend .venv/bin/python .artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-exact-split-tool-20261110-03/probe.py` exit0、probe2.157155s。在02上增加20°两条按实际seam分开的精确顶面conic；near-circle根据方程没有交线，未使用angle cutoff。独立[8份输出支持检查](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-exact-split-tool-output-audit-20261110-03/result.json)命令为同目录 `probe.py`（`PYTHONPATH=backend .venv/bin/python <该路径>`），exit0、probe0.623751s，分别读取四份precise.brep及四份未修STEP。所有原输入、源码及输出工件hash开闭稳定；未导入app.main。

| 样件 | precise误差mm³ | 原样STEP误差mm³ | precise最大样本支持残差mm | STEP最大样本支持残差mm |
| --- | ---: | ---: | ---: | ---: |
| 20° profile | −3.819878e-10 | −3.776677e-10 | 2.199018e-8 | 2.198848e-8 |
| 20° native cylinder | −3.769856e-10 | +1.125272e-9 | 2.199017e-8 | 2.198823e-8 |
| near-circle profile | +4.754156e-9 | −1.424041e-8 | 2.180614e-14 | 5.300655e-8 |
| near-circle native cylinder | +4.754384e-9 | +1.432500e-8 | 2.278586e-14 | 5.300655e-8 |

20°最终体积/STEP体积进入预算，但一条顶面/EXTRUSION裁剪边仍为BSpline，约 `(3.300398,6.797004,8)` 支持残差2.199e-8mm；几何门未过，拒收。near-circle内存体积与支持采样符合门槛，但原样STEP有六条支持超差：moving Ellipse的Cylinder/EXTRUSION pcurve最大5.301e-8mm，planar Ellipse转Circle pcurve约4e-8mm；STEP几何/默认体积仍失败。raw阶段20°约+2.659e-6mm³也未过，不能以最终体积通过覆盖各阶段错误。

## 2026-11-10：读取后pcurve修复的独立阶段定位

[阶段检查](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-split02-independent-support-20261110-02/report.md)复用冻结02输入；初01在截取嵌套helper时SyntaxError，保留且无CAD操作。02 `PYTHONPATH=backend .venv/bin/python .artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-split02-independent-support-20261110-02/probe.py` exit0、probe0.874s，8个输入文件和源码hash闭合。near-circle STEP经Cylinder pcurve修复时默认体积变化约−2.19e-7/−2.38e-7mm³，之后planar仅约−7.3e-12；precise.brep读回再修Cylinder则几乎不变。不能把大差额归于最后planar修复。

Cylinder投影的实际XY向量系数误差界约≤2.20e-12mm（near-circle）、≤1.55e-11mm（20°）；pcurve强制两端Bernstein ordinate后，Taylor截断项须至少采用两倍remainder，仍另缺浮点误差界。Copy候选也尚缺生产精确pcurve修复那套完整Modified、incidence和3D trim保护。因此此独立检查只定位阶段，不验收生产候选。

## 2026-11-10：拆面历史与后导出NURBS控制

[最后控制](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-postexport-nurbs-20261110-02/report.md)命令 `PYTHONPATH=backend .venv/bin/python .artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-postexport-nurbs-20261110-02/probe.py` exit0、probe1.558945s，四路线NURBS后导出、两次fresh clipping history检查；9源码和4份冻结BRep开闭/当前一致。初01 loader SyntaxError原样保留，不计CAD控制。未重新运行旧Boolean输入矩阵。

03实际已按seam分两条cliparc。fresh native history显示 `[0,end]` 在SplitShape实际输出仍IsSame、Fuse Modified后仍为ELLIPSE；`[tau−end,tau]` 在SplitShape阶段就不在实际输出，且Modified/Generated均空。缺口发生在拆面正式入图时，算法原因仍未证实。下一步应以实际共用seam Vertex/连接wire重做两个精确弧的入图验收，不能用坐标近似匹配冒充history。

对03冻结最终precise形状做native NurbsConvert后才导出STEP的新控制也未接受：near-circle STEP支持最大约1.598e-7mm、默认体积误差约+1.20e-8mm³；20°STEP体积约+3.0e-9/+4.1e-9mm³虽在预算内，支持约1.262e-6mm，转换后内存支持约1.347e-5mm。一个near-circle native-cylinder的nearest projection诊断返回11.31mm异常，没有证明曲线真实变化，不据此归因。所有过预算结果和映射异常保留；未做shared-root新控制。

## 2026-11-10：近圆默认原生积分数值定位

[原生积分诊断](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-near-circle-native-integration-20261110-03/report.md)只读同一组保存后的STEP/BRep快照。03命令 `PYTHONPATH=backend .venv/bin/python .artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-near-circle-native-integration-20261110-03/probe.py` exit0、parent内部7.773s，四个whole-only默认GK调用均completed，native调用0.00022–0.039s。02命令同目录编号02的 `probe.py` exit0、parent68.042s，四个固定z=0积分及分Face控制completed，四个默认whole+open-face组合控制各15s超时；超时未先输出whole值，不能据此判定具体Face失败。

| 同一冻结快照 | 默认mass mm³ | 默认相对误差估计 | 固定z=0 mass mm³ |
| --- | ---: | ---: | ---: |
| profile原STEP | 1608.498638626126 | 6.94e-16 | 1608.4986386382707 |
| profile Cylinder pcurve修复后 | 1608.4986384070437 | 6.67e-16 | 1608.4986386382707 |
| native-cylinder原STEP | 1608.498638649929 | 2.23e-10 | 1608.4986386382707 |
| native-cylinder修复后 | 1608.4986384117997 | 2.23e-10 | 1608.4986386382707 |

固定z=0的原生thePln overload在四个快照上完全相同，距独立解析目标仅+2.86036e-10mm³；逐Face和whole结果一致，竖直Cylinder贡献严格为0，其它Face也一致。默认修复后却偏约−2.31e-7/−2.26e-7mm³。profile默认估计折算仅约1.07e-12mm³，远低于实际差额；native-cylinder相对估计已高于请求eps=1e-12。BRep序列化导致与原02内存结果有小差异，因此只比较本表同一冻结快照，不混称原样STEP重新验收通过。

这些证据将默认mass差额收窄到圆柱边域积分的数值稳定性；误差估计不是严格总误差界。固定平面对两例一致不代表任意模型、质心/惯量都通过，生产GK算法和参数未改；原样STEP的支持误差仍单独失败。下一步对tiny cylinder trims用稳定独立边域积分核对native integrand和浮点系数，任何共享性质修复必须覆盖同源mass/centroid/inertia消费者。

原01严格eps/无span/逐Face混合探针CPU运行超过一分钟，无完成stage，owned PID18003经SIGTERM退出143，没有result.json，不计通过；02超时子进程全部回收，03确认whole-only快、未继续默认open-face控制。更严格eps、无span、默认逐Face积分仍未完成，时间限制不算几何失败。所有完成的源码/工件hash开闭和当前一致，app.main未导入；owned进程均退出，未访问真实库/凭据或改变依赖/部署。

## 2026-11-10：P9.5共用seam Vertex裁剪与融合候选

按前一接续只建立新artifact epoch，未修改生产Boolean/Section或接受typed Ellipse。两条顶面cliparc共用同一个实际原生seam Vertex，单边Add与连接wire均生成同hash的split-tool；两条branch与两条cliparc全部实际IsSame，原03的第二cliparc丢失缺口已在本候选修复。拆面02实际命令`PYTHONPATH=backend .venv/bin/python .artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-connected-clip-20261110-02/probe.py` exit0、2.645903333s；01 loader SyntaxError exit1原样保留，无CAD操作。

随后只对20°的profile/native-cylinder两个root验证Fuse。两cliparc各有唯一实际Modified ELLIPSE，完整范围/端点和PLANE+EXTRUSION两实际支持保持；safe Copy保护原输入。命令`PYTHONPATH=backend .venv/bin/python .artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-connected-clip-fuse-20261110-01/probe.py` exit0、4.294842292s，[结果与完整收据](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-connected-clip-fuse-20261110-01/report.md)分别保留raw/precise/原样STEP，accepted_repair=false。

| root | precise体积误差mm³ | 原样STEP误差mm³ | precise最大支持样本mm | STEP最大支持样本mm |
| --- | ---: | ---: | ---: | ---: |
| profile | −7.27596e-12 | −2.34195e-11 | 2.08204e-14 | 1.56329e-11 |
| native cylinder | −2.04636e-12 | +1.47907e-9 | 2.08204e-14 | 1.56348e-11 |

最终两20°precise/STEP的体积、内外点、支持样本均进入原1e-9mm/1e-8mm³预算。raw体积仍单独超预算；near-circle未重跑、不计通过。最终支持样本不是包含浮点的全区间误差界，材料PASS不替代完整接受矩阵。

[独立只读audit](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-connected-independent-audit-20261110-01/audit-report.md)读取两拆面BRep、两precise BRep和两原样STEP：合法单solid，四弧端点、ordered trim、两实际Face incidence、共用seam均在1e-9；168 face-wire边实例、689858次native支持求值（4097点+native knots），最大STEP残差1.5635e-11mm，全部冻结输入hash开闭稳定。原audit exit1保留：当前cad/topology已被并行P9.3修改，与候选生成时hash不同；这是冻结几何样本证据，不声称当前producer同源或全区间证明。未删除/放宽assert或重跑合格冻结几何。

P9.5的next：near-circle原样STEP支持、tiny Cylinder稳定边域性质、完整浮点/来源/输入保护和正式typed N/S/API/C、legacy/browser/download联验仍未完成；外部reader丢弃planar pcurve、tiny imported rod preview失败和旧imported cap key缺失仍未核。P9.3独立继续其原声明来源及消费者，不以新增typed子集作为笼统阻塞。旧候选的失败、probe超时/中断与原日期完整保留；本轮未访问真实项目库/模型凭据，未改变依赖、迁移或部署。

## 2026-11-18：P8.1 ARM64 独立卷只读检查

当日 SSH/HTTPS/runtime 检查通过。data、备份和恢复副本均在 `/dev/sda1`，独立卷未提供，`production_validated=false`。[只读原记录](archive/validation-p85-readiness-20261118.md#2026-11-18p81p85接续准备) · [检查工件（本机）](../.artifacts/p81-readiness-20261118/README.md)

## 2026-11-18：P4.1正拔模方向修正与FDM真实首建缺陷

P4.1的57定向节点/独立审阅与原失败已[归档](archive/validation-p85-molding-draft-fix-20261118.md)。首次FDM原模型run-01因缺零件出口失败，原下载未保存且库已清理，不能补造；原失败完整保留于[FDM修复档案](archive/validation-p85-fdm-initial-export-fix-20261118.md)。

## 2026-11-18：P4.6首创建FDM出口修复与真实代表件验收

P4.6按原受限验收范围恢复[x]：compute在首次CAD payload前非剪枝补原生定义/材料，后同步仍由真实几何决定；材料/pose/副本/datum/删除实例及split历史有12不同定向节点/真实API/CAD证据，独立Ship。详细原命令/SHA/初失败在[FDM修复归档](archive/validation-p85-fdm-initial-export-fix-20261118.md)。已有CI映射覆盖test_requirements，未重复测试。

真实FDM run-02为7provider/v2，模型自行改一次invalid_tool_arguments后创建壳、检查/导出。原整体和part STL闭合且无非流形/自交；STEP单solid、V11712mm³/质心与冻结一致，BOM14.52288g。独立[最终工程/任务收据](../.artifacts/p85-real-model-fdm-20261118/run-02/independent-engineering-final-02.json)passed，原verifier仅CGFlag质心API误用已纠正，原失败与未改工件/公差记录保留于[四工艺原验收](archive/validation-p85-real-model-four-processes-20261118.md#2026-11-18fdm真实代表件run-02验收)。

## 2026-11-25：P9.5 typed Ellipse Section 原生解析后端子项

把既有前端 typed Ellipse 契约接到生产后端几何，不触碰冻结 20°/near-circle 复杂融合样件的 artifact 链。`backend/app/service.py` 增加 `SketchEllipseSectionRequest` 与 preview 类型校验；`backend/app/domain.py` 增加严格 `SketchEllipseSectionSource`、source union、Ellipse 与 Circle 分离的 component key role；`backend/app/sketch_section.py` 新增 `resolve_ellipse_section`，以 `BRepAlgoAPI_Section` 的真实完整周期、单 seam Vertex、唯一 CYLINDER 父面、无额外 face/solid、解析半轴/中心/平面支撑及 UV 隐式方程为权威；端盖裁剪后的多 edge 混合拓扑、平行/共面与越界平面均被拒绝。`backend/app/sketch_projection.py` 的 capture、re-check、CAD recompute 与 preview 按 `curve_type` 分派并做 source identity 校验。椭圆长半轴按 `radius / abs(dot(axis, normal))`，UV 旋转规范到 `[0°,180°)`；Circle 与完整 Ellipse 不得互换标签或复用 component identity。

新增 [原生椭圆回归](../backend/tests/test_sketch_ellipse_section_runtime.py)：完整 ELLIPSE 的 canonical UV、source key 与手工 Circle key 不等价、保存重载/fresh build 后重解、裁剪及平行拒绝、伪造身份和请求 schema。本机定向结果：`sh scripts/test-backend.sh backend/tests/test_sketch_ellipse_section_runtime.py -q -x` → **4 passed in 4.02s**，标准隔离下 `-q` → **4 passed in 4.03s**；`sh scripts/test-backend.sh backend/tests/test_sketch_section_runtime.py backend/tests/test_sketch_line_section_runtime.py backend/tests/test_sketch_circular_projection_runtime.py backend/tests/test_sketch_ellipse_section_runtime.py -q` → **122 passed in 210.50s**；`git diff --check` 无输出。测试先发现 fixture 高度与实际根体长度不符、被端盖裁剪、反平行轴区间与长半轴公式错误，保留失败结论并修正 fixture/解析后才得到上述结果。脚本 `scripts/ci_changed_tests.py` 的 `SECTION_TESTS` glob 已自动包含新测试文件。

范围边界：这只证明独立原生完整斜截面从请求到求解的后端链，不是 P9.5 完成。同日续修工作区既有 `service.py` 对 `project.evaluation_sketch_ids` 的直接假设：`_validate_projection_reports` 与 `_refresh_projection_sketches` 在属性不存在时回退到全部当前 sketch，真实 `Project` 仍使用 rollback/suppression 感知的集合；此前使用 `SimpleNamespace` 的协议测试 40 failed/68 passed 已修正。四个协议/契约套件结果 103 passed/2.12s；与运行时套件合并为 225 passed/211.83s，保留原失败记录，不冒称更早时点已通过。

## 2026-11-26typed Ellipse Datum 修改的关联性与协议修复

在公共 API 回归中新增 `test_typed_ellipse_section_entity_follows_datum_change_without_new_source`：先保存 20° 完整 native ELLIPSE 截面，再以 `update_datum` 把独立 plane Datum 绕 X 轴改到 35°。断言新版本递增、几何同版、有效单实体、source identity 不变；CAD 重算把存储椭圆实体的长半轴从 `8/cos20°` 更新到 `8/cos35°`，重新加载与新版本完全一致，独立求解器子进程重放得到同一完整 Sketch/实体，报告平面框架与解析 35° 法向一致。这个测试证明的是独立平面 Datum 修改后 source 身份稳定、几何与求解结果跟随，不是复杂样件或生成链的验收。

首次运行 `sh scripts/test-backend.sh backend/tests/test_sketch_ellipse_section_api.py -q -x` 在 `update_datum` 返回 500 `invalid_geometry_protocol`，按真实失败保留并诊断：直接调用 `cad.build_geometry` 显示几何成功，但服务层 `_refresh_projection_sketches` 以 `ValueError: CAD changed ordinary authored geometry or projected entity identity` 拒绝保存，因为排除表只列出 line/circle/arc 的可变几何，遗漏了 projected ellipse 的长短半轴、旋转和中心字段；Datum 改变本应允许这些派生值跟随。修复 `backend/app/service.py` 排除表加入 ellipse 的四个几何字段，随后测试按真实稳定/变化语义调整：保存后的存储实体跟随 Datum，source 身份和求解器重放后的实体/约束稳定。没有放宽身份、版本或引用校验，也没有改变 constructor profile。

随后补两项边界：独立平面 Datum 改为纯平移（z=8→12）时 source 身份和保存的椭圆实体不变，重载后平面框架/求解器重放与原值一致；直接编辑派生椭圆长半轴的篡改草稿经 `update_sketch` 返回 422 `projection_locked`，项目保持原版本。修正测试文件内联空行后最终 `sh scripts/test-backend.sh backend/tests/test_sketch_ellipse_section_api.py -q -x` → **6 passed in 55.20s**。定向结果：修复后首轮 `sh scripts/test-backend.sh backend/tests/test_sketch_ellipse_section_api.py -q -x` → **4 passed in 40.05s**；相邻协议/契约回归 `sh scripts/test-backend.sh backend/tests/test_sketch_section_runtime.py backend/tests/test_sketch_section_protocol.py backend/tests/test_sketch_projection_contract.py backend/tests/test_sketch_ellipse_section_runtime.py -q` → **115 passed in 20.50s**。`frontend/e2e/sketch-ellipse-section.pw.ts` 只修正上轮补充断言留下的行首空格，未改变测试行为，本轮未复跑 browser。未运行全后端/前端/浏览器矩阵、复杂样件或 provider 验收；没有提交、推送或部署。

## 2026-11-26typed Ellipse 私有求解回包与跨项目来源回归

沿 typed Ellipse 公共链补齐此前由 Circle 覆盖、Ellipse 未覆盖的协议边界，仍不触碰冻结 20°/near-circle 复杂融合样件 artifact 链。[公共 API 回归](../backend/tests/test_sketch_ellipse_section_api.py)新增 8 项私有 worker 回包伪造参数：在真实 `preview_sketch` 请求上拦截子进程 stdout，保留并验证本机真实求解响应后分别篡改 `source_version`、报告计数/DOF、导出椭圆中心或长半轴、section 父面 key、curve type 与草图创建身份。全部返回 422，校验项目 JSON、版本历史和工件文件快照不变；typed 曲线被改为 circle 时在 Sketch 协议解析层被拒，仍是拒绝伪造而非接受切换。该回归证明 HMAC 后仍有强语义校验，不把签名本身当作拓扑来源证明。

另新增 1 项跨项目 JSON 回归：保存 20° typed Ellipse 截面、导出/导入新项目后，`section_source` 仅新增 `topology_origin`（原项目 ID/保存版本），新项目真实重算有效单实体；新鲜 `preview_sketch` 在同一来源身份下返回相同实体和完全约束报告。篡改导入来源的 `source_feature_created_at` 经 `update_sketch` 返回 422 且项目快照不变；把同版图纸快照的平面框架改 0.1 mm 交给 `resolve_drawing_projections` 被拒绝。失败保留：首轮曾误把曲线类型篡改预期为 `invalid_parameters`，实测服务在协议解析层统一返回 `sketch_preview_failed`，按真实码修正；跨项目 source 比较曾漏掉 `topology_origin: null` 原字段，按实际序列化比较修正。

实际命令：`sh scripts/test-backend.sh backend/tests/test_sketch_ellipse_section_api.py -q -x -k worker_forgery`：首次 1 failed/6 passed（错误预期），修正后 **8 passed in 95.88s**；`... -k json_import`：首次 1 failed（source 比较口径），修正后 **1 passed in 17.70s**；完整 `sh scripts/test-backend.sh backend/tests/test_sketch_ellipse_section_api.py -q -x` → **15 passed in 173.63s**；相邻 `sh scripts/test-backend.sh backend/tests/test_sketch_ellipse_section_api.py backend/tests/test_sketch_ellipse_section_runtime.py backend/tests/test_sketch_section_runtime.py backend/tests/test_sketch_section_protocol.py backend/tests/test_sketch_projection_contract.py backend/tests/test_sketch_line_section_protocol.py backend/tests/test_sketch_curve_projection_contract.py -q -x` → **168 passed in 183.91s**。`git diff --check` 无输出，测试文件无 BOM。未运行全后端/前端/浏览器矩阵、复杂样件或 provider 验收；P9.5 仍 `[ ]`，没有提交、推送或部署。

## 2026-11-25：typed Ellipse 公共 API、保存重载与真实材料边界

新增 [公共 typed Ellipse 回归](../backend/tests/test_sketch_ellipse_section_api.py)，复用真实 CAD 的 `TestClient(create_app(tmp_path, build=cad.build_geometry))`：同版圆拉伸根体和 20° 独立斜 Datum 上向 `/tools` 提交带 `curve_type:"ellipse"` 的 `preview_sketch`，核对未提交项目不被预览修改、原生完整 ELLIPSE 的长短半轴与 UV 旋转、Ellipse role 的 component key 不等于父 Face key 或 Circle role key、HMAC 保护的求解回包和 source identity；`update_sketch` 保存后核对版本、求解报告/平面框架和 store JSON，再用新 `TestClient`/Store 重新加载核对相同 sketch/source，以独立子进程重放求解器，确认解析几何与身份稳定，且未给 resolved projection ID 时求解器仍按 `invalid_geometry` 拒绝使用缓存。另有陈旧版本、错误 curve type、缺失 curve_type 的拒绝测试，均确认项目未变。第三个测试从保存重载后的 source 重新解析真实 Section，构造原生 ELLIPSE 单向薄实体，独立核其解析体积 `πab`、OCCT 有效性及 STEP 导入双向材料；同版根体 HTTP STEP 也做独立材料比较。真实材料/STEP 只覆盖这个单圆完整椭圆截面的薄片和根体，不是冻结复杂样件。

定向命令 `sh scripts/test-backend.sh backend/tests/test_sketch_ellipse_section_api.py -q -x` → **3 passed in 23.07s**；与 typed Ellipse runtime 及四个协议/契约套件合并 `sh scripts/test-backend.sh backend/tests/test_sketch_ellipse_section_api.py backend/tests/test_sketch_ellipse_section_runtime.py backend/tests/test_sketch_section_protocol.py backend/tests/test_sketch_projection_contract.py backend/tests/test_sketch_line_section_protocol.py backend/tests/test_sketch_curve_projection_contract.py -q -x` → **110 passed in 24.36s**，最终清理后同命令复跑 **110 passed in 24.68s**，`git diff --check` 无输出。期间先发现测试助手使用错误 fixture API、过早从版本升级前几何中取 face、`create_sketch` 与已有 sketch 冲突、`update_sketch` 多传 `sketch_id`、`modified_at` 正常随保存变化、陈旧版本实际返回 409 等真实失败，均按实际契约修正，不掩盖原失败。`test_sketch_ellipse_section_api.py` 已被 `ci_changed_tests.py` 的 Section glob 自动纳入后端影响集合；`service.py`/`sketch_projection.py` 变动会选取既有 `sketch-model-section` 浏览器场景，但没有专门的 typed Ellipse browser 场景。未运行浏览器/前端、复杂样件或全量验证；没有恢复 provider 配置，没有提交、推送或部署。

## 2026-11-25：typed Ellipse 专用浏览器场景与有限消费者回归

新增 [Playwright typed Ellipse 回归](../frontend/e2e/sketch-ellipse-section.pw.ts)：登录并新建空白项目，用真实 CAD 生成半径 8 mm、高 16 mm 的圆拉伸根体，通过 UI 创建 z=8、绕 X 轴 +20° 的独立 plane Datum，按当前 B-rep 面/边/顶点选取模式点选唯一 CYLINDER 面，打开草图编辑器并以新草图绑定该 Datum，点击“椭圆交线”。断言请求体含 `curve_type:"ellipse"`、`part_id/reference_id/design_version` 同版且没有旧的 `projection` 字段；响应是 1 个 construction ellipse、完全约束 0 DOF，中心/长短半轴/UV 旋转和局部平面框架与独立的 +20° 解析参考一致；`section_source` 保存 source face key、reference、fingerprint、版本，Ellipse role 的 `component_source_key` 与父 Face key 不同，端点 key 为空。采用后编辑器锁定该实体的尺寸输入、编辑工具和拖动柄，构造几何勾选可切换。此后在同一草图加入一个普通非构造圆，保存并提交一个真实拉伸特征消费者：项目几何有效、单一实体、特征依赖根体；另取精确 STEP 下载、检查 `ISO-10303-21` 文件头并写测试输出目录。项目重新加载后目标草图 source 不变，重新打开编辑器得到新鲜预览：section ellipse 实体逐字段不变且保持锁定，普通轮廓圆保持 3 DOF（报告为欠约束，不能误报完全约束）。完整项目 JSON 导出再导入新建项目后核对 `section_source` 的 `topology_origin` 与几何有效/单实体。测试输出目录保留首次预览 JSON、锁定截图、STEP、重放预览、当前项目 JSON 与项目快照。

有限消费者范围：这里只证明一个普通闭合圆可与锁定的 construction ellipse 共存于同一草图并由当前 CAD 拉伸；直接以 construction ellipse 作拉伸轮廓会真实失败（`invalid_profile: operation requires exactly one closed nonconstruction wire`）。不是以椭圆轮廓生成实体，也不是冻结 20°/near-circle 复杂融合样件或完整公共链验收；下载的精确 STEP 检查了文件头，未在此场景独立回读材料（原生薄片与根体的双向材料/STEP 回读由前述公共 API 测试覆盖）。`scripts/ci_changed_tests.py` 的 `BROWSER_APP_TESTS["sketch_section.py"]` 增加 `sketch-ellipse-section`，新 e2e 文件无前端导入消费者，不显式映射时只改它不会选中浏览器测试；`python3 scripts/ci_changed_tests.py --files frontend/e2e/sketch-ellipse-section.pw.ts backend/app/sketch_section.py` → browser true，包含新场景和既有 Section browser 场景。API 测试只清理未使用的 `assert_material` import 与 `solver_material()` 辅助函数，行为未变。

定向结果：`npm --prefix frontend run test:e2e -- e2e/sketch-ellipse-section.pw.ts` → 首次 **1 passed in 32.7s**，补 STEP 文件头断言后复跑 **1 passed in 34.8s**；`npm --prefix frontend run typecheck` 通过；`npm --prefix frontend run test -- --run src/sketchEllipseSection.test.ts src/sketchSectionLoop.test.ts` → **2 files passed, 97 tests passed**；`python3 -m unittest scripts.test_ci_changed_tests -q` → **Ran 49 tests ... OK**；`sh scripts/test-backend.sh backend/tests/test_sketch_ellipse_section_api.py -q -x` → **3 passed in 23.62s**。浏览器首次暂存后出现版本未增加且提示 `invalid_profile`，原因是仅用构造椭圆作轮廓；尝试切换构造勾选未解决，改为保存前加入普通圆。先尝试 `save()` 后再画圆，因对话框已关闭找不到“画圆”工具栏；保存后“添加特征”又被未关闭的草图对话框遮挡，均按真实交互顺序修正。重放阶段只选第二个草图没有预览响应，额外点“求解草稿”又遇到 `sketch_preview_busy`，最终先等首个自动求解完成再切换；重放报告起初误写完全约束，实际普通圆为 3 DOF，按实测修正为欠约束并继续核对椭圆实体不变。一次 Python 写入带来的 BOM 字符已删除。`git diff --check` 无输出。未运行全后端/前端/浏览器矩阵、复杂样件或 provider 验收；没有提交、推送或部署。

## 2026-11-26 项目开发维护技能

将 LINUX DO 原帖的规则、当前事实与决策笔记写法适配为 [project-maintenance](../.agents/skills/project-maintenance/SKILL.md)，通过 [开发接续规则](../AGENTS.md) 和 [项目文档入口](README.md) 提供给编码智能体。[来源与项目适配](../.agents/skills/project-maintenance/references/source-notes.md) 记录按需建立笔记、保留旧证据及复用项目定向验证的取舍。当前 Codex 会话的可用技能目录已列出该项目技能。产品 CAD 智能体在 `backend/app/agent.py` 从根 `skills/` 读取三份固定技能。

- `.venv/bin/python /Users/mac/.codex/skills/.system/skill-creator/scripts/quick_validate.py .agents/skills/project-maintenance` 通过。上轮链接校验发现技能入口的相对路径错误，修正后复验通过。本次检查技能与文档入口、验证锚点以及修改处的空白字符。
- `make test-plan` 和 `make test` 的 `FILES` 均为 `AGENTS.md docs/README.md .agents/skills/project-maintenance/SKILL.md .agents/skills/project-maintenance/references/source-notes.md docs/development-plan.md docs/validation.md`。上轮 `make test-plan` 因本机 Xcode 许可返回 69，直接运行同一 Python 选择器成功。本次两条 `make` 命令均退出 0，计划的各项代码检查均为 `false`，执行命令输出 `No affected checks selected.`。
- 导入 `app.agent.DESIGN_SKILL` 的只读探针记录了实际读取路径。结果为根 `skills/` 下 `mechanical-product-design`、`mechanical-dfm-review`、`mechanical-engineering-review` 的三份 `SKILL.md`，聚合文本与三份原文拼接完全相同。
- 独立只读演练以 P9.5 STEP 导入的冻结样件回归为例。演练把已验证行为限定在导入子集，保留 P9.5 待验与旧失败证据链接，并指向生产 `build_geometry`/API、原样 STEP 读回、体积、材料点、逐边支持及消费者的后续验收。演练沿用已有真实回执，未重跑 CAD，也未写入演练笔记。

## 2026-11-26 现行文档整改与 P8.5 取消

按用户决定取消 P8.5，并移除首版和 P14 发布对该项的依赖。现行任务清单为 102 项，其中 59 项通过、43 项待验。P8.1 独立卷仍为部署发布门槛。历史数值、四工艺代表件、接管前置修复、混合 run-01 失败和 run-02 未启动的记录保留在 [P8.5 归档](archive/validation-p85-final-20261126.md)。本轮没有启动混合验收或变更原冻结包。

[Section 契约](sketch-section-contract.md) 维护完整原生椭圆交线的请求和边界，主契约、架构和前端说明已同步。原拒绝 `curve_type:"ellipse"` 的结论保留为当时审计。P9.5 复杂样件生产链仍待验。已收尾的 P9.6 与 P9.5 旧接续可从 [归档索引](archive/README.md) 追溯。[文档入口](README.md#工件取回与复现) 说明仍需使用的本机工件如何取回和复现。

- 对本轮 22 份 Markdown 文件定向执行 `make test-plan FILES=…` 和 `make test FILES=…`，均退出 0，未选中代码测试。另核对相对链接、锚点、任务状态和 `git diff --check`。
- [STEP reader 决策笔记](../.agents/notes/implemented/cad/2026-11-25-scope-step-reader-settings.md) 由 `cad._read_step_assembly` 的注释链接。执行 `sh scripts/test-backend.sh backend/tests/test_precise_planar_ellipse_guards.py::test_stepcaf_import_scopes_strict_options_and_recovers_cylindrical_ellipse backend/tests/test_precise_planar_ellipse_guards.py::test_cylindrical_ellipse_repair_preserves_material_sources_and_input -q`，2 项通过（3.23 秒）。代码修改仅涉及注释，本轮未重新验收复杂样件或接入部署环境。
