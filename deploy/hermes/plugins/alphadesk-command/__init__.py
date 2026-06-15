from __future__ import annotations

import asyncio
import html
import json
import logging
import os
import re
import shlex
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo


TRIGGER = "采集近30天数据并生成报告"
COMMAND = "alphadesk-report"
WERSS_COMMAND = "alphadesk-werss"
SCHEDULE_COMMAND = "alphadesk-schedule"
SUPPORTED_PLATFORMS = {"weixin", "lightclawbot"}
REPORT_SCRIPT = Path.home() / ".hermes" / "skills" / "alphadesk-cloud-report" / "scripts" / "collect_report.py"
RENDER_SCRIPT = Path.home() / ".hermes" / "skills" / "alphadesk-cloud-report" / "scripts" / "render_report_pdf.py"
SOURCE_AUTH_SCRIPT = Path.home() / ".hermes" / "skills" / "alphadesk-cloud-report" / "scripts" / "source_auth.py"
REPORT_OUTPUT_DIR = Path.home() / ".hermes" / "alphadesk-reports"
HERMES_AGENT_ROOT = Path.home() / ".hermes" / "hermes-agent"
HERMES_CONFIG_PATH = Path.home() / ".hermes" / "config.yaml"
HERMES_ENV_PATH = Path.home() / ".hermes" / ".env"
HERMES_SKILLS_DIR = Path.home() / ".hermes" / "skills"
GROWTH_HUNTER_SKILL_NAME = "a-share-growth-hunter"
GROWTH_HUNTER_SKILL_PATH = HERMES_SKILLS_DIR / GROWTH_HUNTER_SKILL_NAME / "SKILL.md"
CROSS_VALIDATION_MAX_CHARS_PER_SKILL = int(os.environ.get("ALPHADESK_CROSS_VALIDATION_MAX_CHARS", "2600"))
CROSS_VALIDATION_SKILLS = (
    "announcement-search",
    "report-search",
    "hithink-finance-query",
    "hithink-event-query",
    "hithink-business-query",
    "hithink-industry-query",
    "hithink-market-query",
    "hithink-insresearch-query",
    "hithink-astock-selector",
)
REPORT_REQUEST_CN_RE = re.compile(r"采集近(?P<days>\d{1,2})天(?:的)?数据.*生成(?:分析)?报告")
REPORT_FALLBACK_CN_RE = re.compile(r"(生成|输出|整理).{0,8}(信源|三信源|聚合).{0,8}(报告|PDF)", re.I)
REPORT_TODAY_RE = re.compile(r"(采集|生成|输出|整理).{0,20}(今天|今日|最新|当天).{0,20}(信源|资讯|数据|三信源|聚合).{0,20}(报告|PDF|分析)", re.I)
SCHEDULE_HINT_RE = re.compile(r"(定时|计划任务|每天|每日|每个工作日|工作日|早上|上午|定期|周期)", re.I)
SCHEDULE_LIST_RE = re.compile(r"(列出|查看|查询|看看|有哪些|列表).{0,12}(定时|计划任务|任务)", re.I)
SCHEDULE_DELETE_RE = re.compile(r"(删除|取消|移除|停用|关闭).{0,12}(定时|计划任务|任务)(?:\s*(?P<id>[a-f0-9]{6,32}))?", re.I)
SCHEDULE_HISTORY_RE = re.compile(r"(执行记录|运行记录|历史|记录).{0,12}(定时|计划任务|任务|报告)?(?:\s*(?P<id>[a-f0-9]{6,32}))?", re.I)
SCHEDULE_REDELIVER_RE = re.compile(r"(重发|补发|重新发送).{0,12}(定时|计划任务|任务|报告)?(?:\s*(?P<id>[a-f0-9]{6,32}))?", re.I)
SCHEDULE_RETRY_RE = re.compile(r"(重试|立即执行|重新生成|再跑一次).{0,12}(定时|计划任务|任务|报告)?(?:\s*(?P<id>[a-f0-9]{6,32}))?", re.I)
SCHEDULE_TIME_RE = re.compile(
    r"(?:早上|上午)\s*(?P<morning_hour>\d{1,2})(?:\s*(?:点|:|：)\s*(?P<morning_minute>\d{1,2})?)?"
    r"|(?P<hour>\d{1,2})\s*(?:点|:|：)\s*(?P<minute>\d{1,2})?"
)
QUOTED_TITLE_RE = re.compile(r"[“\"](?P<title>[^”\"]{2,80})[”\"]")
REPORT_REQUEST_RE = re.compile(r"采集近?(?P<days>\d{1,2})天(?:的)?数据.*生成(?:分析)?报告")
REPORT_FALLBACK_RE = re.compile(r"(生成|输出|做|整理).{0,8}(信源|三信源|聚合).{0,8}(报告|PDF)", re.I)
ANALYSIS_PREFIX_RE = re.compile(r"(?:帮我|请)?(?:分析一下|分析下|分析|研究一下|研究下|看看|看一下)(?P<query>[\w\u4e00-\u9fff·（）()\- ]{2,60})")
ANALYSIS_SUFFIX_RE = re.compile(r"(?P<query>[\w\u4e00-\u9fff·（）()\- ]{2,60})(?:分析|怎么样|怎么看|如何|值得关注吗|能不能看)")
MARKET_HINT_RE = re.compile(
    r"(A股|股票|个股|公司|行业|产业|板块|赛道|财报|公告|估值|订单|产能|半导体|芯片|光模块|算力|新能源|机器人|医药|消费|证券|银行|保险|[036]\d{5})",
    re.I,
)
GROWTH_HUNTER_EXPLICIT_RE = re.compile(
    r"(成长股|戴维斯|双击|黄金击球|成长加速|财务拐点|订单|产能|客户|毛利率|估值弹性|值博率|机构共识|催化)",
    re.I,
)
GROWTH_HUNTER_BROAD_RE = re.compile(
    r"(板块|行业|产业链|市场|大盘|指数|宏观|政策|信源|三信源|聚合|报告|资讯|复盘)",
    re.I,
)
META_OR_RUNTIME_QUESTION_RE = re.compile(
    r"("
    r"(hermes|agent|alphadesk|你|你们|这里|这次|当前|后台).{0,30}"
    r"(配置|供应商|模型|provider|config\.ya?ml|deepseek|jojo|skill|插件|工具|mcp|日志|调用|用了|使用|走的)"
    r"|"
    r"(调用|用了|使用|走了).{0,16}(哪些|什么|哪个|哪几个).{0,16}(skill|插件|工具|mcp|供应商|模型)"
    r"|"
    r"(skill|插件|工具|mcp|配置|供应商|模型|provider|config\.ya?ml|deepseek|jojo|api\s*key).{0,30}"
    r"(吗|么|什么|哪些|哪个|为什么|怎么|如何|是否|是不是)"
    r")",
    re.I,
)
WERSS_MANAGEMENT_RE = re.compile(
    r"^(?:请|帮我|麻烦)?\s*"
    r"(?P<action>公众号订阅状态|查看现有订阅公众号|查看订阅公众号|查看公众号订阅|现有订阅公众号|已订阅公众号|搜索公众号订阅|新增公众号订阅|添加公众号订阅|加入公众号订阅|移除公众号订阅|删除公众号订阅|补采公众号订阅|补采公众号|公众号授权|微信公众号授权|重新授权公众号|登录公众号)"
    r"\s*(?P<target>.*)$",
    re.I,
)
DEFAULT_AUDIT_PATH = Path.home() / ".hermes" / "alphadesk-command.audit.jsonl"
DEFAULT_STATE_PATH = Path.home() / ".hermes" / "alphadesk-command.state.json"
DEFAULT_SCHEDULE_PATH = Path.home() / ".hermes" / "alphadesk-command.schedules.json"
DEFAULT_SCHEDULE_OUTBOX_PATH = Path.home() / ".hermes" / "alphadesk-command.schedule-outbox.jsonl"
PDF_MEDIA_RE = re.compile(r"MEDIA:/\S+?\.pdf\b", re.I)
LONG_REPLY_PDF_THRESHOLD = int(os.environ.get("ALPHADESK_LONG_REPLY_PDF_THRESHOLD", "1500"))
logger = logging.getLogger(__name__)
_scheduler = None
_scheduler_jobs_loaded: set[str] = set()


def _compact_text(value: str) -> str:
    return re.sub(r"\s+", "", str(value or "")).strip()


def _match_report_request(value: str) -> int | None:
    compact = _compact_text(value)
    if REPORT_TODAY_RE.search(compact):
        return 1
    match = REPORT_REQUEST_RE.search(compact)
    if not match:
        match = REPORT_REQUEST_CN_RE.search(compact)
    if not match and not REPORT_FALLBACK_RE.search(compact) and not REPORT_FALLBACK_CN_RE.search(compact):
        return None
    if not match:
        return 30
    return max(1, min(30, int(match.group("days"))))


def _clean_query(value: str) -> str:
    query = re.sub(r"\s+", " ", str(value or "")).strip(" \t\r\n，。！？；：,.!?;:、")
    query = re.sub(r"^(一下|下|关于|对|把|给我|帮我)", "", query).strip(" \t\r\n，。！？；：,.!?;:、")
    query = re.sub(r"(的)?(情况|资料|数据|报告|PDF|pdf)$", "", query).strip(" \t\r\n，。！？；：,.!?;:、")
    return query[:60]


def _match_analysis_request(value: str) -> str | None:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if not text:
        return None
    if META_OR_RUNTIME_QUESTION_RE.search(text):
        return None
    for pattern in (ANALYSIS_PREFIX_RE, ANALYSIS_SUFFIX_RE):
        match = pattern.search(text)
        if not match:
            continue
        query = _clean_query(match.group("query"))
        if len(query) < 2:
            continue
        if MARKET_HINT_RE.search(text) or len(query) <= 16:
            return query
    return None


def _classify_alphadesk_request(value: str) -> dict | None:
    if META_OR_RUNTIME_QUESTION_RE.search(str(value or "")):
        return None
    days = _match_report_request(value)
    if days is not None:
        return {"intent": "report", "days": days, "query": ""}
    return None


