# -*- coding: utf-8 -*-
"""
微信回复助手 —— 启动入口（纯文字控制台工作台）。

用法：
    python main.py            正常启动（首次运行会自动进入配置引导）
    python main.py --setup    重新运行配置引导
    python main.py --mock     模拟模式：不连微信，用脚本化消息做干跑自测
"""
import argparse
import os
import queue
import sys
import threading

# 保证以项目根目录运行
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from config import CONFIG_PATH, load_config, save_config, setup_config, PROVIDER_META, PROVIDER_MODELS  # noqa: E402
from llm_client import LLMClient  # noqa: E402
from memory import ChatMemory  # noqa: E402
from wechat_bot import MockWxDriver, RealWxDriver, WeChatBot  # noqa: E402

APP_NAME = "微信回复助手"


def _setup_console():
    """确保控制台按 UTF-8 显示中文/符号（兼容各种 Windows 代码页，避免 GBK 报错）。"""
    if getattr(sys, "frozen", False):
        try:
            os.system("chcp 65001 >nul 2>&1")
        except Exception:
            pass
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


_setup_console()

APP_VERSION = "1.2.0"

BANNER = f"""
╔══════════════════════════════════════════════════════╗
║          微 信 回 复 助 手   v{APP_VERSION}                  ║
║          多 AI 接入 · 关键词回复 · 智能值班          ║
╠══════════════════════════════════════════════════════╣
║  [AI]   provider 切换服务商    apikey 设置密钥       ║
║         model 选择模型         think 深度思考开关     ║
║         search 联网搜索开关    ai on/off AI总开关     ║
║  [关键词] keyword 查看规则     keyword add 词=回复   ║
║         keyword del 词         keyword on/off 开关    ║
║  [人设]  persona 查看          persona 联系人 人设    ║
║         gpersona 全局人设      delpersona 删除        ║
║  [范围]  mode all/whitelist    add/del 白名单        ║
║         block/unblock 黑名单   group on/off 群回复    ║
║         trigger 触发词          nickname 群昵称        ║
║  [费用]  budget 每日预算        usage 今日用量         ║
║         maxtokens 回复上限      history 上下文条数     ║
║  [节奏]  cooldown 冷却秒数      delay 回复延迟秒      ║
║  [其他]  manual 手动补回复      reset 清空记忆         ║
║         status 状态             pause/resume 暂停恢复  ║
║         help 帮助               quit 退出              ║
╠══════════════════════════════════════════════════════╣
║  支持：DeepSeek / OpenAI GPT / Grok / 豆包           ║
║  适配：微信 PC 4.1.8    系统：Windows 10/11 64位     ║
╚══════════════════════════════════════════════════════╝
"""


def make_ai(cfg):
    """按当前配置构建多服务商 LLM 客户端。"""
    pv = cfg["provider"]
    pid = pv["active"]
    p = pv["providers"].get(pid) or {}
    return LLMClient(
        provider=pid,
        api_key=p.get("api_key", ""),
        base_url=p.get("base_url", ""),
        model=p.get("model", ""),
        temperature=pv.get("temperature", 0.7),
        max_tokens=pv.get("max_tokens", 300),
        timeout=pv.get("timeout", 60),
        thinking=bool(pv.get("thinking")),
        web_search=bool(pv.get("web_search")),
    )


def provider_has_key(cfg, pid):
    if not cfg.get("enable_ai", True):
        return True  # 未开启AI时不需要Key
    return bool((cfg["provider"]["providers"].get(pid) or {}).get("api_key"))


def provider_name(cfg, pid):
    return (cfg["provider"]["providers"].get(pid) or {}).get("name") or PROVIDER_META.get(pid, {}).get("name", pid)


