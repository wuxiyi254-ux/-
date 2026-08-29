# -*- coding: utf-8 -*-
"""
配置管理模块：负责读取 / 写入 config.json，并在首次运行时提供交互式配置引导。

交互式引导遵循“可自定义、可交互”原则：所有参数都通过 input() 输入，可随时用
`python main.py --setup` 重新配置。
"""
import json
import os
import sys

if getattr(sys, "frozen", False):
    # 打包为 exe 后，配置文件放在 exe 同目录（便于用户编辑/持久化）
    _APP_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    _APP_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(_APP_DIR, "config.json")

# ---------------------------------------------------------------------------
# 服务商元信息：id -> (显示名, 是否支持深度思考, 是否支持联网搜索)
# ---------------------------------------------------------------------------
PROVIDER_META = {
    "deepseek": {"name": "DeepSeek", "thinking": True, "web_search": False},
    "openai": {"name": "OpenAI GPT", "thinking": True, "web_search": True},
    "grok": {"name": "Grok (xAI)", "thinking": True, "web_search": True},
    "doubao": {"name": "豆包（火山方舟）", "thinking": True, "web_search": True},
}

# 各服务商推荐模型：[(模型名, 说明), ...]
PROVIDER_MODELS = {
    "deepseek": [
        ("deepseek-chat", "V3 均衡版（推荐，便宜好用）"),
        ("deepseek-v4-flash", "V4 flash 最快最便宜"),
        ("deepseek-v4-pro", "V4 pro 最强最贵"),
        ("deepseek-reasoner", "R1 推理版（适合数学/逻辑，可开深度思考）"),
    ],
    "openai": [
        ("gpt-4o-mini", "便宜快（推荐）"),
        ("gpt-4o", "均衡版"),
        ("o4-mini", "o 系列推理版（可开深度思考）"),
        ("gpt-5", "最新最强（贵）"),
    ],
    "grok": [
        ("grok-3-mini", "便宜快（推荐）"),
        ("grok-3", "均衡版"),
        ("grok-4", "最新版"),
    ],
    "doubao": [
        ("doubao-seed-1.6-flash", "便宜快（推荐）"),
        ("doubao-seed-1.6-pro", "均衡版"),
        ("doubao-1.5-pro-32k", "长上下文版（32k）"),
    ],
}

