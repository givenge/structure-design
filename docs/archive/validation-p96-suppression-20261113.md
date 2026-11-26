# P9.6特征抑制与恢复原验收

原验证日期：2026-11-13；归档/只读核账日期：2026-11-18（Asia/Shanghai）。下文由当前validation.md搬移，保留各次原日期、失败、实际命令和证据，只修正相对链接；2026-11-18追加核账不表示当日重跑验证。现行接续见[开发计划](../development-plan.md)。

## 2026-11-13：P9.6特征抑制与恢复子阶段

用户完整开发目标active；P9.6主项保持`[ ]`，历史插入/重排与回滚位置仍缺。本轮沿已有CAD/Project/CAS工具流，未部署、访问真实库/模型凭据、迁移或运行真实solver。

当前实现与新样件已经验证；受影响38个既有后端模块流水仍在运行，未将接口存在或测试启动当成完成。接续handle和下一动作见开发计划顶部，最终结果收取后追加本节。

- 原始后端首轮3失败/1通过9.75s：全抑制版本Store.load要求几何中的草图报告，抑制单根后旧几何触发expected instances校验，测试错误地从detail.message读取具体诊断。已修复Store无有效特征分支及单项旧几何，测试查看实际错误结构。原工具输出收取后无完整磁盘日志，保留真实摘要，不伪造full log。
- backend-02为2失败/2通过9.63s，BOM查询漏必填version；backend-03为4通过14.78s。布尔首轮8失败/10.38s，单项Boolean创建与旧几何校验相冲突，另5项诊断断言位置错误；修复后5项消费者通过，3项Boolean因BOM漏version再失败，纠正后3通过6.06s。原日志/明确标注的摘要均保留在[工件目录](../../.artifacts/p96-suppression-20261113/)。
- 最终新两模块11通过/1失败24.23s：动力学补验fixture未指定有效零件材料；补实际catalog材料后该节点1通过4.69s。当前12项全部有通过证据，后端原快照/旧历史/STEP SHA不改，恢复非法孔切除原子失败。
- 前端相关39 files/1027通过2.64s，build通过Vite1.56s；selector首39项3失败是严格预期集合未含新测试，更新映射契约后最终39通过3.005s。
- 首browser1通过26.1s，最终行为browser1通过24.0s；从四LINE20×20×20拉伸块和r2贯通孔，真实下载初始/抑制/恢复/失败保留四STEP独立回读，双向材料差全部0。抑制体积8000mm³，有孔体积7748.6725877128mm³。抑制草稿撤销/重做/刷新保存与失败保留草稿通过；稳定截图已检查，发现ID和抑制按钮缺间隔，仅补12px后将重验单一browser/build。

### 同日续收：图纸边界与去重后端

上一段是原接续时状态。旧session78993/61226/36709/83684均已确认不存在，没有重启仍在运行的流程。最终浏览器日志`browser-qa.log`为1通过/24.1s、build-final为Vite1.78s；两张1280×720截图与当前App/CSS源码摘要一致，12px间距已检查，见[QA记录](../../.artifacts/p96-suppression-20261113/browser-qa-review.md)。

- 原38模块收集704节点，旧流水255通过/4失败，在下一个JSON历史往返节点等待后中断（1463.44s）。四失败是三/四截面loft旧测试直接调用默认STEP writer，回读体积差1.20e-6至5.25e-6mm³。测试改接生产`step_export.write_step`及既有绘图指纹表示；不改变原1e-8mm³材料门。第一次writer补验2通过/2失败6.15s暴露ruled有限曲线表示变化，映射修正后仅2原失败节点通过5.25s；最终`sh scripts/test-backend.sh backend/tests/test_p93_sweep_loft_sources.py -q --tb=short`整模块16通过10.02s，日志`legacy-writer-final.log`。
- `remaining-backend-nodes.json`准确等于704节点收集顺序的后445项；已过前259项未整体重验。JSON historical/current各单独通过（historical59.69s），旧等待没有重现；不能把旧threading栈直接判成死锁。后续313节点分组收取，307通过、6个两截面loft来源断言失败；6例真实candidate与legacy的标量差为2.16666655e-6或2.62499987e-6mm³，超过既有EPS1e-6，而双向Boolean差均0，产品按现有契约保留legacy/untracked。该组失败不是抑制造成或STEP导出后才出现；旧强求unique的测试正在补对实际材料拒绝语义的验收，不扩展来源范围。剩130项继续去重执行，未标全边界完成。[续收清单与命令](../../.artifacts/p96-suppression-20261113/export-audit/remaining-backend-audit.json)保留完整节点/原日志；分组receipt保留每次exit与源码时点。
- 导出审计实际输入为导入20³ CNC块、r2贯通孔与4×4×2口袋。抑制后保存成功、STEP/CNC材料正确，但`_drawing_schedules`先取空`owners[0]`抛IndexError，PDF由200变409 `drawing_unavailable`；`_feature_detail_pages`仍生成被抑制口袋详图。原[失败实证](../../.artifacts/p96-suppression-20261113/export-audit/suppression-export-evidence.json)与1通过/4.00s的诊断探针保留（通过表示成功复现失败，不表示PDF通过）。
- 产品修复只改绘图索引空owner分支、抑制状态行、有效详图/尺寸消费者与两个重复特征检查。参数索引保留输入并显示已抑制，公差来源保持；被抑制的重复孔/口袋不干扰有效唯一匹配，多有效消费者仍拒绝。同日`sh scripts/test-backend.sh`定向索引、详图、整体尺寸及sweep/loft来源5节点通过197.20s；两个既有重复保护节点通过2.94s。selector映射新增抑制PDF节点与PDF运行环境，40通过3.836s；命令范围见`test-plan-drawing.json`，未补跑整绘图/浏览器矩阵。
- 新真实API/PDF节点与小型重复映射节点首批1通过/1失败5.13s；后者fixture漏solid_count/local_bbox，补齐后只重跑该节点1通过2.64s，已过PDF未重跑。真实PDF/CAD覆盖active v4、suppressed v5、restored v6与旧版字节保护：前后7页（详图2/3、制造尺寸4、参数索引5、标注索引7），抑制4页（参数索引2、标注索引4，无详图和制造尺寸）。实际体积7716.672587712844↔8000mm³，整机/CNC STEP双向材料差≤1e-7mm³。输出[同版证据](../../.artifacts/p96-suppression-20261113/drawing-final/evidence.json)保留PDF/JSON/STEP；Poppler80dpi渲染抑制4页与恢复7页，全部完整视觉检查无裁切/重叠/缺字，见[pdf-qa](../../.artifacts/p96-suppression-20261113/drawing-final/pdf-qa.json)。首次渲染误用无版本文件名exit1，纠正实际版本文件后exit0，未生成错误工件。