def run_mock(cfg, log=print):
    """模拟模式：不连接微信，验证自动回复逻辑是否正常。"""
    log(f"进入【模拟模式】：不连接微信，模拟一条私聊消息 + 一条群消息。\n")
    driver = MockWxDriver(log=log)
    # 用真实 AI（若当前服务商已配 key），否则用固定回复的假 AI
    if provider_has_key(cfg, cfg["provider"]["active"]):
        ai = make_ai(cfg)
    else:
        class _FakeAI:
            def chat(self, messages, max_tokens=None):
                return "收到，我晚点回复你～"

        ai = _FakeAI()

    bot = WeChatBot(cfg, driver, ai, log=log)

    # 场景1：私聊
    driver.feed("张三", "", "在吗？晚上一起吃饭吗", is_group=False)
    # 场景2：群聊（若群回复开启且配置了昵称）
    if cfg["reply"]["group_reply"] and cfg["reply"].get("my_nickname"):
        driver.feed("老同学群", "李四", f"@{cfg['reply']['my_nickname']} 周末聚会你来不来？", is_group=True)

    bot._tick()
    log("\n----- 模拟结果 -----")
    if driver.sent:
        for s in driver.sent:
            log(f"→ 已向「{s['chat']}」发送（@ {s['at']}）：{s['content']}")
        log(f"✓ 自动回复逻辑正常，共发送 {len(driver.sent)} 条。")
        return 0
    else:
        log("✗ 没有产生任何回复，请检查配置（是否被黑名单/冷却/群开关/关键词拦截）。")
        return 1


def _show_provider(cfg, log=print):
    pv = cfg["provider"]
    log(f"当前服务商：{provider_name(cfg, pv['active'])}（{pv['active']}）")
    log(f"深度思考：{'开' if pv.get('thinking') else '关'}   联网搜索：{'开' if pv.get('web_search') else '关'}")
    for pid, p in pv["providers"].items():
        key = p.get("api_key", "")
        masked = (key[:6] + "****" + key[-4:]) if len(key) > 12 else ("已配置" if key else "未配置")
        log(f"  · {p.get('name', pid)} [{pid}]  模型={p.get('model','?')}  Key={masked}"
            f"  思考={'√' if p.get('thinking') else '×'} 联网={'√' if p.get('web_search') else '×'}")


def _show_keywords(cfg, log=print):
    kw = cfg.get("keyword_reply") or {}
    log(f"关键词自动回复：{'开' if kw.get('enabled') else '关'}（共 {len(kw.get('rules') or [])} 条）")
    for i, r in enumerate(kw.get("rules") or [], 1):
        log(f"  {i}. 命中「{r.get('keyword')}」→ {r.get('reply','')[:40]}")
    log("用法：keyword add 关键词=回复内容   /   keyword del 关键词   /   keyword on|off")


