from __future__ import annotations

import asyncio
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from .config_store import LOG_DIR, fail, ok, read_json, write_json
from .logger import log_error, log_info
from .material_name_parser import MaterialNameParser
from .qianchuan_selectors import get_selectors


QIANCHUAN_HOME = "https://qianchuan.jinritemai.com/"
QIANCHUAN_VIDEO_LIBRARY_URL = "https://qianchuan.jinritemai.com/tools/creative-management/video-library?aavid={aavid}"
STORE_FILE = "qianchuan_video_library.json"


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def clean_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def normalize_search_text(value: Any) -> str:
    return clean_text(value).lower()


def material_type_from_name(name: str) -> str:
    text = clean_text(name)
    match = re.match(r"^([A-Za-z]{1,4})([\u4e00-\u9fa5A-Za-z])([\u4e00-\u9fa5A-Za-z])([A-Za-z]+\d+)", text)
    if match:
        return match.group(1)
    match = re.match(r"^[A-Za-z]{1,6}", text)
    return match.group(0) if match else ""


def keyword_matches_item(item: dict, keyword: str) -> bool:
    query = clean_text(keyword)
    if not query:
        return True
    normalized = normalize_search_text(query)
    name = clean_text(item.get("material_name") or item.get("file_name") or item.get("name"))
    material_type = normalize_search_text(material_type_from_name(name))
    tags = item.get("tags") if isinstance(item.get("tags"), list) else []
    tag_text = normalize_search_text(" ".join(str(x) for x in tags))
    id_text = normalize_search_text(" ".join(str(item.get(k) or "") for k in ("qianchuan_material_id", "material_id", "video_id", "item_id")))
    if re.fullmatch(r"[A-Za-z]{1,3}", query):
        return (
            material_type == normalized
            or normalize_search_text(name).startswith(normalized)
            or normalized in set(tag_text.split())
        )
    if re.fullmatch(r"\d{6,}", normalized):
        return normalized in id_text
    return normalized in normalize_search_text(f"{name} {tag_text}") or normalized in id_text


def first_value(data: dict, keys: tuple[str, ...]) -> Any:
    for key in keys:
        if key in data and data.get(key) not in (None, ""):
            return data.get(key)
    return ""


def url_value(value: Any) -> str:
    if isinstance(value, dict):
        url_list = value.get("urlList") or value.get("url_list") or []
        if isinstance(url_list, list) and url_list:
            return clean_text(url_list[0])
        return clean_text(value.get("url") or value.get("uri") or "")
    return clean_text(value)


def metric_value(data: dict, *paths: str) -> str:
    for path in paths:
        current: Any = data
        for part in path.split("."):
            if isinstance(current, dict):
                current = current.get(part)
            else:
                current = None
                break
        if isinstance(current, dict):
            value = current.get("valueStr") or current.get("ValueStr") or current.get("displayValue") or current.get("value")
        else:
            value = current
        if value not in (None, ""):
            return clean_text(value)
    return ""


def material_source_text(value: Any) -> str:
    source_map = {
        "45": "本地上传",
        "153": "AI 修复素材",
    }
    text = clean_text(value)
    if re.search(r"消耗|ROI|\d{4}-\d{2}-\d{2}|^\d+(?:\.\d+)?\s*/", text):
        return ""
    return source_map.get(text, text)


def normalize_tags(value: Any) -> list[str]:
    if isinstance(value, list):
        return [clean_text(x) for x in value if clean_text(x) and clean_text(x) != "-"]
    text = clean_text(value)
    if not text or text == "-":
        return []
    bad = re.compile(r"AI\s*修复素材|本地上传|消耗|ROI|\d{4}-\d{2}-\d{2}|^\d+(?:\.\d+)?$")
    return [x for x in re.split(r"[,，、\s]+", text) if x and x != "-" and not bad.search(x)]