历史子阶段仅有artifact-only预研：[真实操作链](../../.artifacts/p96-history-order-20261113/probe-01/README.md)9项assert通过。两数组顺序实际被CAD圆角/倒角前置合并为相同结果，孔后倒角预期相比产品多去除3.403392041458mm³；ready批次使扩展前的孔提前，材料差9.424777960769mm³。局部复制/排序候选匹配独立CQ操作链，源码输入开闭保持；未改生产、未用此结果宣告历史功能或P9.6整项完成。

## 2026-11-18：收尾收据只读核账

本节在2026-11-18读取11月13日已生成的日志、节点清单、源码和工件SHA；没有重新运行CAD、后端、前端、浏览器或PDF验证。上文保留原失败、等待与未收取完的当时状态，不覆盖为新的验证日期。

[最终来源与验收收据](../../.artifacts/p96-suppression-20261113/final-source-and-acceptance-receipt.json)创建于2026-11-13T07:36:41Z，所列全部当前修改/新增文件SHA在本次核账时与磁盘一致。源码未变化，因此不重复已有合格验证。该收据只支持P9.6抑制受影响边界，不支持全项目、solver或部署验收。

| 原11月13日证据 | 最终结果与收据 |
| --- | --- |
| 原704节点集合 | 255已过前缀 + 4正式writer修正 + 2单独JSON往返 + 307分组通过 + 6材料拒绝修正 + 130末组 = 704/704；收集无重复，后445项与原收集后缀完全一致 |
| 两截面loft原六失败 | 原几何材料预算不变，产品仍拒绝超标候选并保留legacy/untracked；[六节点](../../.artifacts/p96-suppression-20261113/loft-source-fix/negative-test-02.log)6 passed/5.52s，[两个合格对照](../../.artifacts/p96-suppression-20261113/loft-source-fix/positive-test-final.log)2 passed/3.10s；原[命令脚本](../../.artifacts/p96-suppression-20261113/loft-source-fix/positive-test-command.sh)和材料诊断保留 |
| 去重后末130项 | project_document 41/78.00s、sketch_features 39/832.43s、step_import 39/610.99s、topology_references 11/22.22s，均exit0；[汇总](../../.artifacts/p96-suppression-20261113/remaining-final/summary.json)和[完整argv/时点收据](../../.artifacts/p96-suppression-20261113/remaining-final/receipt.json)保留 |
| 新抑制验收与绘图边界 | 新12项抑制加PDF/重复消费者两项均有通过证据，共14项；绘图5+2共7项，原失败和各次定向结果见上文 |
| 前端与浏览器 | 39 files/1027 passed/2.64s，build Vite1.78s，browser QA 1 passed/24.1s，原[QA记录](../../.artifacts/p96-suppression-20261113/browser-qa-review.md)保留 |
| PDF与同版CAD | active/restored各7页、suppressed4页；抑制无参数详图和制造尺寸页，恢复重新映射。11页既有视觉QA及PDF/PNG SHA全部一致，见[PDF收据](../../.artifacts/p96-suppression-20261113/drawing-final/pdf-qa.json) |

末130项节点状态逐一与选定清单对应，四份日志SHA一致。sketch_features与step_import的六次60秒faulthandler栈输出后来均通过；不能记为超时或死锁。运行期间仅抑制绘图guard与不被选中的测试文件变化，原输入均为active特征，已有[源码漂移语义审查](../../.artifacts/p96-suppression-20261113/remaining-final/source-drift-review.json)说明无需重跑。核账时没有pytest、CAD、Vite、Playwright或uvicorn任务运行。

P9.6特征抑制/恢复子阶段据此收尾。P9.6主项仍`[ ]`，历史插入/重排与回滚位置继续开发；P9.5 typed Ellipse、P8.1/P8.5仍未完成，production_validated=false。旧接续顶部完整归档于[历史实施前原文](development-handoff-before-p96-history-20261118.md)。本次没有访问真实项目库、模型凭据、部署、迁移或运行真实solver。