def _handle_command(bot, cfg, memory, line, stop_event, log=print, defer=None):
    """处理一条控制台命令。返回 True 表示应退出。

    defer：可选的“转发函数”。当命令需要操作微信驱动（manual）且当前
    不在主线程时，把原始命令行塞给 defer，由主循环空闲时再真正执行。
    """
    cmd, _, arg = line.partition(" ")
    cmd = cmd.lower().strip()
    arg = arg.strip()
    changed = False  # 是否需要保存配置

    def save():
        nonlocal changed
        if changed:
            save_config(cfg, CONFIG_PATH)
            log("（配置已保存，立即生效）")

    if cmd in ("quit", "exit"):
        log("正在退出...")
        bot.stop()
        stop_event.set()
        return True
    elif cmd == "pause":
        bot.pause()
    elif cmd == "resume":
        bot.resume()
    elif cmd == "status":
        print(bot.status())

    # ---------------- 服务商 ----------------
    elif cmd == "provider":
        if not arg:
            _show_provider(cfg)
        else:
            pid = arg.lower()
            if pid not in cfg["provider"]["providers"]:
                print(f"未知服务商：{pid}。可用：{' / '.join(cfg['provider']['providers'])}")
            else:
                cfg["provider"]["active"] = pid
                print(f"已切换到 {provider_name(cfg, pid)}（{pid}）")
                if not provider_has_key(cfg, pid):
                    print(f"⚠ 该服务商尚未配置 Key，请用：apikey {pid} <你的Key>")
                changed = True
                save()
                _rebuild_ai(bot, cfg, log)
    elif cmd == "apikey":
        parts = arg.split(None, 1)
        if not parts:
            _show_provider(cfg)
        elif len(parts) == 1:
            pid = parts[0].lower()
            p = cfg["provider"]["providers"].get(pid)
            if not p:
                print(f"未知服务商：{pid}。可用：{' / '.join(cfg['provider']['providers'])}")
            else:
                key = p.get("api_key", "")
                print(f"{provider_name(cfg, pid)} 的 Key：{key[:6] + '****' + key[-4:] if len(key) > 12 else ('已配置' if key else '未配置')}")
        else:
            pid, key = parts[0].lower(), parts[1].strip()
            if pid not in cfg["provider"]["providers"]:
                print(f"未知服务商：{pid}。可用：{' / '.join(cfg['provider']['providers'])}")
            elif not key:
                print("Key 不能为空")
            else:
                cfg["provider"]["providers"][pid]["api_key"] = key
                print(f"已保存 {provider_name(cfg, pid)} 的 Key")
                changed = True
                save()
                _rebuild_ai(bot, cfg, log)
    elif cmd == "model":
        parts = arg.split(None, 1)
        if not parts:
            # 无参数：显示所有服务商当前模型 + 推荐模型
            for pid, p in cfg["provider"]["providers"].items():
                cur = p.get("model", "?")
                print(f"  · {p.get('name', pid)} [{pid}]：当前={cur}")
                recs = PROVIDER_MODELS.get(pid, [])
                for mname, mdesc in recs:
                    star = " ★推荐" if mname == cur else ""
                    print(f"      - {mname}  —  {mdesc}{star}")
            print("\n用法：model <服务商> <模型名>    例：model deepseek deepseek-chat")
        elif len(parts) == 1:
            pid = parts[0].lower()
            p = cfg["provider"]["providers"].get(pid)
            if not p:
                print(f"未知服务商：{pid}。可用：{' / '.join(cfg['provider']['providers'])}")
            else:
                print(f"{p.get('name', pid)} [{pid}] 当前模型：{p.get('model','?')}")
                recs = PROVIDER_MODELS.get(pid, [])
                if recs:
                    print("推荐模型：")
                    for mname, mdesc in recs:
                        star = " ★当前" if mname == p.get("model") else ""
                        print(f"  - {mname}  —  {mdesc}{star}")
                print(f"\n设置：model {pid} <模型名>")
        else:
            pid, m = parts[0].lower(), parts[1].strip()
            if pid not in cfg["provider"]["providers"]:
                print(f"未知服务商：{pid}。可用：{' / '.join(cfg['provider']['providers'])}")
            elif not m:
                print("模型名不能为空")
            else:
                cfg["provider"]["providers"][pid]["model"] = m
                print(f"已设置 {provider_name(cfg, pid)} 的模型：{m}")
                changed = True
                save()
                _rebuild_ai(bot, cfg, log)
    elif cmd == "think":
        if not arg:
            print(f"深度思考：{'开' if cfg['provider'].get('thinking') else '关'}")
            print("用法：think on  /  think off")
        else:
            on = arg.lower() in ("on", "开", "1", "yes", "true")
            off = arg.lower() in ("off", "关", "0", "no", "false")
            if not (on or off):
                print("用法：think on  /  think off")
            else:
                cfg["provider"]["thinking"] = on
                if on and not cfg["provider"]["providers"][cfg["provider"]["active"]].get("thinking"):
                    print(f"⚠ {provider_name(cfg, cfg['provider']['active'])} 可能不支持深度思考，开启后若报错会自动降级")
                print(f"深度思考已{'开启' if on else '关闭'}")
                if bot.ai is not None:
                    bot.ai.thinking = on
                changed = True
                save()
    elif cmd == "search":
        if not arg:
            print(f"联网搜索：{'开' if cfg['provider'].get('web_search') else '关'}")
            print("用法：search on  /  search off")
        else:
            on = arg.lower() in ("on", "开", "1", "yes", "true")
            off = arg.lower() in ("off", "关", "0", "no", "false")
            if not (on or off):
                print("用法：search on  /  search off")
            else:
                cfg["provider"]["web_search"] = on
                if on and not cfg["provider"]["providers"][cfg["provider"]["active"]].get("web_search"):
                    print(f"⚠ {provider_name(cfg, cfg['provider']['active'])} 不支持联网搜索，已自动忽略该功能")
                    cfg["provider"]["web_search"] = False
                print(f"联网搜索已{'开启' if cfg['provider']['web_search'] else '关闭'}")
                if bot.ai is not None:
                    bot.ai.web_search = cfg["provider"]["web_search"]
                changed = True
                save()

    # ---------------- 关键词回复 ----------------
    elif cmd == "keyword":
        kw = cfg.setdefault("keyword_reply", {})
        kw.setdefault("enabled", True)
        kw.setdefault("rules", [])
        if not arg:
            _show_keywords(cfg)
        elif arg.lower() in ("on", "开"):
            kw["enabled"] = True
            print("关键词自动回复已开启")
            changed = True
        elif arg.lower() in ("off", "关"):
            kw["enabled"] = False
            print("关键词自动回复已关闭")
            changed = True
        elif arg.lower().startswith("add "):
            rule = arg[4:].strip()
            if "=" not in rule:
                print("用法：keyword add 关键词=回复内容\n例如：keyword add 在吗=在的呢，请问有什么可以帮你？")
            else:
                k, _, r = rule.partition("=")
                k, r = k.strip(), r.strip()
                if not k or not r:
                    print("关键词和回复内容都不能为空")
                else:
                    for x in kw["rules"]:
                        if x.get("keyword") == k:
                            x["reply"] = r
                            print(f"已更新关键词「{k}」的回复")
                            changed = True
                            break
                    else:
                        kw["rules"].append({"keyword": k, "reply": r})
                        print(f"已新增关键词「{k}」→ {r}")
                        changed = True
        elif arg.lower().startswith("del "):
            k = arg[4:].strip()
            before = len(kw["rules"])
            kw["rules"] = [x for x in kw["rules"] if x.get("keyword") != k]
            if len(kw["rules"]) < before:
                print(f"已删除关键词「{k}」")
                changed = True
            else:
                print(f"「{k}」不存在")
        else:
            print("用法：keyword / keyword on|off / keyword add 词=回复 / keyword del 词")
        save()

    # ---------------- 人设 ----------------
    elif cmd == "gpersona":
        if not arg:
            print("【全局人设】\n" + cfg["persona"])
        else:
            cfg["persona"] = arg
            print("已设置全局人设")
            changed = True
            save()
    elif cmd in ("persona", "delpersona"):
        personas = cfg.setdefault("personas", {})
        if cmd == "delpersona":
            if arg and arg in personas:
                del personas[arg]
                print(f"已删除「{arg}」的专属人设")
                changed = True
            else:
                print(f"「{arg}」没有专属人设")
        elif not arg:
            print("【全局人设】\n" + cfg["persona"])
            print("\n【专属人设】")
            if personas:
                for k, v in personas.items():
                    print(f"· {k}：{v[:40]}" + ("…" if len(v) > 40 else ""))
            else:
                print("（无）")
            print("\n用法：persona 联系人 人设内容  /  gpersona 全局人设内容  /  delpersona 联系人")
        elif " " not in arg:
            if arg in personas:
                print(f"「{arg}」的专属人设：\n{personas[arg]}")
            else:
                print(f"「{arg}」未设置专属人设，使用全局人设")
        else:
            name, _, ptext = arg.partition(" ")
            personas[name] = ptext.strip()
            print(f"已为「{name}」设置专属人设")
            changed = True
        save()

    # ---------------- 联系人专属 token / history ----------------
    elif cmd in ("token", "deltoken"):
        mts = cfg.setdefault("contact_max_tokens", {})
        if cmd == "deltoken":
            if arg and arg in mts:
                del mts[arg]
                print(f"已删除「{arg}」的 token 上限")
                changed = True
            else:
                print(f"「{arg}」没有设置 token 上限")
        elif not arg:
            print("【各联系人 token 上限】")
            for k, v in mts.items():
                print(f"· {k}：{v}")
            print(f"全局默认：{cfg['provider'].get('max_tokens', 300)}")
            print("用法：token 联系人 数字  /  deltoken 联系人")
        elif " " not in arg:
            v = mts.get(arg)
            print(f"「{arg}」的 token 上限：{v if v is not None else '未设置（用全局 ' + str(cfg['provider'].get('max_tokens', 300)) + '）'}")
        else:
            name, _, num = arg.partition(" ")
            try:
                n = int(num.strip())
                if n < 10 or n > 8000:
                    print("数字应在 10~8000 之间")
                else:
                    mts[name] = n
                    print(f"已为「{name}」设置 token 上限：{n}")
                    changed = True
            except ValueError:
                print("请输入数字，例如：token 张三 150")
        save()
    elif cmd in ("history", "delhistory"):
        mhs = cfg.setdefault("contact_max_history", {})
        if cmd == "delhistory":
            if arg and arg in mhs:
                del mhs[arg]
                print(f"已删除「{arg}」的上下文条数设置")
                changed = True
            else:
                print(f"「{arg}」没有设置上下文条数")
        elif not arg:
            print("【各联系人上下文条数】")
            for k, v in mhs.items():
                print(f"· {k}：{v}")
            print(f"全局默认：{cfg['memory'].get('max_history', 6)}")
            print("用法：history 数字(全局) 或 history 联系人 数字(专属)  /  delhistory 联系人")
        elif " " not in arg and arg.isdigit():
            n = int(arg)
            if n < 1 or n > 30:
                print("数字应在 1~30 之间")
            else:
                cfg["memory"]["max_history"] = n
                print(f"已设置全局上下文条数：{n}")
                changed = True
        elif " " not in arg:
            v = mhs.get(arg)
            print(f"「{arg}」的上下文条数：{v if v is not None else '未设置（用全局 ' + str(cfg['memory'].get('max_history', 6)) + '）'}")
        else:
            name, _, num = arg.partition(" ")
            try:
                n = int(num.strip())
                if n < 1 or n > 30:
                    print("数字应在 1~30 之间")
                else:
                    mhs[name] = n
                    print(f"已为「{name}」设置上下文条数：{n}")
                    changed = True
            except ValueError:
                print("请输入数字，例如：history 无忧雨 12")
        save()

    # ---------------- 范围 ----------------
    elif cmd == "mode":
        if not arg:
            print(f"回复范围：{'白名单' if cfg['reply']['mode'] == 'whitelist' else '全部好友'}")
            print("用法：mode all  /  mode whitelist")
        else:
            if arg.lower() in ("all", "全部"):
                cfg["reply"]["mode"] = "all"
                print("已改为回复全部好友")
            elif arg.lower() in ("whitelist", "白名单"):
                cfg["reply"]["mode"] = "whitelist"
                print("已改为仅回复白名单")
            else:
                print("用法：mode all  /  mode whitelist")
                return False
            changed = True
            save()
    elif cmd == "group":
        if not arg:
            print(f"群聊自动回复：{'开' if cfg['reply']['group_reply'] else '关'}")
            print("用法：group on  /  group off")
        else:
            on = arg.lower() in ("on", "开", "1")
            off = arg.lower() in ("off", "关", "0")
            if not (on or off):
                print("用法：group on  /  group off")
            else:
                cfg["reply"]["group_reply"] = on
                print(f"群聊自动回复已{'开启' if on else '关闭'}")
                changed = True
                save()
    elif cmd == "groupat":
        if not arg:
            print(f"仅被 @ 时回复：{'开' if cfg['reply']['group_at_only'] else '关'}")
        else:
            on = arg.lower() in ("on", "开", "1")
            off = arg.lower() in ("off", "关", "0")
            if not (on or off):
                print("用法：groupat on  /  groupat off")
            else:
                cfg["reply"]["group_at_only"] = on
                print(f"群聊仅被 @ 时回复已{'开启' if on else '关闭'}")
                changed = True
                save()
    elif cmd == "nickname":
        if not arg:
            print(f"我的群昵称：{cfg['reply'].get('my_nickname') or '（未设置）'}")
        else:
            cfg["reply"]["my_nickname"] = arg
            print(f"已设置群昵称：{arg}")
            changed = True
            save()
    elif cmd == "trigger":
        tks = cfg["reply"]["trigger_keywords"]
        if not arg:
            print(f"触发关键词（仅命中才回，空=所有消息都回）：{tks or '无'}")
            print("用法：trigger add 词  /  trigger del 词")
        elif arg.lower().startswith("add "):
            k = arg[4:].strip()
            if k and k not in tks:
                tks.append(k)
                print(f"已添加触发词「{k}」")
                changed = True
        elif arg.lower().startswith("del "):
            k = arg[4:].strip()
            if k in tks:
                tks.remove(k)
                print(f"已删除触发词「{k}」")
                changed = True
            else:
                print(f"「{k}」不在触发词中")
        else:
            print("用法：trigger add 词  /  trigger del 词")
        save()
    elif cmd in ("add", "del", "block", "unblock") and arg:
        if cmd == "add":
            if arg not in cfg["reply"]["whitelist"]:
                cfg["reply"]["whitelist"].append(arg)
                print(f"已加入白名单：{arg}")
        elif cmd == "del":
            cfg["reply"]["whitelist"] = [x for x in cfg["reply"]["whitelist"] if x != arg]
            print(f"已从白名单移除：{arg}")
        elif cmd == "block":
            if arg not in cfg["reply"]["blacklist"]:
                cfg["reply"]["blacklist"].append(arg)
                print(f"已加入黑名单：{arg}")
        else:
            cfg["reply"]["blacklist"] = [x for x in cfg["reply"]["blacklist"] if x != arg]
            print(f"已从黑名单移除：{arg}")
        changed = True
        save()

    # ---------------- 费用 / 长度 ----------------
    elif cmd == "budget":
        if not arg:
            print("【每日预算】" + bot.usage_text() + "（0=不限制）")
            print("用法：budget 数字  （例如 budget 50000 = 每天最多用 5 万 token）")
        else:
            try:
                n = int(arg.strip())
                if n < 0:
                    print("请输入非负数字")
                else:
                    cfg.setdefault("cost", {})["daily_token_budget"] = n
                    print(f"已设置每日 token 预算：{n}（0=不限制）")
                    changed = True
            except ValueError:
                print("请输入数字，例如：budget 50000")
        save()
    elif cmd == "maxtokens":
        if not arg:
            print(f"全局回复 token 上限：{cfg['provider'].get('max_tokens', 300)}")
            print("用法：maxtokens 数字  （10~8000）")
        else:
            try:
                n = int(arg.strip())
                if n < 10 or n > 8000:
                    print("数字应在 10~8000 之间")
                else:
                    cfg["provider"]["max_tokens"] = n
                    print(f"已设置全局 token 上限：{n}")
                    changed = True
            except ValueError:
                print("请输入数字，例如：maxtokens 300")
        save()
    elif cmd == "maxlen":
        if not arg:
            print(f"单条回复最大字数：{cfg['safety'].get('max_reply_length', 300)}")
            print("用法：maxlen 数字  （10~5000）")
        else:
            try:
                n = int(arg.strip())
                if n < 10 or n > 5000:
                    print("数字应在 10~5000 之间")
                else:
                    cfg["safety"]["max_reply_length"] = n
                    print(f"已设置单条回复最大字数：{n}")
                    changed = True
            except ValueError:
                print("请输入数字，例如：maxlen 300")
        save()
    elif cmd == "cooldown":
        if not arg:
            print(f"【冷却期】当前 {cfg['safety'].get('cooldown_seconds', 20)} 秒")
            print("用法：cooldown 秒数  （同一会话两次回复的最小间隔，0=不限）")
        else:
            try:
                n = int(arg.strip())
                if n < 0 or n > 3600:
                    print("请输入 0~3600 之间的秒数")
                else:
                    cfg["safety"]["cooldown_seconds"] = n
                    print(f"已设置冷却期：{n} 秒（立即生效）")
                    changed = True
            except ValueError:
                print("请输入数字，例如：cooldown 10")
        save()
    elif cmd == "delay":
        if not arg:
            print(f"【回复延迟】当前 {cfg['safety'].get('reply_delay', 0)} 秒")
            print("用法：delay 秒数  （收到消息后等 N 秒再发送回复，0=立即回复）")
        else:
            try:
                n = int(arg.strip())
                if n < 0 or n > 120:
                    print("请输入 0~120 之间的秒数")
                else:
                    cfg["safety"]["reply_delay"] = n
                    print(f"已设置回复延迟：{n} 秒（立即生效）")
                    changed = True
            except ValueError:
                print("请输入数字，例如：delay 3")
        save()
    elif cmd == "usage":
        print(bot.usage_text())
    elif cmd == "manual":
        if defer is not None:
            defer(line)
            print("（manual 已提交，主循环空闲时执行）")
        else:
            name, _, content = arg.partition(" ")
            if not name or not content:
                print("用法：manual 联系人 消息内容\n例如：manual 张三 在吗今晚吃什么")
                print("（把对方发的原文粘贴进来，程序会生成并发送回复）")
            else:
                ok, msg = bot.manual_reply(name, content)
                if ok:
                    print(f"✓ 已向「{name}」发送：{msg}")
                else:
                    print(f"✗ 手动回复失败：{msg}")
    elif cmd == "reset":
        memory.reset()
        print("已清空全部对话记忆")
    elif cmd == "help":
        print(BANNER)
    elif cmd == "ai":
        if not arg:
            print(f"AI 自动回复：{'开' if cfg.get('enable_ai', True) else '关（仅关键词回复）'}")
            print("用法：ai on  /  ai off")
        else:
            on = arg.lower() in ("on", "开", "1", "yes", "true")
            off = arg.lower() in ("off", "关", "0", "no", "false")
            if not (on or off):
                print("用法：ai on  /  ai off")
            elif on:
                if not provider_has_key(cfg, cfg["provider"]["active"]):
                    print(f"⚠ 当前服务商 {provider_name(cfg, cfg['provider']['active'])} 未配置 API Key，请先用 apikey 指令设置。")
                else:
                    cfg["enable_ai"] = True
                    _rebuild_ai(bot, cfg, log)
                    print("AI 自动回复已开启")
                    changed = True
                    save()
            else:
                cfg["enable_ai"] = False
                if bot is not None:
                    bot.ai = None
                print("AI 自动回复已关闭，仅使用关键词自动回复")
                changed = True
                save()
    else:
        print("未知命令，输入 help 查看帮助。")
    return False


