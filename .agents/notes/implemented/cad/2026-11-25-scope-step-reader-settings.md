# 串行应用 STEP reader 参数并恢复椭圆 pcurve

**Status** `implemented`。决定与验证日期为 2026-11-25（Asia/Shanghai）。适用于项目 STEP 导入及经验证的平面、圆柱上原生 ELLIPSE 边的 pcurve 恢复。

## Problem

冻结近圆 STEP 的默认读回丢失了椭圆边和面的精确对应。以第一次取样为例，默认读回的最大支撑偏差约 `5.30e-8 mm`。恢复 pcurve 后偏差仍超限，GK 体积差增至约 `−2.24e-7` 至 `−2.33e-7 mm³`。近圆样本门要求支撑误差在 `1e-9 mm` 内、体积差在 `1e-8 mm³` 内，并保持材料分类。[隔离导入矩阵](../../../../docs/validation.md#实际stepcaf导入路径上的隔离恢复)

## Decision

在 `_STEP_IMPORT_LOCK` 内保存 OCCT `Interface_Static` 的进程级参数，以会话精度 `1e-12 mm`（`read.precision.mode=1`）和 3D 曲线优先（`read.surfacecurve.mode=3`）完成读取及转换。装配名称与长度单位使用同一作用域。无论导入成功或抛异常，都在 `finally` 恢复原值；参数设置或恢复失败会使该次导入失败。锁须覆盖完整的读取与转换，因为这些参数存放在进程级注册表中。[STEP 读取实现](../../../../backend/app/cad.py) · [STEP 输入契约](../../../../docs/contract.md#step-输入p24)

实体校验按可信的 3D 椭圆边恢复平面 pcurve；圆柱面只在该边的径向投影满足圆柱半径及参数约束时生成带误差界的 2D B 样条。修改前先执行原生 Copy，要求 Face/Edge/Vertex 各有唯一、实际的 Modified 后代。支持面、3D 曲线、位置、拓扑邻接、trim 和容差都要保持，更新后再核支撑和有效性。已有正确支持时复用原实体。[拓扑恢复实现](../../../../backend/app/topology.py)

## Alternatives considered

- 导出侧控制能保留读入路径。实测 CadQuery 的 `precision_mode` 三档以及降低原生边容差均未改善回读；关闭写入 pcurve 使支持偏差扩大到约 `8e-4 mm`。
- 只让 reader 优先使用 3D 曲线，可降低曲面上的读回残差，但近圆的平面 pcurve 仍被读成 Circle，冻结样例在该面上仍约 `4e-8 mm`。单独做 pcurve 恢复则在默认 reader 后仍超限。
- 导出前把平面 pcurve 换成有理 B 样条，直接转换后原 trim 的映射偏差约 `0.128 mm`。按原边参数插值可改善导出前支持，STEP 读回仍超限。[导出控制、转换与 reader 对照](../../../../docs/validation.md#2026-11-25typed-ellipse-step传输审计与隔离读回恢复)

## Consequences

组合方案让两件冻结 near-circle 输入在严格导入与恢复后通过该批采样门。两件样例的 GK 体积差约 `−4.77e-9/+4.75e-9 mm³`，最大样本支撑误差约 `5.01e-13 mm`，材料点分类正确。导入须串行执行，有 pcurve 需要修复时增加一次形体复制与校验。升级 CadQuery/OCP/OCCT 或改变 STEP 精度策略时，复核同一冻结输入、单位/装配与异常后的参数恢复。[生产回归与原命令](../../../../docs/validation.md#2026-11-25p95-step导入严格reader与圆柱椭圆pcurve恢复进入生产)

20° 和 near-circle 复杂融合样件仍需由当前 `build_geometry`/API 生成，再核原样下载 STEP、体积、材料点、逐边支持和消费者。此决定的验收范围为导入和恢复。[P9.5 接续](../../../../docs/development-plan.md#当前接续点)
