# -*- coding: utf-8 -*-
"""
多服务商 LLM 客户端。

DeepSeek / OpenAI GPT / Grok(xAI) / 豆包(火山方舟) 均提供 OpenAI 兼容接口，
统一用 openai SDK 接入，按服务商映射“深度思考 / 联网搜索”参数：
  * DeepSeek：extra_body.thinking；聊天接口不支持联网搜索
  * OpenAI  ：o 系列模型用 reasoning_effort；tools.web_search 联网
  * Grok    ：extra_body.thinking / extra_body.tools.web_search
  * 豆包    ：extra_body.thinking / extra_body.tools.web_search

当某个模型不支持所请求的功能时，自动降级（去掉该参数重试一次）并记录警告，
保证“开了不报错、关掉就省钱”。
"""
from openai import OpenAI


class LLMError(Exception):
    """LLM 调用失败。"""


class LLMClient:
    def __init__(
        self,
        provider: str = "deepseek",       # deepseek / openai / grok / doubao
        api_key: str = "",
        base_url: str = "https://api.deepseek.com",
        model: str = "deepseek-chat",
        temperature: float = 0.7,
        max_tokens: int = 300,
        timeout: int = 60,
        max_retries: int = 2,
        thinking: bool = False,
        web_search: bool = False,
    ):
        if not api_key:
            raise LLMError(f"[{provider}] 缺少 API Key，请先用指令 apikey {provider} <你的Key> 配置。")
        self.provider = provider
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.thinking = thinking
        self.web_search = web_search
        self.last_usage = None   # 最近一次调用的 token 用量 {prompt/completion/total}
        self.last_warning = ""   # 最近一次自动降级的提示
        self._client = OpenAI(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
            max_retries=max_retries,
        )

    # ---------------- 参数映射 ----------------
    def _apply_feature(self, kwargs: dict) -> bool:
        """把 thinking / web_search 映射进请求参数。返回是否成功应用。"""
        body = {}
        if self.thinking:
            p = self.provider
            if p == "deepseek":
                body["thinking"] = {"type": "enabled"}
            elif p in ("grok", "doubao"):
                body["thinking"] = {"type": "enabled"}
            elif p == "openai":
                if self.model.lower().startswith(("o1", "o3", "o4")):
                    kwargs["reasoning_effort"] = "medium"
                # gpt 系列无思考参数，忽略
        if self.web_search:
            p = self.provider
            if p == "openai":
                kwargs["tools"] = [{"type": "web_search"}]
            elif p == "grok":
                body["tools"] = [{"type": "web_search"}]
            elif p == "doubao":
                body["tools"] = [{"type": "web_search", "web_search": {"enable": True}}]
            # deepseek 聊天接口不支持联网搜索，忽略
        if body:
            kwargs["extra_body"] = body
        return bool(body or "reasoning_effort" in kwargs or "tools" in kwargs)

    def _looks_unsupported(self, err: str) -> bool:
        """判断错误是否由“功能参数不被支持”引起。"""
        e = str(err).lower()
        keywords = ("unknown parameter", "unknown argument", "unsupported", "not supported",
                    "invalid parameter", "extra_body", "reasoning_effort", "web_search",
                    "invalid_request_error", "unexpected field", "not allowed", "400")
        return any(k in e for k in keywords)

    # ---------------- 主调用 ----------------
    def chat(self, messages, max_tokens=None):
        """发送一组对话消息，返回回复文本；失败时抛出 LLMError。"""
        self.last_warning = ""
        kwargs = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
            "max_tokens": max_tokens or self.max_tokens,
            "stream": False,
        }
        applied = self._apply_feature(kwargs)
        try:
            resp = self._client.chat.completions.create(**kwargs)
        except Exception as e:
            if applied and self._looks_unsupported(str(e)):
                # 服务端在生成前就拒绝了请求，没有消耗 token，去掉功能参数重试一次
                for k in ("extra_body", "reasoning_effort", "tools"):
                    kwargs.pop(k, None)
                try:
                    resp = self._client.chat.completions.create(**kwargs)
                except Exception as e2:
                    raise LLMError(f"[{self.provider}] 调用失败：{e2}") from e2
                feat = [f for f, on in (("深度思考", self.thinking), ("联网搜索", self.web_search)) if on]
                self.last_warning = f"[{self.provider}] 当前模型不支持 {('、'.join(feat))}，已自动关闭该功能重试"
            else:
                raise LLMError(f"[{self.provider}] 调用失败：{e}") from e

        # 记录真实 token 用量（供每日预算统计）
        try:
            u = resp.usage
            self.last_usage = {
                "prompt_tokens": int(getattr(u, "prompt_tokens", 0) or 0),
                "completion_tokens": int(getattr(u, "completion_tokens", 0) or 0),
                "total_tokens": int(getattr(u, "total_tokens", 0) or 0),
            }
        except Exception:
            self.last_usage = None

        content = None
        try:
            content = resp.choices[0].message.content
        except (IndexError, AttributeError):
            content = None
        if content is None or not content.strip():
            raise LLMError(f"[{self.provider}] 模型返回了空内容")
        return content.strip()


# 兼容旧名（deepseek_client.DeepSeekClient -> llm_client.DeepSeekClient）
DeepSeekClient = LLMClient