def _rebuild_ai(bot, cfg, log=print):
    """服务商/密钥/模型变更后，若机器人在运行则重建 AI 客户端（热切换）。"""
    if bot is None or not cfg.get("enable_ai", True):
        return
    if not provider_has_key(cfg, cfg["provider"]["active"]):
        return
    try:
        new_ai = make_ai(cfg)
        bot.ai = new_ai
        log(f"✓ AI 已热切换为 {provider_name(cfg, cfg['provider']['active'])} / {cfg['provider']['providers'][cfg['provider']['active']]['model']}")
    except Exception as e:
        log(f"⚠ 热切换失败（保留原 AI）：{e}")


def _diagnose_wechat():
    """微信连接失败时，检测本机微信进程与主窗口标题，给出精准提示。"""
    try:
        import psutil
        import win32gui
        import win32process
    except Exception as e:
        return f"（无法读取系统状态，请人工确认微信已启动登录）诊断异常：{e}"

    try:
        wechat_pids = []
        weixin_ver = ""
        for p in psutil.process_iter(["pid", "name", "exe"]):
            name = (p.info["name"] or "").lower()
            if name in ("weixin.exe", "wechat.exe", "wechatappex.exe"):
                wechat_pids.append(p.info["pid"])
            if name in ("weixin.exe", "wechat.exe"):
                try:
                    weixin_ver = (psutil.Process(p.info["pid"]).exe())
                except Exception:
                    pass
        if not wechat_pids:
            return "未检测到微信进程（Weixin.exe）。请先打开微信 PC 客户端并登录，再运行本程序。"

        version_tip = ""
        try:
            import win32api
            exe = None
            for p in psutil.process_iter(["pid", "name", "exe"]):
                if (p.info["name"] or "").lower() in ("weixin.exe", "wechat.exe"):
                    try:
                        exe = p.info["exe"]
                        break
                    except Exception:
                        pass
            if exe:
                vi = win32api.GetFileVersionInfo(exe, "\\")
                ms, ls = vi["FileVersionMS"], vi["FileVersionLS"]
                ver = f"{(ms >> 16) & 0xffff}.{ms & 0xffff}.{(ls >> 16) & 0xffff}.{ls & 0xffff}"
                def _cmp(a, b):
                    aa, bb = [int(x) for x in a.split(".")], [int(x) for x in b.split(".")]
                    for x, y in zip(aa, bb):
                        if x != y:
                            return 1 if x > y else -1
                    return 0
                if _cmp(ver, "4.1.8.0") > 0:
                    version_tip = (
                        f"注意：当前微信版本 {ver} 高于 wxauto4 官方支持的 4.1.8，"
                        "微信 4.1.9+ 改动了主窗口结构，很可能会一直连不上。"
                        "可尝试降级微信到 4.1.8（官方适配版本），或等待 wxauto4 更新。"
                    )
        except Exception:
            pass

        titles = []

        def _cb(hwnd, _):
            if not win32gui.IsWindowVisible(hwnd):
                return
            try:
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
            except Exception:
                return
            if pid in wechat_pids:
                t = win32gui.GetWindowText(hwnd)
                if t:
                    titles.append(t)

        win32gui.EnumWindows(_cb, None)
        if version_tip:
            return version_tip + " 当前可见窗口：" + (" / ".join(titles) if titles else "无")
        if titles:
            return (
                "检测到微信正在运行，但当前主窗口标题是："
                + " / ".join(titles)
                + "。若显示“加载聊天记录”，请等它加载完（标题变成“微信”）再运行；"
                "若长时间卡在加载，请退出微信重新登录。同时确保微信主窗口未最小化。"
            )
        return "检测到微信进程在运行，但找不到可见主窗口。请打开并确保微信主窗口未最小化，再运行本程序。"
    except Exception as e:
        return f"（诊断失败：{e}）请人工确认微信已启动并登录。"


