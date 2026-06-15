from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(frozen=True, slots=True)
class SourceDefinition:
    id: str
    display_name: str
    category: str
    collection_mode: str
    capabilities: tuple[str, ...]
    credential_mode: str
    risk_level: str
    detail: str


@dataclass(frozen=True, slots=True)
class ToolDefinition:
    id: str
    name: str
    kind: str
    priority: int
    status: str
    detail: str


SOURCES = (
    SourceDefinition(
        id="akshare",
        display_name="A股市场数据（AkShare / BaoStock / TuShare）",
        category="market_data",
        collection_mode="akshare",
        capabilities=("quotes", "company_profile", "fundamentals", "market_snapshot"),
        credential_mode="optional_token",
        risk_level="low",
        detail="结构化市场数据聚合；单个上游异常时保留其他组件结果。",
    ),
    SourceDefinition(
        id="itick",
        display_name="iTick 行情 API",
        category="market_data",
        collection_mode="itick_market_data",
        capabilities=("stock_quote", "stock_kline", "forex_quote", "crypto_quote", "market_snapshot"),
        credential_mode="encrypted_api_key",
        risk_level="low",
        detail="通过 iTick REST API 读取股票实时行情与 K 线；API Key 仅在本机加密保存。",
    ),
    SourceDefinition(
        id="x-twtapi",
        display_name="X（TwtAPI）",
        category="social_media_search",
        collection_mode="x_twtapi",
        capabilities=("tweet_search", "user_timeline", "trends", "social_signal", "stock_research_evidence"),
        credential_mode="encrypted_api_key",
        risk_level="medium",
        detail="通过 TwtAPI 调用 X/Twitter Search、Trends 与指定博主时间线；API Key 仅在本机加密保存。",
    ),
    SourceDefinition(
        id="industry-news",
        display_name="产业趋势公开资讯",
        category="public_industry_news",
        collection_mode="industry_news",
        capabilities=("industry_rankings", "industry_news", "company_news", "announcements"),
        credential_mode="none",
        risk_level="low",
        detail="东方财富行业排名与资讯、个股资料和巨潮公告。",
    ),
    SourceDefinition(
        id="ths-flash",
        display_name="同花顺 7x24 快讯",
        category="public_market_flash",
        collection_mode="ths_flash",
        capabilities=("market_flash", "important_flash", "stock_mentions", "concept_tags", "article_body"),
        credential_mode="none",
        risk_level="low",
        detail="同花顺公开 7x24 快讯接口；按时间窗分页采集，color=2 作为重要红字快讯优先信号，并补抓正文链接。",
    ),
    SourceDefinition(
        id="wechat-mp-rss",
        display_name="微信公众号（WeRSS）",
        category="public_wechat_articles",
        collection_mode="wechat_rss",
        capabilities=("wechat_qr_login", "wechat_official_accounts", "subscription_management", "rss_feed", "article_snapshot"),
        credential_mode="optional_access_key",
        risk_level="medium",
        detail="通过 AlphaDesk 弹窗完成微信扫码授权，后台读取严格时间窗内的 RSS 快照。",
    ),
    SourceDefinition(
        id="ima-knowledge",
        display_name="IMA 知识库",
        category="private_knowledge_base",
        collection_mode="ima_knowledge_base",
        capabilities=("knowledge_base_search", "knowledge_base_browse", "private_knowledge_retrieval"),
        credential_mode="encrypted_openapi_key",
        risk_level="medium",
        detail="通过 IMA OpenAPI 搜索可访问知识库，默认覆盖全部可访问知识库，也可用环境变量限定范围。",
    ),
    SourceDefinition(
        id="zsxq",
        display_name="知识星球",
        category="authenticated_community",
        collection_mode="zsxq_mcp",
        capabilities=("mcp_topic_feed", "structured_topic", "group_feed"),
        credential_mode="encrypted_mcp_url",
        risk_level="high",
        detail="通过知识星球 MCP 读取长期星球主题列表；MCP URL 仅在本机加密保存。",
    ),
    SourceDefinition(
        id="web-rumors",
        display_name="MX 小作文频道",
        category="authenticated_rumors",
        collection_mode="requests",
        capabilities=("authorized_request_replay", "room_feed"),
        credential_mode="encrypted_session_config",
        risk_level="high",
        detail="授权会话信源；严格按房间白名单和时间窗采集。",
    ),
    SourceDefinition(
        id="tg-public",
        display_name="TG 小作文频道",
        category="public_rumors",
        collection_mode="requests",
        capabilities=("public_preview", "channel_feed"),
        credential_mode="none",
        risk_level="medium",
        detail="Telegram 公开预览页面；按游标向前翻页至时间窗边界。",
    ),
)

TOOLS = (
    ToolDefinition(
        id="akshare",
        name="A股市场数据聚合",
        kind="python",
        priority=1,
        status="ready",
        detail="AkShare 优先，BaoStock 自动后备，TuShare 配置 token 后参与；组件独立限时。",
    ),
    ToolDefinition(
        id="itick_market_data",
        name="iTick 行情 API",
        kind="python_http",
        priority=2,
        status="ready",
        detail="专用 REST 适配器，按 REGION:CODE 读取实时 quote 与 K 线。",
    ),
    ToolDefinition(
        id="requests",
        name="HTTP 请求与产业资讯采集",
        kind="python",
        priority=3,
        status="ready",
        detail="公开接口、结构化网页与产业趋势公开资讯；统一使用浏览器 UA。",
    ),
    ToolDefinition(
        id="ths_flash",
        name="同花顺 7x24 快讯",
        kind="python_http",
        priority=4,
        status="ready",
        detail="轮询同花顺公开快讯接口，按时间窗、关键词、股票字段和 tagInfo 检索，并补抓正文 URL。",
    ),
    ToolDefinition(
        id="x_twtapi",
        name="X/Twitter TwtAPI 检索",
        kind="python_http",
        priority=5,
        status="ready",
        detail="读取 X 搜索、趋势和指定用户时间线，API Key 本机加密保存。",
    ),
    ToolDefinition(
        id="ima_openapi",
        name="IMA 知识库 OpenAPI",
        kind="python_http",
        priority=6,
        status="ready",
        detail="搜索个人与共享 IMA 知识库，作为报告和个股研究的私有知识补充。",
    ),
    ToolDefinition(
        id="zsxq_mcp",
        name="知识星球 MCP",
        kind="python_http",
        priority=7,
        status="ready",
        detail="通过 MCP tools/call 获取主题列表与主题详情，替代旧的知识星球浏览器滚动采集。",
    ),
    ToolDefinition(
        id="playwright",
        name="Playwright 持久化浏览器",
        kind="browser",
        priority=8,
        status="setup",
        detail="保留给通用登录态渠道、动态网页与强反爬页面。",
    ),
    ToolDefinition(
        id="manual",
        name="其他人工补充渠道",
        kind="fallback",
        priority=9,
        status="standby",
        detail="保留来源说明，进入报告审查。",
    ),
)

SOURCE_ALIASES = {
    "146aa28e21": "tg-public",
}

SOURCE_BY_ID = {source.id: source for source in SOURCES}
CANONICAL_CHANNEL_NAMES = {
    **{source.id: source.display_name for source in SOURCES},
    **{alias: SOURCE_BY_ID[source_id].display_name for alias, source_id in SOURCE_ALIASES.items()},
}


def source_catalog() -> list[dict]:
    return [asdict(source) for source in SOURCES]


def tool_catalog() -> list[dict]:
    return [asdict(tool) for tool in TOOLS]
