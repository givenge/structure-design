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
- P9.3 的 `source_keys/source_status` 表示经 CAD 生成历史证明的来源；新选择的来源 key 由服务自动捕获，不要编造、删除 key 或改用指纹绕过 ambiguous/missing。已追踪的单轮廓拉伸/旋转、截面和路径可追踪的扫掠、可证明作者贡献的放样及固定 STEP 来源可按唯一身份跟随修改，选面与正 Z 拉伸自动顶面抽壳的保留面/偏置面/开口环带身份分开，下游可随厚度/拉伸高度变化，旧整面不能改绑环带；stock/sheet_blank 的盒体面/边和 shell 根体内外面已有真实模板角色来源；独立盖板、配孔、密封槽、定位销和卡扣/切窗已有局部作者角色；盖板主轮廓绑定 lid/shell 创建身份，附属作者互不替代，槽分裂底面仍 ambiguous，圆缝不伪造唯一边。孔柱自身外体/内孔侧壁与环形端面已有真实角色，来源绑定boss/shell创建身份；顶面Datum按现有source_plane保留面内坐标并跟随高度，曲壁不能创建平面Datum。筋肋自身与下壳定位配合孔已有真实作者角色，分别绑定rib/shell与shell/lid/本locator创建身份；尺寸修改及JSON可按唯一来源跟随，分裂/合并/复制保持歧义。孔底PLANE基准可随深度/高度跟随，曲壁及底部圆边可作B-rep图纸；拔模筋肋侧面实际为BSPLINE，平面基准明确missing/不再是平面，有几何消费者则回滚，回零拔模后须显式重选失效基准。前/后壁opening已通过原YZ截面的真实X向Prism、平移/切除建立自身/shell作者角色，最终Lower/Upper和沿X的Bottom/Top四壁可唯一跟随；Inner/Outer工具面正常消失，交线按原切除事件历史证明。基准/浅孔只按法向与平面距离跟随，保留用户面内坐标；side跨墙图纸点跟随不代表新的面内附件。分裂、共面合并/复制不唯一时保护消费者，删除/同ID重建不继承作者。法兰原六段弧线截面的弯面/直壁/Tip/Root及板边轴端帽已有真实角色，来源绑定自身和实际sheet_blank创建身份；Root融合消失，曲弯面不能创建PLANE Datum，分裂/共面合并/复制保持歧义。法向反转沿用原框架旋转/离面距离恢复，不是新的实体附件。原生板禁止混合其它原生根，native/targeted板API仅支持flange/sheet_cutout；Datum浅孔只是低层primitive CAD证据，不执行未支持的公开hole。附着sketch来源失效后保留诊断、编辑返回409；CAD worker明确拒绝targeted板的extrude/cut/hole，不可将忽略当成功。CNC口袋底/侧壁与沉孔drill/counter圆壁及环形台阶已建立显式作者角色，来源绑定实际stock创建身份或校验后的STEP摘要/import/node/unit，参数不进入身份；同尺寸换源或同ID重建不得继承旧来源。原生stock仅支持pocket/counterbore，真实Datum孔消费者使用现有targeted CNC草图切削，不扩大原生API范围。刀径/刀长/壁厚检查仍可能fail且CAD有效，来源跟随不等于CAM或制造通过。板切孔工具自身已按实际sheet_blank创建身份及hole/slot角色建立来源，孔圆壁/槽直壁及圆角壁/竖边可按唯一身份跟随；透切工具端盖/端盖边消失，板上下孔口边共享Generated身份保持ambiguous，即使当前版本selectable也不得新建关联标注。槽PLANE基准/未消费草图仅按平面法向距离恢复，源失效则保留invalid/诊断与后续编辑409。板API仍只支持flange/sheet_cutout，不能把槽壁Datum当公开浅孔能力。共享轮廓拉伸/切除/旋转已通过实际修面历史保留外边作者，内部共享边消失；多作者同目标必须保持ambiguous。材料重建不一致时保留原几何且不授予来源。共享扫掠截面也已复用实际修面外边作者，内共享边消失；路径仍须可追踪，原模式不变。旧raw共享截面重复内部壁会使Boolean/classifier不稳定，几何等价须核真实STEP材料和分类，不能仅看体积。修面含内孔时保留原raw sweep且不授予来源，STEP非法应失败，不得改成外线框实心体；内孔扫掠仍未验收。共享放样已按正式Vertex/ReShape作者后代及本次实际solver wire顺序装配，并修复纯内部重复膜面；两/三截面smooth/ruled的STEP材料、面边目录和API/图纸已有阶段验收。内部作者消失，合并轨迹ambiguous；变参/作者map顺序、创建身份与同进程缓存已验收，历史STEP字节保持。未知曲线上下文或mixed作者不得授予身份，ValueError可保留原有效loft/untracked，其它内核或有效性失败仍原子拒绝。不得按curve指针、bbox或采样点猜作者；solver wire只确定顺序/方向。重合路径、仅solver容差焊接及多段修面替换仍待扩展。基准和图纸的恢复/失效以最新 geometry 与 diagnostics 为准；历史分析不会自动换绑到新修订。内部CAD已追踪模板/Prism/Revol作者Vertex及真实修改历史，公开kind现为face/edge/vertex；只能从当前真实Vertex或唯一父边的已证明派生点创建关联point Datum，服务捕获source_point_mm，参数重算保留用户局部偏移和rotation。无来源圆缝、重复点、消耗或作者重建不能靠省略key/改status复活；单点不推断方向。顶点图纸仅linear且须同版STEP唯一匹配；边端点/圆心只从当前edge.derived_points明确选择：父边和点均须unique，端点保存实际Vertex key，圆心限定解析CIRCLE，圆缝不是端点；来源字段以当前契约为准，不以坐标排序/弧质心/采样点编造身份。派生point Datum仍只作点，linear位置PDF须同版STEP证明；完整多点构造尚未完成。
- P9.5 当前草图参考 `point(position)` 始终 `construction=true`，支持 fixed/coincident/distance/两轴距离/midpoint/point_on_line/symmetry，不生成轮廓。`tangent` 只连接第一 line/arc 的终点和第二 line/arc 的起点，至少一个为 arc，要求端点重合与有向 G1 连续且不接受 value/positions；槽形使用现有两线两弧组合。完整圆相切、椭圆、样条、修剪/偏移和模型关联投影尚未支持；三点圆弧不能求解为零角、一周或多周，完整圆须使用 circle。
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
