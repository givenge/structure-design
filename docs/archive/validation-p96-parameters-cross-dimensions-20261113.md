# P9.6命名参数与直接跨尺寸引用原验收

原日期：2026-11-13。由当前validation.md搬移；原失败、命令、下一步与证据保留，状态只代表各次验证当时。现行接续见[开发计划](../development-plan.md)。

## 2026-11-13：P9.6命名参数与共享尺寸驱动子阶段

用户恢复开发目标，保持active。从P9.3已收尾基线继续命名参数/表达式。此轮验收的是共享命名参数驱动多个草图/特征；P9.6主项仍`[ ]`，直接跨尺寸引用与历史插入/重排/抑制/回滚位置仍缺。未更新正式服务、访问真实项目库/模型凭据或运行solver。

实现入口是`backend/app/{expressions,domain,service,agent}.py`和`frontend/src/{App,schema,namedParameters,draftHistory}.ts/tsx`。Project保存公式、声明单位、派生value与唯一尺寸绑定；解析器只解释有预算的四则语法树，不执行代码。服务在一次原子批次末求值并重验字段/真实CAD，标记直接消费者和既有DAG下游；间接触及锁定特征或其草图也拒绝。快照中公式与数值不一致拒绝加载，不能搭配旧几何。用户可移除绑定保留最后数值，再显式编辑。候选搜索排除绑定特征尺寸，避免随机值与公式冲突。

本轮实际验证：

| 范围 | 实际结果 |
| --- | --- |
| 初表达式求值器 | 59 passed/0.07s；补相邻数字拒绝后61 passed/0.09s；最后名称换行边界62 passed/0.09s |
| 新真实API/CAD共享驱动 | 3 passed/8.26s |
| 共享契约边界14模块（含上述表达式61/API3） | 322 passed/383.24s；不包含全部后端 |
| 快照一致性/候选调用者及原候选定向回归 | 9 passed/3.99s，36 deselected |
| 新前端与草稿测试 | 首fixture失败修复后39 passed/0.517s；其中新增命名参数3项与新草稿1项 |
| schema/draft/named模块相关前端 | 39 files/1015 passed/2.73s；不是全前端命令 |
| 名称换行修复的前端定向检查 | 3 passed/0.303s |
| 增量选择器 | 38 unittest passed/2.778s |
| 最终浏览器与实际STEP | browser-05 1 passed/20.3s；内容滚动修复后browser-06 1 passed/38.8s |
| 最终生产构建 | `npm run build`通过，Vite 1.66s；既有Zod注释/Three chunk提示保留 |

后端始终通过隔离默认项目库的脚本运行，精确命令：

```sh
sh scripts/test-backend.sh backend/tests/test_expressions.py -q
sh scripts/test-backend.sh backend/tests/test_named_parameters_api.py -q
sh scripts/test-backend.sh backend/tests/test_api.py backend/tests/test_attachments.py backend/tests/test_domain_service.py backend/tests/test_expressions.py backend/tests/test_named_parameters_api.py backend/tests/test_project_document.py backend/tests/test_requirements.py backend/tests/test_sketch_curve_projection_contract.py backend/tests/test_sketch_line_section_protocol.py backend/tests/test_sketch_projection_contract.py backend/tests/test_sketch_section_protocol.py backend/tests/test_tasks.py backend/tests/test_topology_contract.py backend/tests/test_topology_references.py -q --tb=short
sh scripts/test-backend.sh backend/tests/test_named_parameters_api.py::test_parameter_snapshot_consistency_and_identity_fields_are_not_drivable backend/tests/test_named_parameters_api.py::test_expression_input_failures_and_permission_version_guards_keep_saved_state backend/tests/test_domain_service.py -k 'parameter_snapshot or expression_input or optim or candidate or search' -q --tb=short
sh scripts/test-backend.sh backend/tests/test_expressions.py -q --tb=short
python3 -m unittest scripts.test_ci_changed_tests -q
```

在frontend目录运行：