DEFAULT_CONFIG = {
    # ---------------- 总开关 ----------------
    "enable_ai": True,                # 是否接入AI（False=仅关键词自动回复，不需要API Key）
    # ---------------- 多服务商 AI 接入 ----------------
    "provider": {
        "active": "deepseek",        # 当前使用的服务商：deepseek / openai / grok / doubao
        "thinking": False,           # 深度思考总开关（on 更聪明但更烧 token）
        "web_search": False,         # 联网搜索总开关（需服务商支持）
        "temperature": 0.7,
        "max_tokens": 300,           # 全局回复长度上限（输出最贵，调小省钱）
        "timeout": 60,
        "providers": {
            "deepseek": {
                "name": "DeepSeek",
                "api_key": "",                     # sk- 开头
                "base_url": "https://api.deepseek.com",
                "model": "deepseek-chat",
                "thinking": True,                  # 该服务商是否支持深度思考
                "web_search": False,               # 该服务商是否支持联网搜索
            },
            "openai": {
                "name": "OpenAI GPT",
                "api_key": "",                     # sk- 开头
                "base_url": "https://api.openai.com/v1",
                "model": "gpt-4o-mini",            # 便宜好用；o 系列模型可开启深度思考
                "thinking": True,
                "web_search": True,
            },
            "grok": {
                "name": "Grok (xAI)",
                "api_key": "",                     # xai- 开头
                "base_url": "https://api.x.ai/v1",
                "model": "grok-3-mini",
                "thinking": True,
                "web_search": True,
            },
            "doubao": {
                "name": "豆包（火山方舟）",
                "api_key": "",                     # 火山方舟 API Key
                "base_url": "https://ark.cn-beijing.volces.com/api/v3",
                "model": "doubao-seed-1.6-flash",
                "thinking": True,
                "web_search": True,
            },
        },
    },
    # ---------------- 回复范围 ----------------
    "reply": {
        "mode": "all",                    # all=所有好友都自动回复；whitelist=仅白名单
        "whitelist": [],                  # 白名单（名称，子串匹配），mode=whitelist 时生效
        "blacklist": [],                  # 黑名单（好友名/群名，子串匹配），永远不回复
        "trigger_keywords": [],           # 触发关键词，为空=收到任何消息都回；非空=仅命中才回
        "group_reply": False,             # 是否在群里自动回复
        "group_at_only": True,            # 群里仅当有人 @ 我 时回复
        "my_nickname": "",                # 我在群里的昵称，用于识别 @我
        "fallback": "我现在不太方便打字，看到后尽快回你～",
        "fallback_on_error": True,        # AI 出错时是否发送兜底文案
    },
    # ---------------- 关键词自动回复 ----------------
    # 命中关键词时直接回复预设内容，不调用 AI（免费、即时、可控）
    "keyword_reply": {
        "enabled": True,                  # 关键词自动回复总开关
        "rules": [],                      # [{"keyword": "在吗", "reply": "在的呢～"}, ...]
    },
    # ---------------- 防打扰 ----------------
    "safety": {
        "cooldown_seconds": 20,           # 同一会话两次自动回复的最小间隔（防刷屏）
        "dedupe_window_seconds": 300,     # 相同(会话,发送者,内容)在此窗口内只处理一次（防重复）
        "max_consecutive": 3,             # 单个会话连续自动回复上限（额外保险）
        "max_reply_length": 300,          # 单条回复最大长度
        "reply_delay": 2,                 # 收到消息到发送回复的等待秒数（模拟真人；0=立即）
    },
    "memory": {
        "max_history": 6,                 # 每会话保留的上下文条数（越小输入 token 越少越省）
    },
    "bot": {
        "poll_interval": 2,               # 轮询新消息间隔（秒）
        "max_chats_per_tick": 10,         # 每轮最多处理的会话数
    },
    "cost": {
        "daily_token_budget": 0,          # 每日 token 用量预算（0=不限制；超过后当天自动停回，次日重置）
    },
    "persona": (
        "你是一位耐心、亲切、善于为学生做学习规划的老师，正在替我回复微信消息。要求：\n"
        "1. 用老师温和鼓励的口吻，自然、口语化，像真人聊天；\n"
        "2. 回复尽量简短（一般不超过50字，对方提复杂问题时可适当展开）；\n"
        "3. 涉及学习、作业、计划等问题时，给出清晰、可执行的小建议，可用数字分点，但不要用符号堆砌；\n"
        "4. 不要使用 Markdown 语法，不要堆砌符号，可少量使用微信表情；\n"
        "5. 遇到不知道或无法确认的事，就说“晚点回复你”，不要编造；\n"
        "6. 不要暴露你在替人回复或你是 AI 这件事。"
    ),
    "personas": {},          # 按联系人覆盖人设：{"张三": "对张三用这个人设…"}，未设置的走上面的全局 persona
    "contact_max_tokens": {},    # 按联系人覆盖回复 token 上限：{"张三": 150}，未设置的走 provider.max_tokens
    "contact_max_history": {},   # 按联系人覆盖上下文记忆条数：{"张三": 12}，未设置的走 memory.max_history
    "contact_max_reply_length": {},  # 按联系人覆盖单条回复字符上限：{"张三": 1500}，未设置的走 safety.max_reply_length
}


