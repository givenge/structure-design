---
name: mechanical-product-design
description: Choose product architecture, components, closures, and checks from user intent for all mechanical CAD design tasks.
version: 1.0.0
---

# 通用机械产品设计

先理解产品用途、装配动作和用户要求，再选 CAD 特征。模板、既有树和默认参数只是起点，不是需求。

## 通用决策顺序

- 先提取功能、零件边界、接口、装配/维护动作、运动关系、环境、载荷和目标工艺；只把用户明确提供的信息记为需求。
- 先决定哪些对象是制造件、采购件或仅用于避让的包络，再给每个特征对应一个明确功能。没有实际器件、载荷路径或定位需要时，不凭模板添加其支撑结构。
- 根据功能选择结构：需要防护或容纳时考虑壳体，需要刚度时再考虑筋，需要定位时才加基准/销，需要拆装时按用户意图选择卡扣、螺钉、铰链等连接。不能把相似的外形当成满足接口或功能。
- 尺寸优先取自用户输入、明确接口资料或适用且可追溯的规则。关键数据缺失且会改变结构时先澄清；其余可逆起始值必须标为未确认假设。
- 没有专用语义特征时，先检查草图、拉伸、切除、旋转、扫掠和放样能否组合出概念几何；只在真实几何约束或工具 schema 不允许时报告无法创建，并区分概念实体与制造级接口。
- 修改后检查精确实体、装配间隙/干涉和适用制造规则，并核对这些结果绑定修改后的同一版本；几何有效不等于功能、强度或制造已验证。

## 结构选择

