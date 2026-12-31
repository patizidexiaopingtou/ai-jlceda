# 0.65 协同工具

在技能目录下用 python -B 运行 scripts 中的脚本。模型日常只读输出摘要。以下六个入口可分别使用，现阶段仅 DFM 支持直接调度 OpenCode，其他类型由主模型根据计划分派。

| 任务 | 命令参数 | 使用边界 |
|---|---|---|
| 分工 | task_router.py "任务描述" | primary 处理工程决策，worker 执行已授权的常规任务，script 处理确定性检查。已受派传 --assigned。不可将文本命中当授权 |
| 续做 | project_state.py show ROOT | 先检查工程来源及版本，状态只作线索 |
| 写入 | project_state.py update ROOT --patch changes.json --expected N | 写入 ROOT/.ai-jlceda/project.json，N 是读取时的 revision。顶层浅合并，数组整项替换，冲突先重读再决定。约束、未决项和验证结果不得擅自覆盖 |
| 增量 | incremental_check.py before.json now.json | 仅生成计划。正式交付加 --final 强制全检，并实际运行所有检查 |
| 自动派工 | dispatch.py parse dfm.zip --board R4-7 --out newjob | 支持 parse、inspect、run，按派工速查指定参数。禁止递归调度。只记录副模型实际回报的用量，不估算节省百分比 |
| 验收 | result_guard.py newjob | 复核输入摘要、命令、回执、报告和原生包。有效 BLOCK 退出 1，环境或证据错误退出 2。证据完整与制造合格分别判断 |
| 排错 | experience_match.py "错误原文" --limit 3 | 离线关键词匹配，只提供建议，不能自动更改规则、豁免或杀进程 |

## 增量输入

同一工程同一板的两份扁平 JSON 必须提供 tool、rules、schematic、bom、placement、routing、copper、mask、silk、outline、drill。全部取可信版本或分类内容摘要。不要用文件名、时间或占位符代替摘要。上一份另含 passed 数组，取自该版已验收的检查，可用名称为 erc、sync、drc、copper、mask、silk、dfm、bom、cpl。输入不全、不可追溯、跨板、工艺变化或历史记录可疑时全检。复用仅限迭代，不复用未通过的报告。

## 并行纪律

按模块隔离工作目录，先约定输入、输出和退出码，每个写入者只修改自己的文件。共享客户端串行。主模型负责联调，必须用真实格式的通过、带警告与阻断报告检验接口。结果摘要、回执与原始证据冲突时拒绝放行。