def _clean_werss_target(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip(" \t\r\n，。！？；;:：,.!?")


def _classify_werss_management_request(value: str) -> dict | None:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if not text:
        return None
    match = WERSS_MANAGEMENT_RE.match(text)
    if not match:
        return None
    action_text = match.group("action")
    target = _clean_werss_target(match.group("target"))
    if action_text in {"公众号订阅状态", "查看现有订阅公众号", "查看订阅公众号", "查看公众号订阅", "现有订阅公众号", "已订阅公众号"}:
        return {"action": "status", "target": ""}
    if action_text == "搜索公众号订阅":
        return {"action": "search", "target": target}
    if action_text in {"新增公众号订阅", "添加公众号订阅", "加入公众号订阅"}:
        return {"action": "add", "target": target}
    if action_text in {"移除公众号订阅", "删除公众号订阅"}:
        return {"action": "remove", "target": target}
    if action_text in {"补采公众号", "补采公众号订阅"}:
        return {"action": "backfill", "target": target or "全部"}
    if action_text in {"公众号授权", "微信公众号授权", "重新授权公众号", "登录公众号"}:
        return {"action": "login", "target": ""}
    return None


def _extract_command_options(raw_args: str) -> tuple[int, str]:
    days = 30
    query = ""
    tokens = shlex.split(raw_args or "")
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token == "--days" and index + 1 < len(tokens):
            days = max(1, min(30, int(tokens[index + 1])))
            index += 2
            continue
        if token.startswith("--days="):
            days = max(1, min(30, int(token.split("=", 1)[1])))
            index += 1
            continue
        if token == "--query" and index + 1 < len(tokens):
            query = tokens[index + 1].strip()
            index += 2
            continue
        if token.startswith("--query="):
            query = token.split("=", 1)[1].strip()
            index += 1
            continue
        if token.isdigit():
            days = max(1, min(30, int(token)))
        elif not query:
            query = token.strip()
        index += 1
    return days, query


def _quote_command_arg(value: str) -> str:
    return shlex.quote(str(value or ""))


def _command_text_for_classification(classification: dict) -> str:
    parts = [f"/{COMMAND}", "--days", str(int(classification.get("days") or 30))]
    query = str(classification.get("query") or "").strip()
    if query:
        parts.extend(["--query", _quote_command_arg(query)])
    return " ".join(parts)


def _command_text_for_werss_management(classification: dict) -> str:
    action = str(classification.get("action") or "status")
    parts = [f"/{WERSS_COMMAND}", action]
    target = str(classification.get("target") or "").strip()
    if target:
        parts.append(_quote_command_arg(target))
    return " ".join(parts)


def _command_text_for_schedule(classification: dict) -> str:
    action = str(classification.get("action") or "create").strip().lower()
    if action in {"list", "status"}:
        return f"/{SCHEDULE_COMMAND} list"
    if action in {"history", "runs", "records"}:
        schedule_id = str(classification.get("schedule_id") or "").strip()
        return f"/{SCHEDULE_COMMAND} history {schedule_id}".rstrip()
    if action in {"redeliver", "resend"}:
        schedule_id = str(classification.get("schedule_id") or "").strip()
        return f"/{SCHEDULE_COMMAND} redeliver {schedule_id}".rstrip()
    if action in {"retry", "run"}:
        schedule_id = str(classification.get("schedule_id") or "").strip()
        return f"/{SCHEDULE_COMMAND} retry {schedule_id}".rstrip()
    if action in {"delete", "remove", "cancel", "disable"}:
        schedule_id = str(classification.get("schedule_id") or "").strip()
        return f"/{SCHEDULE_COMMAND} delete {schedule_id}".rstrip()
    parts = [
        f"/{SCHEDULE_COMMAND}",
        "create",
        "--days",
        str(int(classification.get("days") or 30)),
        "--hour",
        str(int(classification.get("hour") or 8)),
        "--minute",
        str(int(classification.get("minute") or 0)),
        "--timezone",
        _quote_command_arg(str(classification.get("timezone") or "Asia/Shanghai")),
        "--day-of-week",
        _quote_command_arg(str(classification.get("day_of_week") or "*")),
        "--calendar-policy",
        _quote_command_arg(str(classification.get("calendar_policy") or "daily")),
    ]
    title = str(classification.get("title") or "").strip()
    objective = str(classification.get("objective") or "").strip()
    if title:
        parts.extend(["--title", _quote_command_arg(title)])
    if objective:
        parts.extend(["--objective", _quote_command_arg(objective)])
    query = str(classification.get("query") or "").strip()
    if query:
        parts.extend(["--query", _quote_command_arg(query)])
    for key in ("platform", "chat_id", "chat_type", "user_id", "user_name"):
        value = str(classification.get(key) or "").strip()
        if value:
            parts.extend([f"--{key.replace('_', '-')}", _quote_command_arg(value)])
    return " ".join(parts)


def _audit_path() -> Path:
    configured = os.environ.get("ALPHADESK_COMMAND_AUDIT_PATH", "").strip()
    return Path(configured) if configured else DEFAULT_AUDIT_PATH


def _state_path() -> Path:
    configured = os.environ.get("ALPHADESK_COMMAND_STATE_PATH", "").strip()
    return Path(configured) if configured else DEFAULT_STATE_PATH


def _schedule_path() -> Path:
    configured = os.environ.get("ALPHADESK_COMMAND_SCHEDULE_PATH", "").strip()
    return Path(configured) if configured else DEFAULT_SCHEDULE_PATH


def _schedule_outbox_path() -> Path:
    configured = os.environ.get("ALPHADESK_COMMAND_SCHEDULE_OUTBOX_PATH", "").strip()
    return Path(configured) if configured else DEFAULT_SCHEDULE_OUTBOX_PATH


def _source_attr(source, name: str) -> str:
    return str(getattr(source, name, "") or "")


def _preview_text(value: str, limit: int = 160) -> str:
    compact = re.sub(r"\s+", " ", str(value or "")).strip()
    return compact[:limit]


def _mask_chat_id(value: str) -> str:
    raw = str(value or "").strip()
    if not raw:
        return "-"
    if len(raw) <= 8:
        return raw[:2] + "***"
    return f"{raw[:4]}...{raw[-4:]}"


def _record_alphadesk_request(event, *, intent: str, days: int, query: str) -> None:
    source = getattr(event, "source", None)
    platform = str(getattr(getattr(source, "platform", None), "value", "") or "").lower()
    text_preview = _preview_text(getattr(event, "text", ""))
    payload = {
        "timestamp": time.time(),
        "timestamp_iso": datetime.now(timezone.utc).isoformat(),
        "platform": platform,
        "command": COMMAND,
        "intent": intent,
        "days": days,
        "query": query,
        "user_id": _source_attr(source, "user_id"),
        "user_name": _source_attr(source, "user_name"),
        "chat_id": _source_attr(source, "chat_id"),
        "chat_type": _source_attr(source, "chat_type"),
        "message_id": _source_attr(event, "message_id"),
        "content_preview": text_preview,
    }
    try:
        path = _audit_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n")
    except OSError:
        logger.debug("alphadesk command audit write failed", exc_info=True)
    logger.info(
        "alphadesk command matched: platform=%s user=%s chat=%s intent=%s days=%s query=%r msg=%r",
        platform,
        payload["user_name"] or payload["user_id"] or "unknown",
        payload["chat_id"] or "unknown",
        intent,
        days,
        query,
        text_preview,
    )
def _load_state() -> dict:
    path = _state_path()
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        logger.debug("alphadesk state read failed", exc_info=True)
    return {}


def _save_state(state: dict) -> None:
    path = _state_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        tmp.replace(path)
    except Exception:
        logger.debug("alphadesk state write failed", exc_info=True)


def _load_schedule_state() -> dict:
    path = _schedule_path()
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                schedules = data.setdefault("schedules", [])
                if isinstance(schedules, list):
                    return data
    except Exception:
        logger.debug("alphadesk schedule state read failed", exc_info=True)
    return {"schedules": []}


def _save_schedule_state(state: dict) -> None:
    path = _schedule_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        tmp.replace(path)
    except Exception:
        logger.debug("alphadesk schedule state write failed", exc_info=True)


def _append_schedule_outbox(item: dict) -> None:
    path = _schedule_outbox_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(item, ensure_ascii=False, separators=(",", ":")) + "\n")
    except Exception:
        logger.warning("alphadesk schedule outbox write failed", exc_info=True)


def _find_schedule_by_prefix(state: dict, schedule_id: str) -> tuple[dict | None, str]:
    schedule_id = str(schedule_id or "").strip()
    if not schedule_id:
        active = [
            item for item in state.get("schedules") or []
            if isinstance(item, dict) and item.get("status") == "active"
        ]
        if len(active) == 1:
            return active[0], ""
        return None, "请提供定时任务 ID。可先执行 /alphadesk-schedule list 查看。"
    matches = [
        item for item in state.get("schedules") or []
        if isinstance(item, dict) and str(item.get("id") or "").startswith(schedule_id)
    ]
    if not matches:
        return None, f"未找到定时任务：{schedule_id}"
    if len(matches) > 1:
        ids = ", ".join(str(item.get("id")) for item in matches)
        return None, f"任务 ID 前缀不唯一，请提供更完整 ID：{ids}"
    return matches[0], ""


def _record_schedule_run(schedule_id: str, run_item: dict) -> None:
    state = _load_schedule_state()
    schedule, error = _find_schedule_by_prefix(state, schedule_id)
    if not schedule:
        logger.warning("alphadesk schedule run could not be recorded: %s", error)
        return
    runs = schedule.setdefault("runs", [])
    if not isinstance(runs, list):
        runs = []
        schedule["runs"] = runs
    runs.append(run_item)
    del runs[:-20]
    schedule["updated_at"] = datetime.now(timezone.utc).isoformat()
    schedule["last_run_id"] = run_item.get("run_id", "")
    schedule["last_run_at"] = run_item.get("completed_at") or run_item.get("started_at") or ""
    schedule["last_status"] = run_item.get("status", "")
    schedule["last_delivery_status"] = run_item.get("delivery_status", "")
    schedule["last_delivery_error"] = run_item.get("delivery_error", "")
    schedule["last_result_preview"] = _preview_text(run_item.get("result", ""), 240)
    _save_schedule_state(state)
    _append_schedule_outbox(run_item)