def _deep_merge(defaults, user):
    """递归合并：以 user 覆盖 defaults，保证缺失键被补齐。"""
    if not isinstance(user, dict):
        return user
    out = dict(defaults)
    for k, v in user.items():
        if k in out and isinstance(out[k], dict) and isinstance(v, dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config(path=CONFIG_PATH):
    """读取配置，缺失的键用默认值补齐。"""
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                user_cfg = json.load(f)
            return _deep_merge(DEFAULT_CONFIG, user_cfg)
        except (json.JSONDecodeError, OSError) as e:
            print(f"[警告] 读取 {path} 失败（{e}），将使用默认配置。")
            return json.loads(json.dumps(DEFAULT_CONFIG, ensure_ascii=False))
    return json.loads(json.dumps(DEFAULT_CONFIG, ensure_ascii=False))


def save_config(cfg, path=CONFIG_PATH):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def _ask(question, default=None):
    """带默认值的输入：直接回车则取默认值。"""
    if default is None or default == "":
        prompt = f"{question}："
    else:
        prompt = f"{question}（默认 {default}）："
    while True:
        try:
            val = input(prompt).strip()
        except (EOFError, KeyboardInterrupt):
            print("\n已取消配置。")
            raise SystemExit(0)
        if val == "":
            if default is not None:
                return default
            print("该项不能为空，请重新输入。")
            continue
        return val


def _ask_int(question, default, minimum=0):
    while True:
        val = _ask(question, default)
        try:
            n = int(val)
            if n >= minimum:
                return n
        except ValueError:
            pass
        print(f"请输入不小于 {minimum} 的整数。")


def _ask_yesno(question, default="n"):
    val = _ask(question, "y/n" if default == "" else ("y" if default else "n")).lower()
    return val.startswith(("y", "是"))


def _ask_list(question, default=""):
    """逗号/空格/换行分隔成列表。"""
    val = _ask(question, default if default else "")
    items = [x.strip() for x in val.replace("，", ",").replace("\n", ",").split(",") if x.strip()]
    return items


def _ask_choice(question, choices, default=None):
    """列出选项让用户输入数字选择，也可直接输入自定义值。
    choices: [(value, description), ...]
    """
    print(f"\n{question}")
    for i, (val, desc) in enumerate(choices, 1):
        marker = "  ← 默认" if val == default else ""
        print(f"  {i}. {val}  —  {desc}{marker}")
    print("  （输入数字选择，或直接输入其他模型名，回车=用默认）")
    while True:
        try:
            val = input("请选择：").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n已取消配置。")
            raise SystemExit(0)
        if val == "":
            if default:
                return default
            print("请输入数字或模型名。")
            continue
        if val.isdigit():
            idx = int(val) - 1
            if 0 <= idx < len(choices):
                return choices[idx][0]
            print(f"数字应在 1~{len(choices)} 之间。")
            continue
        return val


def setup_config(cfg=None):
    """交互式配置引导，返回更新后的配置 dict。"""
    if cfg is None:
        cfg = load_config()
    print("=" * 56)
    print("  微信回复助手 · 配置引导")
    print("  （直接回车=使用默认值，随时 Ctrl+C 取消）")
    print("=" * 56)

    print("\n【1/4】AI 接入")
    cfg["enable_ai"] = _ask_yesno(
        "是否接入 AI 自动回复？（y=需要API Key，AI智能回复；n=仅关键词自动回复，免费、不需要Key）",
        "y" if cfg.get("enable_ai", True) else "n",
    )
    if cfg["enable_ai"]:
        names = " / ".join(f"{k}({PROVIDER_META[k]['name']})" for k in PROVIDER_META)
        active = _ask(f"使用哪个服务商？（{names}）", cfg["provider"]["active"]).lower()
        if active not in cfg["provider"]["providers"]:
            print(f"未知服务商 {active}，已回退到 deepseek。")
            active = "deepseek"
        cfg["provider"]["active"] = active
        p = cfg["provider"]["providers"][active]
        p["api_key"] = _ask(f"请输入 {PROVIDER_META[active]['name']} 的 API Key", p["api_key"])
        p["model"] = _ask_choice(
            f"选择 {PROVIDER_META[active]['name']} 的模型",
            PROVIDER_MODELS.get(active, []),
            p["model"],
        )
        cfg["provider"]["thinking"] = _ask_yesno("开启深度思考？（开=更聪明但更烧 token）", cfg["provider"]["thinking"])
        if PROVIDER_META[active]["web_search"]:
            cfg["provider"]["web_search"] = _ask_yesno("开启联网搜索？（需服务商支持）", cfg["provider"]["web_search"])
    else:
        print("  → 已关闭 AI，将仅使用关键词自动回复（可稍后用指令开启）。")
        cfg["keyword_reply"]["enabled"] = True

    print("\n【2/4】回复范围")
    mode = _ask("回复模式：1=所有好友  2=仅白名单", "1" if cfg["reply"]["mode"] == "all" else "2")
    cfg["reply"]["mode"] = "all" if mode == "1" else "whitelist"
    if cfg["reply"]["mode"] == "whitelist":
        cfg["reply"]["whitelist"] = _ask_list("白名单好友（逗号分隔）", "，".join(cfg["reply"]["whitelist"]))
    cfg["reply"]["group_reply"] = _ask_yesno("是否在群聊里自动回复？", cfg["reply"]["group_reply"])
    if cfg["reply"]["group_reply"]:
        cfg["reply"]["group_at_only"] = _ask_yesno("仅在被 @ 时回复？", cfg["reply"]["group_at_only"])
        if cfg["reply"]["group_at_only"]:
            cfg["reply"]["my_nickname"] = _ask("你在群里的昵称（用于识别 @你）", cfg["reply"]["my_nickname"])
    cfg["reply"]["trigger_keywords"] = _ask_list(
        "触发关键词（逗号分隔；留空=收到任何消息都回复）",
        "，".join(cfg["reply"]["trigger_keywords"]),
    )
    cfg["reply"]["blacklist"] = _ask_list("黑名单（逗号分隔；留空=无）", "，".join(cfg["reply"]["blacklist"]))

    print("\n【3/4】防打扰设置")
    cfg["safety"]["cooldown_seconds"] = _ask_int("两次自动回复的最小间隔（秒）", cfg["safety"]["cooldown_seconds"])
    cfg["memory"]["max_history"] = _ask_int("每会话保留的上下文条数", cfg["memory"]["max_history"])

    print("\n【4/4】其他")
    cfg["bot"]["poll_interval"] = _ask_int("轮询间隔（秒）", cfg["bot"]["poll_interval"])

    print("\n配置完成，已保存到 config.json（可随时用 --setup 重新配置，或用控制台指令随时调整）。")
    return cfg


if __name__ == "__main__":
    new_cfg = setup_config(load_config())
    save_config(new_cfg, CONFIG_PATH)
    print("配置文件已保存：", CONFIG_PATH)
