# 2026-11-07：P9.5 有限LINE关联正投影逐轮记录

本档保留原日期、初失败、源码变化、审查反例与逐轮证据；早轮状态按其当时源码和验收时点读取，当前接续以[开发计划](../development-plan.md)和[当前验证](../validation.md)为准。

## 2026-11-07：有限LINE关联正投影实施与验收中

首批支持同native Definition的四LINE单闭合extrude root输出边：父edge与两个endpoint唯一；target plane Datum独立或可在同root输出阶段唯一恢复。投影绑定显式上游阶段，consumer消耗最终边不改变其来源；圆/圆弧、跨Definition/STEP、下游modified-edge阶段和真实交线尚未实施，P9.3/P9.5保持未完成。

model_projection专用关系、source-aware preview、CAD root实际edge/Vertex解析、同版frame及延迟sketch/consumer重算已接入。源创建身份、ordered端点keys与初次reference_id/fingerprint/design_version审计不重签；JSON导入新项目保留原origin。solver精确排除投影四坐标；前后端禁止关联几何直接写入/复制，允许construction及完整实体删除。空draft仅专用首proposal允许，普通preview/save仍至少一个实体。以下属于实现中实跑，不能当最终稳定验收。

| 当前实跑 | 原始结果与接续 |
| --- | --- |
| core低层 | 16passed/15.44s；首败为fixture tuple违反strict list，原失败保留。随后17通过含15mm modified边拒绝及完整root边允许；current审计无request recapture护栏后复跑中，另一次guard轮16passed/1failed为测试污染共享Vertex cache，正在恢复隔离 |
| API api-initial | 19节点/2passed/17failed/66.38s；真实root来源与普通空草稿拒绝已过。合法首proposal HTTP200且生成真实line/link，但专用pattern:null被普通serializer省略；保持冻结断言，仅对model_projection恢复显式null，第二轮待验 |
| frontend npm test / npm run build | 当前857passed/38files/3.14s，build exit0/Vite1.58s；actualframe三plane/rotation/translation与伪frame拒绝已过。此前新fixture误填native root的target_definition_id，修合法fixture，未放宽生产；新E2E已写，尚未启动 |

逐轮命令、日志、XML、源码及handoff保存于 `.artifacts/p95-line-projection-20261107/`，与圆弧1071旧验收分开，不累加不同源码或重复节点。首个真实样件为20×10×4 root/top Datum，一条20mm投影边与三条普通line组成2mm strip cut1；width20→24须同版跟随，独立Box−notch体积760→912mm³，memory与实际下载STEP双向材料差、端点及有效性均须核验。API完整链、服务协议拒绝、稳定浏览器、下载STEP及普通回归尚未全部完成。

当前core/fixtures/frontend代理正在验收，普通后端回归运行中，尚未启动浏览器服务；交接时以最新工件/进程状态为准。无正式库/凭据、新依赖、迁移、部署、提交或推送。P8.1 ARM64独立卷/P8.5综合验收、production_validated=false和两服务器原实测范围保持，真实模型与部署没有本轮重验。下一动作见[计划顶部](../development-plan.md#当前接续点)。

### 实源审查后的必要修复

从真实API worker result与fresh-process GeometryResult只读重放，12项/2.06s确认服务允许篡report plane/origin/Datum/frame，以及geometry成功时漏/重复/contradictory linked report；源码与API fixture前后相同。合法Quaternion norm1.000000002下，20mm实际LINE投影经真实frame/plane helper偏差1.60000006133032e-7mm。原接受/超差证据保存于backend-core/review-protocol-evidence，不能把该审查passed解释为功能验收通过。

服务已补linked report metadata/counts/成功status/有效target Datum物理frame以及每个linked恰一次报告的拒绝门；修后root-contract-report-guard **34passed**，实际CAD/前端Quaternion归一化与实源重放仍待完成。此前普通相关279passed/541.35s属于服务门修改前源码，integration尚有旧test helper两参数未同步projection的首失败；已只同步该测试调用者后完整interaction11passed/69.07s。所有旧失败、源码变化和日志保留，最终API/browser/ordinary仍须按修后源码核验。

API首次完整27为26passed/1failed/346.64s，唯一错误是陈旧source审计应精确409 stale_brep_reference、测试误写422，修断言后单节点1passed/7.37s。浏览器第四轮1.3m已贯通1000→1200mm³的equal驱动普通轮廓consumer、同版变参、锁定/staging/undo/CAS/STEP与JSON下载；最终origin断言混淆导出current6和初次audit3而失败，两审计语义保持不同。此前429同步问题、按钮accessible name错误及第三轮主动中断均保留；不算完成。待后端修后重跑。

## 修后固定源码最终验收与子阶段收尾

2026-11-07：普通相关290passed/428.20s、integration198passed/536.26s、core24passed/22.81s、API28passed/281.07s，共16files/540不同repo节点，0失败/错误/跳过/重复；25app与各组测试源码开末及当前一致。17协议重放/4.49s另列，不把旧反例复现passed当产品验收。真实nearunit帧、root-top4→6恢复、消费原边后的跟随、六种batch顺序与late version/permission、memory/STEP双向材料均已验收。

最终frontend862passed/38files/3.76s，build exit0/Vite2.16s；browser第五轮1passed/1.2m，45源开末及后检一致。两最终实际下载STEP独立2passed/2.53s，1000→1200mm³、valid/1solid/BOP、Box union双向材料差0、10关键Vertex与紧bbox≤1e-9，两最终截图逐张目检。完整原命令/XML/SHA与最终源核对见[汇总](../../.artifacts/p95-line-projection-20261107/root-final-check.json)、[core](../../.artifacts/p95-line-projection-20261107/backend-core/normalized-handoff.json)、[API索引](../../.artifacts/p95-line-projection-20261107/backend-fixtures/README.md)、[前端](../../.artifacts/p95-line-projection-20261107/frontend-progress.md)。原失败、审查漏洞、测试容器/命名/状态/修订误判均保留，不覆盖日期或改写失败结论。

有限LINE子阶段完成，P9.3/P9.5整项及整个开发目标仍未完成。所有本轮测试句柄终态，8000/5173无监听；无正式库/凭据、新依赖、迁移、部署、提交或推送，production_validated=false及ARM64独立卷/P8.5缺口保持。圆/圆弧投影及真实交线后续继续，下一源桥以当前计划为准。