```sh
npx vitest run src/namedParameters.test.ts src/store.draft.test.ts
npx vitest related --run --passWithNoTests src/schema.ts src/draftHistory.ts src/namedParameters.ts
npx vitest run src/namedParameters.test.ts
npm run build
npm run test:e2e -- e2e/named-parameters.pw.ts --output=../.artifacts/p96-named-parameters-20261113/browser-06 --reporter=line
```

真实样件由一个`span`和依赖参数`half=span/2`（输出cm）驱动两个独立圆柱的radius/diameter及两extrude.length。20→24mm、JSON导出/导入→28mm、重载和恢复20mm均经API真实CAD及独立STEP回读；旧修订JSON/文件SHA保持。新增/改写绑定、未知参数、循环、单位错、除零、缺目标、重复目标及非法实际CAD拒绝；viewer、版本CAS/幂等重放、人工接管和间接AI锁均保持原保护。派生value输入999被重算，不作为驱动；损坏快照数值101与公式100明确拒绝。

最终browser-06从UI创建命名参数/4绑定，已暂存命令撤销/重做和刷新恢复，保存20→24mm；绑定特征数值及整个草图尺寸关系禁用，未暂存修改Esc确认放弃，unknown_parameter保存失败保留v4与草稿且可放弃。两个实际下载STEP独立`cq.importers.importStep`检查有效2solid、理论体积及双向Boolean材料；20mm体积706.8583470577138mm³、24mm体积1221.4512237010697mm³，双向材料均[0,0]。该检查不导入app.main，也不依赖显示网格或数据库声明体积。

证据目录[本轮artifacts](../../.artifacts/p96-named-parameters-20261113)；最终两STEP、独立材料JSON与命名参数草稿/保存截图在[browser-06](../../.artifacts/p96-named-parameters-20261113/browser-06/named-parameters.pw.ts-sha-ef8be-history-and-drive-real-STEP)。1280×720截图检查后，将新弹窗改为内容区滚动，标题、取消/暂存按钮保持可见，未新增填充文案。最终源码摘要与结果收据收录于该目录，摘要是验收后记录，不冒充各历史测试运行前的freeze。

历史失败完整保留：初表达式postfix单位优先级和预算测试数据修正；前端首fixture缺必填字段、首typecheck未接弹窗入口修正；browser-01重复名称strict定位失败、browser-02误用了仅shell的root-feature定位超时、browser-03实例/特征同名仍重复、browser-04误用草图取消按钮失败，均为测试定位问题，trace/error-context及当时下载保留在各目录，未覆盖成新日期或通过。browser-05首次全链通过，视觉内容滚动修复后仅重跑该浏览器和build。名称边界与候选调用者修复后只跑相应定向测试，不重复322旧集合或完整P9.3矩阵。

`make test-plan FILES='backend/app/expressions.py backend/app/domain.py backend/app/service.py backend/app/agent.py frontend/src/namedParameters.ts frontend/src/App.tsx frontend/src/schema.ts frontend/src/draftHistory.ts'`实际exit69，系统Xcode许可仍未同意。使用同一Makefile入口脚本`python3 scripts/ci_changed_tests.py --files ...`取得选择：14后端边界模块、相关前端、critical-flow/named浏览器，无full/solver；本次浏览器只选named对应场景。新表达式映射与shared module新API消费者已纳入增量选择器，不自动回退全量。

所有本次CAD/build/browser进程已退出，未运行真实模型/solver、数据库迁移或正式部署。未新增依赖；P8.1独立卷/P8.5综合发布未完成，production_validated=false。目标保持active，下一条动作是冻结直接跨草图/特征尺寸引用与命名依赖的联合循环诊断并继续P9.6，不把已验收子阶段作为完整项目完成。


## 2026-11-13：P9.6直接跨尺寸引用子阶段

上一共享命名参数子阶段已验收；本轮继续直接读取其它特征数值和驱动草图尺寸。用户完整开发目标保持active，P9.6整项仍`[ ]`，历史插入/重排/抑制/恢复和回滚位置尚未实现；未部署、访问真实项目库/凭据或运行solver。