def run_real(cfg, log=print):
    log(f"正在连接微信客户端（请确认微信 PC 4.1.8 已启动并登录）...")
    try:
        driver = RealWxDriver(log=log)
    except Exception as e:
        log(f"\n[错误] 连接微信失败：{e}")
        log(_diagnose_wechat())
        return 1

    if cfg.get("enable_ai", True):
        ai = make_ai(cfg)
    else:
        ai = None
        log("（AI 已关闭，仅使用关键词自动回复。输入 help 查看如何开启 AI）")
    memory = ChatMemory(cfg["memory"]["max_history"])
    bot = WeChatBot(cfg, driver, ai, memory=memory, log=log)

    # 机器人主循环运行在主线程（wxauto4 的 COM/UI 自动化在主线程最稳）。
    # 控制台命令：不碰微信驱动的命令在输入线程直接即时处理；只有 manual
    # （需要操作微信）转发给主循环执行。
    cmd_q = queue.Queue()
    stop_event = threading.Event()

    print(BANNER)

    def console_reader():
        while not stop_event.is_set():
            try:
                line = input("bot> ").strip()
            except (EOFError, KeyboardInterrupt):
                cmd_q.put("quit")
                break
            if not line:
                continue
            try:
                _handle_command(bot, cfg, memory, line, stop_event, log=log, defer=cmd_q.put)
            except Exception as e:
                print(f"[命令错误] {e}")

    threading.Thread(target=console_reader, daemon=True, name="console-reader").start()

    def on_tick():
        while True:
            try:
                line = cmd_q.get_nowait()
            except queue.Empty:
                break
            if _handle_command(bot, cfg, memory, line, stop_event, log=log, defer=None):
                return

    try:
        bot.run(stop_event=stop_event, on_tick=on_tick)
    except KeyboardInterrupt:
        log("\n收到 Ctrl+C，正在退出...")
    finally:
        bot.stop()
        stop_event.set()
    log("已退出。微信窗口保持原样，请放心。")
    return 0


