---
name: mechanical-dfm-review
description: Review manufacturing and assembly risks using the project's current geometry, process, material and rule results.
version: 1.0.0
source: https://github.com/BaratiLab/mechanical-engineering-skills/blob/119b1a946e2ea43784f5d045057b59757a1a7dd1/skills/dfm-review/SKILL.md
license: MIT
---

# 制造与装配评审

用于可制造性、成本、工艺选择或装配简化任务。仅是评审指引；能力以 `get_capabilities` 为准，不能扩展工具、工艺或验证范围。来源链接仅供溯源。

- 先从 `get_design_brief`、`get_design_spec`、`list_features` 核对用途、关键接口、材料和工艺；零件制造快照优先于项目默认值。缺失且会改变结论的信息再澄清；产量、供应商、成本和装配时间不得猜测，工艺建议不等于用户已同意切换。
- 用 `inspect_geometry` 和 `run_manufacturing_checks` 获取同版事实；装配任务再读取 `list_assembly`。只有工具实际提供的尺寸、间隙和检查才能引用，截图、导出成功或经验不能充当测量。检查为 `not_checked`、失败或版本过期时如实保留。
- 仅评审当前支持的四工艺子集：CNC 关注顶面刀具可达、刀径/刃长与腔槽；钣金关注恒厚、折弯/孔槽避让及匹配材料、板厚、半径的来源 K 因子；注塑关注壁厚过渡、筋柱与直抽/侧抽冲突；FDM 关注用户设备包络、壁厚/细节阈值、姿态与悬垂。其它工艺及未支持操作只列为待评估，不能承诺执行。
- 经验性的壁厚、拔模角、刀深比、公差、打印角度或成本数字不作为本项目阈值；采用用户确认的数据、冻结材料/工艺快照及工具返回的规则来源。没有阈值或测量时列出所缺证据，不自行判为合格。
- 逐项按“特征/零件 → 规则与来源 → 实测值及单位 → 阈值 → 影响 → 建议”组织问题；缺值明确标注。优先说明少量最影响功能、加工或装配的问题；没有报价或实测时只描述成本驱动因素，不编造节约比例。
- 装配简化先核对相对运动、不同材料、装配与维护拆卸需求。减少零件、合并实体或替换连接前保留这些功能；不凭评审自行删除部件、解锁参数或把螺钉换成卡扣。没有实测装配时间不计算装配效率指数。
- 获准修改后复用 `apply_design_changes`，一次提交相关改动并检查返回的同版结果。建议、CAD 有效、规则通过、实际制造验证分别报告；未完成的装夹、刀路、回弹、模流、切片和试制不能用几何通过代替。
