# 来源与移植说明

本项目技能由本仓库重新编写，参考了以下公开 Agent Skill 对“按闭合方式选择结构”“把卡扣几何与材料/制造验证分开”的组织方式；未复制其 CAD 代码、数值表或大段原文。

- [n3r/AgentCAD enclosures skill](https://github.com/n3r/AgentCAD/blob/main/agentcad/skills/enclosures/SKILL.md)
- [n3r/AgentCAD snap-fits skill](https://github.com/n3r/AgentCAD/blob/main/agentcad/skills/snap-fits/SKILL.md)
- 源码快照：`n3r/AgentCAD` commit `4b00aa5`；仓库声明 Apache-2.0，见其 [LICENSE](https://github.com/n3r/AgentCAD/blob/main/LICENSE)。

上游示例使用 build123d；本技能已改写为本项目的受控工具名、`snap_fit` schema、OCCT 重算和规则编号。上游的数值表不会被当作本项目已验证的材料数据。
