"""Daily rotating greetings via tier-2 LLM (cached per locale, UTC day).

Covers both:
- Empty-state chat hero welcome lines (10 per day).
- Pet speech-bubble acknowledgment lines shown after agent replies (10 per day).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
from datetime import datetime, timezone

from typing import TYPE_CHECKING

from suiagent.exceptions.llm import LLMServiceError
from suiagent.llm import ChatMessage
from suiagent.llm import MessageRole as LLMMessageRole

if TYPE_CHECKING:
    from suiagent.llm.service import LLMService

logger = logging.getLogger(__name__)

_CACHE_LOCK = asyncio.Lock()
_CACHE: dict[str, tuple[str, list[str]]] = {}

_PET_BUBBLE_CACHE_LOCK = asyncio.Lock()
_PET_BUBBLE_CACHE: dict[str, tuple[str, list[str]]] = {}

_GREETING_SYSTEM = """You write short welcome lines for an AI assistant's empty chat screen.
Tone: warm, witty, lightly playful — clever wordplay or gentle humor is welcome; still safe for work
(no slurs, no harassment, no medical/legal certainty claims). Invite the user to start a task or chat.

Rules:
- Output ONLY a JSON array of exactly 10 strings, no markdown fences, no keys, no commentary.
- Each string is one line (question, invitation, or quip), max 72 characters.
- Match the requested UI language exactly (Simplified Chinese or English as specified).
- Lines must be clearly distinct; at most one tasteful emoji per line (often zero is fine).
- No quotes around the array; valid JSON only."""

_PET_BUBBLE_SYSTEM = """You write very short post-reply captions for an AI desk-pet speech bubble.
These appear beside a small mascot after the assistant finishes answering.
Tone: brief, warm, lightly playful — like a tiny sidekick acknowledging the reply is done.

