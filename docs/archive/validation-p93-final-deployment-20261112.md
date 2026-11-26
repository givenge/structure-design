# 2026-11-12：P9.3最终验收与ARM部署原记录

保留原日期、暂停状态、命令及证据；当前开发见[计划](../development-plan.md)。

## 2026-11-12：P9.3最终验收与暂停收尾

P9.3按计划声明范围验收完成，A/B均闭合，主清单103项/58完成。用户本日要求完成本阶段后暂停目标、记录进度并推送GitHub；本次仅完成Git收尾，不启动下一阶段。P9.5 typed Ellipse、P8.1/P8.5及production_validated=false边界保持。

[11月10–11日原验证](validation-p93-20261110-11.md)、[11月12日逐轮原验证](validation-p93-20261112.md)和[最终验收前原接续](development-handoff-before-p93-final-20261112.md)保留原日期、所有失败、精确命令、源码时点与证据路径。正式native构建/Vertex、模板和普通来源、有限多段修面/Circle sweep、投影→REF/Datum→孔/配合/图纸/分析选择复用对应原日期证据，不重跑合格旧矩阵。

最终新增闭合证据：

- [world完整reader](../../.artifacts/p93-smooth-world-bake-reader-20261112-01/report.md)：**1 passed/10.13s，120/120门**，26正式绑定、8Q逐值差0、12Edge/6Face/24活动PCurve的literal trim/完整支撑/实际参数域/有向wire与材料均通过。最大支撑界2.6062021046192313e-11mm，scalar差4.2518877307884395e-11mm³，双向材料0；源码/input/runtime开闭及当前SHA一致。精确隔离Store命令、环境、JUnit与原失败在[actual-command](../../.artifacts/p93-smooth-world-bake-reader-20261112-01/reader-03/actual-command.json)。
- [degree11当前求值器SHA](../../.artifacts/p93-strict-download-20261112-01/degree11-evaluator-current-01/report.md)：**1 passed/15.76s**，21条来源SHA开闭一致，纯stored-basis覆盖6Face/24PCurve，0新reader/CAD/Boolean。原degree11收据及其旧epoch不改写。
- [公共24阶段覆盖](../../.artifacts/p93-strict-download-20261112-01/public-coverage.json)：四族各initial/未消费作者重建/两孔/resize/JSON/JSON再编辑全部exact-Q/support/domain通过。四smooth两孔、h10、h12最后必要支撑分别1 passed/21.65s、24.44s、21.01s，复用已有材料。三ruled最后两阶段（[精确命令](../../.artifacts/p93-strict-download-20261112-01/three-ruled-current-public-11/actual-command.json)）[实际API收据](../../.artifacts/p93-strict-download-20261112-01/three-ruled-current-public-11/receipt.json) **1 passed/5.37s**：原live12Q等旧rawQ，保7.999999750000001；同生产reader全Q exact，正式检查Copy42个VEF/40活动PCurve、完整basis/literal与20Edge/10Face/40PCurve支撑通过。首次必要双向材料2Boolean、scalar4.55e-13mm³/双向0；第二同几何阶段按原Q/native/saved BRep/STEP实体完整身份复用，不额外材料Boolean；两个普通生产reader，0额外strict reader。
- 三ruled旧BRep重新导入会改变1ULP，相关green只验新imported native，不能闭旧raw-Q门；原失败保留。实际pipeline的STEP writer→STL mesher→STEP importer会在中段把两cap Face Checkedflag改为true；本轮分别冻结writer前后及post-STL reader入口，逐行证明仅该缓存标志差、其它所有BRep/几何basis/poles/trim/rawQ不变，reader入口至验算后全字节保持。早期把两边界差异归因checker的诊断更正保留在最终审计，不修改生产代码或手动恢复flags。

[四族最终browser索引](../../.artifacts/p93-multi-loft-browser-20261112-01/final-browser-index.json)记录全部20实际STEP与8实际PDF、各argv/JUnit/源码/输入SHA：

| 实际场景 | 结果/runner秒数 | STEP | PDF |
| --- | --- | ---: | ---: |
| three-smooth-04 | 1 passed/216.72s | 5 | 2 |
| four-smooth-01 | 1 passed/289.43s | 5 | 2 |
| three-ruled-04 | 1 passed/153.95s | 5 | 2 |
| four-ruled-02 | 1 passed/182.07s | 5 | 2 |

