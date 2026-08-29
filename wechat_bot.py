# -*- coding: utf-8 -*-
"""
核心自动回复机器人。

实现思路（适配 wxauto4 免费版）：
    wxauto4（免费版）没有内置的“回调式监听”（AddListenChat 等为 Plus 版功能），
    因此这里采用【轮询】方案：
        1) driver.get_new_sessions()  —— 找到有新消息的会话
        2) driver.open_chat(名称)      —— 打开对应聊天窗口
        3) driver.get_messages()       —— 读取窗口内的消息
        4) 对新的、符合条件的文本消息，调用 DeepSeek 生成回复
        5) driver.send_text(回复)      —— 发送

驱动层做了抽象，便于在“没有微信”的环境下自测：
    * RealWxDriver —— 基于 wxauto4 的真实驱动
    * MockWxDriver —— 脚本化模拟消息，用于干跑测试（main.py --mock / test_dryrun.py）
"""
import json
import os
import sys
import time
from datetime import date

if getattr(sys, "frozen", False):
    # 打包为 exe 后，usage.json 放在 exe 同目录
    _APP_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    _APP_DIR = os.path.dirname(os.path.abspath(__file__))
USAGE_FILE = os.path.join(_APP_DIR, "usage.json")


# ---------------------------------------------------------------------------
# 驱动层（真实）
# ---------------------------------------------------------------------------
class RealWxDriver:
    _WIN_CLASS = "Qt51514QWindowIcon"  # 微信 4.x 主窗口类名

    def __init__(self, log=print):
        # comtypes 在 PyInstaller 打包后可能无法生成 UIAutomation 类型库缓存，
        # 提前把 gen_dir 指到用户临时目录，确保可写。
        try:
            import comtypes.client
            import tempfile
            gen_dir = os.path.join(tempfile.gettempdir(), "comtypes_gen_wxauto4")
            os.makedirs(gen_dir, exist_ok=True)
            comtypes.client.gen_dir = gen_dir
        except Exception:
            pass

        from wxauto4 import WeChat  # 延迟导入，避免无微信时模块级报错

        self.log = log
        # 先记录用户当前微信窗口的位置/大小，构造库实例后再还原
        # （wxauto4 库在初始化/使用中偶尔会把窗口移到最左或改变大小）
        self._win_rect = self._capture_win_rect()
        self.wx = WeChat(ads=False)  # ads=False 屏蔽库自带的推广横幅
        self._current_type = "friend"  # 当前打开的聊天窗口类型
        self._restore_window()

    def _capture_win_rect(self):
        """记录微信主窗口矩形 (left, top, width, height)。"""
        try:
            import win32gui
            hwnd = win32gui.FindWindow(self._WIN_CLASS, None)
            if not hwnd:
                return None
            l, t, r, b = win32gui.GetWindowRect(hwnd)
            return (l, t, r - l, b - t)
        except Exception:
            return None

    def _restore_window(self):
        """把微信主窗口设置到目标尺寸（横向占屏幕 1/2、竖向顶满屏幕工作区），
        避免库内部改动窗口影响操作。

        - 宽度 = 所在屏幕工作区宽度的 1/2（最小 480px，防止极窄屏幕不可用）
        - 高度 = 所在屏幕工作区高度（顶满，不含任务栏）
        - 位置：靠左对齐（x=工作区左边界）、顶部对齐（y=工作区上边界）
        - 基于屏幕工作区比例计算，适配所有分辨率和屏幕尺寸
        - 不改变窗口层级（SWP_NOZORDER）、不抢焦点（SWP_NOACTIVATE）；
          最小化时不打扰（保持最小化状态）。
        """
        if not self._win_rect:
            return
        try:
            import win32gui
            import win32api
            import win32con
            hwnd = win32gui.FindWindow(self._WIN_CLASS, None)
            if not hwnd or win32gui.IsIconic(hwnd):
                return
            # 所在显示器的工作区（不含任务栏），自动适配多显示器和任意分辨率
            info = win32api.GetMonitorInfo(win32api.MonitorFromWindow(hwnd))
            work_l, work_t, work_r, work_b = info["Work"]
            work_w = work_r - work_l
            work_h = work_b - work_t
            # 横向占 1/2（最小 480px），竖向顶满
            target_w = max(int(work_w / 2), 480)
            target_h = work_h
            target_x = work_l   # 靠左
            target_y = work_t   # 顶部对齐
            flags = win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE | win32con.SWP_SHOWWINDOW
            win32gui.SetWindowPos(hwnd, 0, target_x, target_y, target_w, target_h, flags)
        except Exception:
            pass

    def get_new_sessions(self):
        """返回“有新消息”的会话名称列表。

        wxauto4 的 SessionElement 没有 isnew/new_count 字段（早期版本写错了字段名）。
        正确做法：GetSession() 返回整个会话列表，每个会话用 unread_count 判断是否
        有未读（底层解析会话文本里的“［N条］”）。这里做了多重兼容，避免字段名差异。
        """
        try:
            # 先切到聊天页，确保会话列表可见（否则可能拿到空列表）
            try:
                self.wx.SwitchToChat()
            except Exception:
                pass
            sessions = self.wx.GetSession()
        except Exception as e:
            self.log(f"[驱动] GetSession 失败：{e}")
            return []
        result = []
        for s in sessions:
            try:
                name = self._session_name(s)
                if not name:
                    continue
                if self._session_unread(s) > 0:
                    result.append(name)
            except Exception:
                continue  # 单个会话解析失败不影响其他会话
        return result

    @staticmethod
    def _session_name(s):
        """尽力取会话名：name/remark 属性 > 文本首行 > info dict。"""
        for attr in ("name", "remark", "nickname"):
            try:
                v = getattr(s, attr, None)
                if v:
                    return str(v).strip()
            except Exception:
                continue
        try:
            content = getattr(s, "content", "") or ""
            first = str(content).split("\n")[0].strip()
            if first:
                return first
        except Exception:
            pass
        try:
            info = getattr(s, "info", None) or {}
            if isinstance(info, dict):
                for k in ("name", "remark", "nickname"):
                    if info.get(k):
                        return str(info[k]).strip()
        except Exception:
            pass
        return ""

    @staticmethod
    def _session_unread(s):
        """尽力取未读数：数值属性 > 布尔属性 > info dict > 文本［N条］解析。"""
        import re

        for attr in ("unread_count", "new_count", "unread", "msg_count", "unread_num"):
            try:
                v = getattr(s, attr, None)
                if callable(v):
                    v = v()
                if v:
                    return int(v)
            except Exception:
                continue
        for attr in ("isnew", "is_new", "has_unread"):
            try:
                v = getattr(s, attr, False)
                if v:
                    return 1
            except Exception:
                continue
        try:
            info = getattr(s, "info", None) or {}
            if isinstance(info, dict):
                for k in ("unread_count", "new_count", "unread", "msg_count"):
                    if info.get(k):
                        return int(info[k])
                for k in ("isnew", "is_new", "has_unread"):
                    if info.get(k):
                        return 1
        except Exception:
            pass
        try:
            content = getattr(s, "content", "") or ""
            m = re.search(r"\[(\d+)条\]", str(content))
            if m:
                return int(m.group(1))
        except Exception:
            pass
        return 0

    def open_chat(self, name):
        self.wx.ChatWith(name)
        self._current_type = "friend"
        try:
            info = self.wx.ChatInfo() or {}
            self._current_type = info.get("chat_type", "friend")
        except Exception:
            pass
        self._restore_window()

    def get_messages(self):
        """返回当前聊天窗口的消息列表（归一化 dict）。跳过解析失败的 None。"""
        try:
            msgs = self.wx.GetAllMessage()
        except Exception as e:
            self.log(f"[驱动] GetAllMessage 失败：{e}")
            return []
        out = []
        for m in msgs:
            if m is None:  # wxauto4 对部分消息（如长文本）截图方向检测失败时会返回 None
                continue
            try:
                out.append(
                    {
                        "attr": getattr(m, "attr", None),
                        "type": getattr(m, "type", None),
                        "content": getattr(m, "content", "") or "",
                        "sender": getattr(m, "sender", "") or "",
                        "is_group": (self._current_type == "group"),
                        "raw": m,
                    }
                )
            except Exception:
                continue
        self._restore_window()
        return out

    def send_text(self, content, at=None):
        kwargs = {"msg": content, "clear": True}
        if at:
            kwargs["at"] = at
        ok = False
        try:
            self.wx.SendMsg(**kwargs)
            ok = True
        except Exception as e:
            self.log(f"[驱动] 发送失败：{e}")
        if ok:
            # 发完切到“文件传输助手”，让刚聊过的人不再是活跃会话，
            # 否则他下次发消息没有未读数、程序检测不到就不会回复
            self.switch_to_file_transfer()
        self._restore_window()
        return ok

    def switch_to_file_transfer(self):
        """把当前会话切到“文件传输助手”（内置会话，永远存在）。

        作用：让刚处理过的会话处于非活跃状态，对方下次发消息才会有未读数，
        才能被自动监听发现并回复。
        """
        for name in ("文件传输助手", "File Transfer", "filehelper"):
            try:
                self.wx.ChatWith(name)
                self._current_type = "friend"
                return True
            except Exception:
                continue
        self.log("[驱动] 切换到文件传输助手失败（已忽略，不影响运行）")
        return False