Rules:
- Output ONLY a JSON array of exactly 10 strings, no markdown fences, no keys, no commentary.
- Each string max 60 characters. They acknowledge/celebrate a completed reply.
- Match the requested UI language exactly (Simplified Chinese or English as specified).
- Lines must be clearly distinct; at most one tasteful emoji per line (often zero is fine).
- Do NOT repeat the answer content; these are generic "done" acknowledgments with personality.
- No quotes around the array; valid JSON only."""


def _utc_day() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def normalize_greeting_locale(locale: str | None) -> str:
    raw = (locale or "en-US").strip().replace("_", "-")
    low = raw.lower()
    if low.startswith("zh"):
        return "zh-CN"
    return "en-US"


def default_greetings(locale: str) -> list[str]:
    if locale == "zh-CN":
        return [
            "GM——余额看一眼，行情瞄一眼，今天从哪笔交易开场？",
            "发送 SUI、挂单 DEEP、查委托额度，一句话我帮你跑完。",
            "钱包已就位，zkLogin 一键登录，今天不需要私钥也不需要密码。",
            "Deepbook 池子已经就绪——限价单、市价单，还是先看看池子深度？",
            "你的链上管家已上线——管余额、管委托、管挂单，顺便管你忘了取回的结算金。",
            "撤销、提现、再挂新单——交易节奏你定，执行交给我。",
            "委托到期了吗？额度还剩多少？问一句我帮你扫一遍。",
            "三句话之内，我能帮你创建委托、挂单交易、提取收益——要试试吗？",
            "不是钱包，是带脑子的钱包——代理交易、自动执行、链上透明。",
            "新的一天，新的行情。要查池子、下订单、还是先收一笔款？",
        ]
    return [
        "GM — check your balance, scan the pool, what trade opens your day?",
        "Send SUI, place a DEEP order, or check delegation allowance — one sentence is all I need.",
        "Wallet's ready. zkLogin means no private keys, no passwords, just you.",
        "Deepbook pools are live — limit orders, market orders, or want to check depth first?",
        "Your on-chain concierge is here: balances, delegations, orders, and that settlement you forgot to withdraw.",
        "Cancel, withdraw, re-list — you set the pace, I handle the execution.",
        "Delegation expiring? Allowance running low? One question and I'll scan everything.",
        "Three sentences: I can create a delegation, place an order, and withdraw earnings. Wanna try?",
        "Not just a wallet — a wallet with a brain. Agent trading, auto-execution, on-chain transparency.",
        "New day, new market. Check a pool, place an order, or collect a payment first?",
    ]


def _sanitize_line(s: object) -> str | None:
    if not isinstance(s, str):
        return None
    text = " ".join(s.split())
    text = text.strip()
    if len(text) < 2:
        return None
    if len(text) > 120:
        text = text[:120].rstrip()
    return text


def _parse_greeting_json(raw: str) -> list[str] | None:
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
        text = text.strip()
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        m = re.search(r"\[[\s\S]*\]", text)
        if not m:
            return None
        try:
            data = json.loads(m.group(0))
        except (TypeError, ValueError):
            return None
    if not isinstance(data, list):
        return None
    out: list[str] = []
    for item in data:
        line = _sanitize_line(item)
        if line:
            out.append(line)
        if len(out) >= 10:
            break
    if len(out) < 10:
        return None
    return out


async def _generate_with_llm(llm: LLMService, locale: str, day: str) -> list[str] | None:
    lang_hint = "Simplified Chinese (zh-CN)" if locale == "zh-CN" else "English (en-US)"
    user_msg = (
        f"Calendar day (UTC): {day}.\n"
        f"UI language: {lang_hint}.\n"
        "Return the JSON array now."
    )
    messages = [
        ChatMessage(role=LLMMessageRole.SYSTEM, content=_GREETING_SYSTEM),
        ChatMessage(role=LLMMessageRole.USER, content=user_msg),
    ]
    try:
        response = await llm.complete(
            messages,
            tier="tier2",
            temperature=0.85,
            max_tokens=512,
            tool_choice="none",
        )
    except LLMServiceError:
        logger.debug("daily_greetings_llm_failed", exc_info=True)
        return None
    except Exception:
        logger.debug("daily_greetings_llm_unexpected", exc_info=True)
        return None
    return _parse_greeting_json(response.content or "")


async def get_daily_greetings_for_locale(llm: LLMService | None, locale: str) -> tuple[str, list[str]]:
    """Return ``(utc_date_iso, greetings_10)`` using cache and optional LLM."""
    norm = normalize_greeting_locale(locale)
    day = _utc_day()
    async with _CACHE_LOCK:
        hit = _CACHE.get(norm)
        if hit and hit[0] == day:
            return day, list(hit[1])
    base = default_greetings(norm)
    generated: list[str] | None = None
    if llm is not None:
        generated = await _generate_with_llm(llm, norm, day)
    merged = generated if generated else base
    async with _CACHE_LOCK:
        hit = _CACHE.get(norm)
        if hit and hit[0] == day:
            return day, list(hit[1])
        _CACHE[norm] = (day, merged)
        logger.info("daily_greetings_cached locale=%s day=%s source=%s", norm, day, "llm" if generated else "default")
    return day, list(merged)


# ---------------------------------------------------------------------------
# Pet bubble greetings (post-reply acknowledgment lines)
# ---------------------------------------------------------------------------


def default_pet_bubble_greetings(locale: str) -> list[str]:
    """Static fallback pet bubble lines when LLM is unavailable."""
    if locale == "zh-CN":
        return [
            "搞定啦，看看回复吧~",
            "回答已就位，请过目。",
            "任务完成，给你比个心。",
            "写好了！有问题随时再问。",
            "答案新鲜出炉 ✨",
            "好了好了，看这里~",
            "已处理，等你下一道指令。",
            "这一轮交差！",
            "完工！下一个挑战呢？",
            "今日份回答已送达。",
        ]
    return [
        "All set — see my reply here.",
        "Done! Let me know if you need more.",
        "Fresh answer, hot off the press.",
        "Task complete. What's next?",
        "Delivered — hope that helps!",
        "Here you go ✨",
        "Reply ready. Fire away again anytime.",
        "Wrapped up! Anything else?",
        "Another one down. You're on a roll.",
        "Finished — I'll be right here.",
    ]


_PERSONALITY_MAX_CHARS = 2000


def _personality_hash(personality: str | None) -> str:
    if not personality:
        return "none"
    digest = hashlib.sha256(personality.strip().encode("utf-8")).hexdigest()
    return digest[:12]


def _pet_bubble_cache_key(locale: str, personality: str | None) -> str:
    return f"{locale}:{_personality_hash(personality)}"


async def _generate_pet_bubbles_with_llm(
    llm: LLMService,
    locale: str,
    day: str,
    personality: str | None = None,
) -> list[str] | None:
    lang_hint = "Simplified Chinese (zh-CN)" if locale == "zh-CN" else "English (en-US)"
    user_lines = [
        f"Calendar day (UTC): {day}.",
        f"UI language: {lang_hint}.",
    ]
    if personality:
        trimmed = personality.strip()
        if len(trimmed) > _PERSONALITY_MAX_CHARS:
            trimmed = trimmed[:_PERSONALITY_MAX_CHARS].rstrip()
        user_lines.append("")
        user_lines.append("Pet personality (write the bubble lines AS this character):")
        user_lines.append(trimmed)
    user_lines.append("")
    user_lines.append("Return the JSON array now.")
    user_msg = "\n".join(user_lines)
    messages = [
        ChatMessage(role=LLMMessageRole.SYSTEM, content=_PET_BUBBLE_SYSTEM),
        ChatMessage(role=LLMMessageRole.USER, content=user_msg),
    ]
    try:
        response = await llm.complete(
            messages,
            tier="tier2",
            temperature=0.85,
            max_tokens=512,
            tool_choice="none",
        )
    except LLMServiceError:
        logger.debug("daily_pet_bubbles_llm_failed", exc_info=True)
        return None
    except Exception:
        logger.debug("daily_pet_bubbles_llm_unexpected", exc_info=True)
        return None
    return _parse_greeting_json(response.content or "")


async def get_daily_pet_bubble_greetings(
    llm: LLMService | None,
    locale: str,
    personality: str | None = None,
) -> tuple[str, list[str]]:
    """Return ``(utc_date_iso, pet_bubble_lines_10)`` using cache and optional LLM.

    When ``personality`` is provided, lines are generated in that character's voice
    and cached under a personality-aware key so different personas don't share lines.
    """
    norm = normalize_greeting_locale(locale)
    day = _utc_day()
    cache_key = _pet_bubble_cache_key(norm, personality)
    async with _PET_BUBBLE_CACHE_LOCK:
        hit = _PET_BUBBLE_CACHE.get(cache_key)
        if hit and hit[0] == day:
            return day, list(hit[1])
    base = default_pet_bubble_greetings(norm)
    generated: list[str] | None = None
    if llm is not None:
        generated = await _generate_pet_bubbles_with_llm(llm, norm, day, personality)
    merged = generated if generated else base
    async with _PET_BUBBLE_CACHE_LOCK:
        hit = _PET_BUBBLE_CACHE.get(cache_key)
        if hit and hit[0] == day:
            return day, list(hit[1])
        _PET_BUBBLE_CACHE[cache_key] = (day, merged)
        logger.info(
            "daily_pet_bubbles_cached locale=%s day=%s persona=%s source=%s",
            norm,
            day,
            _personality_hash(personality),
            "llm" if generated else "default",
        )
    return day, list(merged)
