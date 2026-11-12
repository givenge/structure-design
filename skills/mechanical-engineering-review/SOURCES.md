# 来源与适配

本技能于 2026-11-09 从 [capwitf/mechanical-cad-skills 的 cad-engineering-sanity](https://github.com/capwitf/mechanical-cad-skills/blob/aa431596857b9afb8026aebf178a8f70f23fe698/cad-engineering-sanity/SKILL.md) 改写。固定 commit：`aa431596857b9afb8026aebf178a8f70f23fe698`。MIT 版权与许可原文保存在 [LICENSE.upstream](LICENSE.upstream)。

| 已审阅的上游路径 | 原始文件 SHA-256 |
| --- | --- |
| `cad-engineering-sanity/SKILL.md` | `e2b34cacfbd2d0759db47a11cc54e49b91196474447299f372aeec099d80d9a2` |
| `LICENSE` | `3905e653629fe72f49fc437ae85c26966cfd7a6063e1ba41e129d4a53eea674e` |

保留载荷路径、接口、材料、厚度、间隙、工艺、失效模式及结论证据分级。将上游较宽的 `Verified` 定义收紧为本项目同版本工具实际证明的范围；渲染不能证明 B-rep、配合、强度或制造合格。删除无关类别的强制量化、完整表格和调用其它 `cad-*` skills 的 Handoff；补充当前材料快照、单位/坐标、版本与受控工具约束。

上游该目录只有技能文本及 Codex 显示元数据，没有脚本或二进制。运行时仅加载本地适配后的 `SKILL.md`，不加载上游元数据、不下载其它技能、不新增分析执行器。修改适配内容时增加技能版本，并重验运行时请求与现有工具约束。
