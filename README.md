# Smart QQ Group for AstrBot

面向 QQ 群的 AstrBot 智能管理插件，迁移自 [Smart_Group_Bot](https://github.com/Hamster-Prime/Smart_Group_Bot) 的核心设计。插件复用 AstrBot 已配置的模型、人格、工具和 QQ 适配器，不再运行独立 Telegram Bot。

## 功能

- 最近群消息归档、永久群记忆和 LLM 上下文增强。
- 关键词、正则和可选 LLM 语义审核。
- 违规计数、自动禁言、撤回、踢出和全局封禁。
- 新成员欢迎、封禁用户重入拦截和批量入群爆破保护。
- 关键词自动回复、循环定时消息和民主投票移出。
- 按 QQ 群隔离的 SQLite 持久化数据。
- AstrBot WebUI 可视化配置，并复用 AstrBot 的模型供应商。

## 平台兼容

| 能力 | NapCat/OneBot (`aiocqhttp`) | QQ 官方机器人 |
| --- | --- | --- |
| AI 对话、群记忆、静态/语义审核 | 支持 | 支持 |
| 关键词自动回复 | 支持 | 支持 |
| 撤回、禁言、踢出、全群禁言 | 支持，需要机器人管理员权限 | 平台接口不支持时自动降级 |
| 入群事件、欢迎、爆破保护 | 支持 | 取决于官方事件权限 |
| 主动定时消息 | 支持 | AstrBot 当前不支持官方 QQ 主动发送 |

Telegram Mini App 被 AstrBot WebUI 替代；多模型、人格、TTS、知识库 RAG 和工具调用由 AstrBot 本身提供。Telegram 专属的人机验证、贴纸文件 ID、内联按钮和 ChatPermissions 没有 QQ 等价接口，不能逐字节复刻。插件实现的是 QQ 平台上的等价管理语义。

## 安装

在 AstrBot WebUI 的插件安装页面填写：

```text
https://github.com/Hmily1223/astrbot_plugin_smart_qq_group
```

也可以将仓库克隆到 AstrBot 的 `data/plugins/astrbot_plugin_smart_qq_group/` 后重载插件。推荐使用 NapCat 配合 AstrBot 的 `aiocqhttp` 适配器，以获得完整群管理能力。

要求 AstrBot `>= 4.9.2, < 5`，已在 AstrBot `4.27.3` 和 Python `3.12` 上完成集成测试。模型供应商、唤醒词、仅 @ 回复和人格仍在 AstrBot WebUI 中配置。

## 命令

```text
/smart status

/smart rule add 违禁词
/smart rule regex 正则表达式
/smart rule list
/smart rule delete 规则ID

/smart memory add 群长期事实
/smart memory list
/smart memory delete 记忆ID

/smart warning get QQ号
/smart warning clear QQ号
/smart mute QQ号 秒数
/smart kick QQ号
/smart ban QQ号 原因
/smart unban QQ号
/smart raid true|false

/smart keyword add contains 触发词 => 回复内容
/smart keyword list
/smart keyword delete 条目ID

/smart schedule add 间隔分钟 消息内容
/smart schedule list
/smart schedule delete 条目ID

/smart vote start 目标QQ号 所需票数 原因
/smart vote cast 投票ID
```

修改审核、记忆、成员和自动化配置需要 AstrBot 管理员权限。投票命令可供普通群成员使用。

## 数据与安全

数据库位于：

```text
data/plugin_data/astrbot_plugin_smart_qq_group/smart_qq.db
```

每个群的数据按群号隔离。群聊历史在注入模型时被明确标记为不可信内容并限制长度。LLM 语义审核默认关闭，开启后会对每条普通群消息产生一次模型请求。

## 开发与测试

```bash
python -m unittest discover -s tests -v
ruff check .
```

测试覆盖存储隔离、审核解析、违规记录、全局封禁、入群窗口、关键词回复、定时消息、投票状态机、OneBot 动作映射，以及 AstrBot 插件注册与生命周期。

## 许可与来源

本项目使用 MIT License。上游 `Smart_Group_Bot` 的原始版权声明已保留；本插件的 AstrBot/QQ 适配代码为独立重写。