- 开始写入前读取项目需求、规格、特征、精确几何和同版检查。为每个将保留或新增的特征说明它服务的功能。
- 项目可用多个无依赖的 extrude、revolve、sweep 或 loft 特征创建独立制造实体；之后每个实体特征必须直接依赖且仅归属一个根特征。不同零件的特征不能互相引用；重复零件使用独立 PartInstance。
- 多个原生根体需要做 Fuse/Common/Cut/Split 时，用显式 `boolean` 特征指定目标体、工具体和操作。并集/交集/差集更新目标并消耗工具；分割会生成独立零件。工具必须是未放置且未附加特征的原生根体；分割必须是目标体的最后一道操作。运算失败时保留原版本，不得把重叠源体和结果一起导出。
- 对选定 B-rep 面/边、抽壳、拔模和阵列，先读取当前同版几何与所属零件基准。`hollow` 明确开口面和向内/向外厚度；`draft` 需要有效轴向基准与中性面；`fillet/chamfer` 的局部目标使用唯一边或面边界。`pattern` 矩形复制使用同零件 plane datum，圆周复制使用 axis datum；复制加料特征做并体，复制孔/切除继续切除。旧修订、错误零件或歧义拓扑不能用相似面猜测恢复。
- P9.3 的 `source_keys/source_status` 表示经 CAD 生成历史证明的来源；新选择的来源 key 由服务自动捕获，不要编造、删除 key 或改用指纹绕过 ambiguous/missing。已追踪的单轮廓拉伸/旋转、截面和路径可追踪的扫掠、可证明作者贡献的放样及固定 STEP 来源可按唯一身份跟随修改，选面与正 Z 拉伸自动顶面抽壳的保留面/偏置面/开口环带身份分开，下游可随厚度/拉伸高度变化，旧整面不能改绑环带；stock/sheet_blank 的盒体面/边和 shell 根体内外面已有真实模板角色来源；独立盖板、配孔、密封槽、定位销和卡扣/切窗已有局部作者角色；盖板主轮廓绑定 lid/shell 创建身份，附属作者互不替代，槽分裂底面仍 ambiguous，圆缝不伪造唯一边。孔柱自身外体/内孔侧壁与环形端面已有真实角色，来源绑定boss/shell创建身份；顶面Datum按现有source_plane保留面内坐标并跟随高度，曲壁不能创建平面Datum。筋肋自身与下壳定位配合孔已有真实作者角色，分别绑定rib/shell与shell/lid/本locator创建身份；尺寸修改及JSON可按唯一来源跟随，分裂/合并/复制保持歧义。孔底PLANE基准可随深度/高度跟随，曲壁及底部圆边可作B-rep图纸；拔模筋肋侧面实际为BSPLINE，平面基准明确missing/不再是平面，有几何消费者则回滚，回零拔模后须显式重选失效基准。前/后壁opening已通过原YZ截面的真实X向Prism、平移/切除建立自身/shell作者角色，最终Lower/Upper和沿X的Bottom/Top四壁可唯一跟随；Inner/Outer工具面正常消失，交线按原切除事件历史证明。基准/浅孔只按法向与平面距离跟随，保留用户面内坐标；side跨墙图纸点跟随不代表新的面内附件。分裂、共面合并/复制不唯一时保护消费者，删除/同ID重建不继承作者。法兰原六段弧线截面的弯面/直壁/Tip/Root及板边轴端帽已有真实角色，来源绑定自身和实际sheet_blank创建身份；Root融合消失，曲弯面不能创建PLANE Datum，分裂/共面合并/复制保持歧义。法向反转沿用原框架旋转/离面距离恢复，不是新的实体附件。原生板禁止混合其它原生根，native/targeted板API仅支持flange/sheet_cutout；Datum浅孔只是低层primitive CAD证据，不执行未支持的公开hole。附着sketch来源失效后保留诊断、编辑返回409；CAD worker明确拒绝targeted板的extrude/cut/hole，不可将忽略当成功。CNC口袋底/侧壁与沉孔drill/counter圆壁及环形台阶已建立显式作者角色，来源绑定实际stock创建身份或校验后的STEP摘要/import/node/unit，参数不进入身份；同尺寸换源或同ID重建不得继承旧来源。原生stock仅支持pocket/counterbore，真实Datum孔消费者使用现有targeted CNC草图切削，不扩大原生API范围。刀径/刀长/壁厚检查仍可能fail且CAD有效，来源跟随不等于CAM或制造通过。板切孔工具自身已按实际sheet_blank创建身份及hole/slot角色建立来源，孔圆壁/槽直壁及圆角壁/竖边可按唯一身份跟随；透切工具端盖/端盖边消失，板上下孔口边共享Generated身份保持ambiguous，即使当前版本selectable也不得新建关联标注。槽PLANE基准/未消费草图仅按平面法向距离恢复，源失效则保留invalid/诊断与后续编辑409。板API仍只支持flange/sheet_cutout，不能把槽壁Datum当公开浅孔能力。共享轮廓拉伸/切除/旋转已通过实际修面历史保留外边作者，内部共享边消失；多作者同目标必须保持ambiguous。材料重建不一致时保留原几何且不授予来源。共享扫掠截面也已复用实际修面外边作者，内共享边消失；路径仍须可追踪，原模式不变。旧raw共享截面重复内部壁会使Boolean/classifier不稳定，几何等价须核真实STEP材料和分类，不能仅看体积。修面含内孔时保留原raw sweep且不授予来源，STEP非法应失败，不得改成外线框实心体；内孔扫掠仍未验收。共享放样已按正式Vertex/ReShape作者后代及本次实际solver wire顺序装配，并修复纯内部重复膜面；两/三截面smooth/ruled的STEP材料、面边目录和API/图纸已有阶段验收。内部作者消失，合并轨迹ambiguous；变参/作者map顺序、创建身份与同进程缓存已验收，历史STEP字节保持。未知曲线上下文或mixed作者不得授予身份，ValueError可保留通过实体有效性及真实自交检查的原loft/untracked；shared raw-loft fallback须通过BRepAlgoAPI_Check(...,False,True)，其它内核或有效性失败仍原子拒绝。不得按curve指针、bbox或采样点猜作者；solver wire只确定顺序/方向。重合路径、仅solver容差焊接及多段修面替换仍待扩展。基准和图纸的恢复/失效以最新 geometry 与 diagnostics 为准；历史分析不会自动换绑到新修订。内部CAD已追踪模板/Prism/Revol作者Vertex及真实修改历史，公开kind现为face/edge/vertex；只能从当前真实Vertex或唯一父边的已证明派生点创建关联point Datum，服务捕获source_point_mm，参数重算保留用户局部偏移和rotation。无来源圆缝、重复点、消耗或作者重建不能靠省略key/改status复活；单点不推断方向。顶点图纸仅linear且须同版STEP唯一匹配；边端点/圆心只从当前edge.derived_points明确选择：父边和点均须unique，端点保存实际Vertex key，圆心限定解析CIRCLE，圆缝不是端点；来源字段以当前契约为准，不以坐标排序/弧质心/采样点编造身份。派生point Datum仍只作点，linear位置PDF须同版STEP证明；完整多点构造尚未完成。
- P9.5 草图参考 `point(position)` 始终 `construction=true`，支持 fixed/coincident/distance/两轴距离/midpoint/point_on_line/symmetry，不生成轮廓。line/arc 的 `tangent` 连接第一实体终点与第二实体起点，至少一个为arc，要求重合与有向G1；完整圆也支持 circle-circle/circle-arc 相切，内/外切分支按初始几何就近确定，弧段必须包含接触点，line-circle尚不支持。tangent不接受value/positions；槽形使用两线两弧。三点弧不能为零角或达到一周，完整圆用circle；圆周点约束仍未开放。
- 旋转椭圆使用 `center/major_radius/minor_radius/rotation_degrees`；周期闭合样条使用4–32个 `control_points`，CAD为真实周期B-spline，画布显示近似。两者当前仅支持fixed约束，可作为单闭合轮廓；开放样条、其它椭圆/样条约束和多轮廓ellipse/spline未开放。LINE及平行圆/有限弧关联正投影按下述专用路径执行，单circle或四LINE闭环交线使用下述专用路径，其它模型曲线投影和交线尚未实现。
- 有限LINE关联正投影仅支持同原生Definition的独立四非construction LINE单闭合extrude根体输出边、唯一父edge和两个真实Vertex端点；target须为同Definition有效plane Datum，关联基准须可在该root阶段恢复。先保存上游模型/基准，再从inspect_geometry选择同版完整边，用preview_sketch的projection（source_feature_id/part_id/reference_id/fingerprint/design_version与新entity_id/constraint_id）生成construction line；空草稿只在此首proposal允许。采用成功返回的完整sketch，不能伪造来源/坐标或仅复制entities；失败没有可采用几何。
- model_projection专用driving关系仅一个line/circle/arc，value/positions/pattern为空，projection_source保存root创建身份、父edge及初始选择审计。有限line/arc保存ordered两个真实Vertex keys，完整circle必须endpoint_source_keys=[]且不把seam伪装端点。几何重算始终跟随声明root阶段，不依靠最终边仍存在或旧坐标；不可单删关系、换源、直接改坐标、复制/变换、offset/阵列，允许construction和完整实体删除。普通尺寸/重合可引用投影，冲突保原有效版本。consumer直接依赖root并属于同Definition；JSON导入新项目保原topology_origin且真实重建。圆/弧仅同Definition的单circle或arc+chord普通extrude root、与实际圆轴平行/反平行的有效plane Datum；弧保实际Circle支撑和trim的0.5内点，不三点重新拟圆、不改成短弧。倾斜圆/弧、跨Definition/STEP及下游modified-edge首次绑定未实现；当前验收状态见development-plan/validation。
- model_section专用关系使用严格单circle或四LINE闭环的section_source，与projection_source互斥。preview_sketch.section选择同native Definition独立extrude根体：单circle选当前unique CYLINDER Face，四LINE闭环用face_references配对四个entity_id/reference_id/fingerprint与当前unique PLANE侧Face。目标为独立有效plane Datum：单circle须严格内平行/反平行，四LINE可斜切但须横截四条实际唯一轴边的严格内部，四fixed侧面/轴边及共享新Vertex由完整原生history证明。采用完整返回Sketch与canonical创建身份，不手写来源/component/endpoint key或坐标；四线组用同一constraint ID作为共同operation，四component和四共享新endpoint保持整组。来源由真实Section Generated/Modified与same ancestor证明，endpoint来自唯一轴向Edge Generated，新component不借旧rim；周期缝无endpoint。已存关系按声明root恢复，ordinary equal/concentric或端点重合消费者直接依赖root。Section锁/source审计覆盖每个成员，允许construction切换和完整组删除，CAS/history/JSON/drawing沿共享门；倾斜circle/其它截面组件/STEP/cross Definition及modified-stage首次绑定不开放。Datum同ID重建无birth字段保证。

