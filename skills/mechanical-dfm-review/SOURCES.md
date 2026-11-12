# 来源与适配

本技能于 2026-11-09 从 [BaratiLab/mechanical-engineering-skills 的 dfm-review](https://github.com/BaratiLab/mechanical-engineering-skills/blob/119b1a946e2ea43784f5d045057b59757a1a7dd1/skills/dfm-review/SKILL.md) 的评审流程改写。固定 commit：`119b1a946e2ea43784f5d045057b59757a1a7dd1`。MIT 版权与许可原文保存在 [LICENSE.upstream](LICENSE.upstream)。

| 已审阅的上游路径 | 原始文件 SHA-256 |
| --- | --- |
| `skills/dfm-review/SKILL.md` | `b25a66b13049480e491971894807081b21dfbc4a404b9d17c16601aa7127e68f` |
| `skills/dfm-review/references/rules.md` | `4eaad04454a048eb7e0e3dbc3520459649eaf2b52eed07e1159f25f424d39096` |
| `skills/dfm-review/references/process_select.md` | `58912220226733cc2eb18567bbf0a9ebde850136b7614a373b451b24bff493aa` |
| `LICENSE` | `6f39e04fa146498cf0c8a76c40325c2938f11189c1cac4d5b6f4f33246658d47` |

保留工艺/功能澄清、几何事实、逐特征问题、成本因素、DFA 与保留功能的评审顺序。改为本项目已有受控工具和同版规则结果；删除直接执行 CadQuery 的流程、经验数值表、报价、产量分界、无实测装配时间的 DFA 指数和未经用户授权的连接替换。铸造、SLA/SLS 等不属于当前支持工艺，未纳入运行时能力。

运行时只加载适配后的 `SKILL.md`；上游程序、参考表、来源文件和许可证不注入模型，不会联网获取或执行。修改适配内容时增加技能版本，并重验运行时请求与现有工具约束。
