# 结构设计平台：架构与实施边界

## 当前开发方向（2026-10-21）

新的实施顺序、依赖与勾选状态以 [开发计划](development-plan.md) 为准。项目处开发初期，只维护一套当前 Project 模型和接口；模型直接随开发演进，不提供旧 API/设计 JSON 读取转换或双写。`current_version` 表示同一项目中的设计修订号。用户已确认通用机械零件与运动机构、四工艺同批交付、刚体动力学与线弹性静力、STEP输入和小团队私有部署。

项目只保留一套随开发直接演进的 Project/API 契约，当前 API 路径为 `/api/v1`、设计 JSON 为 `schema_version: "1.0"`；早期只读原型已移除，不维护兼容层。参数化根特征仍按项目工艺生成；STEP 混装支持零件级工艺/材料快照、版本化 BOM、CNC 顶面腔槽/沉孔与单件 STEP、FDM 定向单件 STL，以及显式平板和折弯来源驱动的钣金法兰与零件 DXF。未创建相应原生特征的工艺规则明确为未检查。

P9.6命名参数与尺寸绑定保存到同一个Project快照。`expressions.py`用有预算的语法树解释四则运算和单位维度，禁止代码执行；命名参数和显式`${feature:ID.field}`/`${sketch:ID.constraint}`绑定共用一个带单位的依赖求值器，联合循环拒绝。`set_named_parameters`和普通源尺寸修改在服务层单项/原子批次结束后求值、重验数值/草图字段并标记消费者及现有DAG下游重算。数值引用不改变跨零件几何依赖或归属。CAD/规则/导出继续消费已解析的数值，不另建几何管线。Project加载只核公式与数值一致，不能静默改尺寸后复用旧几何。前端只编辑表达式与绑定，结果由服务端返回，复用既有CAS/草稿命令历史。直接跨尺寸引用已完成真实CAD/API/browser子阶段验收，历史顺序与回滚沿下述入口编辑，边界见[命名参数契约](contract.md#命名参数与尺寸绑定p96)。

P9.6特征抑制/恢复沿同一Project、工具批次与CAD重算链实现。`Feature.suppressed`默认false并与suppressed状态一致；`active_features`只筛选当前参与构建的特征，完整参数、ID/创建身份、依赖、目标、来源与锁仍保存在快照。`suppressed_definition_ids`识别被抑制根体及split输出，`inactive_definition_ids`另加入活跃Boolean消耗的刀具根体和split目标根体；定义、材料快照、基准和实例ID/位姿保留，以免状态切换丢失人工编辑。几何、BOM、检查、动力学刚体及零件级输出只使用活跃实体。活跃依赖/目标、直接尺寸表达式、投影/交线及有效拓扑基准、关节/配合、B-rep标注消费被抑制来源时明确拒绝；不自动替换关联。被抑制参数仍可合法编辑，恢复必须通过实际CAD，失败保留版本和工件。无STEP导入且全部原生特征被抑制时，geometry为null、assembly/checks为空，几何导出409。前端动作复用权限、暂存、撤销/重做及刷新恢复，数值来源选择排除草稿中被抑制来源而保留绑定目标。P9.6各子阶段与部署验收分别记录，详见[抑制与恢复契约](contract.md#特征抑制与恢复p96)。

P9.6历史插入/重排复用`create_feature.before_feature_id`与`set_feature_order`，不增加另一套Project或几何管线。数组保存优先顺序；worker每轮只取第一个ready特征，孔/圆角/倒角按实际顺序执行。服务层在插入/重排时校验显式与所用隐式几何来源先后，保留身份并重算最早改动之后的全部特征，AI仍受锁保护。数值表达式预求值与几何历史独立；详见[历史顺序契约](contract.md#特征插入与顺序p96)。

当前 JSON 作为便携设计输入导出，STEP 源文件以内嵌内容和大小/SHA-256 关联；不携带服务端几何、检查或历史记录。导入只接受严格校验的当前契约，在独立暂存目录用真实 CAD 重建后，以调用账号为 owner 保存成新 v1 项目，再基于该修订生成检查与 BOM。来源校验、CAD 或原子保存失败时清理暂存结果，不触碰来源项目或写入半成品。

动力采用独立 Chrono worker，网格/静力采用 Gmsh/CalculiX worker，和 CAD 一样使用冻结输入、独立输出目录、状态与来源版本。独立求解器真实启动和数值算例是 P0/P5/P6 的验收门槛；官方接口存在不算验收。小团队继续 SQLite WAL + 单调度器 + 私有文件卷，重计算按资源排队。

迁移前先验证项目库备份和恢复；数据库结构版本与设计JSON/CAD协议版本分开管理。P0 备份/恢复与迁移、CPU 独立求解器基本算例已验收，求解器 Linux amd64 用户态经 Rosetta 执行，原生目标服务器仍待 P8 验收。

P1.1 曾试验另一套只读领域模型；该原型不属于产品要求。新功能沿当前唯一 `Project` 模型演进。P2.1/P2.2 已接通草图、通用实体特征与真实 CAD 重算；P2.3 已为当前 CAD 来源接通重复实例、局部位姿和静态装配检查；P2.4 已接通真实 STEP 导入；P2.5 已提供装配/特征树、参数和位姿编辑及视口平移预览。P4.1/P4.2 在注塑模板中加入正 Z 拔模壳/盖/筋/柱、自动盖孔、壳壁定位销孔和盖板定位销、可选密封槽、简单悬臂卡扣/扣位窗口；检查螺钉与定位销几何配合、壁筋厚度关系、正Z直抽和侧抽冲突。螺纹强度、卡扣保持力、密封、材料适用性和模具可制造性仍未验证。P4.3 已接通空白 CNC 项目的矩形毛坯、顶面腔槽/阶梯、通盲孔和沉孔，以及基础刀具刃长、内角和孔边距检查；当前仍未接入装夹、切削参数和刀路碰撞。P4.4/P4.5 已接通恒厚板、90°圆柱弯曲法兰、板面孔槽与角部避让，以及根据匹配的来源 K 因子生成同版毫米 DXF；来源真实性、回弹和成形极限仍未验证。P4.6 可选打印轴向并以其定向 STL，按用户输入的设备体积和阈值检查已知参数化壁厚/细节及向下网格面；支撑不自动生成，薄区/悬垂分析不等同切片器。

注塑下壳的长宽保持最大外包络，正角内外壁向顶部开口扩大，水平壁厚恒定；盖板、定位、侧开孔、卡扣和STEP图纸跟随该实际壁位置。圆角在底部消失的过渡范围明确拒绝，几何失败保留旧版全部工件。修正仅更新shell构造及其消费者，柱/筋的共享拔模构造保持各自方向；见[壳体几何契约](contract.md)。注塑下壳消费者与失败保护已完成定向验收。FDM 布尔拆分在首次生成修订即提供零件出口，见 [FDM 首次出口回归](validation.md#2026-11-24boolean-split首修订fdm出口)。

视口剖切使用显示网格求交并只对闭合环生成中性三角封口；开口或非流形截面跳过封口。此图层仅为显示辅助，不回写 CAD/B-rep/文件导出或分析输入。

CAD 预览按精确 B-rep 面/边/顶点生成显示映射；`reference_id` 继续绑定当前修订、零件与几何指纹，mesh 序号不作为拓扑身份。P9.3 在此之外增加 `source_keys/source_status`：单轮廓拉伸/旋转由草图实体、特征/草图创建身份及 OCCT Prism/Revol 的生成角色播种，Boolean、圆角/倒角、选面抽壳、拔模和实例变换按 OCCT Modified/Generated/IsSame 历史传播；导入来源固定在经摘要验证的 STEP 文件/节点内。来源分裂、合并或复制引发歧义时不就近匹配，新关联也不能把已知歧义降级为旧指纹。基准、选边/选面特征及图纸记录经服务器验证的来源 key；重算在构建下游草图前恢复基准，并在最终实体再次检查。唯一来源可跟随参数变化，已追踪来源失效且有几何消费者则整个修改回滚；无几何消费者的基准/配合置失效，图纸保留旧修订索引并报告影响对象。唯一来源面不再为PLANE时按CAD恢复结果报告missing及非平面原因，保留失效/回滚保护；失效基准不会因来源重新平面化自动复活，须显式重选。历史快照/分析不重写。尚未提供来源历史的几何保持 untracked，旧引用仍限保守的指纹路径；未追踪模板基准沿用原有冻结位姿几何并标 invalid/提示重新选择，禁止新增下游引用，不能宣称全部特征已获得稳定命名。

派生点保留父edge引用，端点以实际唯一Vertex来源key选择，解析圆心来自BRepAdaptor_Curve.Circle.Location；闭合边缝不作端点。作者邻接身份原本碰撞时，仅在所有实际相邻边与作者有唯一Curve/完整Range/Location对应后，以BRep_Tool.Parameter证明first/last角色；已唯一的旧来源key保持原字符串。重合/未知作者仍拒授，不能通过坐标排序或edge方向获得身份。

CAD生成同版derived_points，服务共用角色/key选择器验证point Datum与linear标注；恢复先核父边再核点属于该边，保留可信局部偏移和旋转。视口明确选端点/圆心并显示点标记，使用当前描述而非上传选点坐标，沿用原生bbox支点和导入祖先变换。PDF核同版STEP父边及实际点，投影包含完整实体与材料之外的圆心；任一来源失效保留诊断与旧索引。


模板来源阶段已覆盖 stock、sheet_blank 与 shell 根体。盒体六面来自 MakeBox 的显式面 API，边按两个真实相邻角色面播种；外壳由显式创建的四条直边及可选四条圆角边，通过 Prism/ThruSections 的端盖和 Generated 关系建立内外体角色，再经有历史的平移与切除得到实际壳体。角色包含特征 ID、类型和创建时间，内腔与外体分开；同一角色可随尺寸、圆角和拔模算法切换保持，圆角消失则 missing，兼容分片/合并及复制不能唯一时保持 ambiguous。边的身份只取真实面交集，seam、未证明相邻面与顶点/派生点不伪造唯一来源。定位孔、卡扣切窗和导入件钣金模板的复制/切孔沿用同一历史传播。stock/sheet 的现有操作限制不变；钣金切孔的hole/slot工具也已播种实际blank作者角色。法兰沿用六段原弧线截面，通过带板边方向的Prism生成OuterBend/OuterWall/Tip/InnerWall/InnerBend/Root和起止Bottom/Top角色；弯面为实际CYLINDER，直壁/端盖为PLANE，Root融合到板体后消失，分裂/共面合并及复制保留歧义。来源绑定法兰与实际sheet_blank创建身份，合法native/targeted板的局部上下文取实际blank，原融合事件作者保持。原生板不能与原生壳/毛坯根混合；板API仅支持flange/sheet_cutout，不存在合法Datum浅孔几何消费者，附着sketch失效后报告诊断并拒绝编辑。CAD前置校验也拒绝targeted板的raw extrude/cut/hole，避免未支持特征被忽略后假成功。基准沿用法向旋转/平面距离恢复：同法向保持原面内位置，反转法向按原框架旋转位姿，不能理解为新的实体附件。前/后壁开口已按原四边YZ截面建立Lower/Inner/Upper/Outer角色，真实Prism沿X方向后经有历史的平移与切除传播；来源绑定opening/shell创建身份，尺寸和侧选项不进入身份，原Boolean事件作者保持。正常穿墙后Inner/Outer工具面消失，最终四壁为Lower/Upper与沿X的Bottom/Top端面，新交线只按真实Generated历史证明；分裂、相邻共面合并及复制保留歧义。基准仍只随平面法向/距离恢复并保留用户面内坐标；开口跨墙侧切换时图纸点可跟随，但不构成新的面内几何附件。筋肋使用同一矩形Prism/ThruSections角色并经有历史的平移与下壳融合，来源绑定自身/shell创建身份，参数和轴向尺寸不参与身份；拔模侧面及四条连接边实际为BSPLINE，不能伪装为PLANE/LINE。下壳定位配合孔以显式圆柱端盖/侧面角色及平移播种，来源绑定shell/lid/本locator创建身份与hole角色，保持原切除事件作者、真实圆柱半径/深度和配合保护。孔底PLANE基准可随深度/高度跟随，曲壁与底部CIRCLE边可作B-rep图纸；圆缝不伪造来源。孔柱外体与内孔使用显式圆柱/圆锥端盖和侧面角色，经真实切除、平移与下壳融合传播；来源绑定自身及shell创建身份，无关孔柱重建不影响其来源，尺寸和拔模算法切换沿用同一角色，圆缝仍不伪造作者边。独立 lid 使用同一主轮廓角色，配孔及定位销来自 MakeCylinder/Cone 的显式端盖/侧面，密封槽来自外/内作者 wire 的环面 Prism，卡扣与切窗保留各组件的真实角色及融合歧义。主轮廓绑定 lid/shell 创建身份，孔/销/卡扣只追加自身作者；缓存包含各连接参数及创建身份，独立 lid 的最终基准从其实际形状恢复。尺寸/位姿变化与 JSON 继续编辑已有真实 STEP/基准/图纸回归；槽分裂底面时保留 ambiguous，历史文件不重写，不能宣称全部模板来源已完成。

CNC pocket复用显式直线/圆角轮廓Prism的Bottom/Top及各侧壁角色，counterbore的drill/counter分别使用显式Cylinder角色，经有历史的平移/融合与原切除事件传播。来源绑定实际stock创建身份或经文件大小/SHA/单位/实际节点校验后的STEP摘要、import ID、假定单位与node ID，内部source_origins只随实际source_shapes建立；同一身份进入工具缓存，保留原target bbox位置计算。缺少真实stock或STEP目标时在缓存前拒绝，不能忽略特征后返回success。参数不进入身份，分裂/共面合并/复制仍歧义；原三轴加工、刀具及壁厚规则不变。原生stock仍只允许pocket/counterbore，合法Datum孔几何消费者使用targeted CNC已有草图切削。最终唯一基准恢复后同步未被几何特征消费的有效草图框架；失效/歧义或原先无效的草图不由此复活，几何消费者仍在其实际构建阶段校验框架。

钣金sheet_cutout按hole/slot区分工具角色，分别复用Cylinder或显式轮廓Prism，范围绑定自身/实际sheet_blank创建身份；沿用原-EPS与thickness+2EPS平移透切。原native/targeted cut事件、blank局部参数与依赖缓存保持，缺少实际STEP目标或native blank在缓存前拒绝。孔圆壁、槽直/圆角壁及竖直壁边可唯一恢复；工具端盖和端盖边在透切后消失，上下板孔口边共享真实Generated来源而保持ambiguous，不能将当前版本selectable外推为跨版本来源唯一。槽PLANE基准与未消费草图按原source_plane政策跟随；板API仍仅flange/sheet_cutout，失效附着草图报告诊断且后续编辑409。领域图、CAD与服务仅从实际sketch/profile/path/section字段识别草图消费，不把side/shape等同名字符串当引用，真实跨零件Datum消费保护保持。

旋转来源使用真实 Revol 的 FirstShape/LastShape/Generated 关系。整周首尾边若重合保留全部角色并标 ambiguous，端面消失则 missing，轴上退化边与非作者定义的圆缝不生成虚假唯一身份；几何仍由有效性和 STEP 回读验证。拉伸/旋转共用作者边焊接映射；单轮廓的共享作者边通过原ShapeFix_Shape和ShapeFix_Face共用的ShapeBuild_ReShape恢复，只有Apply后属于最终面Edges的真实成员才播种来源。内部共享边被修面消耗后没有后代；多个作者映射同一目标保留全部key并标ambiguous。CAD先核对重建面与原solver面双向面积差，材料不一致时保留原配方且untracked；该比较不用于来源匹配。多段修面按下述有限接入规则恢复；其余未验solver焊接和重合路径继续untracked；扫掠截面复用同一修面历史；含innerWires时CAD保留原raw配方/untracked与STEP保护，来源primitive明确拒绝，不能只取outerWire而添加材料。内部_members/resolve现纳入Vertex以沿原IsSame/Modified/Generated、clean/copy/transform/subset传播；Prism/Revol为至少两条不同实际作者边相邻顶点的FirstShape/LastShape播起止角色，整周重合保留歧义。模板角点按全部实际相邻tracked edges角色播种，未知相邻边和圆缝不授予角点身份；公开schema/视口现已接入实际Vertex，关联point Datum按唯一来源恢复局部偏移；边端点/解析圆心已沿父edge与实际Vertex身份接入，完整构造关系仍待扩展。

多段修面将真实ReShape返回的Wire/Compound解析为最终Face成员，保持原作者ID，不建立segment ID；仅1保留段仍保存分割标记，新分割点须有原作者Curve/Location和原Range端点参数证据才可播种Vertex。所有来源调用者逐实际Edge读取Generated，多个后代共享key并保持ambiguous。建面默认隔离Copy且复用原作者别名，避免MakeWire/FaceFix修改作者与solver。原生SplitEdge缺参数一致性时，只对完整解析LINE/CIRCLE pcurve修复，要求3D/surface handle与location、全区间pcurve支持、有限trim和公差不变，否则拒绝。公共单轮廓Prism的invalid原始面回退要求真实多段后代及valid无孔Face，并以整个有效的原solver STEP平面材料参考核标量/双向有效面积差；参考复合体仅作材料校验，不建实体或授来源。原raw Solid仍invalid不作Boolean基线。冻结样件的公共cap/盲孔/图纸、JSON/历史与STEP已验；低层Revolve/Sweep/Loft/Template调用者已验，不外推其它公共组合，见[当前验证](archive/validation-p93-20261110-11.md#2026-11-10p93多段修面来源与公开消费者正式接入)。

扫掠截面通过_profile_face真实修面外wire及作者映射构造，路径沿用原作者边焊接映射，保持现有 MakePipeShell 的非 Frenet、transformed、Add(false,false) 与实体化参数。截面边和路径边各自 Generated 的真实拓扑交集定位侧面，截面作者顶点和路径边定位轨迹边，路径作者顶点和侧面定位中间截面边；只有同一个 TopLoc 上的 IsSame 成员才能播种，编号/几何近似不参与命名。开路径的 FirstShape/LastShape 端面及其与侧面共有边带独立角色；闭合路径返回的 Wire 不伪造端面或端边。来源包含特征、截面、路径创建身份；尺寸/路径编辑和 JSON 下游已验收，路径拉直后统一面保留全部贡献并标 ambiguous。圆 seam 不算作者顶点；共享截面的内部作者边经修面消耗后missing，外边及端盖/轨迹来源按实际Generated关系保留。路径重合或仅solver容差可重建闭合/连通关系时，保留原求解wire并保持untracked。旧共享截面raw实体含重复内部壁，原始跨对象Boolean和classifier可能不稳定；修后截面须以真实旧STEP材料双向差与实体分类验证，不能只比较体积。

放样沿用ThruSections实体化和默认兼容参数；平滑面按所有截面作者边的真实Generated贡献集合命名，直纹结合非末截面GeneratedFace的出站段区分。相同集合的多个分片标ambiguous，缺少出站关系的段保持未证明状态；圆seam不作为作者顶点。首尾端盖及截面边只依赖feature与自身截面创建身份，无关截面作者替换不使它们失效；平滑重建后的端盖边用生成侧面边与对应端盖边的IsSame交集恢复。端面基准/孔/图纸随高度、截面半径及JSON编辑已验收；自身作者替换时保留missing或回滚带几何消费者的修改，历史文件不改写。其它模板工具与完整来源范围仍待扩展。

共享放样仅在face_profile作者门后构建独立_loft_profile_wire：ConnectWires提供真实Vertex map，规范FORWARD的ReShape替换必须产生IsSame/Modified作者后代；本次实际未放置solver wire只提供完整曲线context、trim和location的一对一装配顺序/方向。原solver Wire.combine和作者单边wire重连的遍历不同，三截面smooth曾有真实材料差，现已按实际solver顺序修复并经独立旧STEP双向差验收。各截面_profile_face实际外边作者区分retained/discarded；仅纯discarded贡献的内部Generated膜面Remove，端盖FaceFix须保持双向材料面积，Sewing按正式Modified/ModifiedSubShape传播来源并保留多输入合并歧义。零free/multiple edge、单shell、valid实体和体积有运行时保护，最终实际面/边与STEP一对一由真实产品测试验收。未知/多匹配或mixed贡献的ValueError只可回退到通过实体有效性及真实自交检查的原loft/untracked；shared raw-loft fallback须通过BRepAlgoAPI_Check的self-intersection门，非法则invalid_solid并原子拒绝，不能以BRepCheck-valid或STEP字节相同伪装成功；loft构建阶段的其它kernel异常或候选_valid失败仍geometry_failure，原有效项目及工件保持；_authored_edges材料授权门沿用异常时拒授来源并尝试原配方的规则。全局_profile_wire的默认构建路径与solver-only焊接授权门保持。共享作者材料门、截面retained/discarded分类和端盖材料验证使用Copy(copyGeom=False).Modified的唯一Edge副本；副本必须保留Curve.This、完整Range及Location，避免MakeWire原地更新原作者/solver顶点。作者输入按sketch.entities的显式声明顺序读取，字典顺序不影响来源。最终线框还须通过WireExplorer完整成员、实际方向及Vertex端点IsSame连接组验证，Closed/isValid不能单独证明连通。

三/四截面四LINE solver-only loft采用原solver顺序的正式Vertex/Edge历史，保原Q与原曲线trim；只读native_plan和独立legacy非破坏材料门通过后才提供来源。step_export统一model/CNC/static required-part出口，正式Copy保护原Face flags，实例位置沿正式Transform/history烘焙，再在实际world basis上规划；完整native writer binder映射不按几何猜匹配。required Q按实际格式选择默认或长度受控bounded-17，所有requirements参与绑定；目标副本恢复world Q后再验exact Q、公差与归属，严格失败原子保护。平滑step_chart按实际degree4/6/11 PCurve构建单调UV重参数化及有全域error bound的inverse；cubic轨迹/[1,3]微有理曲面的degree9/10双span采用分段Taylor Surface11/12与inverse9/10。STEP副本的近似、实际缓存、量化与求值全计原1e-9mm预算，原native的Q/poles/weights/trim保持；不声称近似表示的全部点集数学精确相等。typed EDGE_LOOP仅循环起点改变以避免固定reader漏装direct PCurve。finite孔/切沿正式非破坏Boolean/history传播而保原BSP支撑；默认Boolean仍沿原清理行为。未知来源继续untracked，完整公共/browser/实际下载的当前证据见开发计划与validation，不把有限证据外推任意曲面。

选面和自动顶面抽壳使用真实 MakeThickSolidByJoin 历史及统一面的后续历史，保持现有偏置容差/求交/圆弧接合参数。保留原面沿用其身份，偏置面由 Generated 建新身份；被移除开口面的 Modified 环带用独立角色，不继承旧整面选择。自动顶面仍限正 Z 拉伸，先抽壳其来源实体，再经有历史的切除/融合保留已有加料特征；无其它修改时直接使用抽壳结果。来源包含操作创建身份，内底面基准/孔/图纸可随厚度和拉伸高度变化并经 JSON 导入继续编辑。分裂/合并保持歧义，非作者定义的圆缝及无顶点来源的球面接合保持 untracked；其它模板工具及顶点来源尚未完整覆盖。

拓扑指纹和预览中点的曲线采样使用 CadQuery 的归一化弧长比例，图纸候选方向也沿用正确比例。修正采样会改变旧指纹：具有可独立恢复的原生来源身份时可重建，无可用唯一来源时明确拒绝或降级为图纸来源索引；不重写历史快照、不加旧错误算法适配。STEP 来源 key 本身含文件内几何指纹，旧 key 也可能消失，不能仅因文件摘要相同猜测换绑。旧保存几何在真实重算前保持原快照，元数据保存不冒充采样修复。

Edge签名的长度、采样/fallback和Edge/Face包围盒保六位小数，仅在一个输入ULP及乘法半ULP的half-bin范围内统一nearest-even舍入，避免原样STEP极小浮点差跨舍入阈值；巨大/非有限值沿原策略。它不授来源、不改变实际点基准恢复、Face中心/法向或Vertex描述。重复签名仍不可选，旧无来源指纹不猜测迁移。

同版图纸的STEP边候选保留实际raw表示、严格单span/degree1/two-pole非闭合有限BSP的LINE表示，以及原有正式Bezier转换。每种实际表示同时保留其自身旧`round(length, 6)`诊断别名，历史JSON与STEP不改写。Face逐边从同版edge fingerprint目录唯一选择实际候选，不枚举边界组合；缺失、多解或旧修订仍只列来源索引。这些别名只恢复同版图纸的实际目标，不生成作者或跨版本来源身份。

基准额外保存定义局部坐标中的来源平面方程 `source_plane`，服务从当前真实面及对应版本实例位姿取得；批量修改保留原实例快照以免混用旧几何与新变换。更新时传递来源平面变化并保留用户的离面距离、倾角和面内旋转，切孔导致面质心改变不会使草图漂移；同次构建各中间态共用初始恢复基线，避免旋转累积。缺少旧来源方程的早期记录明确提示其对齐限制。CAD 的 `datum_recoveries` 是受校验的内部协议结果，服务复核当前真实引用后更新基准，再从公开 geometry 中移除该内部载荷。

共享基准写入按实际依赖条件重算：任何引用该Datum的Sketch（含无实体消费者），以及同owner的pattern.datum_id、draft.axis_datum_id/neutral_plane_datum_id；独立工具和batch共用判断。仅名称或无引用基准保持元数据路径，失败仍原子保版/工件；不得给旧坐标或STEP只重签新版本。

真实 Vertex 的签名使用六位局部预览精度的点位置，kind 与版本参与 reference_id；重复位置不选择，不以坐标近似授予跨版身份。STEP 顶点来源绑定已验证文件摘要、import/node/unit 与文件内指纹。point Datum 的可信 source_point_mm 由服务逆实例变换捕获，CAD 按原始基线的新旧局部点差恢复 translation 并保持用户 rotation，服务再核最终来源；点基准缺 key 或可信旧点位置则明确失效。JSON 初始化保留用户位姿并重新捕获真实点，不采用上传点移动位姿；同绑定编辑仅在原基准 valid 时可保留来源，失效圆缝不能借修改 status 复活。视口真实点遵守像素尺度选择、遮挡/隐藏/爆炸/剖切；图纸只对同版STEP唯一顶点生成 linear 位置标注，采样点不作为Vertex或派生点。

模板来源播种在单次调用内缓存每个面的Edges和每条边的Vertices，沿原成员次序完成相邻来源判定；没有跨构建缓存，不改变角色、未知贡献者或歧义保护。真实模板来源及最终公开目录逐项等价，重复拓扑遍历的成本由调用预算回归保护。

装配配合和动力学锚点使用与真实 CAD 相同的坐标映射：关联原生基准以同版 local_bbox.min 为旋转支点，位置为 o+t+R(p-o)；手工原生基准保持既有实例原点约定，导入基准沿节点和全部祖先位姿变换。缺少同版有效几何或原生支点时拒绝求解；方向合成实例与基准四元数，动力学再将 mm 转为 m。映射不修改输入基准或实例。

JSON 导入在新项目 v1 重建几何；已有选面/选边特征通过 `topology_origin` 保存原项目/修订上下文，原引用指纹和选择版本保持原值，避免要求已被圆角消耗的边出现在最终实体上。来源上下文不免除实际 CAD 唯一解析；重新选择清除该上下文，参数修改和连续导入保留。导入基准位姿不受文档中的旧来源平面/点控制，服务内部初始化要求从实际重建结果捕获参考几何。草图更新复用统一变更入口并保留存量创建时间，保证普通更新不会改变来源身份。

四直线单轮廓的 solver-only 焊接 extrude/cut 复用 FreeBounds 实际 Vertex map、ReShape 作者后代及正式 Prism 历史。多输入焊接 Vertex/轨迹保持 ambiguous；端盖、侧面和端边独立授予唯一来源。只在该路径内，对不再 IsSame 原作者的新直边用 BRep_Builder.Range/UpdateVertex 对齐实际焊接 Vertex 的解析曲线参数，避免 STEP 按端点重建 trim 后改变六位指纹。全局精度、旧工件、普通来源门、共享 loft 与 sweep 路径保持；未知历史或材料不符仍保原有效 solver/untracked。

通用空白项目保存至少两张可用截面草图后，AddFeature 在已有参数和草稿保存入口提供 loft；CNC/钣金空白菜单不扩展。

Circle焊接sweep有限来源复用既有正式作者/FreeBounds/ReShape/Pipe历史，仅单XY完整Circle、两LINE开放XZ路径及本次已验近Z端点族进入候选；路径首段从局部原点沿正Z，第二段终端回同轴且仅接头有solver gap。原作者/solver复制保持，候选须通过valid单Solid、无孔完整圆及既有双向材料门，另核candidate对legacy标量≤EPS。端盖/两side/起止圆边唯一，joint圆边ambiguous、周期seam边/点untracked；斜向和未知组合保持原有效legacy。后端已验变参/孔/图纸/JSON/history/失败保护，browser/download状态见当前计划。

受限 solver-only weld loft primitive接受至少两截面、各四条非构造 LINE，且全部都需要焊接；截面与 `welded_profiles` 数量一致。两截面保留原验收；三/四截面仅为通过实际native_plan及独立legacy材料门的输入授来源，并要求finite STEP writer。未知组合保留有效legacy/untracked；实际尺寸和消费者的验收范围见当前计划。旧 `_authored_edges` 前用正式 Copy 安全试闭合；缺作者/未知连接或混合截面保留原有效 solver/untracked。候选须同时满足双向Boolean差与标量体积差≤既有EPS，否则不授来源；布尔差为0不保证微量材料一致。先复制 solver wires 构建有效 legacy，再以独立 `welded_profiles` 调用 `_loft_profile_wire`；正式 FreeBounds/ReShape 后代遵循原 solver 遍历、方向和端点连接组。带 Vertex 贡献表的闭合 LINE helper 再 Copy 整个正式 wire，以唯一 Modified Edge/Vertex、完整成员及相同曲线/range/location核验复制关系，避免 ThruSections 提高与原输入共享的顶点公差；此保护也适用于已有焊接 Prism。两截面只规范复制后的新直边trim，≥3截面保solver原trim及参数，全部原作者/solver输入保持。中间截面边只在真实输出保留时授予来源，smooth消失、ruled保留；多输入轨迹继续ambiguous。

`topology.history` 对实际完成且输出身份一致的 Offset/ThickSolid Join builder 的 Vertex 使用固定 OCCT 7.9.3 编译补充，枚举全部正式 Generated 后代并去重；两个实际后代共享来源 key，自然保持 ambiguous。原 wheel 不替换，其它类型/算法仍查询原 API；Simple 的未初始化或旧 Join builder 不可用于当前结果。缺模块时，邻接超过三张 Face 的 Generated Vertex 仍保守 ambiguous；协议/内核不匹配拒绝加载。`make setup` 与 CI构建入口及平台验收见[原生模块](../backend/native/README.md)。IsSame/Modified、普通三面角与来源唯一性规则保持。

loft 沿实际 Generated/GeneratedFace 聚合既有作者贡献/segment角色；任一原 Vertex 多输入合并的不确定性 OR 到最终生成轨迹，不因聚合成一个 key 洗成 unique。首/末cap及各四条section boundary继续使用自身section与feature创建身份，cap Vertex无正式来源则保持untracked。限定候选未知history/kernel失败/invalid或任一方向材料差超过 EPS 时保原有效legacy/untracked；legacy本身失败仍geometry_failure，普通/共享loft既有失败政策不变。首批交付覆盖两个cap与八条LINE边的实际STEP descriptor、消费者及版本保护；部分矩形侧面因生成轨迹BEZIER在STEP读回为BSPLINE而有nested-edge descriptor差异，该侧面/轨迹的完整STEP映射未验收，图纸保持实际唯一映射失败时的来源索引。不得放宽全局指纹精度或据坐标授予身份。

JSON 导入的 B-rep 图纸标注先保存首次 `topology_origin`。服务须在实际重建 CAD 中证明 source_key 唯一、目标可选及派生点有效，才按既有规则更新当前引用/修订并清除 origin；这与关联基准的唯一来源恢复保持一致。无法恢复的标注保留外部上下文，前端与图纸先检查 origin，不凭修订或 reference_id 碰撞生成当前坐标/引线。新标注入口拒绝非空 origin，连续导入保留尚未恢复的首次 origin，原项目工件与历史不改写。

P1.2 增加 18 条带来源摘要的工艺材料记录、零件级制造快照和版本化 BOM。目录选择复制到零件定义，BOM 只使用同版本 CAD 体积与实例数；缺失密度或采购件实测质量保留为未知。CNC 支持矩形毛坯顶面铣钻，STEP 装配里分配 CNC 的零件可添加顶面腔槽/沉孔并下载单件 STEP；钣金支持恒厚 90°折弯与来源匹配 DXF，STEP 导入钣金件需用户显式建立替代平板和折弯来源后才生成实体特征与展开；FDM 支持姿态检查及零件级 STL。未建工艺原生特征的检查为 `not_checked`。

P5.1 已在当前唯一 `Project` 上接入命名局部基准与 fixed/revolute/prismatic 关节；关节锚点引用实例和基准 ID，支持限位、常量位置/速度/力/力矩设定及图拓扑开链/闭环分类。删除引用对象会显式使关节失效。P5.2 增加持久分析表和受保护 `/api/v1` 读写接口；输入冻结当前 CAD、材料和 Joint 修订，独立 PyChrono 10 worker 在隔离进程中求解，运行/完成/失败/超时/取消都可查询，服务重启后未完成项会记录中断诊断。P5.3 使用同一来源修订重建精确 B-rep，再按质心平移和旋转 SLERP 细化离散轨迹采样，报告距离、相交、初始穿透及采样覆盖；前端可设置间距/位移阈值并显示结果。该检查不是连续无碰撞证明。P5.4 对有关节任务固定 MINRES 精度设置，在每个求解输出时刻验证位置/轴/方向残差，并验证转动速度驱动；真实求解样件覆盖自由体解析解、闭环四连杆、曲柄滑块、过约束、伸直奇异位形和步长减半。该门槛不等同于任意拓扑的秩/自由度分析。前端在零件面板提交重力、固定实例和弹簧/阻尼器并显示运动、反力和轨迹干涉。每次最多运行一个 Chrono 进程；macOS 使用本机 Podman 的固定 Linux 环境，Linux 需通过 `STRUCTURE_CHRONO_PYTHON` 指向锁定的 Python 3.12 环境。Linux 部署的 CPU/内存隔离还要在 P8 验收。

P6.1 在当前材料快照上准备同版静力输入，要求有来源的弹性模量/泊松比；非 bulk 数据须确认各向同性假设。命名边界使用全局坐标平面匹配选定零件的平面 B-rep 面；独立 Gmsh 4.15.2 worker 校验 STEP 摘要，生成 C3D10、命名物理组，并检查 Jacobian、厚度向实际网格跨度与元素/节点预算。P6.2 增加共用 `analysis_runs` 的静力记录、受保护 `/api/v1` 提交/状态/取消/表面场下载接口，以及隔离的 CalculiX 2.23 worker；其结果绑定来源设计/材料修订，求解失败、奇异或反力平衡不满足时保留失败诊断。零件面板可选固定/分量位移、分布力/压力/力矩并查看应力、位移、反力、平衡与诊断；应力云图仅叠加同版零件。

P6.3 当前静力面板可从完成的同版 Chrono 分析选择一个精确输出时刻，并将相连关节反力、驱动器和线/转动弹簧绑定到命名连接面。服务重新核验设计修订、材料修订和 Chrono 输入摘要；接地反力只映射到静力支承，不作为外载重复施加。子侧关节反力由 Chrono link frame 转入项目坐标，再变换到目标件初始参考坐标；快照保存 `m(g-a)`、`-(Iα + ω×(Iω))`、作用点、源 SHA 和来源时刻。网格 worker 在真实面上分布连接合力/合矩并核对平衡；旋转惯性按体积权重分配并校正全局等效矩，不代表逐单元旋转体力场。真实三体 HTTP→CAD→PyChrono→Gmsh→CalculiX 算例覆盖接地支承、非接地转轴反力、转矩驱动和线弹簧；同一 Chrono 来源的两个关键时刻已分别保存为独立静力 run，真实反力误差低于1%，故 P6.3 已验收。P6.4 用真实 CalculiX 验收 100×10×10 mm 拉杆轴向解析值、悬臂解析端位移与三档网格收敛，并比较了动态快照与等效手工静载的支反力；悬臂端位移误差≤0.165%，末两档位移变化0.074%，非奇异积分点应力变化0.302%，等效载荷反力差<0.07%。这些只是矩形样件证据，不声称通用机构工程精度。静力 region 目前只支持全局平面，面板从轴对齐包围盒外侧面选取；固定边峰值仍可能是奇异应力，复杂 CAD/薄壁结构尚无收敛证据。

## 现状与第一阶段决定

检查日期：2026-10-15（Asia/Shanghai）。初始目录为空，无代码、Git 元数据、依赖或 CodeGraph 索引。本机 macOS arm64 / Python 3.13.3 / Node 25.2.0 / npm 11.21.0 / uv。没有需要迁移或兼容的既有调用者、数据与 UI。

第一版闭环是：新建外壳项目 → 参数修改 → 真实 B-rep → 加入器件 → 检查 → 修改 → 新版本 → STEP/JSON。当前新建项目默认改为空白通用结构；电子设备外壳模板仍作为显式起点。该模板功能包含下壳、盖板、矩形器件包络、圆形孔柱、直线加强筋和侧壁开孔；模板特征不会自动成为其它产品的需求。

涉及的交付面：后端领域模型、DAG、规则、持久化、CAD worker、HTTP/Agent tools、导出；前端数据契约、版本状态、特征树、参数面板、网格视口；端到端/CAD回归测试、启动配置与能力文档。

## 分层和所有权

```mermaid
flowchart LR
    UI[React / Zustand 编辑器] --> API[FastAPI 当前接口 + 权限/修订校验]
    LLM[可配置模型 / 本地命令解析] --> Tools[受控设计工具]
    API --> Tools
    Tools --> Domain[Specification + FeatureGraph + Assembly]
    Domain --> DB[(SQLite 不可变版本快照)]
    Domain --> Worker[CAD 单进程 worker / 当前协议]
    Worker --> OCCT[CadQuery / OCP / OCCT]
    OCCT --> BREP[精确实体 + STEP / STL]
    OCCT --> Mesh[离散网格 + 设计版本]
    Domain --> Rules[确定性规则引擎]
    Mesh --> UI
    Rules --> UI
```

- **设计意图**：Specification 保存项目工艺默认值、最大尺寸、材料默认值、最小间隙、壁厚范围、优化权重、未知需求与已确认假设；`PartDefinition.manufacturing` 保存制造件选定的工艺和冻结材料快照。默认值不等于用户确认。
- **参数与语义**：FeatureGraph 保存稳定 feature_id、严格参数、依赖和诊断。参数是唯一编辑源；禁止通过顶点数组修改工程模型。坐标/单位见 [contract.md](contract.md)。
- **装配**：制造件与器件包络分开；绝对坐标和零件语义用于当前规则化装配，不依赖面序号/边序号维持跨版本引用。
- **精确几何**：OCCT 构建与布尔运算在 worker 中，HTTP 层不直接操作内核。实体合法性、体积、包围盒、实际导出文件属于特定版本。

CAD、STEP回读和drawing共用native准确性质：标量体积由启用BSpline span的Gauss–Kronrod只计算Mass；零件质量属性由同精度、启用span/CG/I的Gauss–Kronrod一次计算体积、质心及惯量，不读取或报告标量积分中未计算的CG/I。两者保留原参考点与Eps=1e-12，面积及面质心由adaptive SurfaceProperties计算。保留空形状/接触的零体积和重复native TShape的计数；原生失败或非有限计算结果必须终止CAD，不能降为来源缺失、端口跳过或候选legacy回退。惯量仍关于质心、单位mm⁵，BOM与SI换算使用同版保存值。

全部截面恰为单条完整ELLIPSE的Loft候选先作native NurbsConvert(copy=True)，沿唯一实际Modified传播Edge/Vertex，再由ThruSections的真实Generated授予来源。完整正权rational basis与pole支撑门保原作者曲线；body边界为BSPLINE，Sketch实体仍Ellipse。全部Loft使用不可变输入；shared/welded范围及旧回退规则继续受各自门控，当前联合验收状态见[开发计划](development-plan.md#当前接续点)。

- **网格**：从实体离散生成，仅供 Three.js 显示。记录来源版本，前端拒绝旧版本或非法网格。
- **检查**：独立于大模型。区分 geometry、empirical_dfm、simulation，后两者不能替代材料/模流/有限元实验。
- **项目管理**：owner/管理员在项目管理页分配成员角色、归档/恢复或永久删除；用户账户创建、密码重置与普通账户删除在独立的管理员用户管理页。归档项目从工作区隐藏并拒绝写入；删除前检查活动任务/分析，再清理版本、日志、成员与受限工件。删除用户时保留项目操作审计署名，阻止移除项目所有者或有运行中工作的用户。

CAD worker 协议边界独立于 HTTP。当前进程隔离部署不需要 Redis 或外部队列；后续可把当前任务/结果协议迁移到独立 CAD 容器。CPU 密集型 CAD 不放入浏览器，轻量 UI 计算优先避免无用工作，PWA 等核心稳定后再做。

## 变更与一致性

1. 本机账号 session token、项目角色、严格输入类型、expected_version 校验。
2. 从当前快照复制候选，校验 DAG，标记改动及下游失效；不原地修改已提交快照。
3. 在隔离路径生成该候选版本，执行精确几何和确定性规则。特征缓存由参数与依赖决定；复用不能掩盖失效传播。
4. 参数非法/依赖非法/内核失败丢弃候选，不覆盖原项目和导出。规则失败可提交到 needs_review，便于用户定位干涉并修复。
5. SQLite 原子 compare-and-swap 提交；计算期间如有更新，旧任务返回冲突，不覆盖新版本。
6. 前端原子替换整个 Project；检查、网格和特征树都来自同一版本。恢复历史版本会创建新版本，保留原始审计轨迹。

编辑器的设计写入先暂存；顶部“保存版本”将待保存修改交给同一批量事务，统一校验并生成一个新修订。几何失败或版本冲突不清除草稿，冲突时前端加载最新修订以阻止旧基准重试。已暂存命令连同撤销/重做栈和幂等键写入本机浏览器以供恢复，存储失败会提示；未暂存弹窗/画布编辑仍只在内存中。Agent 持久任务按工具步骤提交，导入、恢复历史与候选应用是各自独立的显式事务。

P1.3 在现有 `/api/v1/projects/{id}/tools` 增加 `apply_design_changes`：整批规格/特征先校验、一次 CAD 重算与规则检查、再用一次版本 CAS 保存。幂等 key 与规范化请求摘要只以 SHA256 写入不可变版本历史；完全相同的重试返回原操作回执，错误批次不保存版本。并发相同 key 仍可能发生重复计算，版本 CAS 保证只有一个结果提交。

P1.4 的参数锁保存在当前项目快照中。用户保存编辑或调整锁会暂停 AI；未保存草稿期间，前端阻止启动或恢复 AI。后续 AI 写入经过服务端锁和版本检查。恢复操作先提交当前版本，再以该版本启动新请求。正在进行的模型网络请求不能中断；其后续写入和陈旧响应会被拒绝。

P1.5 增加首位管理员初始化、管理员建号、scrypt 密码摘要、12小时会话、项目 owner/editor/viewer 角色和资源级授权。项目创建与 owner 关系同一 SQLite 事务提交；旧项目库迁移后由首位管理员取得 owner。项目列表、历史、操作、持久任务、BOM 和工程文件均校验成员权限；配置入口仅管理员可用。Agent 的每次工具写入和 CAD 提交前会重查发起人权限，成员移除会阻止在途任务后续提交。密码重置及用户删除在 P1.8 接入；登录限速仍未实现。

P1.6 将 Agent 请求作为 SQLite 持久任务运行，保存对话、工具参数、步骤回执、递增事件和短租约。单项目 queued/running 任务唯一；项目版本、成功操作审计、写步骤完成和事件同一事务提交。每次领取使用独立租约身份，旧任务的续租、步骤/任务收尾和归还不能改写新租约。正常关闭重排队，崩溃后租约过期可重领；若设计提交成功但响应尚未持久化，步骤回执可防止重复修改。用户可暂停、取消、从最新修订继续。模型等待且无运行步骤/待处理取消时即时暂停并撤销租约，人工可保存；CAD/分析步骤仍在安全检查点暂停，取消保持优先。同版检查点保留对话和待调用，人工改版后清空并重新规划。等待中的模型 HTTP 请求或 CAD 进程不会被强制终止，当前单服务调度器等旧请求返回后处理恢复队列；CAD结果提交前重新验证任务租约、中断标记与CAS。

Agent 分析工具复用 Chrono/CalculiX 服务、`analysis_runs` 和双计算槽。启动工具使用现有请求和同版输入准备器，分析记录、任务步骤回执与事件在同一个 SQLite 事务中写入。服务校验任务身份、租约、中断、成员权限和版本 CAS。重放同一步骤沿用原求解记录，服务重启将未完成分析记为 `worker_interrupted`。结果读工具返回有界的同版摘要，允许编排内部等待最多 30 秒并保存可暂停的读取检查点。等待期间不占用额外求解槽或工具调用预算。CAD 修复状态在任务收尾时按当前版本和真实状态复查，分析运行中或读取成功均不改变它。详细行为见[当前契约](contract.md)。

P3.1 已在当前 Project 上接通空白/外壳模板、原始需求记录、明确字段提取、澄清回答/假设确认的修订保存和按用户恢复对话。新建项目默认从空白机械结构开始；电子设备外壳作为用户可选模板。通用设计技能从 `skills/mechanical-product-design/SKILL.md` 加入 Agent 系统提示词，指导模型按用途和装配关系选择结构，但不增加工具或权限。需求解析只识别有限的明确文本，不替代真实模型理解。P3.4 已在 Ubuntu ARM64 上对管理员配置的 OpenAI-compatible `gpt-6-luna` 完成实际工具调用、两轮真实 CAD 重建及同版检查；范围和证据见 validation.md。

2026-11-09 运行时技能扩充：同一入口显式加载 `mechanical-dfm-review` 与 `mechanical-engineering-review` 的本地 `SKILL.md`，分别改写自 BaratiLab / dfm-review 与 capwitf / cad-engineering-sanity。固定 commit、原文摘要、许可证和删改理由见[技能索引](../skills/README.md)。不加载目录中的其它文件，不引入运行时下载、脚本执行或新工具；实时 capability/schema 与服务端校验优先。技能在模块导入时读取，更新须重启后端；检查点保存完整系统提示词，崩溃重放沿用原文，新任务重新加载本进程文本。本地解析模式保持非模型路径；新增文本的接入测试不代表真实模型或新的制造/求解能力已验收。

P3.2 Agent 先读动态特征/工具能力和当前设计，再允许受控写入；草图/装配写入还需读取对应结构。CAD 写入返回同版规则检查。几何/规则失败保留最近有效修订并最多尝试三次修复；超限后停止写入并向用户报告诊断。批量修改复用已有的原子 `apply_design_changes`。用户明确排除某个组件时，Agent 只获得该组件的删除能力，服务端仍校验特征类型、授权 ID 和依赖；不能借此删除其它结构特征。

Agent 的 multipart 附件在服务端提取 PDF、DOCX、PPTX、XLSX、CSV、JSON、YAML、XML、TXT、Markdown、HTML 文本；页码、工作表/单元格和 CSV 行号随提取文本保留。PNG/JPEG/WebP 与静态 GIF 作为视觉输入传到当前配置的 OpenAI-compatible 模型。每次最多5个文件、单个10 MiB、合计20 MiB，提取上下文按文件/总量截断；Office ZIP 解压大小、图片像素和表格规模也受限。文件需先解析再进入模型对话，内容作为不可信参考资料处理；私有临时附件包随持久任务保存，暂停时保留以支持恢复，任务完成/失败/取消后删除。附件只支持远程模型；扫描版 PDF 不做 OCR，旧版 `.doc/.xls/.ppt` 不支持，STEP 继续走独立导入流程。

P2.1 在当前 Project 上保存 XY/XZ/YZ 标准基准平面、origin、线/圆弧/圆与尺寸/位置约束。CadQuery 的二维约束求解在隔离 CAD worker 执行；报告自由度、开放/闭合轮廓与冲突。欠约束草图可保存并保持提示；冲突约束拒绝提交。

P9.1 在现有草图对话框中增加局部平面 SVG 视口，支持鼠标绘制/拖动、捕捉、矩形/折线、图形约束和尺寸编辑；Three.js 三维视口仍显示已保存的同版实体。草稿经只读 `preview_sketch` 在隔离子进程求解（20秒、2槽），返回实际求解几何与局部 Jacobian 数值秩诊断；新增水平/竖直/平行/垂直/相等约束走已安装的 SciPy，现有约束沿用 CadQuery 求解。可满足但冗余的约束与冲突分别报告；冲突和无效几何不能保存，草图-only 项目也执行真实求解。前端取消或草稿/版本变化后丢弃旧预览；保存仍走统一批量 CAS 与真实 CAD/STEP 验证。删除草图拒绝悬空特征/图纸引用，没有数据库迁移。

P9.5 当前子集复用该链路增加二维参考point和tangent。含point或tangent的草图走现有SciPy分支；point为2DOF、固定构造几何，支持固定/重合/距离/中点/点在线上，以实际Vertex返回预览并从实体轮廓排除。line/arc端点tangent连接第一实体终点到第二实体起点，要求至少一个arc，使用2个重合分量与1个有向G1角差，不额外改变已有弧切向符号。两直线/两圆弧构成的相切槽形已通过真实闭合wire、变参、材料差及STEP回读。整圆-整圆/整圆-圆弧另支持外切和内切，按初始圆心距选择分支并验证接触点在实际弧段内；已验收求解/API预览与交互，闭合实体STEP往返尚未验收，line-circle仍拒绝。JSON/版本/CAS/失败保护使用原服务。所有求解分支重建显式圆边前拒绝零角、一周和多周，SciPy还限制扫角在开区间 `(-2π,2π)`，防止高周数数值解被缩成较短弧。

椭圆与周期闭合样条继续使用同一SketchEntity契约和隔离CAD worker；椭圆以中心、长短半轴和旋转角构建精确OCCT边，样条由4–32个互异控制点生成周期B-spline，两者当前只接受fixed。真实闭合轮廓、拉伸和STEP回读已经分别验收。画布样条采用Catmull-Rom近似，不将其显示曲线作为制造几何；工程图matcher尚不授予椭圆/样条圆弧语义来源。

草图修剪/延伸在 `sketchGeometry.ts` 修改现有line/arc，`SketchCanvas` 根据SVG路径命中传递目标ID与未捕捉的局部点击坐标；两类目标均分派有限line、完整circle与有限arc候选边界。圆弧目标的 `arcBoundaryIntersections` 复用原 `arcGeometry`，line按有限参数、arc按实际有向扫角过滤；`circleCircleIntersections` 从较小支撑圆计算解析交点，`exactCircleTangency` 仅接受可证明的切点。双根不按接近程度合并，同圆/近同圆或数值不确定直接传播失败，不跳过错误边界或对重复边界同点全局去重后伪装唯一。修剪只接受目标严格内部根，延伸按所点首/尾端的有向缺失角区间过滤；剩余候选必须恰一根，不选最近。

`arcAtParameters` 按持久实际支撑圆/方向及新参数区间生成through中点，保留support_circle、未编辑端点与ID/type/construction，核输出三点有限、各分量±10000mm、扫角合法及三点非退化。`arcGeometry` 读取实际支撑，加载与编辑链不再重新拟合。`sketchArc.ts` 与 `arc_geometry.py` 实施同一精确有理三点创建规范，共享binary64 fixtures；明确点编辑重建实际支撑，刚体/镜像/offset/pattern直接变换它。domain/Zod拒绝缺失或不匹配支撑；solver输入输出沿原5DOF并保留through参数角色，使用显式gp_Circ边。数学精度、真实kernel点求值、共享拓扑STEP和浏览器连续链分别验收，当前实施及回归问题见开发计划。

两有限直线共享角的普通几何圆角由 `filletSketchLines` 计算内角平分线圆心与r/tan(θ/2)退让，复用 `chamferSketchLines` 的严格共享端点、支路、schema/预算、源方向和全部linked约束删除proposal，再以通过半径/圆心/切向及小弧验证的普通arc替换connector。`SketchCanvas` 仅提供半径输入、确认/取消与Esc；无圆角专用约束kind、API、字段或driving半径。真实求解、CAD与版本保护沿既有line/arc路径，不能由局部工具证明任意轮廓减材或稳定拓扑来源。

约束删除确认、取消不改草稿、预览失效及保存复用原 `preview_sketch`/普通arc更新/批量CAS，无新schema/API/数据库字段。确认仅删除引用目标的草图约束，不自动级联删除图纸标注；遗留非法引用由项目校验以422原子拒绝并保当前/历史版本和既有工件。构造圆/弧边界保留且不进入实体轮廓。圆目标、多段拆分、其它曲线圆角、其它曲线倒角及其它模型投影仍缺；LINE及平行圆/有限弧关联正投影按本文件末尾重算路径执行，分轮验收见当前计划。制造标注资格与P9.3来源范围不扩，P9.5整项未完成；P9.3验收状态见[开发计划](development-plan.md)。

`chamferSketchLines`为两有限line生成普通坐标proposal，不新增变换或driving倒角关系。它先校验现行Sketch schema、两distinct源ID、相同construction与唯一严格共享端点，再按选择顺序从角向各自另一端计算退让；距离与源线长有限、距离>1e-9mm且小于源线长，单位向量叉积绝对值>1e-10，实际移动/残段/连接线均>1e-9mm。第三line/arc共享端点以及第三有限line内部/数值不确定支路拒绝；输出完整schema/实体预算与±10000mm坐标校验失败时不产生部分草稿，不增加距离硬上限。保源ID/另一端对象、方向/construction及其它几何，追加新ID的普通connector，并返回全部源linked约束ID供SketchCanvas确认；取消/Esc不采用proposal。App沿原preview/暂存/普通update_sketch/CAS链提交；图纸残留引用仍422保护所有版本/工件。源变参不自动维持退让关系，任意轮廓的加减材料效果不由局部helper推断；无新API/schema/数据字段、P9.3作者来源或制造目标，联合验收状态见计划与[当前验证](validation.md)。

`mirrorSketchEntities` 已接入同一草图line/arc/circle关于line无限支撑轴的关联副本，验收状态见当前计划。镜像保留源实体和原约束，副本使用新ID并保持construction；line两端各一条symmetry，arc参数0/0.5/1各一条symmetry，circle圆心symmetry加equal半径，复用现有SciPy残差、实际参数点和版本契约。圆弧反转扫角并保留半径，0.5是实际曲线中点；固定源/轴的三组圆弧关系有1个冗余标量，如实报告可满足的overconstrained。源或轴修改后，旧副本输入通过求解跟随；没有隐式fixed，关系仍为可编辑/删除的普通约束。`SketchCanvas` 先选源，再以点击或Enter选轴，Esc取消不改草稿；空源、源含轴、轴非line或长度<=1e-9、point/ellipse/spline源、坐标越界和草图预算超限由完整草稿校验拒绝，无部分写入。保存继续核全项目预算、版本、真实CAD和STEP，复用批量CAS；没有mirror kind、新API或数据库字段，跨草图与其它曲线镜像仍未实现。

`offsetSketchEntity` 与 `SketchCanvas` 已接入同一草图单条line/arc/circle关联偏移，验收状态见当前计划。选择单条源曲线、输入有符号“偏移距离”mm并创建副本；源ID/type/construction和原约束保留，副本使用新ID并保持type/construction，追加一条普通driving offset，无隐式fixed。domain/Zod统一要求 `entity_ids=[source,copy]` 为两个不同的同类型line/arc/circle、`driving=true`、`positions=null`、有限非零 `abs(value)<=10000`。line沿源有向左单位法向平移两个对应端点，4个mm残差；circle同心且半径差为value，3个mm残差；arc另关联实际CadQuery起角与有向扫角，共5个残差，半径正值向外且不反转扫角。offset显式进入现有SciPy分支，复用固定坐标消元、Jacobian分块与数值秩；解析4/3/5行避免合法短线被有限差分扰成零长，并参与行列均衡。源线长度<=1e-9明确拒绝，实际偏移半径<=1e-9在重建前失败，不借残差容差通过。源或距离修改后旧副本输入经真实求解跟随，原预算、版本/CAS、失败回滚和工件保护保持；无新API或数据库字段。开放line/arc须人工补齐闭合轮廓及构造几何，自动接角、多曲线轮廓偏移和ellipse/spline偏移尚未实现；制造标注目标和P9.3稳定来源范围不扩大，多wire的untracked政策保持。

关联线性草图阵列复用SketchConstraint而不另建副本/命令数据库：一条 `linear_pattern` 以pattern.source_count和ordered entity_ids记录源组及后续副本组，pattern.step_mm为共享局部XY步距，数量由组数确定含源。domain/Zod核对完整组、unique存在ID、每列同类型line/arc/circle、有限非零步距和64实体/128约束及全项目预算。源/原约束保留、副本新ID，内部按k×step展开Translation；line端点4、circle圆心/半径3、arc圆心/半径/实际起角/有向扫角5个残差，使用解析-I/+I Jacobian进入既有固定坐标消元、rank与短线重建，不借整圆点约束或隐式fixed。`linearPatternSketchEntities`创建整组；`resizeLinearSketchPattern`保留仍存在ID、增组新ID、返回减组实体/关联约束清单供UI确认，旧副本坐标通过solver随共享步距更新。既有删除/修剪移除完整关联约束，剩余实体不被暗中删除。SketchCanvas提供多选/创建/Escape，App约束表提供数量/步距更新和源选择；预览、采用实际解、暂存、CAS/JSON/历史/失败保护沿原入口。多solid拉伸仅依现有多wire门，作者来源仍untracked；其它曲线与跨草图阵列尚未实现，不扩制造目标、下游图纸/仿真或P9.3来源范围。

`circular_pattern`在同一普通约束/整组引用链增加明确局部center_mm和有符号step_degrees，不新建副本表或API；domain/Zod严格按kind核参数形状，核所有组角mod360互异。内部Rotation按k×step旋转对应line端点与circle/arc圆心，保持半径与有向扫角，CadQuery内部起角按其+Y顺时针定义跟随旋转。源−R/目标+I及半径/弧参数−I/+I解析块复用固定消元、rank和短线B-rep；线性/圆周/矩形的Translation/Rotation最终源线/副本线长与显式Length目标均须大于1e-9mm。前端circularPatternSketchEntities逐点创建新ID，resizeCircularSketchPattern保持现存ID/坐标并返回减量清单；App共用阵列缓冲字段/删除确认，SketchCanvas共用数量/创建、圆周专用圆心/角步距与可选标记。角正值局部CCW，无隐式fixed；预览/采用真实解/暂存/CAS/JSON/历史/失败保护及多wire untracked原门保持。阶段验收状态见计划；其它曲线/跨草图阵列仍缺，制造目标与稳定作者来源不扩展。

`rectangular_pattern`在同一普通约束中保存source_count、column_count和局部XY step_mm，源位于格点(0,0)，全部完整组按row-major引用；行数由总组数/column_count推导，不另存rows/count。domain/Zod严格核整数行列、完整组、unique存在ID、同位置line/arc/circle类型、至少2组及64实体/128约束和全项目预算；有多列/行的活动轴步距绝对值须分别大于1e-9mm，未用轴允许0，两分量有限且位于±10000mm。内部按[column×dx,row×dy]复用Translation解析4/3/5行、固定消元、rank及短线B-rep门，不引入求解器或公开变换kind。rectangularPatternSketchEntities创建新ID整组；resizeRectangularSketchPattern用旧column_count解码旧cell，交集格点保ID/对象/作者坐标，增列在每行插入新格而不扁平尾裁，仅新增cell由当前源与新步距创建。移除cell列出实体及全部引用约束供App确认，其它阵列解除后的剩余几何保留；取消不改草稿。SketchCanvas提供行列/局部步距输入、Escape和行列标记，App复用源选择、字段缓冲与更新确认；预览/实际求解/暂存/CAS/JSON/历史及失败工件保护沿原入口。最终联合与下载STEP验收状态见计划；无新API/数据库/依赖、隐式fixed、制造目标或稳定作者来源，多wire untracked及原后续特征门保持，P9.5整项仍未完成；P9.3验收范围见开发计划。

P9.5 的 midpoint/point_on_line 继续复用显式参考 point、原 line/arc 和同一求解/预览/版本链。midpoint 用实际 curve 参数0.5的2分量重合，圆弧按扫角中点；point_on_line 仅一个有符号垂距残差，允许无限支撑线的延长线且保留沿线自由度，不新增线实体。两者引用顺序可换、无 value/positions，非法配对在 domain/Zod 拒绝。真实短线远点揭出原有限差分/SVD的秩误报：Fixed坐标列按确切单位行消元，point_on_line用解析Jacobian避免扰成零长及蕴含关系的截断误差，含该约束的矩阵单轮行列均衡以保留独立单位约束。原残差总标量数仍用于冗余计数；同pair的midpoint已数学蕴含online，秩估计识别此冗余以避免大坐标极短线的舍入产生假独立阶，不削弱残差校验。不通过clamp分母或加沿线方向掩盖欠约束。新27与旧38草图节点已通过，API/browser最终联验见开发计划当前记录。

P9.5 的 concentric/diameter 复用同一物理参数、残差、数值秩与预览/保存路径；即使没有 point 或方向约束也显式进入 SciPy，避免旧 CadQuery 求解器接收未支持的 kind。同心为圆心差的2分量，直径为2r的一维尺寸；圆保持3DOF、弧保持5DOF，固定参考后仍保留目标半径/扫角的真实自由度。schema/实体配对/默认值/标记/草稿调用同步；radius↔diameter 按2倍转换名义值。工程图只扩唯一XY圆孔与单弧加弦目标，按既有 solver entity/STEP 匹配检查实际半径、圆心、扫角、面积与轴向范围；直径页用Ø，公差幅度仍±mm。径向类别避免把radius+diameter当作两个独立弧尺寸；同心关系不推导GD&T。多wire/非XY直径和构造参考关系不自动开放制造标注；缺失/重复仍回退索引。

P9.5 两轴距离继续复用Distance的参数锚点、同一SciPy/数值秩和版本链，显式映射HorizontalDistance/VerticalDistance以免下划线kind落入未支持CQ分支。残差使用B−A对应分量，0/负mm合法；欧式distance仍用norm及正值门。point白名单、positions许可和完整圆无锚拒绝同步；前端按原引用顺序取实际默认值，不按作者声明顺序重排或clamp0。轴尺寸线/引线与nominal分开计算。制造候选只作静态类型/引用/消费者验证，不能用旧作者坐标否定约束驱动后的模型；solver entity-ID参数点与同版STEP唯一壁统一决定signednominal与投影。单wire纯line XY CNC cut在实例逆变换后匹配局部轴，yaw/tilt沿既有STEP路径验证；0投影、多个wire、重复/缺壁仅列索引，公差幅度仍±mm。point/line/arc的轴距求解不等于全部制造目标已映射。

P2.2 从草图生成 B-rep 拉伸/旋转/切除/圆孔、扫掠和放样；对现有壳体/参数化特征支持真实阵列、镜像和全边倒圆/倒角。每一步在隔离 CAD worker 计算，STEP 回读验证后才提交同版项目快照。extrude/cut 复用同一多轮廓门：XY/XZ/YZ 草图（含实际 plane_frame）上的多个闭合 line/arc/circle wire，逐 Face 校验有效正面积且互不重叠、不嵌套；cut 另要求每个 cutter 都移除目标材料。各 wire 独立生成真实 Prism 后组合为 Compound，独立根拉伸可含多个 solid；追加融合和单实体操作继续执行原结果门。此路径没有正式作者历史，当前拓扑保持 untracked，不扩大 P9.3-A 来源范围；ellipse/spline 多轮廓和嵌套孔区域尚未开放。P2.9/P2.11 已扩展局部基准与唯一 B-rep 面/边操作；参数修改后的来源恢复正在 P9.3 推进；共享边的单轮廓拉伸/切除/旋转已接入精确修面作者历史；共享扫掠截面也已复用实际修面作者；共享放样已通过正式后代wire和内部膜面修复建立可证明来源；受限solver容差焊接和多段修面沿各自正式历史与材料门授来源；重合路径及未验组合继续保留求解后的有效几何且不推断身份。

P2.3 在当前 `Project` 内保存 `PartDefinition`、`PartInstance` 和局部 `Pose`；现有 CAD 来源可创建多个实例，每个项目最多128个。位姿围绕来源几何包围盒最小点；制造件执行真实相交检查，器件包络计算真实距离。CAD 只在项目修改后重建，前端收到已变换到项目坐标系的网格。

P2.4 已将 STEP 输入接到同一 `Project`：原始文件按修订留存并校验摘要，OCP 保留层级、命名、局部变换与声明单位，内部按 mm 计算。导入实体作为采购零件参与真实 B-rep、装配检查与输出；可以通过目标零件定义追加局部草图拉伸/切除/孔特征。上传最大50 MiB、项目源文件总计100 MiB、最多8个文件、128个装配节点/实例、32层和100,000个面。P2.5 工作台提供文件上传、装配树/实体选择、XYZ 平移和旋转输入与视口拖动平移预览；导入零件的局部矩形/圆轮廓和特征通过同一原子批次创建。P7.6 已接通当前修订唯一 B-rep 面/边/顶点选择和 PDF 位置标注；P2.9/P9.1 已接通局部平面与约束草图编辑。未声明长度单位使用请求中的明确假设；不恢复源 CAD 特征历史。

“能够生成实体”不是“通过所有检查”，更不是“可生产”。所有版本默认需要工程审核；失败的候选不能在优化中评分。

## AI 和优化

领域模型不包含供应商字段。模型提供商/URL/模型名/请求参数/凭据保存在服务端本机配置，读取配置时隐藏凭据。OpenAI-compatible 适配器只负责结构化 tool calls。没有配置时只提供明确标注的有限本地指令解析，不模拟大模型回复。

Agent 与手动编辑使用同一组 tools 和版本校验。破坏性删除需要显式确认，模型不能自行扩大权限。远端模型请求是否含项目数据取决于启用的调用；默认本地命令模式不发送远端请求。owner/editor/viewer 权限仅在本机工作台启用，暂不支持 SSO、组织目录或公网认证。

候选搜索使用有种子的随机采样。运行保存项目 ID/修订、来源 Project SHA、输入摘要、变量范围、约束、指标定义/权重、显式选择的分析 run/限值和种子/数量；每个候选保存完整设计快照摘要、失败原因、同版 CAD preview/检查、分析摘要及目标/评分。P7.2 覆盖 shell、component XY、boss、rib、opening 参数；用户选择当前动力学 run 时也会有界采样关节 drive。每个候选先构建真实 CAD 并过滤 error 级规则。用户未选择仿真约束时不会启动求解器；选择后每个可行候选会用冻结来源请求重跑 Chrono/轨迹检查和/或 Gmsh/CalculiX 静力，并受2候选/300秒共享求解预算限制。只有完整 `clear` 动力轨迹、及/或低于用户应力上限的静力结果才能保持可行；任何失败、超时和预算耗尽都不评分。P7.2 真实隔离验收已对两个候选完成 Chrono/B-rep 与非零静载 CalculiX 重跑，并将改变驱动的可行候选通过同一应用入口提交、回读 STEP。P7.3 在候选界面显示指标定义、权重和硬约束；复杂度是本轮不增删特征时恒定的非器件参数化特征数，不表示制造难度或机构复杂度。应用时核对来源版本和快照摘要，经同一 `apply_design_changes`、参数锁、CAD/规则校验、expected_version CAS 与幂等事务重新提交，并审计候选 run/id/SHA 和变更关节；不直接把 preview 几何写成生产设计。指标是估算，不代表其他结构强度、真实热性能或模流优化。真实证据和限制见 `validation.md`。

P7.4 增加受保护的 `GET /api/v1/projects/{id}/export/pdf?version=N&tolerance_mm=...`。它从同版 STEP 用 OCCT 隐线投影生成三视图、总体尺寸和按纸面尺寸实算的比例，汇总零件材料/工艺、用户输入的一般线性公差、同版检查、最新有效动力/静力分析与缺项；长零件表续页。参数化 shell、component、boss、rib、opening、stock、sheet_blank、pocket、counterbore、sheet_cutout 另有局部尺寸示意页，尺寸值取自同一修订参数，按页幅自动选比例并明确坐标来源。Project `drawing_annotations` 每条目标唯一绑定 `feature_id/parameter` 或 `sketch_id/constraint_id`，记录用户公差和来源；草图目标支持唯一 CNC cut 使用的矩形 XY 线长/水平或垂直定位距离/相邻直边角度/轴对齐方向角，以及 XY/XZ/YZ 单圆 CNC cut/hole 的 radius 和单弧加弦 CNC cut 的 radius/arc_angle 约束。对几类可唯一映射的总体尺寸、零拔模 CNC boss 外径/孔径圆柱壁与 `height` 外圆柱壁、零拔模 shell 四个外角圆柱壁、pocket/counterbore 和圆/矩形 CNC 草图切削，从最终同版 STEP 的实体/面生成局部投影；boss 拔模后外内壁为锥面，当前只保留来源索引；零拔模 shell 四个外圆角 STEP 圆柱壁可唯一匹配并投影，拔模后回退来源索引；矩形距离只在两测点和方向可在 STEP 直壁投影唯一匹配时生成双向尺寸线，夹角/方向角只在方向符合约束且对应 STEP 直壁唯一匹配后生成角度标注，圆/圆弧半径页只在圆柱半径、圆心、弧角对应面积和轴向范围唯一匹配后生成真实径向引线；圆弧角页从求解后的轮廓取得扫角/圆心/半径，逐项匹配 STEP 圆柱面的面积、位置与轴向范围，不唯一的情况保留参数来源索引。草图矩形 profile 在局部坐标中轴对齐；实例/祖先绕局部 Z 轴任意角旋转时，线端点、圆心和圆弧方向按层级变换后参与 STEP 唯一匹配；导入 STEP 实体的 `geometry.parts[].local_bbox` 保存来源局部边界，CNC pocket 底面长/宽（含长宽相等的方形底面）、其 `corner_radius` 圆柱角壁和 counterbore 圆柱/深度尺寸据此计算局部位置，变换后再核对最终 STEP 面；`pocket.x`/`pocket.y` 与 `counterbore.x`/`counterbore.y` 仅在同版 STEP 底面或孔/沉孔圆柱面唯一匹配时，按局部 XY 原点生成定位尺寸；重复目标仅保留索引；圆角半径须由四个 STEP 圆柱角壁及唯一底面轮廓共同确认；倾斜实例对混合多wire完整圆 radius 沿变换后的圆柱轴生成正投影；line entity ID 的 length 和全直线多wire orientation 映射唯一 STEP 平面壁并按局部草图平面投影；混合多wire distance 按两个 line entity ID 和 positions 从 solver 最终边取点，核实两 STEP 侧壁的法向、面积和四顶点唯一对应后，将实际侧壁还原到零件局部 XY 坐标与测点共同投影；倾斜混合多wire angle 复用两直壁唯一匹配，并在局部视图核实切深两端公共顶点后画内角弧，保留原有向约束角来源。任一实例侧壁缺失、被合并/切碎、不能唯一对应，或定位视图宽高退化时整项只保留索引；其他倾斜草图目标只保留索引。XZ/YZ CNC `cut`/`hole` 的单圆草图 `feature.length` 与 `radius` 标注可在最终同版 STEP 的圆柱半径、轴线、面积、轴向范围及局部边界唯一匹配时生成局部投影；支持实例/祖先绕全局 Z 轴旋转。XZ/YZ 单弧加弦单闭合轮廓的 CNC cut 深度、radius 与 arc_angle 可在最终同版 STEP 的圆柱弧壁和弦线平面唯一匹配后投影；XZ/YZ 双半圆弧双直线闭合胶囊槽的 CNC cut.length 仅在两圆柱弧壁和两平面直壁分别唯一匹配后按局部草图平面投影；XZ/YZ 单个闭合纯直线 wire 的 `cut.length` 仅在每条 STEP 平面侧壁按法向、面积和包围盒唯一匹配后投影；其单边 solver entity-ID `length` 约束还须与最终求解边长吻合，并唯一匹配 STEP 侧壁后才按局部平面视图出图。上述非 XY 目标支持实例/祖先绕全局 Z 轴旋转；XZ/YZ line/arc/circle 多 wire 切深仅在每个 STEP 圆柱/平面壁逐一唯一匹配时投影，并选择保留更大局部轮廓跨度的视向；每个 wire 的相邻共圆弧先合并后匹配最终 STEP 圆柱壁，若最终 STEP 保留分段面则逐弧唯一匹配；跨 wire 圆/弧若圆心与半径在 1e-4 mm 匹配容差内且角度 trim 有正重叠，即使 STEP 分别保存整圆壁与局部壁，也整项回退来源索引；任一壁不唯一时整项回退来源索引；不同 sketch ID 的同向 XY/XZ/YZ 轮廓若共享 STEP 线/弧/圆侧壁，或反向切削的轮廓与轴向区间完全等价，重复目标只保留来源索引；其他不支持曲线和姿态仍只保留来源索引。唯一 CNC XY 单圆孔和四直线矩形切削的 `feature.length` 可在还原零件局部视角后从最终 STEP 圆柱/直壁生成侧投影；实例/祖先任意纯 Z 轴姿态下，带约束或无约束的单闭合 XY 纯直线多边形也须由 solver 解析为唯一 wire，并让每条 STEP 平面侧壁唯一匹配后才生成 `feature.length` 投影；不同 sketch ID 的同一多边形若会重复认领 STEP 侧壁则只列索引；多边形 `SketchConstraint.length` 按实体 ID 映射到 solver 最终边，约束长度匹配且 STEP 侧壁唯一时生成局部尺寸线，等长邻边可按 ID 区分；多边形 `SketchConstraint.angle` 同样按实体 ID 映射，最终直线共用顶点、有向角约束匹配、STEP 侧壁唯一且该顶点在切削深度两端唯一时才生成角弧，约束移动端点仍可映射；多边形 `SketchConstraint.distance` 按实体 ID 与 `positions` 从求解边取点，约束距离匹配且 STEP 侧壁唯一时生成尺寸线；多边形 `SketchConstraint.orientation` 按实体 ID 检查最终边方向，约束角和 STEP 侧壁唯一匹配后生成角弧；XY 胶囊槽可含 solver 可满足的半径、长度和端点重合约束；只有最终单闭合轮廓及两个圆柱弧壁、两个平面直壁逐项唯一匹配后才映射切削长度。受限单弧加弦切口只有在最终 STEP 圆柱弧壁和弦线平面均唯一匹配时才生成侧投影；其他轮廓不唯一时只列索引。共享特征参数标注按全部所属实例核验，只要一个实例不能映射，整项就只列索引。圆弧目标目前仅限一个圆弧、一条弦线、两个端点重合约束，以及至多一个径向尺寸和一个 arc_angle 约束（radius；XY 也允许 diameter）。基准索引只读 PartDefinition 定义的 datum ID、类型、状态和局部位姿。来源不自动验证；有限 GD&T 符号只作索引，不验算几何公差。签审要求对下载 PDF 内容 SHA 明确确认，操作记录与账号、时间、修订、STEP/PDF 摘要绑定；匹配的 PDF 会附设计评审页，明确不是数字签名或制造放行。P7.4 的当前设计评审级输出已于2026-10-27验收，证据与支持边界见 drawing-acceptance.md；复杂 sketch 的未支持尺寸保留来源索引，sweep/loft 只显示最终局部 B-rep 与完整参数来源，完整 GD&T 几何验算未实现，当前 PDF 用于方案与设计评审。 单个CNC cut可含多个互不重叠、不嵌套的闭合XY wire，wire由直线、圆弧、完整圆组成且可混合：CAD分别生成真实切削体，轮廓重叠/嵌套或任一轮廓不与当前目标材料相交均拒绝提交；工程图按solver entity ID逐边匹配STEP平面/圆柱侧壁，并按圆心、半径、扫角、轴向范围和面积验证圆弧壁，任一侧壁不唯一时只列来源索引。混合多wire的弧 radius/arc_angle 与直线 entity-ID length/orientation/distance/angle 已在唯一 STEP 侧壁上投影，angle 同时校验 STEP 切深两端公共顶点；混合多wire的完整圆 radius 按 circle entity ID 匹配 STEP 圆柱面，同半径多圆分别核对各自圆心和轴向范围；倾斜实例沿变换后的圆柱轴建立正投影视图；不能唯一匹配时只列来源索引，其他曲线类型仍未验收。

CNC `counterbore` 的直径与深度同时为0时表示沉孔关闭；对应零值标注只保留来源索引，并说明没有匹配的 STEP 圆柱面，不绘制沉孔尺寸。

零拔模 CNC 壳体的 `rib.length` 和 `rib.height` 只有在最终同版 STEP 的两侧平面壁均按边界、方向及面积唯一匹配后才投影；`rib.thickness` 只有在筋肋顶面按局部边界、方向及面积唯一匹配后生成俯视尺寸，拔模或重复/合并筋肋造成侧壁/顶面不唯一时保留来源索引。`rib.x`/`rib.y` 只有在零拔模壳体的最终 STEP 筋肋顶面边界唯一、且完整外壳俯视投影保留局部 XY 原点时才生成定位尺寸；零位置或顶面合并/遮挡时保留来源索引。零拔模 CNC `boss.height` 仅在最终 STEP 外圆柱壁的半径、轴线、轴向范围和面积唯一匹配时投影；拔模或切削导致边界不唯一时仅保留来源索引。`boss.x`/`boss.y` 仅在零拔模壳体最终 STEP 的内外圆柱面中心均唯一、且俯视图可恢复局部 XY 原点时才生成局部定位尺寸；零位置、重复柱位或拔模时保留来源索引。`opening.width` 和 `opening.height` 在最终同版 STEP 的四张开口边界平面壁都唯一时投影，并按壳体拔模校核面偏移与面积；邻接开口合并边界时保留来源索引。 `opening.x`/`opening.z` 在四张开口 STEP 边界壁唯一且同版外壳投影保留局部原点时，从零件局部 X/Z 原点生成定位尺寸；开口边界合并/被切除或定位值为零时回退来源索引。`shell.wall_thickness`/`shell.floor_thickness` 从同版最终 STEP 的多个正交剖面匹配壁厚/底厚边，全部目标唯一时生成真实截面投影，缺边或受相邻结构遮挡时仅保留来源索引。零拔模 shell 的四个 `corner_radius` 外圆柱角壁都按半径、圆心、轴向范围及面积唯一匹配后生成真实俯视 R 引线；壳体拔模后角壁转为圆锥面，保留来源索引。`shell.draft_angle` 为正值时，从至少三个不同 X 位置的最终 STEP 截面匹配前/后外壁斜线，角度一致后才投影；开口遮挡使有效截面不足时退回来源索引。CNC pocket 的 `x`/`y` 只有在同版 STEP 底面轮廓与保存的局部零件边界唯一匹配时才从局部 XY 原点生成顶视定位尺寸；零位置、重复腔槽或底面不唯一时保留来源索引。拔模壳体开口的 CNC cutter 随高度沿实际内壁轮廓布置并贯穿壁厚，避免内侧残料。

`sheet_blank.length`、`width`、`thickness` 仅在同版最终 STEP 零件的局部轴跨度唯一匹配对应参数时生成尺寸投影；导入 STEP 钣金件的显式平板按来源 `local_bbox` 和实例姿态恢复局部轴，多个轴跨度相等或无唯一匹配时只列来源索引。

`sheet_cutout.x`/`y` 在同版最终 STEP 中的孔圆柱壁或矩形/圆角槽全部侧壁按局部位置、方向、范围与面积唯一匹配后，从平板局部 XY 原点生成定位尺寸；槽定位端点落在实际轮廓的中线极值。圆孔 `length` 作为直径跨圆柱投影，槽 `length`/`width` 从侧壁投影极值生成尺寸，正值 `corner_radius` 只在四个圆柱角壁均唯一匹配时出 R 引线。零圆角方槽仍可映射唯一的平面侧壁尺寸，`corner_radius` 本身只列来源索引。导入实例姿态先逆变换回零件局部坐标；相邻孔槽合并侧壁、面缺失/分裂或目标重复时只列索引；契约拒绝的半宽圆角退化槽不映射尺寸。

`component` 是器件干涉检查用的矩形 envelope，CAD 将其标记为 `envelope` 并从最终物理 STEP 排除。`component.length/width/height` 保留在参数详图与来源索引，不将参数盒误报为最终 STEP 几何尺寸。

工程图的同版分析选择由 `Store.get_latest_completed_analysis_run` 在 SQLite 中按项目、修订、分析类型、完成状态和未过期条件过滤后取最新记录；复用现有分析详情读取，不迁移数据库，也不增加 HTTP 参数。最近20项列表仅服务列表界面，不再截断 PDF 的有效摘要。失败/取消记录不会改变已选摘要，更新的同版有效摘要若改变 PDF 内容，则不会复用旧内容的批准记录。

## 主要技术风险与应对

| 风险 | 当前应对与验证 |
|---|---|
| Python / arm64 wheel 可用性 | 隔离 venv，固定 CadQuery 版本，实际加载 OCP 和 STEP 回读；内核版本记录在结果中 |
| OCCT 布尔/圆角退化 | 每种特征做参数范围校验；检查结果实体合法性和连通性；失败回滚、保留诊断 |
| 跨版本拓扑引用不稳定 | P9.3 对已证明的生成来源按 OCCT 历史恢复，分裂/合并/消失显式失效并保护下游；未追踪路径不猜测恢复，历史快照保持原引用 |
| 并发旧任务覆盖 | expected_version + 提交时数据库CAS；前端验证 geometry.design_version |
| 几何成功误导制造判断 | 经验规则带来源/版本；专业检查 not_checked，界面与报告明确未生产验证 |
| STEP/STL交付错误 | 真实文件导出与 STEP 导入回归；导出排除器件包络；完整工程图和模具数据不冒充完成 |
| 凭据/本地服务暴露 | 本机账号、12小时会话、项目成员授权、在途 Agent 权限复查、Origin/Sec-Fetch 检查和 loopback；可用 `STRUCTURE_ALLOWED_ORIGINS` 精确限制 HTTPS 反代 Host/Origin，但仍需登录限速、密码找回、备份恢复与主机加固 |
| 依赖许可与分发 | 上游许可证与来源单列；二进制分发前整理完整第三方声明和 OCCT 相应义务 |

## 分阶段计划与验收门槛

| 阶段 | 产物 | 进入下一阶段的验证 |
|---|---|---|
| 1 检查与环境 | 本文、依赖、运行脚本、风险记录 | 可重建环境并加载内核 |
| 2 领域与契约 | 独立数据模型、DAG、v1协议、测试 | 非法参数、循环依赖、版本冲突能拒绝 |
| 3 CAD验证 | 真实外壳实体、修改、STEP/STL | 实体检查、体积变化、STEP回读 |
| 4 建模闭环 | 部件包络、规则、事务保存 | 干涉可复现、修改失败保留有效版本 |
| 5 三维编辑器 | 树、参数、视口、检查、历史 | UI编辑触发CAD重算且版本一致 |
| 6 Agent | 受控工具、本地解析、可配置适配器 | 真正工具修改；模型调用边界测试 |
| 7 候选搜索 | 随机种子、硬约束、目标明细 | 可复现，失败候选不评分 |
| 8 工程交付 | STEP/STL/JSON/BOM、回归与操作文档 | 实际文件测试和跨版本流程测试 |

后续扩展：经独立验证的钣金折弯表/回弹与成形规则；更完整的注塑倒扣/材料与供应商规则、通用连接强度检查；CNC 侧向加工/刀路与加工参数；独立圆角/倒角、工程图与 PDF 报告；FDM 切片器/支撑、材料方向性与打印质量验证；多用户任务调度、资源限额与超时取消；PWA。未实现项不在界面放成功占位按钮。


### P9.12 已暂存草稿历史与恢复（进行中）

经统一 Store 暂存的命令可独立撤销/重做，批量命令为一步；它与恢复已保存的项目历史版本分开。草稿的当前命令、撤销/重做栈和幂等重试键按账户/项目/来源版本保存到本机浏览器，正常保存仍是手动 CAS，一次成功只提交一个项目修订。刷新时恢复同账户同项目草稿，过期版本和权限变化冻结提交；成功保存或明确放弃才清理对应本机记录。存储不可用、损坏、超限或另一窗口改写时提示内存/持久化状态，不伪称已保存。localStorage 的跨窗口比较不是原子事务，服务端 CAS 仍为项目写入的最终保护。

该子集尚不覆盖未点击“暂存”的弹窗/画布内部编辑、通用复制粘贴/多选变换，P9.12 保持未完成。草稿恢复只涉及设计变更，不存账户密码、会话令牌或模型端点凭据。


P9.5 两锚点对称复用相同局部草图、实际 line/有向 arc 参数与 preview/CAS/STEP 路径。三引用保持 A/B/basis 的角色顺序，basis 是point中心或line无限轴；circle 在此关系的前两槽明确使用圆心，原通用圆周点函数不改，同心或等半径关系也不暗加。同一line/arc可在前两槽以不同参数复用，Jacobian对同一物理实体的列累加。中心为局部差之和的一半，轴为中点垂距/两锚沿轴分量；无名义value、每条保留2个原始mm残差，实际DOF仍按秩报告。

真实短轴问题同时影响优化与报告：Sym草图的Fixed物理坐标从优化变量精确消元，full-circle seam列继续排除；未固定basis line使用可逆中心/无量纲方向坐标，解析Sym导数复用于优化和rank，原其它关系残差保持。rank的basis列作可逆center/direction变换，再复用行列均衡，以保持极短轴平移与旋转的独立性。默认OCCT两点建边会折叠sub-confusion线段；该Sym路径对极短线直接构造原生Geom_Line、两个真实Vertex与参数区间，并检查B-rep有效，不放大几何。独立STEP单边reader仍会合并此尺度顶点，已保留为格式互通边界；构造轴不进入实体材料STEP，未开放该极小顶点的关联投影。最终新89/旧157联合246节点、20API、40图纸、378frontend unit/build、独立2browser与3下载STEP的2项检查均通过阶段验收；同版源码和具体命令/材料证据以开发计划最新接续及validation为准，P9.5整项仍未完成；P9.3验收范围见开发计划。


P9.5 非驱动参考尺寸沿用SketchConstraint的既有kind/引用/参数，增加default-true的严格driving状态。solve_sketch在数值转换和求解器选择前分离driving项，原CQ/SciPy与短轴/物理rank路径保持；成功验证实际entity edges后才共享量测line/arc/circle和参数点。SketchSolveReport的reference_dimensions仅保存constraint ID/kind/finite值，版本沿preview与geometry外层绑定；作者constraint_count保持总数，参考不进入残差/DOF/冗余。CAD对每个草图生成同版报告；unused invalid datum路径明确清掉量测。service校验完整source参考集，失败空值和协议错误均拒绝覆盖当前有效项目。 本子集的后端/API/完整browser/图纸/独立下载STEP已通过阶段验收，具体同版来源与命令见development-plan/validation；P9.5整项仍未完成；P9.3验收范围见开发计划。REF标签沿既有锚点与引线逐行避让，12/17标签实际bounds已验；视口行耗尽的密集情况保原位置，边界有shortcut记录。

制造注释入口拒绝false目标，轮廓资格、arc/circle/multiwire分类和实际STEP匹配忽略旁观reference，仅保留原driver门。前端从currentPreview绑定真实解/量测和REF标记，草稿变化/失败清旧值，持久草稿只保留driving/nullvalue/refs/positions；报告字段不反写输入。图纸来源索引须绑定同版成功报告并核ID/kind，缺失、旧版和失败显示未求解。当前低层50节点已通过，API/完整图纸和browser联验尚待最终终态，P9.5整项仍未完成；P9.3验收范围见开发计划。


## LINE及平行圆/有限圆弧关联正投影的重算路径

`model_projection`保留声明extrude root创建身份、唯一作者edge、有限line/arc的ordered真实Vertex keys及初次选择审计；完整circle没有作者端点。新proposal和直接新增link都重建当前root/body，核catalog选择与完整root边IsSame，再按目标Datum frame正投影；已存link只解析声明root阶段，consumer消耗最终边不影响关联。当前范围是同native Definition、独立四LINE/单circle/ARC+chord普通extrude root及有效独立/同root可恢复plane Datum。圆/弧从实际Circle读取中心/半径/轴与完整trim，目标法向须平行或反平行；有限弧保有序真实两端点，through取实际trim参数0.5，support直接来自实际Circle，不三点重拟圆。倾斜ellipse/elliptical arc、其它曲线、跨Definition/STEP、modified-edge阶段首次绑定仍未实施。单circle Section公共链复用此重算路径，专用来源、冻结范围与验收见[Section契约](sketch-section-contract.md)和计划。

CAD先求解生产root所需普通草图；linked sketch按consumer调用延迟解析，传实际来源/Datum到`ResolvedProjectionSketch`。所有solver分支精确排除投影line四坐标、circle三及arc五物理参数并检查普通约束冲突与实际曲线精度，root与consumer沿原DAG/缓存计算。内部projection_sketches只更新projected输入几何（line两端、circle中心/半径、arc三witness和support），service校验全部linked恰一次后合并，再完成同版Datum/报告/CAS；普通输入与来源审计保持。preview单独返回完整resolved+solved sketch供显式采用，drawing入口也重新解析实源并核当前snapshot，要求唯一成功且metadata/计数/finite frame匹配的报告。无新数据库表、solver框架或外部依赖。

空draft仅专用首proposal允许；普通快路径不加载Project/native CAD。source-aware payload携带当前存储Project，复用隔离worker的20s超时终止、权限与晚版本复核。前后端禁止直接改投影坐标/换源/单解link/复制/变换，construction与完整实体删除走原保护。JSON导入新项目建立原topology_origin并实算，原历史与失败工件保持；实现和验收进度以计划顶部为准。

## 模型交线与 worker 响应完整性

[交线解析](../backend/app/sketch_section.py)复用 `BRepAlgoAPI_Section`、根体的原生拓扑历史和实际祖先关系，验证同一 Definition 的单圆、完整斜切椭圆或四线闭环。Circle 和 Typed Ellipse 从独立单圆拉伸根体捕获唯一圆柱父面。Loop 从四个实际侧面捕获父面和共享轴边。首次捕获要求当前面和根体阶段面一致，后续按声明根体重算。关联几何交给共享的派生草图解析和求解锁定链，支持来源重建及同版消费者校验。原生证明和消费者范围见[Section 契约](sketch-section-contract.md)。

隔离 worker 在规范目标上下文生成完整 Sketch。每次 linked preview 通过私有 stdin 传入新的 32 字节密钥，worker 对完整结果计算 HMAC。服务端先验证响应完整性，再校验来源、类型、几何、求解报告和平面坐标系，保存仍受版本 CAS 约束。密钥和 MAC 留在私有协议。来源证明来自原生拓扑和实际求解。

P9.6回滚位置使用同一个Project的稳定before-ID游标；完整作者历史通过严格结构校验，当前几何只执行游标前有效特征。Project派生有效草图/Datum与inactive定义集合，CAD、存储、图纸、BOM、检查、分析和前端使用相同版本边界；休眠输入与实例配置保留，来源不能沿用旧报告伪装当前成功。工具、草稿和持久任务复用现有事务，状态见[回滚契约](contract.md#回滚位置p96)。