def _update_schedule_after_run(schedule_id: str, **updates) -> None:
    state = _load_schedule_state()
    changed = False
    for item in state.get("schedules") or []:
        if isinstance(item, dict) and item.get("id") == schedule_id:
            item.update(updates)
            changed = True
            break
    if changed:
        _save_schedule_state(state)


def _local_schedule_date(schedule: dict):
    timezone_name = str(schedule.get("timezone") or "Asia/Shanghai")
    try:
        return datetime.now(ZoneInfo(timezone_name)).date()
    except Exception:
        return datetime.now(timezone.utc).date()


def _is_china_workday(day) -> bool:
    try:
        from chinese_calendar import is_workday

        return bool(is_workday(day))
    except Exception:
        logger.debug("chinese_calendar unavailable; falling back to weekday calendar", exc_info=True)
        return day.weekday() < 5


def _schedule_should_run_today(schedule: dict) -> tuple[bool, str]:
    policy = str(schedule.get("calendar_policy") or "daily").strip().lower()
    if policy in {"", "daily", "none"}:
        return True, "daily"
    if policy == "china_workday":
        day = _local_schedule_date(schedule)
        if _is_china_workday(day):
            return True, f"china_workday:{day.isoformat()}"
        return False, f"not_china_workday:{day.isoformat()}"
    return True, f"unknown_policy:{policy}"


def _day_of_week_matches(schedule: dict, candidate) -> bool:
    raw = str(schedule.get("day_of_week") or "*").strip().lower()
    if raw in {"", "*"}:
        return True
    names = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
    current = candidate.weekday()
    allowed: set[int] = set()
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            start, end = [value.strip() for value in part.split("-", 1)]
            if start in names and end in names:
                start_index = names.index(start)
                end_index = names.index(end)
                if start_index <= end_index:
                    allowed.update(range(start_index, end_index + 1))
                else:
                    allowed.update(range(start_index, 7))
                    allowed.update(range(0, end_index + 1))
            continue
        if part in names:
            allowed.add(names.index(part))
            continue
        if part.isdigit():
            allowed.add(max(0, min(6, int(part))))
    return current in allowed if allowed else True


def _calendar_policy_matches(schedule: dict, candidate) -> bool:
    policy = str(schedule.get("calendar_policy") or "daily").strip().lower()
    if policy in {"", "daily", "none"}:
        return True
    if policy == "china_workday":
        return _is_china_workday(candidate)
    return True


def _next_schedule_run_at(schedule: dict, now: datetime | None = None) -> str:
    if schedule.get("status") != "active":
        return "-"
    timezone_name = str(schedule.get("timezone") or "Asia/Shanghai")
    try:
        tz = ZoneInfo(timezone_name)
    except Exception:
        tz = timezone.utc
        timezone_name = "UTC"
    base = (now or datetime.now(tz)).astimezone(tz)
    hour = max(0, min(23, int(schedule.get("hour") or 0)))
    minute = max(0, min(59, int(schedule.get("minute") or 0)))
    for offset in range(371):
        candidate_date = (base + timedelta(days=offset)).date()
        candidate = datetime.combine(candidate_date, datetime.min.time(), tzinfo=tz).replace(hour=hour, minute=minute)
        if candidate <= base:
            continue
        if not _day_of_week_matches(schedule, candidate_date):
            continue
        if not _calendar_policy_matches(schedule, candidate_date):
            continue
        return f"{candidate.strftime('%Y-%m-%d %H:%M')} {timezone_name}"
    return "-"


def _deliver_schedule_result(schedule: dict, content: str) -> tuple[str, str]:
    platform = str(schedule.get("platform") or "").strip()
    chat_id = str(schedule.get("chat_id") or "").strip()
    if not platform or not chat_id:
        return "skipped", "missing platform or chat_id"
    job = {
        "id": str(schedule.get("id") or "alphadesk-schedule"),
        "name": str(schedule.get("title") or "AlphaDesk scheduled report"),
        "deliver": "origin",
        "origin": {
            "platform": platform,
            "chat_id": chat_id,
        },
    }
    thread_id = str(schedule.get("thread_id") or "").strip()
    if thread_id:
        job["origin"]["thread_id"] = thread_id
    try:
        from cron.scheduler import _deliver_result

        error = _deliver_result(job, content)
    except Exception as exc:
        logger.warning("alphadesk schedule delivery failed", exc_info=True)
        return "failed", f"{type(exc).__name__}: {exc}"
    if error:
        return "failed", str(error)
    return "sent", ""


async def _run_schedule_once_async(schedule: dict, *, force: bool = False, run_kind: str = "scheduled") -> dict | None:
    schedule_id = str(schedule.get("id") or "").strip()
    if not schedule_id or schedule.get("status") != "active":
        return None
    should_run, calendar_reason = _schedule_should_run_today(schedule)
    if force and not should_run:
        calendar_reason = f"forced:{calendar_reason}"
        should_run = True
    if not should_run:
        completed_at = datetime.now(timezone.utc).isoformat()
        run_item = {
            "run_id": uuid4().hex[:12],
            "schedule_id": schedule_id,
            "run_kind": run_kind,
            "status": "skipped",
            "delivery_status": "skipped",
            "delivery_error": "",
            "reason": calendar_reason,
            "started_at": completed_at,
            "completed_at": completed_at,
            "platform": schedule.get("platform") or "",
            "chat_id": schedule.get("chat_id") or "",
            "chat_type": schedule.get("chat_type") or "",
            "user_id": schedule.get("user_id") or "",
            "result": f"Skipped scheduled AlphaDesk report: {calendar_reason}",
        }
        _record_schedule_run(schedule_id, run_item)
        return run_item
    days = int(schedule.get("days") or 30)
    query = str(schedule.get("query") or "").strip()
    title = str(schedule.get("title") or "").strip()
    objective = str(schedule.get("objective") or "").strip()
    raw_args = f"--days {days}"
    if query:
        raw_args += f" --query {_quote_command_arg(query)}"
    started_at = datetime.now(timezone.utc).isoformat()
    run_id = uuid4().hex[:12]
    try:
        result = await _run_report(raw_args, title=title, objective=objective)
        status = "completed" if "MEDIA:" in result else "completed_without_media"
    except Exception as exc:
        result = f"scheduled report failed: {type(exc).__name__}: {exc}"
        status = "failed"
        logger.warning("alphadesk scheduled report failed", exc_info=True, extra={"schedule_id": schedule_id})
    completed_at = datetime.now(timezone.utc).isoformat()
    delivery_status, delivery_error = (
        _deliver_schedule_result(schedule, result)
        if status in {"completed", "completed_without_media"}
        else ("skipped", "report generation failed")
    )
    run_item = {
        "run_id": run_id,
        "schedule_id": schedule_id,
        "run_kind": run_kind,
        "status": status,
        "delivery_status": delivery_status,
        "delivery_error": delivery_error,
        "started_at": started_at,
        "completed_at": completed_at,
        "platform": schedule.get("platform") or "",
        "chat_id": schedule.get("chat_id") or "",
        "chat_type": schedule.get("chat_type") or "",
        "user_id": schedule.get("user_id") or "",
        "title": title,
        "objective": objective,
        "calendar_reason": calendar_reason,
        "result": result,
    }
    _record_schedule_run(schedule_id, run_item)
    return run_item


def _run_schedule_once(schedule: dict, *, force: bool = False, run_kind: str = "scheduled") -> dict | None:
    return asyncio.run(_run_schedule_once_async(schedule, force=force, run_kind=run_kind))


def _scheduled_report_job(schedule_id: str) -> None:
    state = _load_schedule_state()
    schedule = next(
        (item for item in state.get("schedules") or [] if isinstance(item, dict) and item.get("id") == schedule_id),
        None,
    )
    if not schedule or schedule.get("status") != "active":
        return
    _run_schedule_once(schedule, force=False, run_kind="scheduled")


def _ensure_scheduler_started() -> tuple[bool, str]:
    global _scheduler
    try:
        from apscheduler.schedulers.background import BackgroundScheduler
        from apscheduler.triggers.cron import CronTrigger
    except Exception as exc:
        return False, f"APScheduler unavailable: {type(exc).__name__}: {exc}"

    if _scheduler is None:
        _scheduler = BackgroundScheduler()
        _scheduler.start()

    state = _load_schedule_state()
    for item in state.get("schedules") or []:
        if not isinstance(item, dict) or item.get("status") != "active":
            continue
        schedule_id = str(item.get("id") or "")
        if not schedule_id or schedule_id in _scheduler_jobs_loaded:
            continue
        day_of_week = "*" if str(item.get("calendar_policy") or "") == "china_workday" else str(item.get("day_of_week") or "*")
        trigger = CronTrigger(
            day_of_week=day_of_week,
            hour=int(item.get("hour") or 8),
            minute=int(item.get("minute") or 0),
            timezone=str(item.get("timezone") or "Asia/Shanghai"),
        )
        _scheduler.add_job(
            _scheduled_report_job,
            trigger,
            args=[schedule_id],
            id=f"alphadesk-{schedule_id}",
            replace_existing=True,
            coalesce=True,
            max_instances=1,
        )
        _scheduler_jobs_loaded.add(schedule_id)
    return True, "APScheduler started"


def _remember_session_intent(session_id: str, classification: dict, user_message: str, platform: str) -> None:
    if not session_id:
        return
    now = time.time()
    state = _load_state()
    sessions = state.setdefault("sessions", {})
    if not isinstance(sessions, dict):
        sessions = {}
        state["sessions"] = sessions
    for key, item in list(sessions.items()):
        if not isinstance(item, dict) or now - float(item.get("timestamp") or 0) > 6 * 3600:
            sessions.pop(key, None)
    sessions[session_id] = {
        "timestamp": now,
        "intent": classification.get("intent") or "analysis",
        "days": classification.get("days") or 30,
        "query": classification.get("query") or "",
        "platform": platform,
        "content_preview": _preview_text(user_message),
        "require_pdf": True,
    }
    _save_state(state)