- 草图修剪/延伸的line/arc目标均接受有限线段、整圆与有限圆弧候选边界，有限弧按实际有向扫角过滤；修剪仅目标严格内部根，延伸仅所点端点原方向的缺失区间根。每次必须唯一，多根或多个边界重复同点拒绝；圆弧目标的同圆/近同圆与数值不确定直接失败，不跳过错误边界或选择最近根。按原支撑圆/方向计算交点和新扫角中点through，保未编辑端点及ID/type/construction，输出三点有限且各分量±10000mm、非退化；arc必须携带实际support_circle，三点创建/明确点编辑使用共享精确规范，变换/修剪/延伸直接维护它，加载或采用解不重新拟合；实际kernel点超差或无法证明唯一必须失败。持久支撑、原冻结CW/CCW链、五轮采用、两下载STEP及50file最终1071后端回归已完成子阶段验收，具体范围见计划；普通arc更新/CAD成功不能报告为前端求交或连续链通过。确认后删除全部引用目标的草图约束，取消保留原草稿；不自动删除图纸标注，遗留非法引用使服务端422 invalid_parameters原子拒绝并保当前/历史版本与工件。圆目标、多交点拆分、其它曲线圆角及其它曲线倒角未实现，没有独立修剪API；复用preview_sketch和普通草图CAS，不扩制造目标或P9.3来源，P9.3/P9.5整项仍未完成。
- 草图两有限line几何倒角只接受同草图两个distinct ID、construction一致、端点坐标唯一一对逐分量严格相同；两距离按源选择顺序，从共享角向各线另一端退让。距离有限>1e-9mm且小于源线长，实际移动/残段/connector长度都>1e-9mm、两角向单位向量叉积abs>1e-10；第三line/arc端点及第三有限line内部/数值不确定支路、无效schema/预算拒绝。保源ID/type/方向/construction和另一端，新增第一退让点→第二退让点的普通新ID connector，其它几何及未引用约束保持。确认删除全部源linked约束，取消/Esc不改草稿，图纸不自动级联删除，遗留非法引用422保护当前/历史版本和工件。没有driving倒角关系或专用API，距离只用于本次proposal、源变参不自动保持；提交普通line更新/preview/CAS，沿原±10000mm坐标/实体预算，不另加距离10000mm上限。不能宣称任意轮廓倒角减材，须核最终闭合CAD/STEP；无新schema/字段/P9.3来源/制造目标。联合验收状态见development-plan/validation，其它曲线圆角、其它曲线倒角与投影仍未完成，原CW连续切点失败历史保留于归档。
- 草图镜像由普通关系组合表达：同一草图line/arc/circle关于distinct line无限支撑轴复制，保留源/原约束/construction，副本新ID，不隐式fixed。line对应两端各一条symmetry；arc按实际有向参数0/0.5/1各一条symmetry，对应source/copy参数相同；circle用圆心symmetry加equal半径。symmetry三槽为source/copy/axis，value为空；保留源与轴变参后的真实求解。没有mirror约束kind；跨草图和point/ellipse/spline镜像未开放。
- 草图单曲线偏移使用普通driving `offset`，ordered `entity_ids=[source,copy]` 为两个distinct同类型line/arc/circle，`value`为有限有符号非零mm且abs≤10000，positions为空。line正值沿start→end左单位法向；circle/arc正值向外增半径、保持圆心，arc保持实际起角与有向扫角。源线和偏移半径须>1e-9，原实体/原约束保留、副本新ID，无隐式fixed；改源或value后用真实求解，不能按旧副本坐标声称完成。自动接角、多曲线轮廓及ellipse/spline偏移未实现，开放曲线须补齐闭合。
- 草图线性/圆周/矩形阵列使用一条普通driving `linear_pattern` / `circular_pattern` / `rectangular_pattern`，value/positions为空。`pattern.source_count=n` 为1–32严格整数；ordered entity_ids平铺源组n个和各副本组n个，全部distinct且存在、总数≤64、至少2n且整除n，数量含源且由组数推导，不另写count。每组对应槽必须同类型line/arc/circle，可混合源组；point/ellipse/spline及跨草图阵列未实现，其他约束不能携带pattern，三种参数形状必须与kind匹配、不能混用。
- `linear_pattern.pattern={source_count,step_mm:[dx,dy]}`：局部XY有符号有限步距mm，每分量abs≤10000，向量长度>1e-9；第k副本组平移k×step。`circular_pattern.pattern={source_count,center_mm:[cx,cy],step_degrees}`：中心是显式局部坐标、各分量有限且abs≤10000，不是实体引用；有限有符号角步距满足0<abs<360，正值局部XY逆时针，第k组绕中心旋转k×step，弧保持有向扫角。总跨度可超过一周，但任何两个组角mod360必须相差>1e-9度，不能产生重复方向；完整等分圆周用step=360/数量且不再复制末尾360°原件。
- `rectangular_pattern.pattern={source_count,column_count,step_mm:[dx,dy]}`：column_count为1–64严格整数，完整组数必须整除column_count，行数由组数/列数推导，不写row_count；至少两格，源为(0,0)，实体按逐行、行内逐列的row-major完整组排列。局部XY正交网格每格平移[col×dx,row×dy]；两个步距均有限且abs≤10000，列数>1时abs(dx)>1e-9、行数>1时abs(dy)>1e-9，单行/单列允许未用轴为0。矩形阵列不接受任意斜交步向量。
- 阵列创建保留源/原约束/construction，副本新ID，无隐式fixed。修改源/步距/中心/角度时保留旧副本ID，由preview和提交时的真实solver跟随；增量只给新增副本新ID，线性/圆周减量时移除末尾副本；矩形变更行列数须按(row,column)保留同一格的已有ID，按新row-major顺序重排，不可按平铺索引尾裁。新增格仅分配新ID，离开网格的格及所有引用它们的约束须同时移除。直接删除或修剪源/副本须移除整条阵列关系，其余几何保持独立。源与副本的实际line长度及其显式Length目标都须>1e-9，不能借残差容差接受坍缩；越界、分组/预算、冲突或CAD重叠/嵌套失败须保护原版本/工件。具体交互、STEP及验收状态以development-plan和实际工具结果为准，P9.5/P9.3整项仍未完成。
- extrude/cut支持单闭合轮廓，或XY/XZ/YZ中多个闭合非construction line/arc/circle轮廓，必须有效正面积、互不重叠且不嵌套。根extrude可得到一个零件内的多solid，后续加料仍须符合融合门，每个cut轮廓必须移除目标材料；hole只接受一个完整圆。revolve/sweep及loft每个截面仍只接受单闭合wire，sweep路径为一条wire。多wire作者来源保持untracked，不据此声明多体下游图纸/分析或稳定拓扑来源已验证；hollow/draft等仍执行原单实体/融合限制。
- `midpoint` 将一个参考point绑定到line/arc的实际参数0.5；弧中点不是弦中点或任意through点。`point_on_line`将一个参考point约束到line的无限支撑线，含延长线且不改变线实体，不固定沿线位置。两者point/curve引用顺序可换、value/positions均为空；固定错位或非法配对应失败，重复/蕴含关系须保留冗余诊断，不暗加方向。
- `concentric` 只连接两个不同circle/arc的圆心，不要求等半径，value/positions为空。`diameter`是单circle/arc支撑圆的正有限mm尺寸，2r=value且positions为空；radius↔diameter切换须乘/除2。未固定的圆心或弧起始/扫角仍保留DOF，radius5+diameter10报告冗余，radius5+diameter12或固定不同圆心报告矛盾。图纸直径仅开放既有唯一XY CNC单圆/单弧加弦目标并核实际STEP，Ø名义值与±mm公差幅度分开；同心不生成同轴度GD&T，多wire/非XY直径及构造参考关系制造目标尚未扩展。
- `horizontal_distance` / `vertical_distance` 是两个distinct point/line/arc实际参数锚点的局部B−A分量，finite0/负合法；positions默认(1,0)并在0–1，point忽略参数，circle无隐含点锚。交换引用要同时交换positions、取负value；保留原引用顺序，默认/换轴从实际锚点重算，不能abs或clamp0。另一方向仍可自由，重复/蕴含轴距保留冗余诊断；旧distance仍是正欧式长度。有限XY单闭合纯line CNC cut轴距公差须核solver参数点和同版STEP壁；0跨度仅索引，公差±mm幅度不随名义符号翻转。其他轴距类型可求解但不假称制造引线已映射。
- `symmetry` 仅约束两个实际锚点：有序A/B/basis三槽、无value、positions恰2默认(1,0)，point取位置、line/arc取实际参数点、circle专门取圆心不取seam且不等半径。basis仅point中心或line无限轴，不改变construction；同一line/arc可在A/B用不同t，basis distinct，旧kind仍要求unique。交换A/B需同时交换positions。每条2个mm残差但消耗真实rank允许的DOF，退化/冲突拒绝；图纸仅关系来源索引，不假称制造尺寸/GD&T或整曲线镜像。sub-confusion构造轴真实B-rep端点保留，独立STEP读者仍可能merge极小顶点，不开放其模型端点关联投影。最终API/browser/交付验证见development-plan。
- 参考尺寸用既有9尺寸kind的 `driving=false,value=null`，缺省driving=true兼容旧驱动；不能给fixed_point或关系约束设false。参考不进入求解残差/DOF/冗余，只从成功实际解的同版 `report.reference_dimensions[{constraint_id,kind,value}]` 读取；0欧式实测、0/负轴分量合法，角度保留既有有向主值/CQ sweep。不得写入客户端measured_value或用作者value/上次结果冒作当前量测，失败/草稿改变清值；切回驱动要合法当前目标。参考不作制造公差/GD&T目标，旁观参考不得破坏旧合法驱动尺寸资格。具体当前交互/STEP/PDF验收状态以development-plan为准，P9.3/P9.5仍整项未完成。


