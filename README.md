# 微信回复助手

一款运行在电脑上的微信 AI 自动回复工具。别人给你发微信时，AI 自动帮你回复。

## 功能特性

- **多 AI 接入**：支持 DeepSeek、OpenAI GPT、Grok(xAI)、豆包(字节) 四大服务商，一键切换
- **关键词自动回复**：完全免费，命中关键词自动回复预设内容，不调用 AI
- **两种模式**：AI 智能模式（需要 API Key）/ 仅关键词模式（免费，不需要 Key）
- **人设定制**：全局人设 + 单人专属人设，给不同的人用不同口吻
- **费用控制**：每日 token 预算、回复长度、上下文条数可调，实时查看用量
- **防打扰**：白名单/黑名单、冷却时间、回复延迟、群聊仅@我回复
- **手动兜底**：监听漏了的消息，一条指令手动补回复

## 系统要求

- Windows 10 / 11 64位
- 微信 PC 4.1.8（必须，其他版本可能无法连接）

## 快速开始

### 方式一：直接运行 exe（推荐）

1. 安装微信 PC 4.1.8 并登录
2. 双击 `微信回复助手.exe`
3. 按配置引导选择是否接入 AI、选服务商、填 API Key、选模型
4. 完成后自动开始监听消息

### 方式二：从源码运行

```bash
# 安装依赖
pip install -r requirements.txt

# 运行
python main.py

# 首次配置
python main.py --setup

# 模拟测试（不连接微信）
python main.py --mock
```

## 控制台指令

在 `bot>` 提示符后输入指令，按回车执行。输入 `help` 查看全部指令。

### AI 相关
| 指令 | 说明 |
|---|---|
| `ai on` / `ai off` | 开启/关闭 AI（关闭后仅关键词回复） |
| `provider` | 查看当前服务商 |
| `provider grok` | 切换服务商 |
| `apikey deepseek sk-xxx` | 设置 API Key |
| `model` | 查看推荐模型 |
| `model deepseek deepseek-chat` | 设置模型 |
| `think on` / `think off` | 深度思考开关 |
| `search on` / `search off` | 联网搜索开关 |

### 关键词回复
| 指令 | 说明 |
|---|---|
| `keyword` | 查看规则 |
| `keyword add 在吗=在的呢~` | 添加规则 |
| `keyword del 在吗` | 删除规则 |
| `keyword on` / `keyword off` | 开关 |

### 其他
| 指令 | 说明 |
|---|---|
| `status` | 查看运行状态 |
| `pause` / `resume` | 暂停/恢复 |
| `manual 张三 对方消息` | 手动补回复 |
| `reset` | 清空记忆 |
| `quit` | 退出 |

完整指令列表请输入 `help` 或参考使用说明文档。

## 项目结构

```
├── main.py           # 主程序入口，控制台交互
├── config.py         # 配置管理，配置引导
├── wechat_bot.py     # 微信机器人核心，消息监听与回复
├── llm_client.py     # 多服务商 LLM 客户端
├── memory.py         # 对话记忆管理
├── requirements.txt  # 依赖列表
└── assets/           # 图标等资源
```

## 注意事项

1. 本工具为个人效率工具，请勿用于营销、骚扰、诈骗、群发广告
2. 自动操作微信存在账号风险，建议使用小号测试
3. 涉及转账、红包、验证码的消息建议用关键词回复或黑名单拦截
4. `config.json` 中存有 API Key，请勿上传到公开仓库（已在 .gitignore 中排除）
5. 必须使用微信 PC 4.1.8 版本

## 许可证

个人使用，请勿用于非法用途。