def _consume_session_intent(session_id: str) -> dict | None:
    if not session_id:
        return None
    state = _load_state()
    sessions = state.get("sessions")
    if not isinstance(sessions, dict):
        return None
    item = sessions.pop(session_id, None)
    _save_state(state)
    if not isinstance(item, dict):
        return None
    if time.time() - float(item.get("timestamp") or 0) > 6 * 3600:
        return None
    return item if item.get("require_pdf") else None


def _alphadesk_pre_llm_context(classification: dict) -> str:
    query = str(classification.get("query") or "").strip()
    days = int(classification.get("days") or 30)
    query_arg = f' --query "{query}"' if query else ""
    return (
        "AlphaDesk explicit report context:\n"
        "- This user request explicitly asks for an AlphaDesk source report.\n"
        "- Keep Hermes as the analyst and use AlphaDesk only as the three-source evidence base.\n"
        "- Before delivering the final answer, include a concise call list naming the source and skill calls used.\n"
        "- Use AlphaDesk evidence collection first when possible:\n"
        f"  python3 ~/.hermes/skills/alphadesk-cloud-report/scripts/collect_report.py --days {days}{query_arg}\n"
        "- The final user-visible answer must be a PDF file, not a long text report.\n"
        "- If you produce analysis text, the AlphaDesk plugin will package it into PDF and replace the chat reply with MEDIA:/...pdf."
    )