def is_material_tag_text(value: Any) -> bool:
    text = clean_text(value)
    if not text or text == "-":
        return False
    if len(text) > 30:
        return False
    if any(ch in text for ch in "{}[]:：'\""):
        return False
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", text):
        return False
    blocked_exact = {
        "正常",
        "可优化",
        "需关注",
        "全部",
        "请选择",
        "搜索",
        "来源",
        "类型",
        "标签",
        "首页",
        "尾页",
        "上一页",
        "下一页",
        "竞价投放",
        "品牌投放",
        "数据",
        "工具",
        "营销",
        "直播剪辑素材",
        "根据商品生产视频",
        "AI成片",
        "AI成片（店铺发布）",
        "AI成片(店铺发布)",
        "搬运素材",
        "首发素材",
        "风控素材",
        "优质素材低质素材首发素材搬运素材",
        "横版视频竖版视频",
        "横版视频",
        "竖版视频",
        "优质素材",
        "低质素材",
    }
    if text in blocked_exact:
        return False
    if re.search(r"\d{4}-\d{2}-\d{2}|^\d+(?:\.\d+)?$|\d+\s*条\s*/?\s*页|ROI|消耗|本地上传|AI\s*修复|审核|共享素材|巨量方舟|巨量引擎工作台|巨量创意PC|星图|亚瑟|即创", text):
        return False
    stripped = re.sub(
        r"直播剪辑素材|根据商品生产视频|AI成片（店铺发布）|AI成片\(店铺发布\)|AI成片|优质素材|低质素材|首发素材|搬运素材|风控素材|横版视频竖版视频|横版视频|竖版视频",
        "",
        text,
    )
    if stripped != text and not stripped.strip():
        return False
    return True


def extract_material_tags(payload: Any) -> list[str]:
    tags: list[str] = []
    seen_nodes: set[int] = set()
    tag_keys = {"tag", "tags", "tagList", "tag_list", "labels", "materialTags", "material_tags", "tagName", "tag_name", "labelName", "label_name"}

    def add(value: Any) -> None:
        for item in normalize_tags(value):
            if is_material_tag_text(item):
                tags.append(item)

    def walk(value: Any, parent_key: str = "", depth: int = 0) -> None:
        if depth > 10:
            return
        if isinstance(value, (dict, list)):
            node_id = id(value)
            if node_id in seen_nodes:
                return
            seen_nodes.add(node_id)
        if isinstance(value, dict):
            keys = set(value.keys())
            for key in keys & tag_keys:
                child = value.get(key)
                if not isinstance(child, (dict, list)):
                    add(child)
            for key, child in value.items():
                key_text = clean_text(key)
                if re.search(r"tag|label|标签", key_text, re.I):
                    add(child)
                walk(child, key_text, depth + 1)
        elif isinstance(value, list):
            for child in value[:1000]:
                walk(child, parent_key, depth + 1)
        elif re.search(r"tag|label|标签", parent_key, re.I):
            add(value)

    walk(payload)
    return list(dict.fromkeys(tags))


def review_status_text(value: Any) -> str:
    text = clean_text(value)
    status_map = {
        "0": "未知",
        "1": "正常",
        "2": "需关注",
        "3": "审核不通过",
        "4": "可优化",
        "5": "审核中",
        "6": "审核通过",
    }
    return status_map.get(text, text)


def normalize_item(raw: dict, source: str = "") -> dict:
    stats = raw.get("materialStatsData") if isinstance(raw.get("materialStatsData"), dict) else {}
    material_id = first_value(
        raw,
        (
            "materialId",
            "material_id",
            "videoId",
            "video_id",
            "creativeId",
            "creative_id",
            "assetId",
            "asset_id",
            "itemId",
            "item_id",
            "id",
        ),
    )
    item_id = first_value(raw, ("itemId", "item_id", "videoId", "video_id"))
    name = first_value(raw, ("title", "materialName", "material_name", "videoName", "video_name", "fileName", "file_name", "filename", "name", "desc"))
    status = first_value(raw, ("reviewStatus", "review_status", "auditStatus", "audit_status", "status", "statusText", "status_text"))
    status_label = first_value(raw, ("reviewStatusText", "review_status_text", "auditStatusText", "audit_status_text", "statusText", "status_text"))
    source_value = first_value(raw, ("materialSource", "material_source", "source", "origin", "sourceType", "source_type", "uploadSource", "upload_source"))
    created_time = first_value(raw, ("createTime", "create_time", "createdTime", "created_time", "firstCreateTime", "first_create_time", "uploadTime", "upload_time"))
    cost = first_value(raw, ("cost", "statCost", "stat_cost", "consume", "costAmount", "cost_amount"))
    material_id_text = clean_text(material_id)
    name_text = clean_text(name or material_id_text)
    return {
        "material_id": material_id_text,
        "qianchuan_material_id": material_id_text,
        "item_id": clean_text(item_id),
        "video_id": clean_text(item_id or material_id_text),
        "video_search_key": material_id_text or name_text,
        "material_name": name_text,
        "file_name": name_text,
        "name": name_text,
        "cover_url": url_value(first_value(raw, ("imageUrl", "image_url", "coverUrl", "cover_url", "poster", "thumbnail", "thumb"))),
        "video_url": url_value(first_value(raw, ("videoUrl", "video_url", "playUrl", "play_url", "url"))),
        "duration": clean_text(first_value(raw, ("duration", "videoDuration", "video_duration", "play_duration"))),
        "size": clean_text(first_value(raw, ("size", "fileSize", "file_size"))),
        "width": clean_text(first_value(raw, ("width", "videoWidth", "video_width"))),
        "height": clean_text(first_value(raw, ("height", "videoHeight", "video_height"))),
        "review_status": clean_text(status),
        "review_status_text": clean_text(status_label) or review_status_text(status),
        "status": clean_text(status),
        "audit_status_code": clean_text(first_value(raw, ("auditStatus", "audit_status"))),
        "delivery_status_code": clean_text(first_value(raw, ("materialDeliveryStatus", "material_delivery_status"))),
        "tags": normalize_tags(first_value(raw, ("tags", "tagList", "tag_list", "labels", "label", "materialTags", "material_tags"))),
        "material_source": material_source_text(source_value),
        "created_time": clean_text(created_time),
        "cost": clean_text(cost) or metric_value(stats, "metrics.statCost", "normalStatsData.statCost"),
        "roi": metric_value(stats, "roi2StatsData.totalPrepayAndPayOrderRoi2", "normalStatsData.prepayAndPayOrderRoi"),
        "ctr": metric_value(stats, "roi2StatsData.totalCvrRateForRoi2", "normalStatsData.ctr"),
        "convert_rate": metric_value(stats, "roi2StatsData.totalConvertRateForRoi2", "normalStatsData.ecpConvertRate"),
        "source": source or "qianchuan_video_library",
    }