### 实现与真实样件

- 显式`${feature:ID.field}`、`${sketch:ID.constraint}`标记按稳定ID读取当前输入值；仅受控数值字段/驱动约束，单位mm/deg/scalar，不读REF实测/B-rep结果。词法器先转换受控引用标记再解释有预算AST，仍拒绝调用/属性/索引；`_dimension_`内部前缀保留，命名参数与绑定最多300个求值节点。
- 命名参数和绑定共用依赖求值与联合循环诊断，绑定公式优先于保存的旧数值，顺序无关。普通特征和单项/批次草图源修改都在原子CAS中重算；消费者及现有几何DAG下游标记，跨零件数值引用不改几何`depends_on`/归属。删除仍被读取的来源、失败求值和间接AI锁均保留当前快照/工件。
- API真实双柱链为`left.length → span(×5，声明cm) → radius-profile.size(÷4) → diameter-profile.size(×2) → right.length(÷2)`，绑定以逆依赖顺序输入。源4→4.8mm后实际STEP为20→24mm模型；JSON导入再改源5.6mm得到28mm模型，历史恢复20mm。各STEP独立CadQuery回读有效2solid、理论体积和双向Boolean材料≤1e-7mm³；旧raw快照与文件SHA保持。另一真实样件从未绑定的草图半径5→6mm驱动两特征，并通过单项API重建24mm模型；AI修改到7mm影响锁定right.length时明确拒绝且原文件保持。
- 外壳候选调用者排除已绑定尺寸与公式读取的特征源尺寸，以保留当前关系；候选表达式变量范围属于P10.1，未实现。
- 前端参数和绑定表达式均可在光标/选区插入当前尺寸引用，512字符边界有定向测试；更改/删除绑定及参数清除旧结果。暂存、撤销/重做、刷新恢复、版本保存与失败保留草稿复用既有链。

### 实际验证

| 范围 | 结果 |
| --- | --- |
| 表达式（含显式标记、安全语法、联合cycle、300节点链） | 73 passed/0.08s |
| 新跨引用真实API/CAD两项 | 2 passed/5.82s，4 deselected |
| 单项草图源/候选源补验 | 2 passed/7.07s，6 deselected |
| 最终受影响14个后端共享边界模块 | **339 passed/390.31s**，1既有Starlette/httpx弃用提示；[完整日志](../../.artifacts/p96-cross-dimensions-20261113/backend-boundary-02.log) |
| 前端关联验证 | 39 files/1016 passed/3.46s |
| 生产构建 | `npm run build`通过，Vite1.69s；既有Zod注释/Three chunk提示保留 |
| browser-02 | 1 passed/26.8s，引用插入/选区替换/刷新恢复/源修改/循环失败与28mm STEP全链通过 |
| browser-03（仅截图禁用有限CSS过渡） | **1 passed/37.3s**；[日志](../../.artifacts/p96-cross-dimensions-20261113/browser-03.log)，稳定1280×720草稿/保存截图已人工视觉检查，标题/操作区常驻，内容可滚动 |

后端均使用隔离默认项目库的脚本：

```sh
sh scripts/test-backend.sh backend/tests/test_expressions.py -q
sh scripts/test-backend.sh backend/tests/test_named_parameters_api.py -k cross_dimension -q --tb=short
sh scripts/test-backend.sh backend/tests/test_named_parameters_api.py -k 'single_sketch or candidate_search' -q --tb=short
sh scripts/test-backend.sh backend/tests/test_api.py backend/tests/test_attachments.py backend/tests/test_domain_service.py backend/tests/test_expressions.py backend/tests/test_named_parameters_api.py backend/tests/test_project_document.py backend/tests/test_requirements.py backend/tests/test_sketch_curve_projection_contract.py backend/tests/test_sketch_line_section_protocol.py backend/tests/test_sketch_projection_contract.py backend/tests/test_sketch_section_protocol.py backend/tests/test_tasks.py backend/tests/test_topology_contract.py backend/tests/test_topology_references.py -q --tb=short > .artifacts/p96-cross-dimensions-20261113/backend-boundary-02.log 2>&1
```