def _cjk_text_length(value: str) -> int:
    return len(re.findall(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]", str(value or "")))


def _should_render_long_reply_pdf(response_text: str) -> bool:
    text = str(response_text or "").strip()
    if not text or PDF_MEDIA_RE.search(text):
        return False
    return _cjk_text_length(text) > LONG_REPLY_PDF_THRESHOLD


def _html_paragraphs_from_lines(lines: list[str]) -> str:
    blocks: list[str] = []
    list_items: list[str] = []

    def flush_list() -> None:
        if not list_items:
            return
        blocks.append("<ul>" + "".join(list_items) + "</ul>")
        list_items.clear()

    for raw in lines:
        line = raw.strip()
        if not line:
            flush_list()
            continue
        bullet = re.match(r"^(?:[-*•]\s+|\d+[.、]\s+)(.+)$", line)
        if bullet:
            item = html.escape(bullet.group(1).strip())
            list_items.append(f'<li><span class="infer">要点</span> {item}</li>')
            continue
        flush_list()
        for chunk in _split_long_text(line, 260):
            blocks.append(f"<p>{html.escape(chunk)}</p>")
    flush_list()
    return "\n".join(blocks)


def _split_long_text(value: str, limit: int) -> list[str]:
    text = str(value or "").strip()
    if len(text) <= limit:
        return [text] if text else []
    chunks: list[str] = []
    current = ""
    for part in re.split(r"([。！？；;.!?])", text):
        if not part:
            continue
        candidate = current + part
        if len(candidate) <= limit:
            current = candidate
            continue
        if current:
            chunks.append(current)
            current = part
        while len(current) > limit:
            chunks.append(current[:limit])
            current = current[limit:]
    if current:
        chunks.append(current)
    return chunks


def _structured_sections_from_text(response_text: str) -> list[tuple[str, list[str]]]:
    sections: list[tuple[str, list[str]]] = []
    current_title = "核心回答"
    current_lines: list[str] = []
    heading_re = re.compile(r"^(?:#{1,3}\s*)?(?:\d+[.、]\s*)?(.{2,40})$")
    for raw in str(response_text or "").splitlines():
        line = raw.strip()
        is_heading = False
        if line:
            markdown_heading = raw.lstrip().startswith("#")
            numbered_heading = bool(re.match(r"^\d+[.、]\s*\S.{0,36}$", line))
            bold_heading = line.startswith("**") and line.endswith("**") and len(line) <= 44
            colon_heading = line.endswith(("：", ":")) and len(line) <= 32
            is_heading = markdown_heading or numbered_heading or bold_heading or colon_heading
        if is_heading:
            if current_lines:
                sections.append((current_title, current_lines))
                current_lines = []
            match = heading_re.match(line.strip("#* ：:"))
            current_title = (match.group(1) if match else line).strip(" *：:")
            continue
        current_lines.append(raw)
    if current_lines:
        sections.append((current_title, current_lines))
    return sections or [("核心回答", [str(response_text or "").strip()])]


def _plain_text_to_structured_html(response_text: str, title: str) -> str:
    sections = _structured_sections_from_text(response_text)
    cards: list[str] = []
    for index, (section_title, lines) in enumerate(sections, start=1):
        cards.append(
            f"""
  <h2>{index}. {html.escape(section_title or '核心回答')}</h2>
  <div class="card">
    <p><span class="source-tag source-high">Hermes</span><span class="source-tag">长回答 PDF</span></p>
    {_html_paragraphs_from_lines(lines)}
  </div>"""
        )
    return f"""<!doctype html>
<html>
<head>
<meta charset="utf-8">
<title>{html.escape(title)}</title>
<style>
body {{ margin: 0; background: #f5f7fb; color: #172033; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; }}
.container {{ max-width: 920px; margin: 0 auto; padding: 36px 40px; }}
.header {{ border-bottom: 3px solid #2563eb; padding-bottom: 18px; margin-bottom: 22px; }}
h1 {{ margin: 0 0 10px; font-size: 28px; line-height: 1.25; color: #0f172a; }}
h2 {{ margin: 26px 0 10px; font-size: 18px; color: #1d4ed8; }}
.meta {{ display: flex; flex-wrap: wrap; gap: 8px; color: #475569; font-size: 13px; }}
.meta span, .source-tag {{ border: 1px solid #dbeafe; background: #eff6ff; border-radius: 999px; padding: 4px 9px; }}
.source-high {{ background: #dcfce7; border-color: #bbf7d0; color: #166534; font-weight: 700; }}
.card {{ background: #ffffff; border: 1px solid #e2e8f0; border-radius: 8px; padding: 16px 18px; margin-bottom: 14px; box-shadow: 0 8px 22px rgba(15,23,42,.06); }}
p {{ margin: 0 0 10px; line-height: 1.75; }}
ul {{ margin: 8px 0 0; padding-left: 20px; }}
li {{ margin: 5px 0; line-height: 1.7; }}
.infer {{ color: #b45309; font-weight: 700; }}
</style>
</head>
<body>
<div class="container">
  <div class="header">
    <h1>{html.escape(title)}</h1>
    <div class="meta">
      <span>生成方：Hermes</span>
      <span>交付形式：PDF</span>
      <span>触发规则：中文回复超过 {LONG_REPLY_PDF_THRESHOLD} 字</span>
      <span>说明：长文本已转为结构化文件版，便于阅读和保存</span>
    </div>
  </div>
  {''.join(cards)}
</div>
</body>
</html>
"""


def _render_response_pdf(response_text: str, state: dict) -> str | None:
    if not response_text.strip() or PDF_MEDIA_RE.search(response_text):
        return None
    if not RENDER_SCRIPT.exists():
        logger.warning("alphadesk render script missing: %s", RENDER_SCRIPT)
        return None
    query = str(state.get("query") or "").strip()
    requested_title = str(state.get("title") or "").strip()
    title = requested_title or f"AlphaDesk-{query or 'Hermes长回答'}分析报告"
    stamp = time.strftime("%Y%m%d-%H%M%S")
    input_path = REPORT_OUTPUT_DIR / f"{title}-{stamp}.html"
    output_path = REPORT_OUTPUT_DIR / f"{title}-{stamp}.pdf"
    input_path.parent.mkdir(parents=True, exist_ok=True)
    input_path.write_text(_plain_text_to_structured_html(response_text, title), encoding="utf-8")
    python_bin = "/opt/alphadesk/.venv/bin/python"
    if not Path(python_bin).exists():
        python_bin = "python3"
    try:
        proc = subprocess.run(
            [
                python_bin,
                str(RENDER_SCRIPT),
                "--input",
                str(input_path),
                "--format",
                "html",
                "--title",
                title,
                "--output",
                str(output_path),
            ],
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=120,
        )
    except Exception:
        logger.warning("alphadesk pdf render failed", exc_info=True)
        return None
    if proc.returncode != 0 or not output_path.exists():
        logger.warning("alphadesk pdf render returned %s: %s", proc.returncode, proc.stdout[-500:])
        return None
    return f"已生成 PDF 版回答，便于阅读和保存。\nMEDIA:{output_path}"


def _load_hermes_provider() -> dict:
    try:
        import yaml
        config = yaml.safe_load(HERMES_CONFIG_PATH.read_text(encoding="utf-8")) or {}
    except Exception:
        logger.warning("failed to read Hermes provider config", exc_info=True)
        return {}
    providers = config.get("providers") if isinstance(config.get("providers"), dict) else {}
    for name in ("custom_jojo", "deepseek", "kimicode"):
        provider = providers.get(name)
        if isinstance(provider, dict) and provider.get("api_key") and provider.get("base_url") and provider.get("model"):
            return {
                "name": name,
                "model": str(provider["model"]),
                "api_key": str(provider["api_key"]),
                "base_url": str(provider["base_url"]),
            }
    return {}


def _extract_final_response(stdout: str) -> str:
    marker = "🎯 FINAL RESPONSE:"
    text = str(stdout or "")
    if marker in text:
        tail = text.split(marker, 1)[1]
        tail = re.sub(r"^-{3,}\s*", "", tail.strip(), flags=re.M)
        tail = tail.split("\n\n👋", 1)[0].strip()
        if tail:
            return tail
    assistant_matches = re.findall(r"🤖 Assistant:\s*(.+)", text)
    if assistant_matches:
        return assistant_matches[-1].strip()
    return text.strip()


def _strip_code_fence(value: str) -> str:
    text = str(value or "").strip()
    fence = re.search(r"```(?:html)?\s*(.*?)```", text, flags=re.I | re.S)
    if fence:
        return fence.group(1).strip()
    return text


def _valid_structured_html(value: str) -> str | None:
    html_text = _strip_code_fence(value)
    lower = html_text.lower()
    if not lower.lstrip().startswith(("<!doctype", "<html", "<body", "<div", "<section", "<article")):
        return None
    invalid_phrases = (
        "尚未完成 html",
        "尚未完成 pdf",
        "无法继续执行",
        "工具调用次数已达上限",
        "不能生成文件",
        "无法生成文件",
    )
    if any(phrase in lower for phrase in invalid_phrases):
        return None

    def has_class(name: str) -> bool:
        return bool(re.search(r"class\s*=\s*['\"][^'\"]*\b" + re.escape(name) + r"\b", lower))

    if (
        re.search(r"<div\b[^>]*class\s*=\s*['\"][^'\"]*\bcontainer\b", lower)
        and has_class("card")
        and has_class("source-tag")
        and has_class("fact")
        and has_class("infer")
        and has_class("unverified")
    ):
        return html_text
    return None


def _strip_embedded_report_requirements(evidence_text: str) -> str:
    text = str(evidence_text or "")
    marker = "\nReport requirements:"
    cross_marker = "# Hermes Cross-Validation Evidence"
    cross_section = ""
    if cross_marker in text:
        cross_section = text[text.index(cross_marker):].strip()
    if marker in text:
        base = text.split(marker, 1)[0].rstrip()
        return base + ("\n\n" + cross_section if cross_section else "")
    return text


def _format_call_list(*, days: int, query: str, cross_validation: str) -> str:
    lines = [
        "本次调用清单：",
        f"- alphadesk-cloud-report：采集近 {days} 天三信源证据（WeRSS、IMA 知识库、知识星球 MCP）。",
        "- Hermes：执行自然语言理解、证据综合、HTML 报告生成与 PDF 交付。",
    ]
    scoped_query = str(query or "").strip()
    if scoped_query:
        lines.append(f"- 查询主题：{scoped_query}")
        used_skills = []
        for skill in CROSS_VALIDATION_SKILLS:
            if f"## {skill}" in cross_validation:
                used_skills.append(skill)
        if used_skills:
            lines.append("- 交叉验证 Skill：" + "、".join(used_skills) + "。")
        if _looks_like_single_stock_query(scoped_query):
            lines.append("- 分析框架：a-share-growth-hunter（仅作为结构化分析框架，不作为事实信源）。")
    else:
        lines.append("- 交叉验证 Skill：未触发，原因是本次为通用信源聚合报告，没有指定股票/公司/行业主题。")
    return "\n".join(lines)


def _prepend_call_list(response_text: str, call_list: str) -> str:
    text = str(response_text or "").strip()
    if not text:
        return call_list
    if text.startswith("本次调用清单："):
        return text
    return call_list.rstrip() + "\n\n" + text


def _evidence_line_value(evidence_text: str, prefix: str) -> str:
    for line in str(evidence_text or "").splitlines():
        if line.startswith(prefix):
            return line.split(":", 1)[1].strip()
    return ""


def _evidence_list_after(evidence_text: str, heading: str, *, limit: int = 20) -> list[str]:
    lines = str(evidence_text or "").splitlines()
    result: list[str] = []
    capture = False
    for line in lines:
        stripped = line.strip()
        if stripped == heading:
            capture = True
            continue
        if capture and stripped and not stripped.startswith("-") and stripped.endswith(":"):
            break
        if capture and stripped.startswith("-"):
            result.append(stripped[1:].strip())
            if len(result) >= limit:
                break
    return result


def _selected_evidence_items(evidence_text: str, *, limit: int = 12) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    current: dict[str, str] | None = None
    content_lines: list[str] = []
    header_re = re.compile(r"^\[(\d+)\]\s+([^|]+)\|\s*([^|]+)\|\s*(.*)$")
    for raw_line in str(evidence_text or "").splitlines():
        line = raw_line.strip()
        match = header_re.match(line)
        if match:
            if current:
                current["content"] = " ".join(content_lines).strip()
                items.append(current)
                if len(items) >= limit:
                    return items
            current = {
                "index": match.group(1).strip(),
                "channel": match.group(2).strip(),
                "time": match.group(3).strip(),
                "title": match.group(4).strip(),
            }
            content_lines = []
            continue
        if current and line and not line.startswith("Source:"):
            content_lines.append(line)
    if current and len(items) < limit:
        current["content"] = " ".join(content_lines).strip()
        items.append(current)
    return items


def _html_list(items: list[str], label_class: str = "fact", label: str = "事实") -> str:
    if not items:
        return f"<li><span class=\"unverified\">待核验</span> 暂无可用条目。</li>"
    return "\n".join(
        f"<li><span class=\"{label_class}\">{html.escape(label)}</span> {html.escape(item)}</li>"
        for item in items
    )


def _fallback_html_report(evidence_text: str, *, days: int, query: str, invalid_output: str = "") -> str:
    title = f"AlphaDesk {query or '三信源'}近{days}天分析报告"
    job = _evidence_line_value(evidence_text, "Job")
    status = _evidence_line_value(evidence_text, "Status")
    lookback = _evidence_line_value(evidence_text, "Lookback days") or str(days)
    source_runs = _evidence_list_after(evidence_text, "Source runs:", limit=10)
    coverage = _evidence_list_after(evidence_text, "Snapshot coverage:", limit=10)
    selected = _selected_evidence_items(evidence_text, limit=12)
    direct_items = [
        item for item in selected
        if query and query.lower() in (item.get("title", "") + item.get("content", "")).lower()
    ]
    evidence_scope = (
        f"本轮采集任务状态为 {status or 'unknown'}。"
        f"围绕 {query or '三信源'} 的直接证据为 {len(direct_items)} 条，"
        f"精选证据总数为 {len(selected)} 条。"
    )
    selected_lines = []
    for item in selected[:8]:
        title_text = item.get("title") or item.get("channel") or "未命名证据"
        content = item.get("content") or "无摘要"
        selected_lines.append(f"{item.get('channel')} | {title_text}：{content[:420]}")
    invalid_note = ""
    if invalid_output:
        invalid_note = (
            "<li><span class=\"unverified\">待核验</span> Hermes 模型本轮未返回合格结构化 HTML，"
            "系统已改用证据包生成兜底报告，避免把过程说明误当成研报。</li>"
        )
    return f"""<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <title>{html.escape(title)}</title>
</head>
<body>
<div class="container">
  <div class="header">
    <h1>{html.escape(title)}</h1>
    <div class="meta">
      <span>Job：{html.escape(job or '-')}</span>
      <span>状态：{html.escape(status or '-')}</span>
      <span>窗口：近 {html.escape(str(lookback))} 天</span>
      <span>信源：WeRSS + IMA 知识库 + 知识星球 MCP</span>
    </div>
  </div>

  <h2>一、结论先行</h2>
  <div class="card">
    <p>
      <span class="source-tag source-high">AlphaDesk 证据包</span>
      <span class="source-tag">Hermes 结构化兜底</span>
    </p>
    <ul>
      <li><span class="fact">事实</span> {html.escape(evidence_scope)}</li>
      <li><span class="infer">推断</span> 当前报告应定位为“证据覆盖与待补采报告”，不能强行给出高置信投资结论。</li>
      <li><span class="unverified">待核验</span> 若需要公司级深度结论，应补采公告、财报、股价、券商研报、公众号与 IMA 知识库中的直接材料。</li>
    </ul>
  </div>

  <h2>二、逐信源状态</h2>
  <div class="card">
    <p>
      <span class="source-tag source-high">采集状态</span>
      <span class="source-tag">水位检测</span>
    </p>
    <ul>
      {_html_list(source_runs, "fact", "事实")}
    </ul>
  </div>

  <h2>三、快照覆盖</h2>
  <div class="card">
    <p>
      <span class="source-tag">快照统计</span>
    </p>
    <ul>
      {_html_list(coverage, "fact", "事实")}
      <li><span class="infer">推断</span> 有快照的信源可作为背景证据；没有快照或失败的信源不能支持确定性结论。</li>
    </ul>
  </div>

  <h2>四、精选证据摘要</h2>
  <div class="card">
    <p>
      <span class="source-tag source-high">知识星球 / WeRSS / IMA</span>
    </p>
    <ul>
      {_html_list(selected_lines, "fact", "事实")}
    </ul>
  </div>

  <h2>五、待核验与风险提示</h2>
  <div class="card">
    <p>
      <span class="source-tag">AlphaDesk 风控</span>
    </p>
    <ul>
      {invalid_note}
      <li><span class="unverified">待核验</span> 本报告不得替代投资建议；证据不足处必须回到原始信源复核。</li>
      <li><span class="unverified">待核验</span> IMA 超量、WeRSS 无快照或知识星球证据偏背景化时，结论置信度应下调。</li>
      <li><span class="infer">推断</span> 下一步应按“公司公告/财报/产业链订单/客户与竞品/股价与估值”补齐直接证据。</li>
    </ul>
  </div>
</div>
</body>
</html>"""


async def _run_subprocess(command: list[str], *, cwd: Path | None = None, timeout: int = 1800) -> tuple[int, str]:
    env = _subprocess_env()
    proc = await asyncio.create_subprocess_exec(
        *command,
        cwd=str(cwd) if cwd else None,
        env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    try:
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        stdout, _ = await proc.communicate()
        return 124, stdout.decode("utf-8", errors="replace")
    return proc.returncode or 0, stdout.decode("utf-8", errors="replace")


def _load_dotenv(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return values
    for line in lines:
        item = line.strip()
        if not item or item.startswith("#") or "=" not in item:
            continue
        key, value = item.split("=", 1)
        key = key.strip()
        value = value.strip().strip("'\"")
        if key:
            values[key] = value
    return values


def _subprocess_env() -> dict[str, str]:
    env = os.environ.copy()
    env.update(_load_dotenv(HERMES_ENV_PATH))
    return env


def _extract_werss_command_options(raw_args: str) -> tuple[str, str]:
    tokens = shlex.split(raw_args or "")
    if not tokens:
        return "status", ""
    action = tokens[0].strip().lower()
    target = " ".join(tokens[1:]).strip()
    aliases = {
        "状态": "status",
        "status": "status",
        "search": "search",
        "搜索": "search",
        "add": "add",
        "新增": "add",
        "添加": "add",
        "加入": "add",
        "remove": "remove",
        "delete": "remove",
        "删除": "remove",
        "移除": "remove",
        "backfill": "backfill",
        "补采": "backfill",
        "login": "login",
        "auth": "login",
        "授权": "login",
    }
    return aliases.get(action, action), target


async def _run_werss(raw_args: str) -> str:
    if not SOURCE_AUTH_SCRIPT.exists():
        return f"AlphaDesk source auth script is missing: {SOURCE_AUTH_SCRIPT}"
    action, target = _extract_werss_command_options(raw_args)
    action_map = {
        "status": "werss-status",
        "search": "werss-search",
        "add": "werss-add",
        "remove": "werss-remove",
        "backfill": "werss-backfill",
        "login": "werss-login",
    }
    script_action = action_map.get(action)
    if not script_action:
        return "不支持的 WeRSS 管理动作。可用：status/search/add/remove/backfill/login。"
    if action in {"search", "add", "remove"} and not target:
        return f"请提供公众号名称、关键词、编号或 id。示例：/{WERSS_COMMAND} {action} 半导体行业观察"
    if action == "backfill" and not target:
        target = "全部"
    command = ["python3", str(SOURCE_AUTH_SCRIPT), script_action]
    if target:
        command.extend(["--query", target])
    code, stdout = await _run_subprocess(command, timeout=240)
    text = stdout.strip() or f"WeRSS command exited with code {code}."
    if code != 0 and "MEDIA:" not in text:
        return f"WeRSS 管理命令失败：exit={code}\n{text}"
    return text


def _looks_like_single_stock_query(query: str) -> bool:
    text = re.sub(r"\s+", "", str(query or "")).strip()
    if not text:
        return False
    if re.search(r"\b[036]\d{5}\b", text):
        return True
    if GROWTH_HUNTER_EXPLICIT_RE.search(text):
        return True
    if GROWTH_HUNTER_BROAD_RE.search(text):
        return False
    return 2 <= len(text) <= 12 and bool(re.search(r"[\u4e00-\u9fff]", text))


def _load_growth_hunter_skill(max_chars: int = 7000) -> str:
    try:
        text = GROWTH_HUNTER_SKILL_PATH.read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    if len(text) <= max_chars:
        return text
    return text[:max_chars].rstrip() + f"\n\n[Growth hunter framework truncated: {len(text) - max_chars} chars]"


def _growth_hunter_prompt_section(query: str) -> str:
    if not _looks_like_single_stock_query(query):
        return ""
    framework = _load_growth_hunter_skill()
    if not framework:
        return ""
    return f"""

# A-Share Growth Hunter Framework

The user query appears to be a company-level A-share growth-stock analysis target: {query}

Use the following framework as an analysis structure only. It is not a data source. All facts must still come from AlphaDesk evidence and external skill evidence.

{framework}
""".strip()


def _analysis_prompt(evidence_text: str, *, days: int, query: str, title: str = "", objective: str = "") -> str:
    report_title = title or f"AlphaDesk {query or '三信源'}近{days}天分析报告"
    evidence_body = _strip_embedded_report_requirements(evidence_text)
    growth_section = _growth_hunter_prompt_section(query)
    growth_requirement = (
        "\n12. 如果出现 A-Share Growth Hunter Framework，必须增加“市值区间与六维评分”“公开披露与私域线索一致性”“右侧确认信号/证伪信号”三个部分；如果证据不足，不得强行给高确信结论。"
        if growth_section
        else ""
    )
    growth_block = f"\n\n{growth_section}" if growth_section else ""
    objective_requirement = f"\n13. 本次定时任务主题/目标：{objective or title}" if (objective or title) else ""
    return f"""
你是 Hermes 行业分析师。请基于下面的 AlphaDesk 三信源证据包和 Hermes 自动补充的外部 Skill 证据，生成完整中文 HTML 报告。

硬性要求：
1. 只输出 HTML，不要输出 Markdown，不要输出解释文字。
2. 顶层必须包含 <div class="container">。
3. 每个主题必须使用 <div class="card">。
4. 每个 card 开头必须有 <span class="source-tag">，AlphaDesk 三信源主证据可用 <span class="source-tag source-high">；外部 Skill 证据必须标注具体 Skill 名称。
5. 每条要点必须使用 <span class="fact">事实</span>、<span class="infer">推断</span> 或 <span class="unverified">待核验</span>。
6. AlphaDesk 是证据基座，但不是唯一来源；公告、研报、财务、行情、机构观点等外部 Skill 用于补证和交叉验证。
7. 如果 AlphaDesk 证据与外部 Skill 结果冲突，必须显式写出冲突来源、时间戳/口径差异和置信度，不要静默合并。
8. 对于外部 Skill 证据，只要出现 result_status=ok_with_output，或 exit=0 且 output 非空，就必须摘取其中的关键事实；不得写成“未获得结果数据”。
9. 如果证据不足，仍然输出 PDF 友好的“证据不足/待补采”报告，不要编造事实。
10. 不要输出“尚未完成 HTML 文件保存”“尚未完成 PDF 渲染”“我无法生成文件”等过程说明；你只负责返回可渲染 HTML。
11. 报告标题：{report_title}
{growth_requirement}
{objective_requirement}

证据包：
{evidence_body}
{growth_block}
""".strip()


async def _collect_evidence(days: int, query: str) -> tuple[int, str]:
    if not REPORT_SCRIPT.exists():
        return 2, f"AlphaDesk report script is missing: {REPORT_SCRIPT}"
    command = ["python3", str(REPORT_SCRIPT), "--days", str(days)]
    if query:
        command.extend(["--query", query])
    command.extend(["--max-evidence-chars", "24000", "--limit-per-channel", "12", "--preview-chars", "1200"])
    return await _run_subprocess(command, timeout=1900)




def _clip_skill_output(value: str, limit: int = CROSS_VALIDATION_MAX_CHARS_PER_SKILL) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + f" ...[truncated {len(text) - limit} chars]"


def _iwencai_skill_command(skill: str, query: str, *, limit: int = 3) -> list[str] | None:
    base = HERMES_SKILLS_DIR / skill
    if skill == "announcement-search":
        script = base / "scripts" / "__main__.py"
        return ["python3", str(script), query, "-l", str(limit)] if script.exists() else None
    if skill == "report-search":
        script = base / "scripts" / "cli.py"
        return ["python3", str(script), "-q", query, "-l", str(limit), "-f", "json"] if script.exists() else None
    script = base / "scripts" / "cli.py"
    return ["python3", str(script), "--query", query, "--limit", str(limit)] if script.exists() else None


async def _collect_cross_validation_evidence(query: str) -> str:
    scoped_query = str(query or "").strip()
    if not scoped_query:
        return ""

    plan = [
        ("announcement-search", f"{scoped_query} 最新公告", 3),
        ("report-search", f"{scoped_query} 研究报告", 3),
        ("hithink-finance-query", f"{scoped_query} 财务指标", 3),
        ("hithink-event-query", f"{scoped_query} 事件", 3),
        ("hithink-business-query", f"{scoped_query} 主营业务 主要客户 供应商", 3),
        ("hithink-industry-query", f"{scoped_query} 行业数据 行业估值", 3),
        ("hithink-market-query", f"{scoped_query} 行情 资金流向", 3),
        ("hithink-insresearch-query", f"{scoped_query} 研报评级 盈利预测", 3),
        ("hithink-astock-selector", scoped_query, 3),
    ]

    sections = [
        "",
        "# Hermes Cross-Validation Evidence",
        "说明：以下为 Hermes 在 AlphaDesk 三信源证据之外，自动调用外部 Skill 得到的补证结果。用于查漏、交叉验证、识别证据冲突，不替代 AlphaDesk 基座。",
    ]
    for skill, skill_query, limit in plan:
        command = _iwencai_skill_command(skill, skill_query, limit=limit)
        if command is None:
            sections.append(f"\n## {skill}\nstatus=missing_script")
            continue
        code, output = await _run_subprocess(command, timeout=75)
        clipped = _clip_skill_output(output)
        result_status = "ok_with_output" if code == 0 and clipped else ("ok_empty" if code == 0 else "failed")
        sections.append(
            f"\n## {skill}\n"
            f"query={skill_query}\n"
            f"exit={code}\n"
            f"result_status={result_status}\n"
            f"output={clipped or '(empty)'}"
        )
    return "\n".join(sections)


async def _generate_html_with_hermes(evidence_text: str, *, days: int, query: str, title: str = "", objective: str = "") -> tuple[int, str]:
    provider = _load_hermes_provider()
    if not provider:
        return 2, "Hermes provider config is missing"
    run_agent = HERMES_AGENT_ROOT / "run_agent.py"
    python_bin = HERMES_AGENT_ROOT / "venv" / "bin" / "python"
    if not run_agent.exists():
        return 2, f"Hermes run_agent.py is missing: {run_agent}"
    command = [
        str(python_bin if python_bin.exists() else "python3"),
        str(run_agent),
        "--query",
        _analysis_prompt(evidence_text, days=days, query=query, title=title, objective=objective),
        "--max_turns",
        "1",
        "--model",
        provider["model"],
        "--api_key",
        provider["api_key"],
        "--base_url",
        provider["base_url"],
    ]
    code, stdout = await _run_subprocess(command, cwd=HERMES_AGENT_ROOT, timeout=240)
    return code, _extract_final_response(stdout)


async def _render_text_to_pdf(text: str, *, days: int, query: str, is_html: bool, title: str = "") -> str:
    if not RENDER_SCRIPT.exists():
        return f"AlphaDesk PDF render script is missing: {RENDER_SCRIPT}"
    title = title or f"AlphaDesk-{query or '三信源'}近{days}天分析报告"
    stamp = time.strftime("%Y%m%d-%H%M%S")
    suffix = "html" if is_html else "md"
    input_path = REPORT_OUTPUT_DIR / f"{title}-{stamp}.{suffix}"
    output_path = REPORT_OUTPUT_DIR / f"{title}-{stamp}.pdf"
    input_path.parent.mkdir(parents=True, exist_ok=True)
    input_path.write_text(text, encoding="utf-8")
    python_bin = "/opt/alphadesk/.venv/bin/python"
    if not Path(python_bin).exists():
        python_bin = "python3"
    code, stdout = await _run_subprocess(
        [
            python_bin,
            str(RENDER_SCRIPT),
            "--input",
            str(input_path),
            "--format",
            "html" if is_html else "markdown",
            "--title",
            title,
            "--output",
            str(output_path),
        ],
        timeout=180,
    )
    if code != 0 or not output_path.exists():
        return f"AlphaDesk PDF render failed: {stdout[-500:]}"
    return f"已生成 PDF 版报告，便于阅读和保存。\nMEDIA:{output_path}"


def _pre_llm_call(**kwargs):
    platform = str(kwargs.get("platform") or "").lower()
    if platform not in SUPPORTED_PLATFORMS:
        return None
    user_message = str(kwargs.get("user_message") or "")
    classification = _classify_alphadesk_request(user_message)
    if classification is None:
        return None
    if classification.get("intent") != "report":
        return None
    session_id = str(kwargs.get("session_id") or "")
    _remember_session_intent(session_id, classification, user_message, platform)
    return {"context": _alphadesk_pre_llm_context(classification)}


def _transform_llm_output(**kwargs):
    platform = str(kwargs.get("platform") or "").lower()
    if platform not in SUPPORTED_PLATFORMS:
        return None
    session_id = str(kwargs.get("session_id") or "")
    state = _consume_session_intent(session_id)
    response_text = str(kwargs.get("response_text") or "")
    if not state and _should_render_long_reply_pdf(response_text):
        state = {
            "intent": "long_reply",
            "days": 0,
            "query": "",
            "title": "Hermes 长回答",
            "platform": platform,
            "require_pdf": True,
        }
    if not state:
        return None
    return _render_response_pdf(response_text, state)


async def _run_report(raw_args: str, *, title: str = "", objective: str = "") -> str:
    days, query = _extract_command_options(raw_args)
    collect_code, evidence = await _collect_evidence(days, query)
    if collect_code != 0 and not evidence.strip():
        return f"AlphaDesk 采集失败，未生成 PDF：exit={collect_code}"
    cross_validation = await _collect_cross_validation_evidence(query)
    call_list = _format_call_list(days=days, query=query, cross_validation=cross_validation)
    combined_evidence = evidence + ("\n\n" + cross_validation if cross_validation else "")
    html_code, html_report = await _generate_html_with_hermes(
        combined_evidence,
        days=days,
        query=query,
        title=title,
        objective=objective,
    )
    structured_html = _valid_structured_html(html_report) if html_code == 0 else None
    if structured_html:
        rendered = await _render_text_to_pdf(structured_html, days=days, query=query, is_html=True, title=title)
        if "MEDIA:" in rendered:
            return _prepend_call_list(rendered, call_list)
        logger.warning("alphadesk analysis pdf render failed, falling back to evidence pdf: %s", rendered)
    fallback_html = _fallback_html_report(
        combined_evidence,
        days=days,
        query=query,
        invalid_output=html_report if html_code == 0 else f"html_generation_exit={html_code}",
    )
    return _prepend_call_list(
        await _render_text_to_pdf(fallback_html, days=days, query=query, is_html=True, title=title),
        call_list,
    )


def _extract_schedule_command_options(raw_args: str) -> tuple[str, dict]:
    tokens = shlex.split(raw_args or "")
    action = tokens[0].lower() if tokens else "list"
    options = {
        "days": 30,
        "query": "",
        "hour": int(os.environ.get("ALPHADESK_SCHEDULE_DEFAULT_HOUR", "8")),
        "minute": int(os.environ.get("ALPHADESK_SCHEDULE_DEFAULT_MINUTE", "0")),
        "timezone": os.environ.get("ALPHADESK_SCHEDULE_TIMEZONE", "Asia/Shanghai"),
        "day_of_week": "mon-fri",
        "calendar_policy": "daily",
        "schedule_id": "",
        "title": "",
        "objective": "",
        "platform": "",
        "chat_id": "",
        "chat_type": "",
        "user_id": "",
        "user_name": "",
    }
    index = 1 if tokens else 0
    while index < len(tokens):
        token = tokens[index]
        if token.startswith("--") and index + 1 < len(tokens):
            key = token[2:].replace("-", "_")
            value = tokens[index + 1]
            if key in {"days", "hour", "minute"}:
                options[key] = int(value)
            elif key in options:
                options[key] = value.strip()
            index += 2
            continue
        if action in {
            "delete",
            "remove",
            "cancel",
            "disable",
            "history",
            "runs",
            "records",
            "redeliver",
            "resend",
            "retry",
            "run",
        } and not options.get("schedule_id"):
            options["schedule_id"] = token.strip()
        index += 1
    options["days"] = max(1, min(30, int(options["days"])))
    options["hour"] = max(0, min(23, int(options["hour"])))
    options["minute"] = max(0, min(59, int(options["minute"])))
    return action, options


def _extract_schedule_title(text: str) -> str:
    for match in QUOTED_TITLE_RE.finditer(str(text or "")):
        title = re.sub(r"\s+", " ", match.group("title")).strip(" ，。；;:：")
        if not title:
            continue
        if _match_report_request(title) is not None:
            continue
        if any(word in title for word in ("采集", "生成报告", "数据")) and len(title) > 12:
            continue
        return title[:80]
    compact = re.sub(r"\s+", "", str(text or ""))
    if "今日复盘" in compact and "资讯聚合" in compact:
        return "今日复盘+资讯聚合"
    if "今日复盘" in compact:
        return "今日复盘"
    if "资讯聚合" in compact:
        return "资讯聚合"
    return ""


def _classify_schedule_request(value: str, event=None) -> dict | None:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if not text:
        return None
    delete_match = SCHEDULE_DELETE_RE.search(text)
    if delete_match:
        id_match = re.search(r"\b[a-f0-9]{6,32}\b", text, re.I)
        return {
            "action": "delete",
            "schedule_id": str((id_match.group(0) if id_match else delete_match.group("id")) or "").strip(),
        }
    for regex, action in (
        (SCHEDULE_HISTORY_RE, "history"),
        (SCHEDULE_REDELIVER_RE, "redeliver"),
        (SCHEDULE_RETRY_RE, "retry"),
    ):
        match = regex.search(text)
        if match:
            id_match = re.search(r"\b[a-f0-9]{6,32}\b", text, re.I)
            return {
                "action": action,
                "schedule_id": str((id_match.group(0) if id_match else match.group("id")) or "").strip(),
            }
    if SCHEDULE_LIST_RE.search(text):
        return {"action": "list"}
    if not SCHEDULE_HINT_RE.search(text):
        return None
    days = _match_report_request(text)
    if days is None:
        return None
    default_hour = int(os.environ.get("ALPHADESK_SCHEDULE_DEFAULT_HOUR", "8"))
    default_minute = int(os.environ.get("ALPHADESK_SCHEDULE_DEFAULT_MINUTE", "0"))
    hour = default_hour
    minute = default_minute
    time_match = SCHEDULE_TIME_RE.search(text)
    if time_match:
        parsed_hour = int(time_match.group("morning_hour") or time_match.group("hour"))
        parsed_minute = int(time_match.group("morning_minute") or time_match.group("minute") or 0)
        if 0 <= parsed_hour <= 23 and 0 <= parsed_minute <= 59:
            hour = parsed_hour
            minute = parsed_minute
    source = getattr(event, "source", None) if event is not None else None
    title = _extract_schedule_title(text)
    return {
        "action": "create",
        "intent": "schedule_report",
        "days": days,
        "query": "",
        "title": title,
        "objective": title or _preview_text(text, 120),
        "hour": hour,
        "minute": minute,
        "timezone": os.environ.get("ALPHADESK_SCHEDULE_TIMEZONE", "Asia/Shanghai"),
        "day_of_week": "*",
        "calendar_policy": "china_workday" if "工作日" in text else "daily",
        "platform": str(getattr(getattr(source, "platform", None), "value", "") or "").lower(),
        "chat_id": _source_attr(source, "chat_id"),
        "chat_type": _source_attr(source, "chat_type"),
        "user_id": _source_attr(source, "user_id"),
        "user_name": _source_attr(source, "user_name"),
        "content_preview": _preview_text(text),
    }


def _create_schedule(options: dict) -> dict:
    schedule_id = uuid4().hex[:12]
    created_at = datetime.now(timezone.utc).isoformat()
    item = {
        "id": schedule_id,
        "status": "active",
        "created_at": created_at,
        "updated_at": created_at,
        "days": int(options.get("days") or 30),
        "query": str(options.get("query") or ""),
        "title": str(options.get("title") or ""),
        "objective": str(options.get("objective") or ""),
        "day_of_week": str(options.get("day_of_week") or "mon-fri"),
        "hour": int(options.get("hour") or 8),
        "minute": int(options.get("minute") or 0),
        "timezone": str(options.get("timezone") or "Asia/Shanghai"),
        "calendar_policy": str(options.get("calendar_policy") or "daily"),
        "platform": str(options.get("platform") or ""),
        "chat_id": str(options.get("chat_id") or ""),
        "chat_type": str(options.get("chat_type") or ""),
        "user_id": str(options.get("user_id") or ""),
        "user_name": str(options.get("user_name") or ""),
    }
    state = _load_schedule_state()
    state.setdefault("schedules", []).append(item)
    _save_schedule_state(state)
    ok, message = _ensure_scheduler_started()
    item["scheduler_ready"] = ok
    item["scheduler_message"] = message
    return item


def _delete_schedule(schedule_id: str) -> tuple[bool, str]:
    schedule_id = str(schedule_id or "").strip()
    if not schedule_id:
        return False, "请提供要删除的定时任务 ID。可先执行 /alphadesk-schedule list 查看。"
    state = _load_schedule_state()
    matches = [
        item for item in state.get("schedules") or []
        if isinstance(item, dict) and str(item.get("id") or "").startswith(schedule_id)
    ]
    if not matches:
        return False, f"未找到定时任务：{schedule_id}"
    if len(matches) > 1:
        ids = ", ".join(str(item.get("id")) for item in matches)
        return False, f"任务 ID 前缀不唯一，请提供更完整 ID：{ids}"
    item = matches[0]
    item["status"] = "deleted"
    item["updated_at"] = datetime.now(timezone.utc).isoformat()
    _save_schedule_state(state)
    full_id = str(item.get("id") or "")
    if _scheduler is not None:
        try:
            _scheduler.remove_job(f"alphadesk-{full_id}")
        except Exception:
            logger.debug("alphadesk schedule remove_job skipped", exc_info=True)
    _scheduler_jobs_loaded.discard(full_id)
    return True, full_id


def _format_run_history_lines(runs: list[dict]) -> list[str]:
    lines: list[str] = []
    for run in runs:
        if not isinstance(run, dict):
            continue
        completed_at = str(run.get("completed_at") or run.get("started_at") or "-")
        result_preview = _preview_text(run.get("result", ""), 90) or "-"
        delivery_error = _preview_text(run.get("delivery_error", ""), 70)
        error_note = f"; error={delivery_error}" if delivery_error else ""
        lines.append(
            f"- {run.get('completed_at') or completed_at}: run={run.get('run_id') or '-'} "
            f"schedule={run.get('schedule_id') or '-'} kind={run.get('run_kind') or 'scheduled'} "
            f"status={run.get('status') or '-'} delivery={run.get('delivery_status') or '-'}"
            f"{error_note}; result={result_preview}"
        )
    return lines


def _format_schedule_history(schedule_id: str = "") -> str:
    state = _load_schedule_state()
    if schedule_id:
        schedule, error = _find_schedule_by_prefix(state, schedule_id)
        if not schedule:
            return error
        runs = list(schedule.get("runs") or [])[-10:]
        if not runs:
            return f"定时任务 {schedule.get('id')} 暂无执行记录。"
        return "\n".join([f"AlphaDesk 定时任务执行记录：{schedule.get('id')}"] + _format_run_history_lines(runs))
    all_runs: list[dict] = []
    for schedule in state.get("schedules") or []:
        if not isinstance(schedule, dict):
            continue
        for run in schedule.get("runs") or []:
            if isinstance(run, dict):
                all_runs.append(run)
    all_runs.sort(key=lambda item: str(item.get("completed_at") or item.get("started_at") or ""), reverse=True)
    recent = all_runs[:10]
    if not recent:
        return "暂无 AlphaDesk 定时任务执行记录。"
    return "\n".join(["AlphaDesk 最近定时任务执行记录："] + _format_run_history_lines(recent))


def _redeliver_schedule(schedule_id: str = "") -> str:
    state = _load_schedule_state()
    schedule, error = _find_schedule_by_prefix(state, schedule_id)
    if not schedule:
        return error
    latest = None
    for run in reversed(schedule.get("runs") or []):
        if not isinstance(run, dict):
            continue
        if run.get("status") in {"completed", "completed_without_media"} and str(run.get("result") or "").strip():
            latest = run
            break
    if latest is None:
        return f"定时任务 {schedule.get('id')} 没有可重发的成功报告。"
    started_at = datetime.now(timezone.utc).isoformat()
    delivery_status, delivery_error = _deliver_schedule_result(schedule, str(latest.get("result") or ""))
    completed_at = datetime.now(timezone.utc).isoformat()
    run_item = {
        "run_id": uuid4().hex[:12],
        "schedule_id": schedule.get("id") or "",
        "run_kind": "redeliver",
        "source_run_id": latest.get("run_id") or "",
        "status": "redelivered" if delivery_status == "sent" else "redeliver_failed",
        "delivery_status": delivery_status,
        "delivery_error": delivery_error,
        "started_at": started_at,
        "completed_at": completed_at,
        "platform": schedule.get("platform") or "",
        "chat_id": schedule.get("chat_id") or "",
        "chat_type": schedule.get("chat_type") or "",
        "user_id": schedule.get("user_id") or "",
        "title": schedule.get("title") or "",
        "result": latest.get("result") or "",
    }
    _record_schedule_run(str(schedule.get("id") or ""), run_item)
    if delivery_status == "sent":
        return f"已重发定时任务 {schedule.get('id')} 的最近报告，来源 run={latest.get('run_id') or '-'}。"
    return f"重发失败：{delivery_error or delivery_status}"


async def _retry_schedule(schedule_id: str = "") -> str:
    state = _load_schedule_state()
    schedule, error = _find_schedule_by_prefix(state, schedule_id)
    if not schedule:
        return error
    run_item = await _run_schedule_once_async(schedule, force=True, run_kind="manual_retry")
    if not run_item:
        return f"定时任务 {schedule.get('id') or schedule_id} 当前不可执行。"
    delivery_error = str(run_item.get("delivery_error") or "")
    error_note = f"，投递错误：{delivery_error}" if delivery_error else ""
    return (
        f"已重试定时任务 {run_item.get('schedule_id')}：run={run_item.get('run_id')}，"
        f"status={run_item.get('status')}，delivery={run_item.get('delivery_status')}{error_note}"
    )


def _format_schedule_list() -> str:
    state = _load_schedule_state()
    schedules = [item for item in state.get("schedules") or [] if isinstance(item, dict)]
    if not schedules:
        return "暂无 AlphaDesk 定时报告任务。"
    lines = ["AlphaDesk 定时报告任务："]
    for item in schedules:
        lines.append(
            f"- {item.get('id')}: {item.get('status')} "
            f"{item.get('day_of_week')} {int(item.get('hour') or 0):02d}:{int(item.get('minute') or 0):02d} "
            f"{item.get('timezone')}; policy={item.get('calendar_policy') or 'daily'}; "
            f"next={_next_schedule_run_at(item)}; last={item.get('last_status') or '-'};"
            f" delivery={item.get('last_delivery_status') or '-'}; lookback={item.get('days')}d; "
            f"title={item.get('title') or '-'}; chat={_mask_chat_id(item.get('chat_id') or '')}"
        )
    return "\n".join(lines)


async def _run_schedule(raw_args: str) -> str:
    action, options = _extract_schedule_command_options(raw_args)
    if action in {"list", "status"}:
        ok, message = _ensure_scheduler_started()
        suffix = "" if ok else f"\n调度器状态：{message}"
        return _format_schedule_list() + suffix
    if action in {"history", "runs", "records"}:
        return _format_schedule_history(str(options.get("schedule_id") or ""))
    if action in {"redeliver", "resend"}:
        return _redeliver_schedule(str(options.get("schedule_id") or ""))
    if action in {"retry", "run"}:
        return await _retry_schedule(str(options.get("schedule_id") or ""))
    if action in {"delete", "remove", "cancel", "disable"}:
        ok, message = _delete_schedule(str(options.get("schedule_id") or ""))
        return f"已删除 AlphaDesk 定时报告任务：{message}" if ok else message
    if action != "create":
        return f"不支持的 AlphaDesk 定时任务动作：{action}。可用：create/list/history/redeliver/retry/delete。"
    item = _create_schedule(options)
    ready_note = "APScheduler 已启动。" if item.get("scheduler_ready") else f"但调度器未启动：{item.get('scheduler_message')}"
    title_note = f"；标题：{item['title']}" if item.get("title") else ""
    return (
        "已创建 AlphaDesk 定时报告任务："
        f"{item['id']}；每 {item['day_of_week']} "
        f"{item['hour']:02d}:{item['minute']:02d} {item['timezone']} "
        f"采集近 {item['days']} 天数据并生成报告；日历策略：{item['calendar_policy']}{title_note}。{ready_note}"
    )


def _pre_gateway_dispatch(event, **_kwargs):
    source = getattr(event, "source", None)
    platform = str(getattr(getattr(source, "platform", None), "value", "") or "").lower()
    if platform not in SUPPORTED_PLATFORMS:
        return None

    text = getattr(event, "text", "")
    schedule_classification = _classify_schedule_request(text, event)
    if schedule_classification is not None:
        return {"action": "rewrite", "text": _command_text_for_schedule(schedule_classification)}

    werss_classification = _classify_werss_management_request(text)
    if werss_classification is not None:
        return {"action": "rewrite", "text": _command_text_for_werss_management(werss_classification)}

    classification = _classify_alphadesk_request(text)
    if classification is None:
        return None

    _record_alphadesk_request(
        event,
        intent=classification["intent"],
        days=classification["days"],
        query=classification["query"],
    )
    return {"action": "rewrite", "text": _command_text_for_classification(classification)}


def register(ctx):
    _ensure_scheduler_started()
    ctx.register_hook("pre_gateway_dispatch", _pre_gateway_dispatch)
    ctx.register_hook("pre_llm_call", _pre_llm_call)
    ctx.register_hook("transform_llm_output", _transform_llm_output)
    ctx.register_command(
        COMMAND,
        _run_report,
        description="Generate an AlphaDesk three-source PDF report or scoped analysis evidence pack.",
        args_hint="[--days 1-30] [--query stock/company/industry]",
    )
    ctx.register_command(
        WERSS_COMMAND,
        _run_werss,
        description="Manage AlphaDesk WeRSS official-account subscriptions and QR authorization.",
        args_hint="status | search <keyword> | add <name/id> | remove <name/id> | backfill <name/all> | login",
    )
    ctx.register_command(
        SCHEDULE_COMMAND,
        _run_schedule,
        description="Create and list AlphaDesk scheduled report jobs backed by APScheduler.",
        args_hint="create --days 1-30 [--hour 8] [--minute 0] [--timezone Asia/Shanghai] | list",
    )