- `revolve`、`sweep`、`loft` 可添加实体或切除实体；切除必须明确同体目标，并通过真实 OCCT 与 STEP 检查。开放/退化轮廓或无材料相交时停止提交。
- 多个 `cut`、`hole` 或减材 `revolve`/`sweep`/`loft` 属于同一通道时，填写相同 `channel_group_id`。需要端口验收时，设置目标外部开口数量；每个端口用唯一 `channel_port_id` 绑定一个只产生单个外部开口的来源特征，并提供目标通径；有承口时同时提供目标承口直径和长度。读取同版 `geometry.channel_cut_connectivity`、`geometry.channel_external_port_count`、`geometry.channel_interface_dimensions`；端口/尺寸来源映射不唯一或通道操作含未覆盖的阵列/镜像时接受 `not_checked`，不要推断通过。所有结果仅验证 CAD 几何，不代表制造公差、流量、密封、耐压或符合某个产品标准。
- 装配配合先用 `list_assembly` 核对实例与双方有效 Datum，再添加 point/plane 重合、同轴、距离或角度 mate。求解时必须由用户明确锁定锚点；不要替用户假设哪一个实例固定。只有残差通过且局部 Jacobian 满秩时才写回位姿；欠约束、冗余或冲突必须保留全部原位姿并如实报告。Mate 只定位初始装配，不等同 Chrono 的运动关节；机构运动仍需定义 `Project.joints`。
- 只在用户要求、现有部件接口或明确的载荷路径需要时添加螺柱、螺钉孔、PCB 支撑、定位销、通风口、筋和开槽。电子设备壳体模板不能证明当前产品包含电子器件或需要螺钉。
- 用户提出免工具拆装、卡扣、弹片或 snap-fit 时，采用卡扣闭合；不要同时保留不再需要的螺钉柱。螺钉闭合、压配、铰链或密封各自解决不同问题，不得互相冒充。
- 用户没有说明关键连接方式，且不同方式会改变操作、安全或制造条件时，只问一个聚焦问题；否则选择可逆的起始结构，并把连接与尺寸假设标为未确认。
- 删除用户已有特征需遵守服务端授权和编辑器确认。对新建项目中的模板特征，不得把模板默认值说成用户确认的设计意图。