# ---------------------------------------------------------------------------
# 驱动层（模拟，用于自测）
# ---------------------------------------------------------------------------
class MockWxDriver:
    def __init__(self, log=print):
        self.log = log
        self.sessions = {}      # chat -> list[pending message dict]
        self.sent = []          # 记录已发送的回复
        self._current = None
        self._type = "friend"

    def feed(self, chat, sender, content, is_group=False):
        """模拟收到一条消息。"""
        self.sessions.setdefault(chat, []).append(
            {"sender": sender, "content": content, "is_group": is_group}
        )

    def get_new_sessions(self):
        return [c for c, msgs in self.sessions.items() if msgs]

    def open_chat(self, name):
        self._current = name
        pending = self.sessions.get(name, [])
        self._type = "group" if (pending and pending[-1]["is_group"]) else "friend"

    def get_messages(self):
        pending = self.sessions.pop(self._current, [])
        out = []
        for p in pending:
            out.append(
                {
                    "attr": "friend",
                    "type": "text",
                    "content": p["content"],
                    "sender": p["sender"],
                    "is_group": p["is_group"],
                    "raw": None,
                }
            )
        return out

    def send_text(self, content, at=None):
        self.sent.append({"chat": self._current, "content": content, "at": at})
        self.log(f"[模拟发送] 给 {self._current}（@ {at}）：{content}")
        return True

    def switch_to_file_transfer(self):
        """模拟：切到文件传输助手（记录当前会话为空）。"""
        self._current = "文件传输助手"
        return True