在frontend目录：

```sh
npx vitest related --run --passWithNoTests src/schema.ts src/namedParameters.ts src/App.tsx
npm run build
npm run test:e2e -- e2e/named-parameters.pw.ts --output=../.artifacts/p96-cross-dimensions-20261113/browser-01 --reporter=line
npm run test:e2e -- e2e/named-parameters.pw.ts --output=../.artifacts/p96-cross-dimensions-20261113/browser-02 --reporter=line
npm run test:e2e -- e2e/named-parameters.pw.ts --output=../.artifacts/p96-cross-dimensions-20261113/browser-03 --reporter=line > ../.artifacts/p96-cross-dimensions-20261113/browser-03.log 2>&1
```

系统make的Xcode许可exit69仍是原环境阻塞，本轮未重复执行。实际选择命令：

```sh
python3 scripts/ci_changed_tests.py --files backend/app/expressions.py backend/app/domain.py backend/app/service.py backend/app/agent.py backend/tests/test_expressions.py backend/tests/test_named_parameters_api.py frontend/src/namedParameters.ts frontend/src/namedParameters.test.ts frontend/src/App.tsx frontend/src/schema.ts frontend/e2e/named-parameters.pw.ts
```

该计划选出14后端模块、相关前端、critical-flow/named浏览器；本轮仅选named浏览器场景，无full/solver。共享求值/单项分支行为变更后运行该边界集合，未例行跑全后端/全前端/P9.3旧矩阵。增量映射无新增未知模块，沿用上一阶段已通过38项选择器证据。

### 浏览器与源码证据

[最终browser-03目录](../../.artifacts/p96-cross-dimensions-20261113/browser-03/named-parameters.pw.ts-sha-ef8be-history-and-drive-real-STEP)含20/24/28mm实际下载STEP、三份独立材料JSON、cross-reference-draft/saved.png。20mm体积706.8583470577138mm³，24mm为1221.4512237010697mm³，28mm为1939.6193043263588mm³；三者双向材料差均[0,0]。API另外覆盖JSON再编辑/历史恢复/旧SHA保持，不能用浏览器显示网格替代真实CAD结论。

[验收工件目录](../../.artifacts/p96-cross-dimensions-20261113)保存`pre-boundary-source-sha256.json`（最终后端边界前）、`pre-browser-source-sha256.json`（browser-03前）、结果收据与post-validation源码SHA；两次pre快照仅e2e截图选项不同，功能源码未改。旧共享参数阶段post-validation收据另在其原目录，不冒称这些新改动已在旧阶段验收。

### 失败历史与下一步

首受影响边界流水13失败/179通过后于252.05s手动停止：Agent提示处是f-string，未转义`${...}`造成NameError；双大括号修复后最终339项全过。独立审阅的临时真实CAD探针1 failed/4.04s，证明单项update_sketch提前分支遗漏引用重算；已补接相同解析/间接锁并新增仓库用例通过，未把探针失败覆盖成通过。browser-01失败源于macOS输入Home未移到开头，选区替换收到尾部追加；修正测试为逐次方向键后browser-02通过。02保存截图碰到CSS过渡中间帧，03仅截图禁用有限过渡后复验通过。01 trace/error-context留在原目录。

下一步实施抑制/恢复，保留Feature身份、参数/锁/来源与Definition/Instance；活跃DAG、投影/基准和直接尺寸表达式消费被抑制源须拒绝。先用四LINE根体+孔切除的真实材料差、恢复、失败保持、JSON/历史/草稿验收。当前CAD `_ordered_features`的ready组排序与无Boolean时fillet/chamfer前置是历史重排的实际障碍，届时须验证真实执行顺序，不能只重排Project数组。P9.6整项仍未完成，目标active。