def main():
    parser = argparse.ArgumentParser(description="微信回复助手")
    parser.add_argument("--setup", action="store_true", help="重新运行配置引导")
    parser.add_argument("--mock", action="store_true", help="模拟模式（不连接微信，用于自测）")
    args = parser.parse_args()

    cfg = load_config(CONFIG_PATH)

    if args.setup:
        print("重新配置引导。\n")
        cfg = setup_config(cfg)
        save_config(cfg, CONFIG_PATH)
        print("配置已保存：", CONFIG_PATH)
    elif not provider_has_key(cfg, cfg["provider"]["active"]):
        if args.mock:
            print("（未配置 API Key，模拟模式将使用固定文案代替 AI 回复）\n")
        else:
            print("首次运行 / 配置缺失，进入配置引导。\n")
            cfg = setup_config(cfg)
            save_config(cfg, CONFIG_PATH)
            print("配置已保存：", CONFIG_PATH)

    if args.mock:
        return run_mock(cfg)
    return run_real(cfg)


def _pause_on_exit():
    """程序退出前暂停，让用户能看到错误信息（双击运行时控制台不会闪退）。"""
    if getattr(sys, "frozen", False):
        try:
            input("\n按回车键退出...")
        except (EOFError, KeyboardInterrupt):
            pass


if __name__ == "__main__":
    try:
        code = main()
        if code and code != 0:
            _pause_on_exit()
        sys.exit(code or 0)
    except KeyboardInterrupt:
        print("\n已退出。")
        sys.exit(0)
    except Exception as e:
        print(f"\n[程序异常] {type(e).__name__}: {e}")
        import traceback
        traceback.print_exc()
        _pause_on_exit()
        sys.exit(1)