def looks_like_video_record(item: dict) -> bool:
    return bool(
        first_value(item, ("materialId", "material_id", "videoId", "video_id", "itemId", "item_id", "id"))
        and first_value(item, ("title", "materialName", "material_name", "videoName", "video_name", "name", "fileName", "file_name"))
    )


def extract_video_items(payload: Any, source: str = "") -> list[dict]:
    items: list[dict] = []
    seen_nodes: set[int] = set()

    def walk(value: Any, depth: int = 0) -> None:
        if depth > 10:
            return
        node_id = id(value)
        if node_id in seen_nodes:
            return
        seen_nodes.add(node_id)
        if isinstance(value, dict):
            videos = value.get("personalVideos")
            if isinstance(videos, list):
                for row in videos:
                    if isinstance(row, dict):
                        items.append(normalize_item(row, source=source or "api_video_list"))
                return
            if looks_like_video_record(value):
                items.append(normalize_item(value, source=source or "network_api"))
            for child in value.values():
                walk(child, depth + 1)
        elif isinstance(value, list):
            for child in value[:1000]:
                walk(child, depth + 1)

    walk(payload)
    return dedupe_items(items)


def extract_total_count(payload: Any) -> int | None:
    best: int | None = None
    total_keys = {
        "total",
        "totalCount",
        "total_count",
        "count",
        "recordCount",
        "record_count",
        "totalNum",
        "total_num",
    }

    def set_best(value: Any) -> None:
        nonlocal best
        try:
            number = int(float(str(value).replace(",", "")))
        except Exception:
            return
        if number >= 0 and (best is None or number > best):
            best = number

    def walk(value: Any, depth: int = 0) -> None:
        if depth > 8:
            return
        if isinstance(value, dict):
            for key, child in value.items():
                if key in total_keys and not isinstance(child, (dict, list)):
                    set_best(child)
                else:
                    walk(child, depth + 1)
        elif isinstance(value, list):
            for child in value[:200]:
                walk(child, depth + 1)

    walk(payload)
    return best


def merge_item(base: dict, incoming: dict) -> dict:
    merged = {**base}
    for key, value in incoming.items():
        if key == "tags":
            current = merged.get("tags") if isinstance(merged.get("tags"), list) else []
            extra = value if isinstance(value, list) else normalize_tags(value)
            merged["tags"] = list(dict.fromkeys([*current, *extra]))
        elif value not in (None, "", [], "-") and merged.get(key) in (None, "", [], "-"):
            merged[key] = value
    return merged


def dedupe_items(items: list[dict]) -> list[dict]:
    by_key: dict[str, dict] = {}
    order: list[str] = []
    for item in items:
        key = clean_text(item.get("material_id") or item.get("qianchuan_material_id") or item.get("video_id") or item.get("material_name"))
        if not key:
            continue
        if key not in by_key:
            by_key[key] = item
            order.append(key)
        else:
            by_key[key] = merge_item(by_key[key], item)
    return [by_key[key] for key in order]