## 本项目的卡扣映射

- 只使用 `get_capabilities` 返回的 `snap_fit` schema：`side`、`position`、`beam_width`、`beam_thickness`、`beam_length`、`hook_depth`、`hook_height`、`hook_overhang`、`clearance`。每个卡扣显式依赖当前 `shell` 和 `lid`；当前 CAD 支持 front/back 两侧。
- `snap_fit` 会在盖板上生成卡钩，并在箱体侧壁切出配合扣位。上盖的坐面间隙与卡扣横向间隙分别表达；不要将螺钉孔、定位销或平盖误报为卡扣。
- 卡扣数量和位置应结合产品长度、宽度、开合方向与壳体可用直壁分布；没有载荷资料时将它们标为几何起始方案，不声称保持力已验证。
- 每次相关变更优先一次 `apply_design_changes`，随后核对真实 OCCT 实体及同版检查。`snap.geometry` 只说明卡钩/扣位几何存在且没有实体干涉；`snap.retention` 不计算梁挠度、装配力、疲劳、蠕变或循环寿命。
- 本项目的横向挂钩会触发 `molding.direct_pull` / `molding.side_action` 检查。对注塑设计如实报告侧抽、可收缩型芯或分型面需求；不得为消除检查项而隐藏特征或宣称已经通过模具审核。

## 交付边界

使用已支持的特征、单位和参数 schema，不生成工具不支持的 CAD 字段。检查结果绑定当前版本；精确实体有效不等于装配保持、强度、材料选择、密封或注塑工艺已验证。缺少资料时保留为未验证，并说明解除条件。

- 草图两有限line共享角普通几何圆角复用上述倒角全部严格共享点、construction、支路、退化和预算门；有限半径>1e-9mm，两线各退让r/tan(θ/2)且小于源长，新增第一切点到第二切点的普通小arc，through在内角平分线靠角一侧。源ID/方向/另一端保持，先确认删除全部linked约束，取消/Esc保草稿，图纸非法遗留引用422保版。核三点拟合圆心/半径与两端切向，退化/不确定直接拒绝；无driving半径、新字段/API/制造标注资格或稳定来源，后续变参不自动保圆角，最终闭合和材料以真实CAD/STEP为准。其它曲线圆角仍未完成，原CW链的现行状态见开发计划。
