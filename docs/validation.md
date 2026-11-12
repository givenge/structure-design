# 当前阶段验证记录

接续与完整任务清单见[开发计划](development-plan.md#当前接续点)。本文件保留P9.3最终验收/暂停收尾与尚未完成的typed Ellipse证据；11月12日P9.3逐轮流水已归档。11月10–11日P9.3原失败、正式原生构建、来源/消费者及writer流水见[原日期归档](archive/validation-p93-20261110-11.md)；11月9日共享性质969/969及技能/增量CI命令见[原验证](archive/validation-properties-skills-ci-20261108-10.md)。P9.3与P9.5按各自验收范围记录，不互相笼统阻塞。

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

## 2026-11-12：P9.3最终验收与暂停收尾

P9.3按计划声明范围验收完成，A/B均闭合，主清单103项/58完成。用户本日要求完成本阶段后暂停目标、记录进度并推送GitHub；本次仅完成Git收尾，不启动下一阶段。P9.5 typed Ellipse、P8.1/P8.5及production_validated=false边界保持。

[11月10–11日原验证](archive/validation-p93-20261110-11.md)、[11月12日逐轮原验证](archive/validation-p93-20261112.md)和[最终验收前原接续](archive/development-handoff-before-p93-final-20261112.md)保留原日期、所有失败、精确命令、源码时点与证据路径。正式native构建/Vertex、模板和普通来源、有限多段修面/Circle sweep、投影→REF/Datum→孔/配合/图纸/分析选择复用对应原日期证据，不重跑合格旧矩阵。

最终新增闭合证据：

- [world完整reader](../.artifacts/p93-smooth-world-bake-reader-20261112-01/report.md)：**1 passed/10.13s，120/120门**，26正式绑定、8Q逐值差0、12Edge/6Face/24活动PCurve的literal trim/完整支撑/实际参数域/有向wire与材料均通过。最大支撑界2.6062021046192313e-11mm，scalar差4.2518877307884395e-11mm³，双向材料0；源码/input/runtime开闭及当前SHA一致。精确隔离Store命令、环境、JUnit与原失败在[actual-command](../.artifacts/p93-smooth-world-bake-reader-20261112-01/reader-03/actual-command.json)。
- [degree11当前求值器SHA](../.artifacts/p93-strict-download-20261112-01/degree11-evaluator-current-01/report.md)：**1 passed/15.76s**，21条来源SHA开闭一致，纯stored-basis覆盖6Face/24PCurve，0新reader/CAD/Boolean。原degree11收据及其旧epoch不改写。
- [公共24阶段覆盖](../.artifacts/p93-strict-download-20261112-01/public-coverage.json)：四族各initial/未消费作者重建/两孔/resize/JSON/JSON再编辑全部exact-Q/support/domain通过。四smooth两孔、h10、h12最后必要支撑分别1 passed/21.65s、24.44s、21.01s，复用已有材料。三ruled最后两阶段（[精确命令](../.artifacts/p93-strict-download-20261112-01/three-ruled-current-public-11/actual-command.json)）[实际API收据](../.artifacts/p93-strict-download-20261112-01/three-ruled-current-public-11/receipt.json) **1 passed/5.37s**：原live12Q等旧rawQ，保7.999999750000001；同生产reader全Q exact，正式检查Copy42个VEF/40活动PCurve、完整basis/literal与20Edge/10Face/40PCurve支撑通过。首次必要双向材料2Boolean、scalar4.55e-13mm³/双向0；第二同几何阶段按原Q/native/saved BRep/STEP实体完整身份复用，不额外材料Boolean；两个普通生产reader，0额外strict reader。
- 三ruled旧BRep重新导入会改变1ULP，相关green只验新imported native，不能闭旧raw-Q门；原失败保留。实际pipeline的STEP writer→STL mesher→STEP importer会在中段把两cap Face Checkedflag改为true；本轮分别冻结writer前后及post-STL reader入口，逐行证明仅该缓存标志差、其它所有BRep/几何basis/poles/trim/rawQ不变，reader入口至验算后全字节保持。早期把两边界差异归因checker的诊断更正保留在最终审计，不修改生产代码或手动恢复flags。

[四族最终browser索引](../.artifacts/p93-multi-loft-browser-20261112-01/final-browser-index.json)记录全部20实际STEP与8实际PDF、各argv/JUnit/源码/输入SHA：

| 实际场景 | 结果/runner秒数 | STEP | PDF |
| --- | --- | ---: | ---: |
| three-smooth-04 | 1 passed/216.72s | 5 | 2 |
| four-smooth-01 | 1 passed/289.43s | 5 | 2 |
| three-ruled-04 | 1 passed/153.95s | 5 | 2 |
| four-ruled-02 | 1 passed/182.07s | 5 | 2 |

每场景从UI创建solver-weld截面、真实loft、cap Datum、0.3mm半径/0.5mm深盲孔与两位置标注，height10→JSON→height12→reload，检查旧历史字节。每份实际STEP复用同一reader核原root继承Q exact、全部Edge/Face/活动PCurve与literal/实际参数域/材料，新增独立Boolean点仅按空间预算且不冒称同源身份；默认same-native要求全Q exact。20份最大完整支撑界2.1223e-11mm、最大scalar7.0713e-11mm³、非scalar材料差全0。8份PDF共72页Poppler渲染/视觉通过，Subject版本及STEP SHA关联一致。最终只读摘要0新reader/Boolean；四源码开闭与当前相同，helper SHA为8e02f915766e686f252937a9364542da33d0ea12f41056d8462bc9232152edc6。

实际browser driver从仓库根执行`python3 .artifacts/p93-multi-loft-browser-20261112-01/run_final_browsers.py`，单worker依次完成四场景。它在`frontend/`分别调用`npm run test:e2e -- e2e/multi-weld-loft.pw.ts`，`-g`依次为`3-smooth`、`4-smooth`、`3-ruled`、`4-ruled`，`--output`为上述各自独立目录，`--reporter=line`；显式设置`P93_MULTI_STRICT_HELPER=/Users/mac/project/structure-design/.artifacts/p93-strict-download-20261112-01/strict_download.py`。各精确argv、开闭源SHA及JUnit在索引，旧失败全部保留。后端始终经`sh scripts/test-backend.sh`隔离默认Store。

支撑预算保持1e-9mm、材料1e-8mm³。Taylor/单位权重STEP副本近似、真实parser/cache/direct误差均入预算；原native Q/poles/weights/trim不改。reader部分Vertex公差升至1e-5mm，原约5e-7mm cap容差gap保留；不声明零公差filled-region、任意曲面/姿态或静力Face key重绑定。独立几何bijection与正式检查Copy不授作者，作者来自生产来源历史；P9.5/P9.7/P9.9新增工具继续各自验收。

本次收尾只核SHA/文档/Git，未跑全量测试、求解器、部署、真实模型或迁移。runner/Uvicorn/Vite均退出，未访问真实项目库/凭据；Podman VM保持stopped。[最终源码freeze](../.artifacts/p93-final-acceptance-20261112-01/source-freeze.json)逐路径核四browser/world/degree11闭合epoch等当前文件；首脚本误把nested SHA map当flat导致的只读失败另保留，不涉及CAD或产品失败。系统make因Xcode许可exit69不可用，等价`python3 scripts/ci_changed_tests.py --files`文档范围不选代码测试。收尾20个变更文档的544个本地链接全部存在。Git差异的原第三方许可行末空白、冻结源码及历史快照末尾空行保持原字节；排除这两类纯格式提示后的staged检查通过。归档中一处旧证据目录错链已修复，原日期和失败结论不变。

Git收尾按用户授权使用现有`main`，提交当前已验证源码/测试/CI/技能与本记录并执行`git push origin main`。实际提交与remote核对结果保留在`.artifacts/p93-final-acceptance-20261112-01/github-push.json`；随后按用户要求将goal置paused并保持暂停，等待明确恢复。

## 2026-11-12：P9.3更新Ubuntu ARM64正式服务

用户另行授权更新`ubuntu@arm.grandy.fun:/home/ubuntu/structure-design`。应用源码由`892e99afbf8235c6780c38a979f11b649abb57c5`快进至已推送的`c80051030bc3d80b22300fb917a29a3ea3df681d`；开发goal始终保持paused，没有启动下一阶段。后端/前端依赖锁、数据库schema与既有solver runtime均未变化，复用服务器Python3.12.3、CadQuery2.8.0、OCP7.9.3.1.1及现有node_modules。

- **备份与兼容性**：先在旧服务运行期间执行`.venv/bin/python scripts/project_backup.py backup /home/ubuntu/structure-design-data /home/ubuntu/structure-design-backups/pre-p93-20261112-c800510`，`verify`核28个文件；新版脚本再次verify后restore到新目录`/home/ubuntu/structure-design-backups/restored-p93-20261112-c800510`。恢复副本SQLite integrity=ok、foreign_key_check=0、user_version=6，1 project/20 versions/1 user/12 completed design_tasks。新版`Store.load`与完整文件索引SHA、前端`parseProject`各通过20/20，原历史JSON字节未改。只输出聚合结果，不记录项目参数或模型凭据；[后端兼容性](../.artifacts/p93-arm-deployment-20261112-01/historical-compatibility.json)、[前端兼容性](../.artifacts/p93-arm-deployment-20261112-01/frontend-historical-compatibility.json)。旧前端、systemd单元和外部deploy wrapper另存私有`/home/ubuntu/structure-design-backups/pre-p93-deployment-20261112-c800510`，不混入备份manifest。
- **实机准备**：在独立Git worktree复用依赖，不改变运行中的旧checkout；`env -u CXX .venv/bin/python scripts/build-native-topology-history.py`成功，23.39s，产物为`_native_topology_history.cpython-312-aarch64-linux-gnu.so`，真实ABI为`__pybind11_internals_v5_gcc_libstdcpp_cxxabi1013__`。固定archive/库/源码SHA、原生writer binder及Generated/writer自检均由构建脚本核实；[native metadata](../.artifacts/p93-arm-deployment-20261112-01/native-build-metadata.json)、[构建结果](../.artifacts/p93-arm-deployment-20261112-01/native-build-result.json)。`cd frontend && npm run build`成功，17.69s，Vite构建5.94s；保留既有Zod注释和>500kB chunk提醒，[构建日志](../.artifacts/p93-arm-deployment-20261112-01/frontend-build.log)。
- **ARM定向CAD**：下列命令经现有脚本隔离默认项目库，**3 passed/14.05s**，wrapper15.44s。覆盖真实双Vertex后代/API及STEP、三截面ruled writer/材料/指纹、旋转smooth的model/CNC/static出口及完整Q/材料；不是全量P9.3复验。[精确argv与结果](../.artifacts/p93-arm-deployment-20261112-01/arm-smoke-result.json)、[JUnit](../.artifacts/p93-arm-deployment-20261112-01/arm-smoke.xml)。

```sh
sh scripts/test-backend.sh -q --tb=short \
  --junitxml=/home/ubuntu/structure-design-evidence/p93-update-20261112-c800510/arm-smoke.xml \
  'backend/tests/test_vertex_split_topology.py::test_compiled_native_split_history_keeps_both_actual_descendants_and_step[api]' \
  'backend/tests/test_step_export.py::test_finite_loft_step_preserves_vertices_material_and_fingerprints[3]' \
  'backend/tests/test_step_export.py::test_smooth_required_loft_reaches_world_compound_cnc_and_static_exports[rotated-placed]'
```

- **切换与服务**：停止服务前及停止后重查正式JSON摘要、任务状态和模型配置SHA，确认准备期间未变且无活动设计/分析任务，随后fast-forward、安装实机native及前端产物，在实际systemd环境导入native成功，启动服务并等本机health就绪。切换6.74s，未触发回滚；正式20历史JSON及12 completed任务保持，数据库未迁移。[部署结果](../.artifacts/p93-arm-deployment-20261112-01/deployment.json)。`structure-design.service`为active/running，端口仅`127.0.0.1:3017`，原反代和solver配置保留，Git工作区干净；本机health/auth-status均200、setup_required=false，[服务检查](../.artifacts/p93-arm-deployment-20261112-01/service-verification.json)。临时worktree在保存原生构建证据后清除，共用依赖只移除symlink，未删除其目标。
- **公网闭合**：从本机访问`https://arm.grandy.fun:8096`，TLS证书验证成功；health/auth-status为200，health status=ok、production_validated=false。首页、手册、全部实际JS/CSS和手册图片共18个文件HTTP200，SHA逐个等服务器构建产物；允许Origin=200、外部Origin=403、无会话projects=401。[HTTPS与资源SHA](../.artifacts/p93-arm-deployment-20261112-01/https-verification.json)。本次文档记录另提交并同步GitHub/服务器，不改变已验源码。`python3 scripts/ci_changed_tests.py --files docs/development-plan.md docs/validation.md`不选择代码测试；文档Git差异检查和19个接续/新增证据链接通过，[文档检查](../.artifacts/p93-arm-deployment-20261112-01/documentation-check.json)。

远端详细证据保留在`/home/ubuntu/structure-design-evidence/p93-update-20261112-c800510/`，可验证备份、恢复副本和部署回滚材料仍在私有目录，未覆盖正式库。未执行全量测试、浏览器矩阵、真实模型调用或solver矩阵；本次static节点验证出口而不执行CalculiX求解。正式服务持续运行，无剩余构建/CAD任务。数据与备份仍位于根卷，不能代替P8.1独立卷验收，P8.5综合验收亦未完成；保持production_validated=false与goal paused。