def should_capture_video_url(url: str) -> bool:
    lower = (url or "").lower()
    if "/ad/api/creation/material/video-list" in lower:
        return True
    if not any(host in lower for host in ("qianchuan", "jinritemai", "bytedance", "douyin", "oceanengine", "ecombd", "ad")):
        return False
    return any(word in lower for word in ("material", "creative", "video", "asset", "library", "aweme", "media"))


class QianchuanVideoLibraryService:
    def __init__(self, account_service, browser_service):
        self.account_service = account_service
        self.browser_service = browser_service
        self.parser = MaterialNameParser()

    def list_items(self, account_uuid: str = "", limit: int = 500) -> list[dict]:
        rows = read_json(STORE_FILE, [])
        if not isinstance(rows, list):
            return []
        if account_uuid:
            rows = [x for x in rows if x.get("account_uuid") == account_uuid]
        out = []
        for item in rows[: max(1, min(int(limit or 500), 5000))]:
            if isinstance(item, dict) and not isinstance(item.get("parsed"), dict):
                item = {**item, "parsed": self.parser.parse(item.get("material_name") or item.get("file_name") or item.get("name") or "")}
            out.append(item)
        return out

    def fetch(self, account_uuid: str, payload: dict | None = None) -> dict:
        return asyncio.run(self.fetch_async(account_uuid, payload or {}))

    def fetch_tags(self, account_uuid: str, payload: dict | None = None) -> dict:
        return asyncio.run(self.fetch_tags_async(account_uuid, payload or {}))

    def _video_library_url(self, account: dict, material_cfg: dict, payload: dict) -> str:
        qianchuan = account.get("qianchuan") or {}
        aavid = clean_text(payload.get("aavid") or qianchuan.get("aavid") or qianchuan.get("advertiser_id") or "")
        template = clean_text(payload.get("url") or material_cfg.get("video_library_url") or QIANCHUAN_VIDEO_LIBRARY_URL)
        if "{aavid}" in template:
            return template.replace("{aavid}", aavid)
        if aavid and "aavid=" not in template:
            joiner = "&" if "?" in template else "?"
            return f"{template}{joiner}aavid={aavid}"
        return template or (QIANCHUAN_VIDEO_LIBRARY_URL.replace("{aavid}", aavid) if aavid else QIANCHUAN_HOME)

    async def fetch_tags_async(self, account_uuid: str, payload: dict | None = None) -> dict:
        payload = payload or {}
        if self.browser_service.is_session_running(account_uuid):
            return fail("登录浏览器正在打开，请先完成登录并关闭窗口，再拉取素材标签。", "LOGIN_BROWSER_RUNNING")
        account = self.account_service.get_account(account_uuid)
        if not account:
            return fail("账号不存在", "ACCOUNT_NOT_FOUND")
        try:
            from playwright.async_api import async_playwright
        except Exception:
            return fail("Playwright 不可用，请先安装依赖", "PLAYWRIGHT_NOT_AVAILABLE")

        material_cfg = (get_selectors().get("materials") or {})
        url = self._video_library_url(account, material_cfg, payload)
        capture_seconds = max(2, min(int(payload.get("capture_seconds") or payload.get("wait_seconds") or 5), 20))
        profile_dir = Path(account["profile_dir"])
        profile_dir.mkdir(parents=True, exist_ok=True)
        screenshot_path = LOG_DIR / "screenshots" / f"{account_uuid}_video_tags_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
        state = read_json("app_state.json", {})
        headless = bool(state.get("headless", False))
        captured_tags: list[str] = []
        captured_items: list[dict] = []
        captured_urls: list[str] = []
        final_page_url = url

        async with async_playwright() as p:
            context = await p.chromium.launch_persistent_context(
                str(profile_dir),
                headless=headless,
                viewport={"width": 1600, "height": 900},
                args=["--disable-blink-features=AutomationControlled"],
            )
            page = context.pages[0] if context.pages else await context.new_page()
            await self.browser_service._apply_stealth(page)

            async def on_response(response):
                response_url = response.url
                lower = response_url.lower()
                if not any(host in lower for host in ("qianchuan", "jinritemai", "bytedance", "oceanengine", "ecombd", "ad")):
                    return
                if not any(word in lower for word in ("material", "creative", "video", "asset", "library", "tag", "label")):
                    return
                try:
                    content_type = response.headers.get("content-type", "")
                    if "json" not in content_type and not any(k in lower for k in ("api", "ajax", "rpc")):
                        return
                    data = await response.json()
                    tags = extract_material_tags(data)
                    if tags:
                        captured_urls.append(response_url)
                        captured_tags.extend(tags)
                    items = extract_video_items(data, source="api_video_tag_probe")
                    if items:
                        captured_items.extend(items)
                except Exception:
                    return

            try:
                page.on("response", on_response)
                await page.goto(url, wait_until="domcontentloaded")
                await page.wait_for_timeout(capture_seconds * 1000)
                captured_tags.extend(await self._extract_dom_tags(page, material_cfg))
                final_page_url = page.url
                await page.screenshot(path=str(screenshot_path), full_page=True)
                await context.close()
            except Exception as exc:
                try:
                    await page.screenshot(path=str(screenshot_path), full_page=True)
                except Exception:
                    pass
                try:
                    await context.close()
                except Exception:
                    pass
                log_error(f"千川素材标签抓取失败: {account_uuid} {exc}")
                return fail("千川素材标签抓取失败，已记录页面截图", "QIANCHUAN_MATERIAL_TAG_FETCH_FAILED", {"detail": str(exc), "screenshot": str(screenshot_path)})

        item_tags: list[str] = []
        for item in dedupe_items(captured_items):
            item_tags.extend([tag for tag in item.get("tags", []) if is_material_tag_text(tag)])
        tags = [tag for tag in dict.fromkeys([*captured_tags, *item_tags]) if is_material_tag_text(tag)]
        log_info(f"千川素材标签抓取完成: {account_uuid} 返回 {len(tags)} 个标签")
        return ok(
            {
                "account_uuid": account_uuid,
                "tags": tags,
                "count": len(tags),
                "captured_urls": captured_urls[:20],
                "page_url": final_page_url,
                "screenshot": str(screenshot_path),
            },
            f"已从千川素材库读取标签 {len(tags)} 个",
        )

    async def fetch_async(self, account_uuid: str, payload: dict | None = None) -> dict:
        payload = payload or {}
        if self.browser_service.is_session_running(account_uuid):
            return fail("登录浏览器正在打开，请先完成登录并关闭窗口，再拉取视频库。", "LOGIN_BROWSER_RUNNING")
        account = self.account_service.get_account(account_uuid)
        if not account:
            return fail("账号不存在", "ACCOUNT_NOT_FOUND")
        try:
            from playwright.async_api import async_playwright
        except Exception:
            return fail("Playwright 不可用，请先安装依赖", "PLAYWRIGHT_NOT_AVAILABLE")

        material_cfg = (get_selectors().get("materials") or {})
        url = self._video_library_url(account, material_cfg, payload)
        keyword = clean_text(payload.get("keyword") or "")
        force_latest = bool(payload.get("force_latest"))
        capture_seconds = max(3, min(int(payload.get("capture_seconds") or payload.get("wait_seconds") or 8), 30))
        profile_dir = Path(account["profile_dir"])
        profile_dir.mkdir(parents=True, exist_ok=True)
        screenshot_path = LOG_DIR / "screenshots" / f"{account_uuid}_video_library_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
        state = read_json("app_state.json", {})
        headless = bool(state.get("headless", False))
        captured_items: list[dict] = []
        captured_urls: list[str] = []
        video_list_urls: list[str] = []
        final_page_url = url
        max_pages = max(1, min(int(payload.get("max_pages") or 1), 10))
        page_size = max(10, min(int(payload.get("page_size") or 30), 50))
        total_count: int | None = None

        async with async_playwright() as p:
            context = await p.chromium.launch_persistent_context(
                str(profile_dir),
                headless=headless,
                viewport={"width": 1600, "height": 900},
                args=["--disable-blink-features=AutomationControlled"],
            )
            page = context.pages[0] if context.pages else await context.new_page()
            await self.browser_service._apply_stealth(page)

            async def on_response(response):
                nonlocal total_count
                response_url = response.url
                if not should_capture_video_url(response_url):
                    return
                try:
                    content_type = response.headers.get("content-type", "")
                    if "json" not in content_type and not any(k in response_url.lower() for k in ("api", "ajax", "rpc")):
                        return
                    data = await response.json()
                    payload_total = extract_total_count(data)
                    if payload_total is not None:
                        total_count = payload_total if total_count is None else max(total_count, payload_total)
                    items = extract_video_items(data, source="api_video_list" if "/video-list" in response_url else "network_api")
                    if items:
                        captured_urls.append(response_url)
                        captured_items.extend(items)
                    if "/ad/api/creation/material/video-list" in response_url.lower():
                        video_list_urls.append(response_url)
                except Exception:
                    return

            try:
                page.on("response", on_response)
                await page.goto(url, wait_until="domcontentloaded")
                await page.wait_for_timeout(1200)
                if force_latest:
                    await self._prepare_latest_video_library(page)
                await self._search_video_library(page, material_cfg, keyword)
                await page.wait_for_timeout(capture_seconds * 1000)
                if video_list_urls:
                    for extra_payload in await self._fetch_video_list_pages(page, video_list_urls[-1], max_pages, page_size):
                        payload_total = extract_total_count(extra_payload)
                        if payload_total is not None:
                            total_count = payload_total if total_count is None else max(total_count, payload_total)
                        captured_items.extend(extract_video_items(extra_payload, source="api_video_list_page"))
                dom_items = await self._extract_dom_items(page, material_cfg)
                dom_total = await self._extract_dom_total_count(page)
                if dom_total is not None:
                    total_count = dom_total if total_count is None else max(total_count, dom_total)
                items = self._finalize_items(account_uuid, captured_items + dom_items, keyword)
                final_page_url = page.url
                await page.screenshot(path=str(screenshot_path), full_page=True)
                await context.close()
            except Exception as exc:
                try:
                    await page.screenshot(path=str(screenshot_path), full_page=True)
                except Exception:
                    pass
                try:
                    await context.close()
                except Exception:
                    pass
                log_error(f"千川视频库抓取失败: {account_uuid} {exc}")
                return fail("千川视频库抓取失败，已记录页面截图", "QIANCHUAN_VIDEO_LIBRARY_FETCH_FAILED", {"detail": str(exc), "screenshot": str(screenshot_path)})

        total_count = total_count if total_count is not None else len(items)
        self._save_items(account_uuid, items)
        log_info(f"千川视频库抓取完成: {account_uuid} 返回 {len(items)} 条 / 总数 {total_count}")
        return ok(
            {
                "account_uuid": account_uuid,
                "items": items,
                "count": len(items),
                "total_count": total_count,
                "captured_urls": captured_urls[:20],
                "fetch_pages": max_pages,
                "page_size": page_size,
                "page_url": final_page_url,
                "screenshot": str(screenshot_path),
            },
            f"已从千川视频库读取素材 {len(items)} 条，总数 {total_count} 条",
        )

    def _save_items(self, account_uuid: str, items: list[dict]) -> None:
        existing = read_json(STORE_FILE, [])
        if not isinstance(existing, list):
            existing = []
        others = [x for x in existing if x.get("account_uuid") != account_uuid]
        write_json(STORE_FILE, others + dedupe_items(items))

    async def _search_video_library(self, page, material_cfg: dict, keyword: str) -> None:
        if not keyword:
            return
        selectors = [
            material_cfg.get("video_search_input", ""),
            'input[placeholder*="搜索"]',
            'input[placeholder*="视频"]',
            'input[placeholder*="素材"]',
            'input[placeholder*="名称"]',
            'input[placeholder*="ID"]',
        ]
        for selector in [x for x in selectors if clean_text(x)]:
            try:
                locator = page.locator(selector).first
                if await locator.count():
                    await locator.fill(keyword, timeout=5000)
                    if material_cfg.get("video_search_button"):
                        await page.locator(material_cfg["video_search_button"]).first.click(timeout=5000)
                    else:
                        await locator.press("Enter")
                    await page.wait_for_timeout(1800)
                    return
            except Exception:
                continue

    async def _prepare_latest_video_library(self, page) -> None:
        script = r"""
        async () => {
          const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
          const visible = (el) => {
            const rect = el.getBoundingClientRect();
            const style = getComputedStyle(el);
            return rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden';
          };
          const textOf = (el) => (el && (el.innerText || el.textContent) || '').replace(/\s+/g, ' ').trim();
          const buttons = Array.from(document.querySelectorAll('button,[role="button"],th,span,div')).filter(visible);
          const refresh = buttons.find((el) => /刷新|重置/.test(textOf(el)) && textOf(el).length <= 8);
          if (refresh) {
            refresh.click();
            await sleep(800);
          }
          return { refreshed: Boolean(refresh) };
        }
        """
        try:
            await page.evaluate(script)
            await page.wait_for_timeout(800)
        except Exception:
            return

    async def _fetch_video_list_pages(self, page, first_url: str, max_pages: int, page_size: int) -> list[dict]:
        script = r"""
        async ({ firstUrl, maxPages, pageSize }) => {
          const payloads = [];
          const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
          for (let pageNo = 1; pageNo <= maxPages; pageNo += 1) {
            const url = new URL(firstUrl);
            url.searchParams.set('page', String(pageNo));
            url.searchParams.set('pageSize', String(pageSize));
            url.searchParams.set('page_size', String(pageSize));
            const resp = await fetch(url.toString(), {
              credentials: 'include',
              headers: { accept: 'application/json, text/plain, */*' },
            });
            if (!resp.ok) break;
            const data = await resp.json();
            payloads.push(data);
            const text = JSON.stringify(data);
            const records = (text.match(/materialId/g) || []).length + (text.match(/material_id/g) || []).length;
            const hasMore = /"hasMore"\s*:\s*true/.test(text) || /"has_more"\s*:\s*true/.test(text);
            if (!hasMore && records < pageSize) break;
            await sleep(250);
          }
          return payloads;
        }
        """
        try:
            result = await page.evaluate(script, {"firstUrl": first_url, "maxPages": max_pages, "pageSize": page_size})
        except Exception:
            return []
        return [x for x in result if isinstance(x, dict)] if isinstance(result, list) else []

    async def _extract_dom_total_count(self, page) -> int | None:
        script = r"""
        () => {
          const text = (document.body.innerText || '').replace(/\s+/g, ' ');
          const patterns = [
            /共\s*([0-9,]+)\s*个视频/,
            /共\s*([0-9,]+)\s*条/,
            /总计\s*([0-9,]+)/,
            /总数\s*([0-9,]+)/,
            /([0-9,]+)\s*个视频/
          ];
          for (const pattern of patterns) {
            const m = text.match(pattern);
            if (m && m[1]) return Number(String(m[1]).replace(/,/g, ''));
          }
          return null;
        }
        """
        try:
            value = await page.evaluate(script)
        except Exception:
            return None
        try:
            number = int(value)
        except Exception:
            return None
        return number if number >= 0 else None

    async def _extract_dom_tags(self, page, material_cfg: dict) -> list[str]:
        selectors = [
            clean_text(material_cfg.get("video_tag_select") or ""),
            clean_text(material_cfg.get("material_tag_select") or ""),
            clean_text(material_cfg.get("tag_select") or ""),
        ]
        opened = False
        for selector in [x for x in selectors if x]:
            try:
                locator = page.locator(selector).first
                if await locator.count():
                    await locator.click(timeout=3000)
                    opened = True
                    break
            except Exception:
                continue
        if not opened:
            click_script = r"""
            () => {
              const textOf = (node) => (node && (node.innerText || node.textContent) || '').replace(/\s+/g, ' ').trim();
              const nodes = Array.from(document.querySelectorAll('label,div,span,button,[role="combobox"],[class*="select"],[class*="Select"]'));
              const candidate = nodes.find((node) => /标签/.test(textOf(node)) && /请选择|全部|标签/.test(textOf(node)));
              const target = candidate && (candidate.closest('[role="combobox"],[class*="select"],[class*="Select"]') || candidate);
              if (target && target.click) {
                target.click();
                return textOf(target);
              }
              return '';
            }
            """
            try:
                opened = bool(await page.evaluate(click_script))
            except Exception:
                opened = False
        if opened:
            await page.wait_for_timeout(700)
        script = r"""
        () => {
          const textOf = (node) => (node && (node.innerText || node.textContent) || '').replace(/\s+/g, ' ').trim();
          const nodes = Array.from(document.querySelectorAll('[role="option"],[class*="option"],[class*="Option"],[class*="dropdown"],[class*="Dropdown"],[class*="popover"],[class*="Popover"] label,[class*="popover"] [class*="item"],[class*="Popover"] [class*="item"]'));
          const blocked = /^(全部|请选择|请搜索|搜索|标签|类型|来源|本页全选|正常|可优化|需关注|审核中|审核通过|审核不通过)$/;
          const tags = [];
          for (const node of nodes) {
            const text = textOf(node).replace(/^勾选\s*/, '').trim();
            if (!text || blocked.test(text) || text.length > 30) continue;
            if (/\d{4}-\d{2}-\d{2}|ROI|消耗|本地上传|AI\s*修复/.test(text)) continue;
            tags.push(text);
          }
          return Array.from(new Set(tags));
        }
        """
        try:
            values = await page.evaluate(script)
        except Exception:
            return []
        if not isinstance(values, list):
            return []
        return [clean_text(x) for x in values if is_material_tag_text(x)]

    async def _extract_dom_items(self, page, material_cfg: dict) -> list[dict]:
        if "/tools/creative-management/video-library" not in (page.url or ""):
            return []
        row_selector = clean_text(material_cfg.get("video_result_row") or material_cfg.get("material_row") or "")
        script = r"""
        (selector) => {
          const textOf = (node) => (node && (node.innerText || node.textContent) || '').replace(/\s+/g, ' ').trim();
          const attr = (node, names) => {
            for (const name of names) {
              const value = node.getAttribute && node.getAttribute(name);
              if (value) return value;
            }
            return '';
          };
          let nodes = [];
          if (selector) {
            try { nodes = Array.from(document.querySelectorAll(selector)); } catch (e) { nodes = []; }
          }
          if (!nodes.length) {
            nodes = Array.from(document.querySelectorAll('tbody tr, tr, [class*="ovui-tr"], [class*="table-row"], [class*="TableRow"], [class*="semi-table-row"]'));
          }
          const result = [];
          for (const node of nodes.slice(0, 500)) {
            const text = textOf(node);
            if (!text || !/ID[:：]\s*\d{6,}/.test(text)) continue;
            const cells = Array.from(node.querySelectorAll('td,[role="gridcell"],[class*="table-cell"],[class*="TableCell"],[class*="semi-table-cell"]')).map(textOf).filter(Boolean);
            const videoCell = cells.find((x) => /ID[:：]\s*\d{6,}/.test(x)) || text;
            const id = attr(node, ['data-id', 'data-row-key', 'data-material-id', 'data-video-id', 'data-creative-id']) || ((videoCell.match(/ID[:：]\s*(\d{6,})/) || [])[1] || '');
            if (!id) continue;
            const name = videoCell.replace(/ID[:：]\s*\d{6,}/, '').replace(/正常|需关注|可优化|审核中|审核不通过|审核通过/g, '').replace(/\s+/g, ' ').trim();
            const statusCell = cells.find((x) => /正常|需关注|可优化|审核中|审核不通过|审核通过/.test(x)) || '';
            const tagCell = cells.find((x) => x && x !== statusCell && !/AI\s*修复素材|本地上传|消耗|ROI|\d{4}-\d{2}-\d{2}|^\d+(?:\.\d+)?(?:\s*\/\s*\d+x\d+)?$/.test(x) && !/数据|删除|编辑/.test(x) && !x.includes(id)) || '';
            const sourceCell = cells.find((x) => /AI\s*修复素材|本地上传/.test(x)) || '';
            const timeCell = cells.find((x) => /\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}/.test(x)) || '';
            const metricCell = cells.find((x) => /消耗|ROI/.test(x)) || '';
            const cost = ((metricCell.match(/消耗\s*([\d,.]+)/) || [])[1] || '');
            const roi = ((metricCell.match(/ROI\s*([\d,.]+)/i) || [])[1] || '');
            const sizeCell = cells.find((x) => /\d+(?:\.\d+)?\s*\/\s*\d+x\d+/.test(x)) || '';
            const duration = ((sizeCell.match(/^(\d+(?:\.\d+)?)/) || [])[1] || '');
            const resolution = ((sizeCell.match(/(\d+)x(\d+)/) || []));
            result.push({
              material_id: id,
              qianchuan_material_id: id,
              video_search_key: id || name,
              material_name: name,
              file_name: name,
              name,
              review_status: statusCell,
              review_status_text: statusCell,
              status: statusCell,
              tags: tagCell.split(/[,，、\s]+/).map((x) => x.trim()).filter((x) => x && x !== '-'),
              material_source: sourceCell,
              created_time: timeCell,
              cost,
              roi,
              duration,
              width: resolution[1] || '',
              height: resolution[2] || '',
              source: 'page_dom',
              raw_text: text.slice(0, 800),
            });
          }
          return result;
        }
        """
        try:
            rows = await page.evaluate(script, row_selector)
        except Exception:
            return []
        return dedupe_items([normalize_item(x, source=x.get("source") or "page_dom") for x in rows if isinstance(x, dict)])

    def _finalize_items(self, account_uuid: str, items: list[dict], keyword: str = "") -> list[dict]:
        fetched_at = now_str()
        account = self.account_service.get_account(account_uuid) or {}
        qianchuan = account.get("qianchuan") or {}
        finalized = []
        for item in dedupe_items(items):
            if keyword and not keyword_matches_item(item, keyword):
                continue
            item = {**item}
            item["parsed"] = self.parser.parse(item.get("material_name") or item.get("file_name") or item.get("name") or "")
            item["account_uuid"] = account_uuid
            item["qianchuan_account_id"] = qianchuan.get("aavid") or qianchuan.get("advertiser_id") or ""
            item["fetched_at"] = fetched_at
            item["source"] = item.get("source") or "qianchuan_video_library"
            if not item.get("video_search_key"):
                item["video_search_key"] = item.get("qianchuan_material_id") or item.get("material_name") or ""
            finalized.append(item)
        return finalized