# ---------------------------------------------------------------------------
# 机器人主体
# ---------------------------------------------------------------------------
class WeChatBot:
    def __init__(self, config, driver, ai, memory=None, log=print):
        self.cfg = config
        self.driver = driver
        self.ai = ai                     # 需实现 chat(messages) -> str
        self.log = log
        self.memory = memory
        if self.memory is None:
            from memory import ChatMemory

            self.memory = ChatMemory(config["memory"]["max_history"])

        self._running = False
        self._paused = False
        self._processed = {}       # (chat, sender, content) -> 处理时间戳
        self._last_reply_at = {}   # chat -> 最近一次回复时间
        self._consecutive = {}     # chat -> 连续回复次数
        self._tick_count = 0
        # 每日 token 用量统计
        self._usage_used = 0
        self._usage_date = ""
        self._budget_warned = False
        self._load_usage()

    # ---------------- 状态控制 ----------------
    @property
    def running(self):
        return self._running

    @property
    def paused(self):
        return self._paused

    def pause(self):
        self._paused = True
        self.log("[状态] 已暂停自动回复")

    def resume(self):
        self._paused = False
        self.log("[状态] 已恢复自动回复")

    def stop(self):
        self._running = False

    def status(self):
        lines = []
        lines.append(f"运行中: {self._running} | 暂停: {self._paused} | AI: {'开' if self.cfg.get('enable_ai', True) else '关(仅关键词)'}")
        lines.append(f"会话记忆数: {self.memory.chat_count()}")
        # 服务商信息
        prov = self.cfg["provider"]
        pid = prov["active"]
        meta = prov["providers"].get(pid, {})
        lines.append(f"服务商: {meta.get('name', pid)} | 模型: {meta.get('model', '?')}")
        lines.append(f"深度思考: {'开' if prov.get('thinking') else '关'} | 联网搜索: {'开' if prov.get('web_search') else '关'}")
        # 关键词回复
        kw = self.cfg.get("keyword_reply") or {}
        lines.append(f"关键词回复: {'开' if kw.get('enabled') else '关'} | 规则数: {len(kw.get('rules') or [])}")
        r = self.cfg["reply"]
        lines.append(f"模式: {r['mode']} | 群回复: {'开' if r['group_reply'] else '关'}")
        lines.append(f"白名单: {r['whitelist'] or '无'}")
        lines.append(f"黑名单: {r['blacklist'] or '无'}")
        lines.append(self.usage_text())
        return "\n".join(lines)

    # ---------------- 主循环 ----------------
    def run(self, stop_event=None, on_tick=None):
        """阻塞式运行。stop_event 为 threading.Event 时支持外部停止。"""
        self._running = True
        interval = max(1, int(self.cfg["bot"]["poll_interval"]))
        self.log("[状态] 开始监听微信消息（Ctrl+C 或输入 quit 退出）")
        while self._running:
            if on_tick:
                on_tick()  # 先处理积压命令（如 manual），避免被本轮慢监听拖住
            if not self._paused:
                try:
                    self._tick()
                except Exception as e:
                    self.log(f"[循环异常] {e}")
            if stop_event is not None and stop_event.is_set():
                self._running = False
                break
            if on_tick:
                on_tick()
            time.sleep(interval)

    def _tick(self):
        self._tick_count += 1
        if self._tick_count % 50 == 0:
            self._prune_processed()
        sessions = self.driver.get_new_sessions()
        max_chats = self.cfg["bot"].get("max_chats_per_tick", 10)
        processed_any = False
        for chat in sessions[:max_chats]:
            # 暂停时只“消费”消息（标记已读，避免恢复后补回一堆回复），不产生回复
            self._process_chat(chat, allow_reply=not self._paused)
            processed_any = True
        if processed_any:
            # 兜底：本轮处理过会话后，确保当前页面不在某个用户会话上
            # （否则该用户下次发消息无未读数，无法被检测到）
            self.driver.switch_to_file_transfer()

    def _prune_processed(self):
        """裁剪去重缓存，防止长期运行内存无限增长。"""
        if len(self._processed) <= 5000:
            return
        cutoff = time.time() - self.cfg["safety"]["dedupe_window_seconds"] * 4
        self._processed = {k: v for k, v in self._processed.items() if v >= cutoff}

    # ---------------- 单会话处理 ----------------
    def _process_chat(self, chat, allow_reply=True):
        try:
            self.driver.open_chat(chat)
        except Exception as e:
            self.log(f"[{chat}] 打开聊天窗口失败：{e}")
            return
        msgs = self.driver.get_messages()
        if not msgs:
            return

        now = time.time()
        candidates = []
        skipped = {}  # 诊断：被过滤掉的消息类型统计
        for m in msgs:
            try:
                attr = m.get("attr")
                mtype = m.get("type")
                if attr != "friend" or mtype != "text":
                    key = f"{attr}/{mtype}"
                    skipped[key] = skipped.get(key, 0) + 1
                    continue
                content = (m.get("content") or "").strip()
                if not content:
                    skipped["空内容"] = skipped.get("空内容", 0) + 1
                    continue
                sender = m.get("sender") or ""
                is_group = bool(m.get("is_group"))
                key = (chat, sender, content)
                # 去重：相同内容在窗口期内只处理一次
                if now - self._processed.get(key, 0) < self.cfg["safety"]["dedupe_window_seconds"]:
                    skipped["去重/重复"] = skipped.get("去重/重复", 0) + 1
                    continue
                self._processed[key] = now
                candidates.append({"sender": sender, "content": content, "is_group": is_group})
            except Exception as e:
                # 单条消息解析异常不影响其他消息（wxauto4 对长文本可能返回 None 或缺字段）
                skipped[f"异常:{type(e).__name__}"] = skipped.get(f"异常:{type(e).__name__}", 0) + 1
                self.log(f"[{chat}] 消息处理异常已跳过：{e}")

        if not candidates:
            if msgs:
                self.log(
                    f"[{chat}] 读取 {len(msgs)} 条消息但无可回复文本"
                    f"（类型分布：{skipped or '未知'}）。"
                    f"若对方消息是长文本被误判，可在控制台输入：manual {chat} 对方消息内容"
                )
            return
        if not allow_reply:
            return  # 暂停模式：已标记已读，但不回复

        # 每条消息先过“单条规则”（群@、触发关键词、白名单/黑名单）
        candidates = [
            c for c in candidates
            if self._passes_message_rules(chat, c["sender"], c["content"], c["is_group"])
        ]
        if not candidates:
            return

        # 只保留最近的若干条，一次性合并成一轮对话
        candidates = candidates[-6:]
        newest = candidates[-1]
        # 会话级规则（冷却、连续回复上限）
        if not self._chat_level_allowed(chat):
            return

        # 组装本轮用户输入
        parts = []
        for c in candidates:
            who = f"[群:{chat}] {c['sender']}" if c["is_group"] else chat
            parts.append(f"来自 {who}：{c['content']}")
        user_turn = "\n".join(parts)

        reply = self._generate(chat, user_turn, sender=newest["sender"])
        if not reply:
            return

        # 回复延迟：模拟真人阅读+打字，发送前等 reply_delay 秒（0=立即）
        delay = float(self.cfg.get("safety", {}).get("reply_delay", 0) or 0)
        if delay > 0:
            self.log(f"[{chat}] 回复延迟 {delay:.0f} 秒后发送…")
            time.sleep(delay)

        at = newest["sender"] if (newest["is_group"] and self.cfg["reply"]["group_at_only"]) else None
        ok = self.driver.send_text(reply, at=at)
        if ok:
            self._last_reply_at[chat] = time.time()
            self._consecutive[chat] = self._consecutive.get(chat, 0) + 1
            self.log(f"[回复] {chat}: {reply}")

    def manual_reply(self, chat, content):
        """手动补回复：把一条“来自某联系人”的消息喂入，走完整人设+记忆流程生成并发送。

        用于自动监听漏掉（长文本识别失败、类型被过滤等）时手动兜底。
        返回 (ok, message)；ok=True 时 message 为回复内容。
        """
        content = (content or "").strip()
        if not content:
            return False, "消息内容为空"
        if not chat:
            return False, "缺少联系人，用法：manual 联系人 消息内容"

        # 黑名单保护：黑名单里的人不接受手动回复
        for b in self.cfg["reply"]["blacklist"]:
            if b and b in chat:
                return False, f"「{chat}」在黑名单中，拒绝手动回复"

        # 打开聊天窗口（确保发送到正确的会话）
        try:
            self.driver.open_chat(chat)
        except Exception as e:
            return False, f"打开「{chat}」窗口失败：{e}"

        user_turn = f"来自 {chat}：{content}"
        reply = self._generate(chat, user_turn, sender=chat)
        if not reply:
            return False, "AI 未生成回复（可能是预算不足或模型报错）"

        try:
            ok = self.driver.send_text(reply, at=None)
        except Exception as e:
            return False, f"发送失败：{e}"
        if not ok:
            return False, "发送失败"
        self._last_reply_at[chat] = time.time()
        self._consecutive[chat] = self._consecutive.get(chat, 0) + 1
        self.log(f"[手动回复] {chat}: {reply}")
        return True, reply

    # ---------------- 决策逻辑 ----------------
    def _passes_message_rules(self, chat, sender, content, is_group):
        """单条消息规则：黑名单、群@、白名单、触发关键词。"""
        r = self.cfg["reply"]

        # 黑名单
        for b in r["blacklist"]:
            if b and (b in chat or b in sender):
                return False

        # 群聊
        if is_group:
            if not r["group_reply"]:
                return False
            if r["group_at_only"]:
                nick = (r.get("my_nickname") or "").strip()
                if not nick or ("@" + nick) not in content:
                    return False
        else:
            if r["mode"] == "whitelist":
                if not any(w and w in chat for w in r["whitelist"]):
                    return False

        # 触发关键词（可选）
        kws = [k for k in r["trigger_keywords"] if k]
        if kws and not any(k in content for k in kws):
            return False

        return True

    def _chat_level_allowed(self, chat):
        """会话级规则：连续回复上限 + 冷却。"""
        now = time.time()
        last = self._last_reply_at.get(chat, 0)
        cooldown = self.cfg["safety"]["cooldown_seconds"]
        if now - last >= cooldown:
            self._consecutive[chat] = 0  # 冷却结束后重置计数
        if self._consecutive.get(chat, 0) >= self.cfg["safety"]["max_consecutive"]:
            return False
        if now - last < cooldown:
            return False
        return True

    # ---------------- 回复生成 ----------------
    def _resolve_persona(self, chat, sender=None):
        """按联系人解析人设：优先该联系人专属人设，否则用全局人设。"""
        personas = self.cfg.get("personas") or {}
        if chat in personas:
            return personas[chat]
        if sender and sender in personas:
            return personas[sender]
        return self.cfg["persona"]

    def _resolve_max_tokens(self, chat, sender=None):
        """按联系人解析回复 token 上限：专属上限 > 全局上限。"""
        m = self.cfg.get("contact_max_tokens") or {}
        val = m.get(chat) or (m.get(sender) if sender else None)
        if val:
            return int(val)
        return int(self.cfg.get("provider", {}).get("max_tokens", 300))

    def _resolve_max_history(self, chat, sender=None):
        """按联系人解析上下文记忆条数：专属设置 > 全局设置。"""
        m = self.cfg.get("contact_max_history") or {}
        val = m.get(chat) or (m.get(sender) if sender else None)
        if val:
            return int(val)
        return int(self.cfg.get("memory", {}).get("max_history", 6))

    def _resolve_max_reply_length(self, chat, sender=None):
        """按联系人解析单条回复字符上限：专属设置 > 全局设置。"""
        m = self.cfg.get("contact_max_reply_length") or {}
        val = m.get(chat) or (m.get(sender) if sender else None)
        if val:
            return int(val)
        return int(self.cfg.get("safety", {}).get("max_reply_length", 300))

    # ---------------- 每日 token 用量 / 预算 ----------------
    def _load_usage(self):
        try:
            with open(USAGE_FILE, encoding="utf-8") as f:
                d = json.load(f)
            self._usage_date = str(d.get("date", ""))
            self._usage_used = int(d.get("used", 0) or 0)
        except Exception:
            self._usage_date = ""
            self._usage_used = 0

    def _save_usage(self):
        try:
            with open(USAGE_FILE, "w", encoding="utf-8") as f:
                json.dump({"date": self._usage_date, "used": self._usage_used}, f, ensure_ascii=False)
        except Exception:
            pass

    def _check_reset_usage(self):
        today = date.today().isoformat()
        if self._usage_date != today:
            self._usage_date = today
            self._usage_used = 0
            self._budget_warned = False
            self._save_usage()

    def _budget_allowed(self):
        """每日 token 预算是否还有余量。0 或未设置 = 不限。"""
        budget = int(self.cfg.get("cost", {}).get("daily_token_budget", 0) or 0)
        if budget <= 0:
            return True
        self._check_reset_usage()
        return self._usage_used < budget

    def _record_usage(self, usage):
        if not usage:
            return
        self._check_reset_usage()
        try:
            self._usage_used += int(usage.get("total_tokens", 0) or 0)
            self._save_usage()
        except Exception:
            pass

    def usage_text(self):
        budget = int(self.cfg.get("cost", {}).get("daily_token_budget", 0) or 0)
        self._check_reset_usage()
        if budget <= 0:
            return f"今日已用 token：{self._usage_used}（未设每日上限）"
        remain = max(0, budget - self._usage_used)
        return f"今日已用 token：{self._usage_used} / {budget}（剩余 {remain}）"

    # ---------------- 关键词自动回复 ----------------
    def _keyword_reply(self, text):
        """命中关键词规则则返回预设回复（不消耗 token）；否则返回 None。"""
        kw = self.cfg.get("keyword_reply") or {}
        if not kw.get("enabled", True):
            return None
        for rule in kw.get("rules") or []:
            k = (rule.get("keyword") or "").strip()
            if k and k in text:
                reply = (rule.get("reply") or "").strip()
                if reply:
                    return reply
        return None

    # ---------------- 回复生成 ----------------
    def _generate(self, chat, user_turn, sender=None):
        # 关键词自动回复：命中预设直接返回，不调 AI、不耗 token
        kw_reply = self._keyword_reply(user_turn)
        if kw_reply:
            reply = kw_reply
        elif self.ai is None:
            # AI 未开启且未命中关键词 → 跳过（仅关键词模式）
            return None
        else:
            if not self._budget_allowed():
                if not self._budget_warned:
                    self._budget_warned = True
                    self.log(f"[预算] 今日 token 预算已用完，暂停自动回复（{self.usage_text()}）")
                return None
            system = self._resolve_persona(chat, sender)
            mt = self._resolve_max_tokens(chat, sender)
            messages = [{"role": "system", "content": system}]
            messages += self.memory.get(chat)
            messages.append({"role": "user", "content": user_turn})
            try:
                reply = self.ai.chat(messages, max_tokens=mt)
            except Exception as e:
                self.log(f"[AI错误] {e}")
                if self.cfg["reply"]["fallback_on_error"]:
                    reply = self.cfg["reply"]["fallback"]
                else:
                    return None
            # 记录本次真实 token 用量（LLMClient 会把 last_usage 挂在 ai 上）
            self._record_usage(getattr(self.ai, "last_usage", None))
            # 提示自动降级信息（如模型不支持思考/联网）
            warn = getattr(self.ai, "last_warning", "") or ""
            if warn:
                self.log(warn)
        if not reply:
            return None
        reply = reply.strip()
        maxlen = self._resolve_max_reply_length(chat, sender)
        if len(reply) > maxlen:
            reply = reply[:maxlen] + "…"
        mh = self._resolve_max_history(chat, sender)
        self.memory.add(chat, "user", user_turn, max_history=mh)
        self.memory.add(chat, "assistant", reply, max_history=mh)
        return reply