每场景从UI创建solver-weld截面、真实loft、cap Datum、0.3mm半径/0.5mm深盲孔与两位置标注，height10→JSON→height12→reload，检查旧历史字节。每份实际STEP复用同一reader核原root继承Q exact、全部Edge/Face/活动PCurve与literal/实际参数域/材料，新增独立Boolean点仅按空间预算且不冒称同源身份；默认same-native要求全Q exact。20份最大完整支撑界2.1223e-11mm、最大scalar7.0713e-11mm³、非scalar材料差全0。8份PDF共72页Poppler渲染/视觉通过，Subject版本及STEP SHA关联一致。最终只读摘要0新reader/Boolean；四源码开闭与当前相同，helper SHA为8e02f915766e686f252937a9364542da33d0ea12f41056d8462bc9232152edc6。

实际browser driver从仓库根执行`python3 .artifacts/p93-multi-loft-browser-20261112-01/run_final_browsers.py`，单worker依次完成四场景。它在`frontend/`分别调用`npm run test:e2e -- e2e/multi-weld-loft.pw.ts`，`-g`依次为`3-smooth`、`4-smooth`、`3-ruled`、`4-ruled`，`--output`为上述各自独立目录，`--reporter=line`；显式设置`P93_MULTI_STRICT_HELPER=/Users/mac/project/structure-design/.artifacts/p93-strict-download-20261112-01/strict_download.py`。各精确argv、开闭源SHA及JUnit在索引，旧失败全部保留。后端始终经`sh scripts/test-backend.sh`隔离默认Store。

支撑预算保持1e-9mm、材料1e-8mm³。Taylor/单位权重STEP副本近似、真实parser/cache/direct误差均入预算；原native Q/poles/weights/trim不改。reader部分Vertex公差升至1e-5mm，原约5e-7mm cap容差gap保留；不声明零公差filled-region、任意曲面/姿态或静力Face key重绑定。独立几何bijection与正式检查Copy不授作者，作者来自生产来源历史；P9.5/P9.7/P9.9新增工具继续各自验收。

本次收尾只核SHA/文档/Git，未跑全量测试、求解器、部署、真实模型或迁移。runner/Uvicorn/Vite均退出，未访问真实项目库/凭据；Podman VM保持stopped。[最终源码freeze](../../.artifacts/p93-final-acceptance-20261112-01/source-freeze.json)逐路径核四browser/world/degree11闭合epoch等当前文件；首脚本误把nested SHA map当flat导致的只读失败另保留，不涉及CAD或产品失败。系统make因Xcode许可exit69不可用，等价`python3 scripts/ci_changed_tests.py --files`文档范围不选代码测试。收尾20个变更文档的544个本地链接全部存在。Git差异的原第三方许可行末空白、冻结源码及历史快照末尾空行保持原字节；排除这两类纯格式提示后的staged检查通过。归档中一处旧证据目录错链已修复，原日期和失败结论不变。

Git收尾按用户授权使用现有`main`，提交当前已验证源码/测试/CI/技能与本记录并执行`git push origin main`。实际提交与remote核对结果保留在`.artifacts/p93-final-acceptance-20261112-01/github-push.json`；随后按用户要求将goal置paused并保持暂停，等待明确恢复。

## 2026-11-12：P9.3更新Ubuntu ARM64正式服务

用户另行授权更新`ubuntu@arm.grandy.fun:/home/ubuntu/structure-design`。应用源码由`892e99afbf8235c6780c38a979f11b649abb57c5`快进至已推送的`c80051030bc3d80b22300fb917a29a3ea3df681d`；开发goal始终保持paused，没有启动下一阶段。后端/前端依赖锁、数据库schema与既有solver runtime均未变化，复用服务器Python3.12.3、CadQuery2.8.0、OCP7.9.3.1.1及现有node_modules。

