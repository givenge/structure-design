# 四 LINE Section 正式内部来源桥

2026-11-07，Asia/Shanghai。内部来源桥子阶段完成；公开四 LINE 关系/API/求解授权/前端仍未实施。接续见[开发计划](../development-plan.md#当前接续点)，角色与范围见[Section 契约](../sketch-section-contract.md)。原[研究 packet](../../.artifacts/p95-section-line-research-20261107/packet.md)及原失败保持原日期，不能替代正式验收。

## 实施与正式矩阵

生产只扩展 `backend/app/sketch_section.py`，新增独立 `backend/tests/test_sketch_line_section_sources.py`。`resolve_line_section_loop` 使用显式 operation ID、四个当前固定原生侧 Face、root/profile/target 创建身份与独立 plane Datum。新 Edge 由唯一侧 Face Generated 和同 ancestor 证明；新 Vertex 由唯一实际轴向 Edge Generated，完整 Face/Edge/Vertex 双 history 包含 untracked 父成员；Modified 或其它贡献拒绝。四新边/四新顶点必须实际共享、连通闭合，wire 保留原成员。新角色仅由操作与作者上下文命名，UV 不参与身份。

实际命令：

```sh
.venv/bin/python .artifacts/p95-line-section-bridge-20261107/run_guard.py final \
  backend/tests/test_sketch_line_section_sources.py \
  backend/tests/test_sketch_section_sources.py \
  backend/tests/test_sketch_section_runtime.py
```

runner 实际调用 `sh scripts/test-backend.sh`，完整 argv 在[final result](../../.artifacts/p95-line-section-bridge-20261107/final/result.json)。**144 不同节点全部通过**，63 新桥 + 35 单圆 source + 46 单圆 runtime/CLI，JUnit **78.072s**，wall **78.72123289108276s**。81 是受影响回归，不累加到先前单圆 440；epoch4 的 63 也不重复计数。171 源/配置开闭相同，含全部 26 app、backend tests、隔离脚本、pins 和 pytest.ini；AST 本地 helper 闭包 9 文件在[final closure](../../.artifacts/p95-line-section-bridge-20261107/final/local-helper-closure.json)。验收源码留在 final/source，current 再核相同。

13 个正样件覆盖 base、plane 移动、尺寸变化、antiparallel、作者重排、反向 extrude、XZ/YZ 根轴、root origin 偏移、目标框架旋转/原点偏移、target-YZ、斜四边和凹四边。52 新 Edge、52 实际共享 Vertex、338 个父双 history 扫描。26 次 memory/实际 STEP 薄片与独立 Box 或独立多边形 Prism 比较，双向差全 0；最大体积绝对误差 `3.856825969705824e-11 mm³`，内部精度最大 `1.8115356374411762e-14 mm`。独立 frame 重建返回 UV 至实际 Vertex ≤1e-9 mm；没有用原生 wire 材料成功替代返回坐标或来源正确性。

正例保留同一次真实 Section builder，独立核 raw Generated/Modified/HasAncestor，逐个比较返回的父 Face/轴向 Edge 与实际子 Edge/Vertex；独立读取 13 工件合计 104 个 Generated 成员、0 Modified。[完整摘要与材料路径](../../.artifacts/p95-line-section-bridge-20261107/summary.json)、[实现交接](../../.artifacts/p95-line-section-bridge-20261107/handoff.md)和[独立审查](../../.artifacts/p95-line-section-bridge-20261107/independent-review.md)保留。

拒绝覆盖少/重复/外来 Face、创建身份更换、错误/非独立 root、不独立/失效/缺失 Datum、bad quaternion、cap/common/outside/rim/tilt、missing/ambiguous/重复 side/axis、额外实际成员、同坐标但独立 Vertex、缺 Generated/多贡献/Modified/false ancestor、wire 改写 actual members。真实 5e-7 mm solver-weld 的 CAD 与 Section 有效，但轴向作者 ambiguous，桥明确拒绝授端点来源。

## 保留的原失败与 checker 修正

- epoch1：61 项均在 fixture tuple translation 的严格 Datum schema 被拒绝，JUnit 2.397s；未进入桥。
- epoch2：61 项均因目标缺必填 entities 被拒绝，2.406s；未进入桥。
- epoch3：61 项均因 root 局部 Datum 与 feature target 的公共规则不符被拒绝，2.445s；改用公共合同合法的标准根轮廓，未绕 domain。
- epoch4：新 63 通过 21.597s，仍在独立 UV/raw history 补强前，不替代 final。
- 独立审查初轮 source 不闭合保留；read-02 29 源开闭/current、实读快照及 final171 current 一致，未发现剩余实质内部桥问题。审查没有新增 pytest 节点。
- checker epoch1 的 clone 没重接共享 UV，轮换父声明停在无关的对象共享门。保留原 script/result/correction；epoch2 先接受真实 baseline 和正确 clone，再证明整体 UV+1mm 失败于独立世界重建、轮换父 Face 并规范排序失败于 raw Generated 的 IsSame。此自检不是生产故障，也不计入 pytest 节点。

精确当前源码：Section `f7c720d4f2938dadf977c5da360c502e2f9fc6b2090edb9bd9d38758f49c3b89`；新测试 `961703415f59cd0900080d727149dc1a54f9517a5b1034564a3a7eec7c3c165f`。与单圆已验收 26 app 快照相比，仅 Section 变化；既有 Circle 除 `_context` 默认参数扩展外的函数 AST 相同，且此次 81 联验通过。旧单圆 417/440 与前端/browser 的原 SHA 时点不改写为此新源 epoch。

无真实模型、正式项目库、依赖安装、迁移、部署、提交或推送。CAD/pytest 全部终态。下一条动作是定义一条覆盖四实体的最小公开组关系、组来源与全部派生 ID guard，接通实际四 Face capture、完整 Sketch/+4/+1、solver/CAS/history/JSON/消费者，再验 drawing/frontend/AI/browser/下载 STEP。共享组 constraint ID 可作为共同操作；不强加额外重复身份字段。P9.3/P9.5 保持 `[ ]`。

## 临时回归工件补存

final 没有改 pytest 默认临时目录。确认本次 `pytest-1007` 的 mtime 与实际运行起止匹配后，将 35 单圆 API fixture 的 302 个 STEP/STL/JSON/TXT 精确复制至 final/retained-pytest-temp/pytest-1007；133 STEP、98 STL、70 JSON、1 TXT，2,877,234 字节。原副 SHA/size 相同，35 SQLite 未读/复制/写且 stat 前后相同。[retention](../../.artifacts/p95-line-section-bridge-20261107/final/retained-pytest-temp/retention.json)保原路径、mtime 和逐文件证据。没有重跑或将补存当新验收。

更新后[914 个工件的 SHA/size 清单](../../.artifacts/p95-line-section-bridge-20261107/artifact-files.json)保留原先 605 项索引的历史时点，源/pytest 结果不变。根最终审计见[本桥 root-final-check](../../.artifacts/p95-line-section-bridge-20261107/root-final-check.json)。
