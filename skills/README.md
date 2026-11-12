# 设计助手运行时技能

这些技能供平台内配置的 OpenAI-compatible 模型使用。`backend/app/agent.py` 显式加载以下三份 `SKILL.md`，作为系统提示词中的设计指引；本地命令解析模式不使用模型技能。

| 技能 | 用途 | 来源 |
| --- | --- | --- |
| [mechanical-product-design](mechanical-product-design/SKILL.md) | 产品结构选择与当前 CAD 工具映射 | 现有仓库技能，[来源](mechanical-product-design/SOURCES.md) |
| [mechanical-dfm-review](mechanical-dfm-review/SKILL.md) | 四工艺与装配评审 | BaratiLab / dfm-review，MIT，[固定版本与适配](mechanical-dfm-review/SOURCES.md) |
| [mechanical-engineering-review](mechanical-engineering-review/SKILL.md) | 载荷路径、接口、间隙与工程结论复核 | capwitf / cad-engineering-sanity，MIT，[固定版本与适配](mechanical-engineering-review/SOURCES.md) |

没有技能市场、动态目录扫描、运行时下载或任意代码执行。只有表中显式登记的文本被加载，来源和许可证文件不进入模型上下文；新增文本不会改变 `get_capabilities`、工具 schema、权限、参数锁、版本 CAS 或失败回滚。

技能在后端进程导入时读取，更新文件后需重启后端。新任务使用当前文本；任务检查点保存完整系统提示词（含技能版本与来源 commit），进程中断后重放继续使用原文本。新一轮对话只继承用户/助手消息并创建当前提示词；用户明确恢复暂停任务时也会重新规划。无需迁移数据库。

更新时审读上游及引用内容，固定完整 commit 与 SHA-256，保留许可证，按现有工具改写；不把经验表转成已验证阈值。`scripts/ci_changed_tests.py` 为技能变更选择 Agent 回归。模拟提供商测试验证接入与边界，不能证明真实模型一定遵循文本，也不替代 CAD、制造和求解器验收。