- **备份与兼容性**：先在旧服务运行期间执行`.venv/bin/python scripts/project_backup.py backup /home/ubuntu/structure-design-data /home/ubuntu/structure-design-backups/pre-p93-20261112-c800510`，`verify`核28个文件；新版脚本再次verify后restore到新目录`/home/ubuntu/structure-design-backups/restored-p93-20261112-c800510`。恢复副本SQLite integrity=ok、foreign_key_check=0、user_version=6，1 project/20 versions/1 user/12 completed design_tasks。新版`Store.load`与完整文件索引SHA、前端`parseProject`各通过20/20，原历史JSON字节未改。只输出聚合结果，不记录项目参数或模型凭据；[后端兼容性](../../.artifacts/p93-arm-deployment-20261112-01/historical-compatibility.json)、[前端兼容性](../../.artifacts/p93-arm-deployment-20261112-01/frontend-historical-compatibility.json)。旧前端、systemd单元和外部deploy wrapper另存私有`/home/ubuntu/structure-design-backups/pre-p93-deployment-20261112-c800510`，不混入备份manifest。
- **实机准备**：在独立Git worktree复用依赖，不改变运行中的旧checkout；`env -u CXX .venv/bin/python scripts/build-native-topology-history.py`成功，23.39s，产物为`_native_topology_history.cpython-312-aarch64-linux-gnu.so`，真实ABI为`__pybind11_internals_v5_gcc_libstdcpp_cxxabi1013__`。固定archive/库/源码SHA、原生writer binder及Generated/writer自检均由构建脚本核实；[native metadata](../../.artifacts/p93-arm-deployment-20261112-01/native-build-metadata.json)、[构建结果](../../.artifacts/p93-arm-deployment-20261112-01/native-build-result.json)。`cd frontend && npm run build`成功，17.69s，Vite构建5.94s；保留既有Zod注释和>500kB chunk提醒，[构建日志](../../.artifacts/p93-arm-deployment-20261112-01/frontend-build.log)。
- **ARM定向CAD**：下列命令经现有脚本隔离默认项目库，**3 passed/14.05s**，wrapper15.44s。覆盖真实双Vertex后代/API及STEP、三截面ruled writer/材料/指纹、旋转smooth的model/CNC/static出口及完整Q/材料；不是全量P9.3复验。[精确argv与结果](../../.artifacts/p93-arm-deployment-20261112-01/arm-smoke-result.json)、[JUnit](../../.artifacts/p93-arm-deployment-20261112-01/arm-smoke.xml)。

```sh
sh scripts/test-backend.sh -q --tb=short \
  --junitxml=/home/ubuntu/structure-design-evidence/p93-update-20261112-c800510/arm-smoke.xml \
  'backend/tests/test_vertex_split_topology.py::test_compiled_native_split_history_keeps_both_actual_descendants_and_step[api]' \
  'backend/tests/test_step_export.py::test_finite_loft_step_preserves_vertices_material_and_fingerprints[3]' \
  'backend/tests/test_step_export.py::test_smooth_required_loft_reaches_world_compound_cnc_and_static_exports[rotated-placed]'
```

- **切换与服务**：停止服务前及停止后重查正式JSON摘要、任务状态和模型配置SHA，确认准备期间未变且无活动设计/分析任务，随后fast-forward、安装实机native及前端产物，在实际systemd环境导入native成功，启动服务并等本机health就绪。切换6.74s，未触发回滚；正式20历史JSON及12 completed任务保持，数据库未迁移。[部署结果](../../.artifacts/p93-arm-deployment-20261112-01/deployment.json)。`structure-design.service`为active/running，端口仅`127.0.0.1:3017`，原反代和solver配置保留，Git工作区干净；本机health/auth-status均200、setup_required=false，[服务检查](../../.artifacts/p93-arm-deployment-20261112-01/service-verification.json)。临时worktree在保存原生构建证据后清除，共用依赖只移除symlink，未删除其目标。
- **公网闭合**：从本机访问`https://arm.grandy.fun:8096`，TLS证书验证成功；health/auth-status为200，health status=ok、production_validated=false。首页、手册、全部实际JS/CSS和手册图片共18个文件HTTP200，SHA逐个等服务器构建产物；允许Origin=200、外部Origin=403、无会话projects=401。[HTTPS与资源SHA](../../.artifacts/p93-arm-deployment-20261112-01/https-verification.json)。本次文档记录另提交并同步GitHub/服务器，不改变已验源码。`python3 scripts/ci_changed_tests.py --files docs/development-plan.md docs/validation.md`不选择代码测试；文档Git差异检查和19个接续/新增证据链接通过，[文档检查](../../.artifacts/p93-arm-deployment-20261112-01/documentation-check.json)。

远端详细证据保留在`/home/ubuntu/structure-design-evidence/p93-update-20261112-c800510/`，可验证备份、恢复副本和部署回滚材料仍在私有目录，未覆盖正式库。未执行全量测试、浏览器矩阵、真实模型调用或solver矩阵；本次static节点验证出口而不执行CalculiX求解。正式服务持续运行，无剩余构建/CAD任务。数据与备份仍位于根卷，不能代替P8.1独立卷验收，P8.5综合验收亦未完成；保持production_validated=false与goal paused。
