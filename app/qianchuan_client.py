from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

from .config_store import LOG_DIR, fail, ok
from .diagnostics import selector_failure
from .qianchuan_network_probe import get_api_rules, redact_json, should_capture_url
from .qianchuan_selectors import get_selectors


QIANCHUAN_HOME = "https://qianchuan.jinritemai.com/"


class QianchuanClient:
    def __init__(self, browser_service):
        self.browser_service = browser_service

    async def check_login(self, account_uuid: str) -> dict:
        return await self.browser_service.check_login(account_uuid)

    def selectors(self) -> dict:
        return get_selectors()

    def _section(self, name: str) -> dict:
        value = self.selectors().get(name) or {}
        return value if isinstance(value, dict) else {}

    def _selector(self, section: str, key: str) -> str:
        value = self._section(section).get(key)
        if isinstance(value, list):
            return next((str(x).strip() for x in value if str(x).strip()), "")
        return str(value or "").strip()

    def _account_aavid(self, account_uuid: str) -> str:
        account = self.browser_service.account_service.get_account(account_uuid) or {}
        qianchuan = account.get("qianchuan") or {}
        return str(qianchuan.get("aavid") or qianchuan.get("advertiser_id") or "").strip()

    def _uni_prom_url(self, account_uuid: str, plan_id: str) -> str:
        aavid = self._account_aavid(account_uuid)
        today = datetime.now().strftime("%Y-%m-%d")
        adr = quote(json.dumps({"dateRange": [today, today], "adDetailTab": "creative", "dataOverviewTab": ""}, separators=(",", ":")))
        uni = quote(json.dumps({"uniTab": "ad"}, separators=(",", ":")))
        base = "https://qianchuan.jinritemai.com/uni-prom"
        return f"{base}?aavid={aavid}&adId={plan_id}&ct=1&openMaterialDrawer=&uniVideoTab=1&uni={uni}#shop=&adr={adr}&umg=1&uniVideoTab=1"

    def _uni_prom_list_url(self, account_uuid: str) -> str:
        aavid = self._account_aavid(account_uuid)
        today = datetime.now().strftime("%Y-%m-%d")
        adr = quote(json.dumps({"dateRange": [today, today], "adDetailTab": "creative", "dataOverviewTab": ""}, separators=(",", ":")))
        uni = quote(json.dumps({"uniTab": "ad", "ad": json.dumps({"p": "1", "ps": "100", "sf": "", "st": "desc"}, separators=(",", ":"))}, separators=(",", ":")))
        return f"https://qianchuan.jinritemai.com/uni-prom?aavid={aavid}&ct=1&uni={uni}#shop=&adr={adr}&umg=1"

    def _start_network_trace(self, page, account_uuid: str, trace_name: str, meta: dict | None = None) -> list:
        events: list[dict] = []
        rules = get_api_rules()
        max_events = 160

        def safe_url(url: str) -> str:
            try:
                parts = urlsplit(url)
                sensitive = {"mstoken", "msToken", "a_bogus", "verifyFp", "fp", "token", "auth", "signature", "sign"}
                query = []
                for key, value in parse_qsl(parts.query, keep_blank_values=True):
                    query.append((key, "***" if key in sensitive or key.lower() in sensitive else value))
                return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query, doseq=True), parts.fragment))
            except Exception:
                return url

        async def capture(response):
            try:
                if len(events) >= max_events:
                    return
                request = response.request
                url = response.url
                if request.resource_type not in {"xhr", "fetch"}:
                    return
                if not should_capture_url(url, rules):
                    return
                post_data = request.post_data or ""
                req_json = None
                if post_data:
                    try:
                        req_json = json.loads(post_data)
                    except Exception:
                        req_json = post_data[:4000]
                resp_json = None
                resp_text = ""
                content_type = (response.headers or {}).get("content-type", "")
                if "json" in content_type or any(k in url.lower() for k in ("material", "creative", "ad", "product", "video")):
                    try:
                        resp_json = await response.json()
                    except Exception:
                        try:
                            resp_text = (await response.text())[:6000]
                        except Exception:
                            resp_text = ""
                events.append(
                    {
                        "captured_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                        "trace_name": trace_name,
                        "account_uuid": account_uuid,
                        "meta": meta or {},
                        "url": safe_url(url),
                        "method": request.method,
                        "resource_type": request.resource_type,
                        "status": response.status,
                        "request_post_data": redact_json(req_json) if req_json is not None else "",
                        "response": redact_json(resp_json) if resp_json is not None else resp_text,
                    }
                )
            except Exception:
                return

        def on_response(response):
            try:
                asyncio.create_task(capture(response))
            except Exception:
                pass

        page.on("response", on_response)
        return events

    def _save_network_trace(self, account_uuid: str, trace_name: str, events: list, meta: dict | None = None) -> str:
        if not events:
            return ""
        trace_dir = LOG_DIR / "qianchuan_upload_traces"
        trace_dir.mkdir(parents=True, exist_ok=True)
        path = trace_dir / f"{account_uuid}_{trace_name}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        path.write_text(
            json.dumps(
                {
                    "account_uuid": account_uuid,
                    "trace_name": trace_name,
                    "captured_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "meta": meta or {},
                    "event_count": len(events),
                    "events": events,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        return str(path)

    async def fetch_account_summary(self, account_uuid: str, date_range: str) -> dict:
        selector = self._selector("account", "account_menu_selectors")
        if not selector:
            return selector_failure("account.account_menu_selectors", "未配置账户概览选择器，无法抓取账户汇总数据")

        async def action(page):
            rows = await page.locator(selector).evaluate_all("(nodes) => nodes.map(n => n.innerText)")
            return ok({"date_range": date_range, "raw_rows": rows})

        return await self.browser_service.with_page(account_uuid, self._section("login").get("login_url") or QIANCHUAN_HOME, action)

    async def fetch_plan_list(self, account_uuid: str) -> dict:
        plan_cfg = self._section("plans")
        row_selector = self._selector("plans", "plan_row")
        if not row_selector:
            return await self._fetch_plan_list_auto(account_uuid)

        async def action(page):
            rows = []
            loc = page.locator(row_selector)
            for idx in range(await loc.count()):
                row = loc.nth(idx)
                rows.append(
                    {
                        "plan_id": await self._text_or_attr(row, plan_cfg.get("plan_id", ""), "data-id"),
                        "plan_name": await self._text_or_attr(row, plan_cfg.get("plan_name", "")),
                        "status": await self._text_or_attr(row, plan_cfg.get("plan_status", "")),
                        "cost": await self._text_or_attr(row, plan_cfg.get("plan_cost", "")),
                        "roi": await self._text_or_attr(row, plan_cfg.get("plan_roi", "")),
                        "product_count": 0,
                        "source": "page_dom",
                        "raw_text": (await row.inner_text()).strip(),
                    }
                )
            return ok(rows)

        return await self.browser_service.with_page(account_uuid, plan_cfg.get("plan_list_url") or QIANCHUAN_HOME, action)

    async def _fetch_plan_list_auto(self, account_uuid: str) -> dict:
        url = self._section("plans").get("plan_list_url") or self._uni_prom_list_url(account_uuid)

        async def action(page):
            await page.wait_for_timeout(5500)
            rows = await page.evaluate(
                r"""
                () => {
                  const textOf = (node) => (node && (node.innerText || node.textContent) || '').replace(/\s+/g, ' ').trim();
                  const visible = (el) => {
                    const r = el.getBoundingClientRect();
                    const s = getComputedStyle(el);
                    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
                  };
                  const nodes = Array.from(document.querySelectorAll(
                    'tbody tr, tr, [class*="ovui-tr"], [class*="table-row"], [class*="TableRow"], [class*="semi-table-row"], [class*="ad-list"], [class*="plan"]'
                  )).filter(visible);
                  const out = [];
                  const seen = new Set();
                  for (const node of nodes) {
                    const text = textOf(node);
                    if (!text || !/(ID|计划|投放|预算|ROI|商品|素材)/.test(text)) continue;
                    const idMatches = Array.from(text.matchAll(/(?:计划)?ID[:：]?\s*(\d{10,})/g)).map((m) => m[1]);
                    const id = idMatches.find((x) => x && !seen.has(x));
                    if (!id) continue;
                    seen.add(id);
                    const beforeId = text.split(id)[0].replace(/(?:计划)?ID[:：]?\s*$/, '').trim();
                    const parts = beforeId.split(/\s+/).filter(Boolean);
                    const planName = (parts.reverse().find((x) => x && !/^(商品|素材|数据|计划状态|投放设置)$/.test(x)) || beforeId || id).slice(-80);
                    const status = (text.match(/(投放中|审核中|学习中|暂停|已暂停|已关闭|关闭|未投放|已删除|投放受限|审核失败|启用|运行中)/) || [])[1] || '';
                    const budget = (text.match(/(?:预算|日预算|每日预算)\s*([0-9,.]+元?)/) || [])[1] || '';
                    const roi = (text.match(/ROI\s*(?:目标|值)?\s*([0-9,.]+)/i) || [])[1] || '';
                    const materialCount = (text.match(/素材\s*(\d+)/) || [])[1] || '';
                    const productCount = (text.match(/商品\s*(\d+)/) || [])[1] || '';
                    out.push({
                      plan_id: id,
                      plan_name: planName,
                      status,
                      delivery_mode: budget ? `预算 ${budget}` : '',
                      roi,
                      material_count: materialCount,
                      product_count: productCount || 0,
                      source: 'uni_prom_plan_dom',
                      raw_text: text.slice(0, 1000),
                    });
                  }
                  return out;
                }
                """
            )
            return ok(rows)

        return await self.browser_service.with_page(account_uuid, url, action)

    async def fetch_plan_detail(self, account_uuid: str, plan_id: str) -> dict:
        plans = await self.fetch_plan_list(account_uuid)
        if not plans.get("ok"):
            return plans
        for item in plans.get("data") or []:
            if str(item.get("plan_id")) == str(plan_id):
                return ok(item)
        return fail("未在计划列表中找到该计划", "PLAN_NOT_FOUND", {"plan_id": plan_id})

    async def fetch_plan_product_links(self, account_uuid: str, plan_id: str) -> dict:
        link_cfg = self._section("product_links")
        row_selector = self._selector("product_links", "product_link_row")
        if not row_selector:
            return await self._fetch_plan_product_links_auto(account_uuid, plan_id)
        plan_url = (link_cfg.get("product_link_panel") or "").replace("{plan_id}", str(plan_id)) or self._uni_prom_url(account_uuid, plan_id)

        async def action(page):
            rows = []
            loc = page.locator(row_selector)
            for idx in range(await loc.count()):
                row = loc.nth(idx)
                rows.append(
                    {
                        "product_id": await self._text_or_attr(row, link_cfg.get("product_id", ""), "data-id"),
                        "product_name": await self._text_or_attr(row, link_cfg.get("product_name", "")),
                        "product_url": await self._text_or_attr(row, link_cfg.get("product_url", ""), "href"),
                        "source": "page_dom",
                    }
                )
            return ok(rows)

        return await self.browser_service.with_page(account_uuid, plan_url, action)

    async def fetch_plan_product_links_batch(self, account_uuid: str, plans: list[dict]) -> dict:
        plan_items = []
        for item in plans or []:
            if isinstance(item, dict):
                plan_id = str(item.get("plan_id") or item.get("id") or "").strip()
                plan_name = str(item.get("plan_name") or item.get("name") or item.get("title") or plan_id).strip()
            else:
                plan_id = str(item or "").strip()
                plan_name = plan_id
            if plan_id:
                plan_items.append({"plan_id": plan_id, "plan_name": plan_name or plan_id})
        if not plan_items:
            return fail("缺少计划，无法拉取商品入口", "PLAN_REQUIRED")

        first_url = self._uni_prom_url(account_uuid, plan_items[0]["plan_id"])

        async def action(page):
            all_links = []
            results = []
            for idx, plan in enumerate(plan_items):
                plan_id = plan["plan_id"]
                plan_name = plan["plan_name"]
                try:
                    if idx > 0:
                        await page.goto(self._uni_prom_url(account_uuid, plan_id), wait_until="domcontentloaded", timeout=45000)
                    await page.wait_for_timeout(2200 if idx == 0 else 1600)
                    await self._open_plan_detail_by_id(page, plan_id, "\u5546\u54c1")
                    if await self._is_current_plan_deleted(page, plan_id):
                        results.append({"ok": True, "plan_id": plan_id, "plan_name": plan_name, "count": 0, "skipped": "PLAN_DELETED"})
                        continue
                    await self._ensure_plan_product_tab(page)
                    await self._wait_product_tab_ready(page)
                    products = await self._extract_plan_product_entries(page, plan_id)
                    if not products:
                        await self._ensure_plan_material_tab(page)
                        rows = await self._extract_plan_material_rows(page)
                        seen = set()
                        for row in rows:
                            product_id = row.get("product_id")
                            if str(product_id or "") == str(plan_id):
                                continue
                            if product_id and product_id not in seen:
                                seen.add(product_id)
                                products.append(
                                    {
                                        "product_id": product_id,
                                        "product_name": row.get("product_name", ""),
                                        "product_index": len(products),
                                        "tag": row.get("tag", ""),
                                        "source": "uni_prom_material_dom_fallback",
                                        "raw_text": row.get("raw_text", ""),
                                    }
                                )
                    normalized = []
                    for link_idx, product in enumerate(products):
                        product_id = str(product.get("product_id") or product.get("id") or "").strip()
                        if not product_id or product_id == str(plan_id):
                            continue
                        raw_text = str(product.get("raw_text") or "")
                        if (
                            product.get("is_deleted")
                            or product.get("deleted")
                            or product.get("disabled")
                            or "已删除" in raw_text
                            or "deleted" in raw_text.lower()
                            or "removed" in raw_text.lower()
                        ):
                            continue
                        row = {
                            **product,
                            "product_id": product_id,
                            "product_index": product.get("product_index", product.get("index", link_idx)),
                            "plan_id": plan_id,
                            "plan_name": plan_name,
                        }
                        normalized.append(row)
                    all_links.extend(normalized)
                    results.append({"ok": True, "plan_id": plan_id, "plan_name": plan_name, "count": len(normalized)})
                except Exception as exc:
                    results.append({"ok": False, "plan_id": plan_id, "plan_name": plan_name, "error": str(exc)})
            return ok({"links": all_links, "results": results})

        return await self.browser_service.with_page(account_uuid, first_url, action)

    async def fetch_material_rank(self, account_uuid: str, date_range: str) -> dict:
        selector = self._selector("materials", "material_row")
        if not selector:
            return selector_failure("materials.material_row", "未配置素材排行选择器，无法抓取素材排行")

        async def action(page):
            rows = await page.locator(selector).evaluate_all("(nodes) => nodes.map(n => n.innerText)")
            return ok({"date_range": date_range, "rows": rows})

        return await self.browser_service.with_page(account_uuid, self._section("plans").get("plan_list_url") or QIANCHUAN_HOME, action)

    async def fetch_plan_materials(self, account_uuid: str, plan_id: str) -> dict:
        material_cfg = self._section("materials")
        row_selector = self._selector("materials", "material_row")
        if not row_selector:
            return await self._fetch_plan_materials_auto(account_uuid, plan_id)
        url = (material_cfg.get("material_table") or "").replace("{plan_id}", str(plan_id)) or self._uni_prom_url(account_uuid, plan_id)

        async def action(page):
            rows = []
            loc = page.locator(row_selector)
            for idx in range(await loc.count()):
                row = loc.nth(idx)
                rows.append(
                    {
                        "material_id": await self._text_or_attr(row, material_cfg.get("material_id", ""), "data-id"),
                        "material_name": await self._text_or_attr(row, material_cfg.get("material_name", "")),
                        "review_status": await self._text_or_attr(row, material_cfg.get("review_status", "")),
                        "raw_text": (await row.inner_text()).strip(),
                    }
                )
            return ok(rows)

        return await self.browser_service.with_page(account_uuid, url, action)

    async def upload_material_to_plan(self, account_uuid: str, plan_id: str, material: dict, product_link: dict | None = None) -> dict:
        material_cfg = self._section("materials")
        search_key = material.get("qianchuan_material_id") or material.get("video_search_key") or material.get("material_id") or material.get("video_id") or ""
        if search_key:
            api_result = await self._add_platform_video_to_plan_api(account_uuid, plan_id, material, product_link)
            if api_result.get("ok"):
                return api_result
            auto_result = await self._add_platform_video_to_plan_auto(account_uuid, plan_id, material, product_link, material_cfg)
            if auto_result.get("ok") or not self._can_use_platform_video_library(material_cfg):
                return auto_result
        if self._can_use_platform_video_library(material_cfg):
            return await self._add_platform_video_to_plan(account_uuid, plan_id, material, product_link, material_cfg)
        if self._can_use_local_file_upload(material_cfg):
            return await self._upload_local_file_to_plan(account_uuid, plan_id, material, product_link, material_cfg)
        return selector_failure("materials.video_library_button", "未配置素材上传选择器，且素材缺少千川视频库 ID", {"plan_id": plan_id, "material": material})

    def _cover_web_uri(self, cover_url: str) -> str:
        cover_url = str(cover_url or "").strip()
        if not cover_url:
            return ""
        try:
            path = urlsplit(cover_url).path.lstrip("/")
        except Exception:
            path = cover_url
        return path.split("~", 1)[0].strip("/")

    def _video_uri_for_tea(self, video_url: str) -> str:
        video_url = str(video_url or "").strip()
        if not video_url:
            return ""
        try:
            parts = urlsplit(video_url)
            return f"{parts.netloc}{parts.path}" + (f"?{parts.query}" if parts.query else "")
        except Exception:
            return video_url.replace("https://", "").replace("http://", "")

    def _build_add_material_payload(self, plan_id: str, material: dict, product_link: dict | None) -> dict:
        product_link = product_link or {}
        product_id = str(product_link.get("product_id") or product_link.get("id") or material.get("product_id") or "").strip()
        material_id = str(material.get("qianchuan_material_id") or material.get("material_id") or material.get("video_search_key") or "").strip()
        video_id = str(material.get("video_id") or material.get("item_id") or "").strip()
        cover_url = str(material.get("cover_url") or "").strip()
        width = int(float(str(material.get("width") or 0) or 0)) or 0
        height = int(float(str(material.get("height") or 0) or 0)) or 0
        image_mode = int(float(str(material.get("image_mode") or material.get("imageMode") or 15) or 15))
        video_material = {
            "coverImage": {
                "webUrl": cover_url,
                "webUri": str(material.get("cover_uri") or material.get("webUri") or self._cover_web_uri(cover_url)),
                "width": width,
                "height": height,
            },
            "videoId": video_id,
            "imageMode": image_mode,
            "materialID": material_id,
            "productId": product_id,
            "teaParams": {
                "uri": self._video_uri_for_tea(str(material.get("video_url") or ""))
            },
        }
        return {
            "aggregateAID": str(plan_id),
            "createMultiProductsCreative": [
                {
                    "productId": product_id,
                    "createCreativeInfo": {
                        "proceduralCreative": {
                            "videoMaterial": [video_material],
                        },
                    },
                }
            ],
        }

    def _video_library_search_terms(self, material: dict) -> list[str]:
        terms = []
        for key in ("material_name", "file_name", "name", "title", "video_search_key"):
            value = str(material.get(key) or "").strip()
            if not value:
                continue
            terms.append(value)
            mp4_match = re.search(r"(.+?\.mp4)\b", value, re.I)
            if mp4_match:
                terms.append(mp4_match.group(1).strip())
            cleaned = re.sub(r"\s+(优质|低质|首发|正常|可优化|审核通过|审核中|审核不通过)\s*$", "", value).strip()
            if cleaned:
                terms.append(cleaned)
        return [x for x in dict.fromkeys(terms) if x and not x.isdigit()]

    async def _resolve_video_material_in_page(self, page, aavid: str, material: dict) -> dict:
        terms = self._video_library_search_terms(material)
        if not terms:
            return {}
        result = await page.evaluate(
            r"""
            async ({ terms, aavid }) => {
              const normalize = (value) => String(value || '')
                .toLowerCase()
                .normalize('NFKC')
                .replace(/\s+/g, '')
                .replace(/[【】\[\]（）()]/g, '');
              const firstUrl = (value) => {
                if (!value) return '';
                if (typeof value === 'string') return value;
                if (Array.isArray(value.urlList) && value.urlList[0]) return value.urlList[0];
                if (Array.isArray(value.url_list) && value.url_list[0]) return value.url_list[0];
                return value.url || value.webUrl || value.web_url || '';
              };
              const pickCover = (item) => firstUrl(item.coverUrl || item.cover_url || item.imageUrl || item.image_url || item.poster || item.thumb || item.thumbnail);
              const pickVideo = (item) => firstUrl(item.videoUrl || item.video_url || item.playUrl || item.play_url || item.url);
              const fetchList = async (query) => {
                const url = new URL('/ad/api/creation/material/video-list', location.origin);
                url.searchParams.set('page', '1');
                url.searchParams.set('pageSize', '30');
                url.searchParams.set('orderBy', '2');
                url.searchParams.set('field', 'create_time');
                url.searchParams.set('queryString', query);
                url.searchParams.set('analysisType', '');
                url.searchParams.set('auditStatuses', '');
                url.searchParams.set('source', '45');
                url.searchParams.set('tags', '');
                url.searchParams.set('imageModes', '');
                url.searchParams.set('marGoal', '1');
                url.searchParams.set('filteredAnalysisTypes', '3,6,101');
                url.searchParams.set('newPreAudit', 'false');
                url.searchParams.set('aavid', aavid);
                const resp = await fetch(url.toString(), { credentials: 'include', headers: { accept: 'application/json, text/plain, */*' } });
                let data = null;
                try { data = await resp.json(); } catch (e) { data = null; }
                const videos = (((data || {}).data || {}).personalVideos || ((data || {}).data || {}).videos || []);
                return { ok: resp.ok, data, videos, url: url.toString() };
              };
              for (const term of terms) {
                const payload = await fetchList(term);
                const expected = normalize(term);
                const videos = Array.isArray(payload.videos) ? payload.videos : [];
                const picked = videos.find((item) => {
                  const title = normalize(item.title || item.materialName || item.fileName || item.name);
                  return title && (title === expected || title.includes(expected) || expected.includes(title));
                }) || videos[0];
                if (!picked) continue;
                const itemId = picked.itemId || picked.item_id || picked.videoId || picked.video_id || picked.materialId || picked.material_id || picked.id || '';
                if (!itemId) continue;
                return {
                  ok: true,
                  query: term,
                  api_url: payload.url,
                  item_id: String(itemId),
                  video_id: String(itemId),
                  qianchuan_material_id: String(itemId),
                  material_id: String(itemId),
                  material_name: picked.title || picked.materialName || picked.fileName || picked.name || term,
                  file_name: picked.title || picked.materialName || picked.fileName || picked.name || term,
                  image_mode: picked.imageMode || picked.image_mode || 15,
                  width: picked.width || picked.videoWidth || picked.video_width || 0,
                  height: picked.height || picked.videoHeight || picked.video_height || 0,
                  cover_url: pickCover(picked),
                  video_url: pickVideo(picked),
                };
              }
              return { ok: false, terms };
            }
            """,
            {"terms": terms, "aavid": aavid},
        )
        return result if isinstance(result, dict) else {}

    async def _add_platform_video_to_plan_api(self, account_uuid: str, plan_id: str, material: dict, product_link: dict | None) -> dict:
        product_link = product_link or {}
        product_id = str(product_link.get("product_id") or product_link.get("id") or "").strip()
        material_id = str(material.get("qianchuan_material_id") or material.get("material_id") or material.get("video_search_key") or "").strip()
        video_id = str(material.get("video_id") or material.get("item_id") or "").strip()
        if not product_id:
            return fail("缺少商品 ID，无法接口添加素材", "PRODUCT_ID_REQUIRED", {"plan_id": plan_id, "product_link": product_link})
        if not material_id and not self._video_library_search_terms(material):
            return fail("缺少素材 materialID/videoId，无法接口添加素材", "VIDEO_API_FIELDS_REQUIRED", {"material": material})
        aavid = self._account_aavid(account_uuid)
        url = f"https://qianchuan.jinritemai.com/ad/api/pmc/v1/uni-promotion/material/add-uni-prom-materials?aavid={quote(aavid)}"

        async def action(page):
            await page.wait_for_timeout(1200)
            api_material = dict(material)
            if not str(api_material.get("video_id") or api_material.get("item_id") or "").strip():
                resolved = await self._resolve_video_material_in_page(page, aavid, api_material)
                if resolved.get("ok"):
                    api_material.update({k: v for k, v in resolved.items() if v not in (None, "")})
                else:
                    return fail("未能从千川视频库解析素材 videoId，无法接口添加素材", "VIDEO_API_FIELDS_REQUIRED", {"material": material, "resolve": resolved})
            api_material_id = str(api_material.get("qianchuan_material_id") or api_material.get("material_id") or api_material.get("video_search_key") or "").strip()
            payload = self._build_add_material_payload(plan_id, api_material, product_link)
            result = await page.evaluate(
                r"""
                async ({ url, payload }) => {
                  const resp = await fetch(url, {
                    method: 'POST',
                    credentials: 'include',
                    headers: {
                      'content-type': 'application/json',
                      'accept': 'application/json, text/plain, */*'
                    },
                    body: JSON.stringify(payload)
                  });
                  let data = null;
                  let text = '';
                  try { data = await resp.json(); } catch (e) { text = await resp.text(); }
                  return { http_status: resp.status, ok: resp.ok, data, text };
                }
                """,
                {"url": url, "payload": payload},
            )
            data = result.get("data") if isinstance(result, dict) else None
            status_code = data.get("status_code") if isinstance(data, dict) else None
            api_message = str(data.get("message") or "").lower() if isinstance(data, dict) else ""
            if result.get("ok") and (status_code in (0, "0") or api_message == "success"):
                return ok(
                    {
                        "plan_id": plan_id,
                        "material_id": api_material_id,
                        "qianchuan_material_id": api_material_id,
                        "qianchuan_material_name": api_material.get("material_name") or api_material.get("file_name") or "",
                        "product_link": product_link,
                        "source": "direct_api_add_uni_prom_materials",
                        "status": "added",
                        "verified_in_page": True,
                        "verify": {"api_status_code": status_code, "api_message": data.get("message") if isinstance(data, dict) else ""},
                        "page_url": page.url,
                        "api_url": url,
                    },
                    "已通过千川接口添加素材",
                )
            return fail("千川接口添加素材失败", "DIRECT_API_ADD_MATERIAL_FAILED", {"api_result": result, "payload": payload, "api_url": url})

        return await self.browser_service.with_page(account_uuid, self._uni_prom_url(account_uuid, plan_id), action)

    async def remove_material_from_plan(self, account_uuid: str, plan_id: str, material_id: str) -> dict:
        material_cfg = self._section("materials")
        remove_button = material_cfg.get("remove_button", "")
        if not material_cfg.get("material_row") or not remove_button:
            return await self._remove_material_from_plan_auto(account_uuid, plan_id, material_id)
        url = (material_cfg.get("material_table") or "").replace("{plan_id}", str(plan_id)) or self._uni_prom_url(account_uuid, plan_id)

        async def action(page):
            rows = page.locator(material_cfg["material_row"])
            for idx in range(await rows.count()):
                row = rows.nth(idx)
                current_id = await self._text_or_attr(row, material_cfg.get("material_id", ""), "data-id")
                if str(current_id) == str(material_id):
                    await row.locator(remove_button).click(timeout=10000)
                    if material_cfg.get("confirm_button"):
                        await page.locator(material_cfg["confirm_button"]).click(timeout=10000)
                    return ok({"plan_id": plan_id, "material_id": material_id, "status": "removed"})
            return fail("未在计划素材列表中找到该素材", "PLAN_MATERIAL_NOT_FOUND", {"plan_id": plan_id, "material_id": material_id})

        return await self.browser_service.with_page(account_uuid, url, action)

    async def _remove_material_from_plan_auto(self, account_uuid: str, plan_id: str, material_id: str) -> dict:
        material_id = str(material_id or "").strip()
        if not material_id:
            return fail("缺少素材 ID，无法删除计划素材绑定", "MATERIAL_ID_REQUIRED", {"plan_id": plan_id})
        url = self._uni_prom_url(account_uuid, plan_id)

        async def action(page):
            await page.wait_for_timeout(4500)
            await self._open_plan_detail_by_id(page, plan_id, "\u7d20\u6750")
            if await self._is_current_plan_deleted(page, plan_id):
                return fail("计划已删除，不能参与素材删除", "PLAN_DELETED", {"plan_id": plan_id, "page_url": page.url})
            await self._ensure_plan_material_tab(page)
            removed = await page.evaluate(
                r"""
                ({ materialId }) => {
                  const visible = (el) => {
                    const r = el.getBoundingClientRect();
                    const s = getComputedStyle(el);
                    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
                  };
                  const textOf = (el) => (el && (el.innerText || el.textContent) || '').replace(/\s+/g, ' ').trim();
                  const rows = Array.from(document.querySelectorAll('tr,[role="row"],[class*="table-row"],[class*="TableRow"],[class*="ovui-tr"]'))
                    .filter((el) => visible(el) && textOf(el).includes(materialId))
                    .sort((a, b) => {
                      const ar = a.getBoundingClientRect();
                      const br = b.getBoundingClientRect();
                      return (ar.width * ar.height) - (br.width * br.height);
                    });
                  for (const row of rows) {
                    const buttons = Array.from(row.querySelectorAll('button,a,[role="button"],span,div'))
                      .filter((el) => visible(el) && /删除|移除|解绑/.test(textOf(el)))
                      .sort((a, b) => {
                        const ar = a.getBoundingClientRect();
                        const br = b.getBoundingClientRect();
                        return ar.width * ar.height - br.width * br.height;
                      });
                    const button = buttons[0];
                    if (button) {
                      button.scrollIntoView({ block: 'center', inline: 'center' });
                      button.click();
                      return true;
                    }
                  }
                  return false;
                }
                """,
                {"materialId": material_id},
            )
            if not removed:
                return fail("未在计划素材列表中找到可删除的素材行", "PLAN_MATERIAL_DELETE_BUTTON_NOT_FOUND", {"plan_id": plan_id, "material_id": material_id, "page_url": page.url})
            await page.wait_for_timeout(1200)
            confirmed = await page.evaluate(
                r"""
                () => {
                  const visible = (el) => {
                    const r = el.getBoundingClientRect();
                    const s = getComputedStyle(el);
                    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
                  };
                  const textOf = (el) => (el && (el.innerText || el.textContent) || '').replace(/\s+/g, ' ').trim();
                  const buttons = Array.from(document.querySelectorAll('button,[role="button"]')).filter(visible);
                  const confirm = buttons.find((el) => /确认|确定|删除|移除/.test(textOf(el)) && !/取消/.test(textOf(el)));
                  if (confirm) {
                    confirm.click();
                    return true;
                  }
                  return false;
                }
                """
            )
            await page.wait_for_timeout(2500)
            return ok({"plan_id": plan_id, "material_id": material_id, "status": "removed", "confirmed": bool(confirmed), "page_url": page.url})

        return await self.browser_service.with_page(account_uuid, url, action)

    def _can_use_platform_video_library(self, material_cfg: dict) -> bool:
        required = ("video_library_button", "video_result_row", "add_selected_button")
        return all(str(material_cfg.get(key) or "").strip() for key in required)

    def _can_use_local_file_upload(self, material_cfg: dict) -> bool:
        required = ("upload_button", "file_input", "confirm_button")
        return all(str(material_cfg.get(key) or "").strip() for key in required)

    async def _fetch_plan_product_links_auto(self, account_uuid: str, plan_id: str) -> dict:
        url = self._uni_prom_url(account_uuid, plan_id)

        async def action(page):
            await page.wait_for_timeout(4500)
            await self._open_plan_detail_by_id(page, plan_id, "\u5546\u54c1")
            if await self._is_current_plan_deleted(page, plan_id):
                return ok([])
            await self._ensure_plan_product_tab(page)
            products = await self._extract_plan_product_entries(page, plan_id)
            if not products:
                await self._ensure_plan_material_tab(page)
                rows = await self._extract_plan_material_rows(page)
                seen = set()
                for row in rows:
                    product_id = row.get("product_id")
                    if str(product_id or "") == str(plan_id):
                        continue
                    if product_id and product_id not in seen:
                        seen.add(product_id)
                        products.append(
                            {
                                "product_id": product_id,
                                "product_name": row.get("product_name", ""),
                                "product_index": len(products),
                                "tag": row.get("tag", ""),
                                "source": "uni_prom_material_dom_fallback",
                                "raw_text": row.get("raw_text", ""),
                            }
                        )
            return ok(products)

        return await self.browser_service.with_page(account_uuid, url, action)

    async def _extract_plan_product_entries(self, page, plan_id: str = "") -> list[dict]:
        rows = await page.evaluate(
            r"""
            ({ planId }) => {
              const textOf = (node) => (node && (node.innerText || node.textContent) || '').replace(/\s+/g, ' ').trim();
              const visible = (el) => {
                const r = el.getBoundingClientRect();
                const s = getComputedStyle(el);
                return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
              };
              const attrText = (node) => {
                const parts = [];
                let cur = node;
                for (let i = 0; i < 3 && cur; i += 1) {
                  for (const attr of Array.from(cur.attributes || [])) parts.push(`${attr.name}=${attr.value}`);
                  cur = cur.parentElement;
                }
                return parts.join(' ');
              };
              const containers = Array.from(document.querySelectorAll('[class*="drawer"],[class*="Drawer"],[class*="modal"],[class*="Modal"],[class*="detail"],[class*="Detail"],section,main,body'))
                .filter(visible)
                .map((el) => {
                  const r = el.getBoundingClientRect();
                  const text = textOf(el);
                  let score = 0;
                  if (planId && text.includes(planId)) score += 1000;
                  if (text.includes('商品') && text.includes('素材')) score += 300;
                  if (text.includes('审核状态') && text.includes('净成交ROI')) score += 200;
                  if (r.left > window.innerWidth * 0.25) score += 80;
                  if (r.width < window.innerWidth * 0.85) score += 30;
                  return { el, text, score, left: r.left, area: r.width * r.height };
                })
                .filter((item) => item.area > 3000 && item.score > 0)
                .sort((a, b) => b.score - a.score || b.left - a.left || a.area - b.area);
              const scope = containers[0] ? containers[0].el : document.body;
              const nodes = Array.from(scope.querySelectorAll('tbody tr, tr, [role="row"], [class*="ovui-tr"], [class*="table-row"], [class*="TableRow"], [class*="semi-table-row"]'))
                .filter(visible)
                .map((el) => {
                  const r = el.getBoundingClientRect();
                  return { el, top: r.top, left: r.left, area: r.width * r.height, text: textOf(el) };
                })
                .filter((item) => item.area > 80 || /ID\D{0,4}\d{8,}/i.test(item.text))
                .sort((a, b) => a.top - b.top || a.left - b.left || a.area - b.area)
                .map((item) => item.el);
              const out = [];
              const seen = new Set();
              for (const node of nodes) {
                const text = textOf(node);
                if (!text) continue;
                if (/素材ID[:：]?\s*\d{6,}|material\s*id|\.mp4|审核建议|竖版|横版|我的视频|上传视频|已选择/.test(text)) continue;
                if (/投放方式|预算\(元\)|净成交ROI目标|当前周期|投放中\s+ID|计划状态|投放设置/.test(text)) continue;
                const idMatch = text.match(/(?:商品\s*)?ID\D{0,4}(\d{8,})/i) || attrText(node).match(/(?:product|commodity|item|goods)[_-]?(?:id)?[="':\s-]*(\d{8,})/i);
                if (!idMatch) continue;
                const productId = idMatch[1];
                if (planId && productId === String(planId)) continue;
                if (productId.length < 18) continue;
                if (/\u6bcf\u65e5\u9884\u7b97|ROI\u76ee\u6807|\u63a7\u6210\u672c\u6295\u653e|\u4e00\u952e\u8d77\u91cf|\u7d20\u6750\u8ffd\u6295|\u641c\u7d22\u62a2\u9996\u5c4f/.test(text)) continue;
                if (seen.has(productId)) continue;
                const cells = Array.from(node.querySelectorAll('td,[role="gridcell"],[class*="cell"],[class*="Cell"]')).map(textOf).filter(Boolean);
                const disabledCheckbox = Array.from(node.querySelectorAll('input[type="checkbox"]')).some((input) => input.disabled || input.getAttribute('aria-disabled') === 'true');
                const deletedText = /\u5df2\u5220\u9664|deleted|removed/i.test(text) || cells.some((cell) => /\u5df2\u5220\u9664|deleted|removed/i.test(cell));
                if (deletedText || disabledCheckbox) continue;
                if (cells.length && cells.every((cell) => /^\d[\d,.]*%?$/.test(cell) || cell === '-')) continue;
                const productCell = cells.find((cell) => cell.includes(productId)) || text;
                let before = productCell.split(productId)[0].replace(/(?:商品)?ID\D{0,4}$/i, '').trim();
                before = before.replace(/编辑|删除|破圈实验|\+\d+/g, ' ').replace(/\s+/g, ' ').trim();
                const nameParts = before.split(/\s+/).filter((x) => x && !/^(商品|素材|数据|删除|编辑|追投|操作|审核状态|整体消耗|净成交ROI|净成交订单|1小时内退款率|净成交金额结算率)$/.test(x));
                const productName = (nameParts.join(' ') || before || productId).slice(0, 120);
                if (!productName || productName === productId) continue;
                seen.add(productId);
                const reviewCell = cells.find((cell) => /审核/.test(cell)) || '';
                const costCell = cells.find((cell) => /^\d[\d,.]*$/.test(cell)) || '';
                out.push({
                  product_id: productId,
                  product_index: out.length,
                  product_name: productName,
                  product_url: '',
                  source: 'uni_prom_product_dom',
                  is_deleted: false,
                  disabled: false,
                  review_status: reviewCell,
                  cost: costCell,
                  raw_text: text.slice(0, 800),
                });
              }
              return out;
            }
            """,
            {"planId": str(plan_id or "")},
        )
        if not isinstance(rows, list):
            return []
        return [x for x in rows if isinstance(x, dict)]

    async def _open_plan_detail_by_id(self, page, plan_id: str, preferred_tab: str = "") -> bool:
        plan_id = str(plan_id or "").strip()
        if not plan_id:
            return False
        for _ in range(4):
            ready = await page.evaluate(
                r"""
                ({ planId }) => {
                  const visible = (el) => {
                    const r = el.getBoundingClientRect();
                    const s = getComputedStyle(el);
                    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
                  };
                  const textOf = (el) => (el && (el.innerText || el.textContent) || '').replace(/\s+/g, ' ').trim();
                  return Array.from(document.querySelectorAll('div,section,main,header'))
                    .filter(visible)
                    .some((el) => {
                      const r = el.getBoundingClientRect();
                      const text = textOf(el);
                      return r.left > window.innerWidth * 0.22
                        && r.top < 180
                        && text.includes(planId)
                        && (text.includes('\u6295\u653e\u65b9\u5f0f') || text.includes('\u9884\u7b97') || text.includes('ROI'));
                    });
                }
                """,
                {"planId": plan_id},
            )
            if ready:
                if preferred_tab == "\u5546\u54c1":
                    await self._ensure_plan_product_tab(page)
                elif preferred_tab == "\u7d20\u6750":
                    await self._ensure_plan_material_tab(page)
                return True
            clicked = await page.evaluate(
                r"""
                ({ planId, preferredTab }) => {
                  const visible = (el) => {
                    const r = el.getBoundingClientRect();
                    const s = getComputedStyle(el);
                    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
                  };
                  const textOf = (el) => (el && (el.innerText || el.textContent) || '').replace(/\s+/g, ' ').trim();
                  const rows = Array.from(document.querySelectorAll('tbody tr,tr,[role="row"],[class*="table-row"],[class*="TableRow"],[class*="ovui-tr"],[class*="plan"],[class*="row"],[class*="Row"]'))
                    .filter(visible)
                    .map((el) => {
                      const r = el.getBoundingClientRect();
                      return { el, text: textOf(el), top: r.top, left: r.left, area: r.width * r.height };
                    })
                    .filter((item) => item.text.includes(planId) && item.text.includes('\u5546\u54c1') && item.text.includes('\u7d20\u6750'))
                    .sort((a, b) => a.area - b.area || a.top - b.top || a.left - b.left);
                  const row = rows[0];
                  if (!row) return false;
                  const labels = preferredTab ? [preferredTab] : ['\u7d20\u6750', '\u5546\u54c1'];
                  for (const label of labels) {
                    const target = Array.from(row.el.querySelectorAll('button,[role="button"],a,span,div'))
                      .filter(visible)
                      .map((el) => {
                        const r = el.getBoundingClientRect();
                        return { el, text: textOf(el), area: r.width * r.height };
                      })
                      .filter((item) => item.text === label)
                      .sort((a, b) => a.area - b.area)[0];
                    if (target) {
                      target.el.scrollIntoView({ block: 'center', inline: 'center' });
                      target.el.click();
                      return true;
                    }
                  }
                  row.el.scrollIntoView({ block: 'center', inline: 'center' });
                  row.el.click();
                  return true;
                }
                """,
                {"planId": plan_id, "preferredTab": preferred_tab or ""},
            )
            if not clicked:
                await page.wait_for_timeout(1000)
                continue
            await page.wait_for_timeout(2200)
        return False

    async def _is_current_plan_deleted(self, page, plan_id: str = "") -> bool:
        plan_id = str(plan_id or "").strip()
        if not plan_id:
            return False
        try:
            return bool(
                await page.evaluate(
                    r"""
                    ({ planId }) => {
                      const visible = (el) => {
                        const r = el.getBoundingClientRect();
                        const s = getComputedStyle(el);
                        return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
                      };
                      const textOf = (el) => (el && (el.innerText || el.textContent) || '').replace(/\s+/g, ' ').trim();
                      const blocks = Array.from(document.querySelectorAll('div,section,main,header'))
                        .filter(visible)
                        .map((el) => {
                          const r = el.getBoundingClientRect();
                          return { text: textOf(el), left: r.left, top: r.top, area: r.width * r.height };
                        })
                        .filter((item) => item.left > window.innerWidth * 0.22 && item.text.includes(planId))
                        .sort((a, b) => a.area - b.area || a.top - b.top);
                      const detail = blocks.find((item) => item.top < 220) || blocks[0];
                      return Boolean(detail && /\u5df2\u5220\u9664|deleted|removed/i.test(detail.text));
                    }
                    """,
                    {"planId": plan_id},
                )
            )
        except Exception:
            return False

    async def _ensure_plan_product_tab(self, page) -> None:
        await page.wait_for_timeout(800)
        await page.evaluate(
            r"""
            () => {
              const visible = (el) => {
                const r = el.getBoundingClientRect();
                const s = getComputedStyle(el);
                return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
              };
              const nodes = Array.from(document.querySelectorAll('button,[role="tab"],[role="button"],a,span,div'));
              const node = nodes
                .filter((el) => {
                  if (!visible(el) || (el.innerText || el.textContent || '').trim() !== '\u5546\u54c1') return false;
                  const r = el.getBoundingClientRect();
                  return r.left > window.innerWidth * 0.22 && r.top < 260;
                })
                .sort((a, b) => {
                  const ar = a.getBoundingClientRect();
                  const br = b.getBoundingClientRect();
                  return ar.width * ar.height - br.width * br.height;
                })[0];
              if (node) node.click();
            }
            """
        )
        await page.wait_for_timeout(1800)

    async def _wait_product_tab_ready(self, page) -> None:
        try:
            await page.wait_for_function(
                r"""
                () => {
                  const text = document.body.innerText || '';
                  return /\u5171\s*\d+\s*\u4e2a\u5546\u54c1/.test(text)
                    || (text.includes('\u5546\u54c1') && text.includes('\u5ba1\u6838\u72b6\u6001') && text.includes('\u51c0\u6210\u4ea4ROI'));
                }
                """,
                timeout=5000,
            )
        except Exception:
            pass
        await page.wait_for_timeout(600)

    async def _fetch_plan_materials_auto(self, account_uuid: str, plan_id: str) -> dict:
        url = self._uni_prom_url(account_uuid, plan_id)

        async def action(page):
            await page.wait_for_timeout(4500)
            await self._open_plan_detail_by_id(page, plan_id, "\u7d20\u6750")
            if await self._is_current_plan_deleted(page, plan_id):
                return ok([])
            await self._ensure_plan_material_tab(page)
            rows = await self._extract_plan_material_rows(page)
            return ok(rows)

        return await self.browser_service.with_page(account_uuid, url, action)

    async def _ensure_plan_material_tab(self, page) -> None:
        await page.wait_for_timeout(800)
        await page.evaluate(
            r"""
            () => {
              const visible = (el) => {
                const r = el.getBoundingClientRect();
                const s = getComputedStyle(el);
                return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
              };
              const clickExact = (label) => {
                const nodes = Array.from(document.querySelectorAll('button,[role="tab"],[role="button"],a,span,div'));
                const node = nodes
                  .filter((el) => {
                    if (!visible(el) || (el.innerText || el.textContent || '').trim() !== label) return false;
                    const r = el.getBoundingClientRect();
                    return r.left > window.innerWidth * 0.22 && r.top < 280;
                  })
                  .sort((a, b) => {
                    const ar = a.getBoundingClientRect();
                    const br = b.getBoundingClientRect();
                    return ar.width * ar.height - br.width * br.height;
                  })[0];
                if (node) { node.click(); return true; }
                return false;
              };
              clickExact('\u7d20\u6750');
              setTimeout(() => clickExact('\u89c6\u9891'), 200);
            }
            """
        )
        await page.wait_for_timeout(1500)

    async def _extract_plan_material_rows(self, page) -> list[dict]:
        rows = await page.evaluate(
            r"""
            () => {
              const textOf = (node) => (node && (node.innerText || node.textContent) || '').replace(/\s+/g, ' ').trim();
              const out = [];
              const nodes = Array.from(document.querySelectorAll('tr, [class*="ovui-tr"], [class*="table-row"], [class*="TableRow"]'));
              for (const node of nodes) {
                const text = textOf(node);
                const materialMatch = text.match(/\u7d20\u6750ID[:\uff1a]?\s*(\d{6,})/);
                if (!materialMatch) continue;
                const cells = Array.from(node.querySelectorAll('td,[role="gridcell"],[class*="cell"],[class*="Cell"]')).map(textOf).filter(Boolean);
                const productCell = cells.find((cell) => !/\u7d20\u6750ID/.test(cell) && /ID[:\uff1a]?\s*\d{8,}/.test(cell)) || '';
                const productMatch = productCell.match(/ID[:\uff1a]?\s*(\d{8,})/);
                const tag = (cells.find((cell) => cell && cell !== '-' && cell.length <= 24 && !/^\d{4}-\d{2}-\d{2}/.test(cell) && !/^\d+(\.\d+)?%?$/.test(cell) && !/ID[:\uff1a]?\s*\d/.test(cell) && !/(\u6570\u636e|\u5220\u9664|\u7f16\u8f91|\u8ffd\u6295|\u5ba1\u6838|\u7d20\u6750|\u81ea\u9009\u6295\u653e)/.test(cell)) || '').trim();
                out.push({
                  material_id: materialMatch[1],
                  material_name: (cells.find((cell) => /\u7d20\u6750ID/.test(cell)) || '').replace(/\u7d20\u6750ID[:\uff1a]?\s*\d{6,}/, '').trim(),
                  review_status: (cells.find((cell) => /\u5ba1\u6838/.test(cell)) || ''),
                  product_id: productMatch ? productMatch[1] : '',
                  product_name: productCell.replace(/ID[:\uff1a]?\s*\d{8,}/, '').trim(),
                  tag,
                  source: 'uni_prom_material_dom',
                  raw_text: text.slice(0, 800),
                });
              }
              return out;
            }
            """
        )
        return [x for x in rows if isinstance(x, dict)] if isinstance(rows, list) else []

    async def _add_platform_video_to_plan_auto(self, account_uuid: str, plan_id: str, material: dict, product_link: dict | None, material_cfg: dict) -> dict:
        search_key = str(material.get("qianchuan_material_id") or material.get("video_search_key") or material.get("material_id") or material.get("video_id") or "").strip()
        if not search_key:
            return fail("缺少千川视频库素材 ID，无法自动添加到计划", "VIDEO_LIBRARY_SEARCH_KEY_REQUIRED", {"material": material})
        url = self._uni_prom_url(account_uuid, plan_id)

        async def action(page):
            await page.wait_for_timeout(4500)
            await self._open_plan_detail_by_id(page, plan_id, "\u7d20\u6750")
            if await self._is_current_plan_deleted(page, plan_id):
                return fail("计划已删除，不能参与素材上传", "PLAN_DELETED", {"plan_id": plan_id, "product_link": product_link, "page_url": page.url})
            await self._ensure_plan_material_tab(page)
            opened = await self._click_add_video_button(page, product_link)
            if not opened:
                return fail("未找到计划素材页的“添加视频”按钮", "ADD_VIDEO_BUTTON_NOT_FOUND", {"plan_id": plan_id, "page_url": page.url})
            drawer_ready = await self._wait_video_drawer(page)
            if not drawer_ready:
                return fail("已点击添加视频，但千川视频选择抽屉未打开", "ADD_VIDEO_DRAWER_NOT_OPEN", {"plan_id": plan_id, "page_url": page.url})
            trace_meta = {
                "plan_id": plan_id,
                "material_id": search_key,
                "product_link": product_link or {},
                "operation": "add_platform_video_to_plan",
            }
            trace_events = self._start_network_trace(page, account_uuid, "add_platform_video", trace_meta)

            async def finalize(result: dict) -> dict:
                await page.wait_for_timeout(800)
                trace_path = self._save_network_trace(account_uuid, "add_platform_video", trace_events, trace_meta)
                if trace_path and isinstance(result, dict):
                    data = result.setdefault("data", {})
                    if isinstance(data, dict):
                        data["network_trace"] = trace_path
                return result

            await self._select_video_drawer_product(page, product_link)
            await self._choose_video_source(page, "\u672c\u5730\u4e0a\u4f20")
            selected = await self._search_and_select_video_card(page, search_key, material)
            if not selected.get("ok"):
                return await finalize(selected)
            confirmed = await self._confirm_video_drawer(page)
            if not confirmed:
                self._save_network_trace(account_uuid, "add_platform_video", trace_events, trace_meta)
                return fail("已找到素材但未找到确认/添加按钮", "ADD_VIDEO_CONFIRM_NOT_FOUND", {"plan_id": plan_id, "material_id": search_key, "page_url": page.url})
            await page.wait_for_timeout(3500)
            network_trace = self._save_network_trace(account_uuid, "add_platform_video", trace_events, trace_meta)
            verified = await self._verify_material_added_to_plan(page, search_key, material, product_link)
            if not verified.get("verified"):
                return fail(
                    "已点击确认，但未在计划素材列表验证到该素材",
                    "MATERIAL_ADD_NOT_VERIFIED",
                    {"plan_id": plan_id, "material_id": search_key, "product_link": product_link, "verify": verified, "page_url": page.url},
                )
            return ok(
                {
                    "plan_id": plan_id,
                    "material_id": material.get("material_id") or search_key,
                    "qianchuan_material_id": search_key,
                    "qianchuan_material_name": material.get("material_name") or material.get("file_name") or "",
                    "product_link": product_link,
                    "source": "uni_prom_video_drawer",
                    "status": "added",
                    "verified_in_page": True,
                    "verify": verified,
                    "page_url": page.url,
                    "network_trace": network_trace,
                }
            )

        return await self.browser_service.with_page(account_uuid, url, action)

    async def _select_video_drawer_product(self, page, product_link: dict | None) -> bool:
        product_link = product_link or {}
        product_id = str(product_link.get("product_id") or product_link.get("id") or "").strip()
        product_index = product_link.get("product_index")
        try:
            product_index = int(product_index)
        except Exception:
            product_index = -1
        return bool(
            await page.evaluate(
                r"""
                ({ productId, productIndex }) => {
                  const visible = (el) => {
                    const r = el.getBoundingClientRect();
                    const s = getComputedStyle(el);
                    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
                  };
                  const textOf = (el) => (el && (el.innerText || el.textContent) || '').replace(/\s+/g, ' ').trim();
                  const attrsOf = (el) => Array.from(el.attributes || []).map((a) => `${a.name}=${a.value}`).join(' ');
                  const drawers = Array.from(document.querySelectorAll('[class*="drawer"],[class*="Drawer"]')).filter(visible);
                  const drawer = drawers
                    .filter((el) => {
                      const text = textOf(el);
                      return text.includes('\u6211\u7684\u89c6\u9891') && text.includes('\u5df2\u9009\u62e9');
                    })
                    .sort((a, b) => b.getBoundingClientRect().x - a.getBoundingClientRect().x)[0] || document.body;
                  const top = drawer.getBoundingClientRect().top;
                  const cards = Array.from(drawer.querySelectorAll('button,[role="button"],label,li,div,span'))
                    .filter((el) => {
                      if (!visible(el)) return false;
                      const r = el.getBoundingClientRect();
                      const text = textOf(el);
                      if (r.top > top + 140 || r.width < 40 || r.height < 20 || r.width > 260 || r.height > 90) return false;
                      return text && !text.includes('\u6211\u7684\u89c6\u9891') && !text.includes('\u4e0a\u4f20\u89c6\u9891') && !text.includes('\u5176\u4ed6\u89c6\u9891');
                    })
                    .map((el) => {
                      const r = el.getBoundingClientRect();
                      return { el, text: textOf(el), attrs: attrsOf(el), x: r.x, y: r.y, area: r.width * r.height };
                    })
                    .sort((a, b) => a.y - b.y || a.x - b.x || a.area - b.area);
                  if (!cards.length) return false;
                  if (productId) {
                    const exact = cards.find((item) => item.text.includes(productId) || item.attrs.includes(productId));
                    if (exact) {
                      exact.el.click();
                      return true;
                    }
                  }
                  const unique = [];
                  const seen = new Set();
                  for (const item of cards) {
                    const key = `${Math.round(item.x / 12)}:${Math.round(item.y / 12)}:${item.text.slice(0, 30)}`;
                    if (seen.has(key)) continue;
                    seen.add(key);
                    unique.push(item);
                  }
                  if (productIndex >= 0 && unique[productIndex]) {
                    unique[productIndex].el.click();
                    return true;
                  }
                  return false;
                }
                """,
                {"productId": product_id, "productIndex": product_index},
            )
        )

    async def _click_add_video_button(self, page, product_link: dict | None = None) -> bool:
        return bool(
            await page.evaluate(
                r"""
                ({ productLink }) => {
                  const visible = (el) => {
                    const r = el.getBoundingClientRect();
                    const s = getComputedStyle(el);
                    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
                  };
                  const textOf = (el) => (el && (el.innerText || el.textContent) || '').replace(/\s+/g, ' ').trim();
                  const productIndex = Number(productLink && (productLink.product_index ?? productLink.index));
                  const terms = [
                    productLink && productLink.product_id,
                    productLink && productLink.id,
                    productLink && productLink.product_name,
                  ].map((x) => String(x || '').trim()).filter((x) => x && x !== '计划默认素材入口' && x !== '正在识别该计划的商品/素材入口');
                  const buttons = Array.from(document.querySelectorAll('button')).filter((el) => {
                    const text = textOf(el);
                    return visible(el) && text.includes('\u6dfb\u52a0\u89c6\u9891');
                  });
                  if (terms.length) {
                    const scoped = buttons.map((button) => {
                      let node = button;
                      for (let i = 0; i < 10 && node && node !== document.body; i += 1) {
                        const text = textOf(node);
                        if (terms.some((term) => text.includes(term))) {
                          const r = node.getBoundingClientRect();
                          return { button, area: r.width * r.height, top: r.top, left: r.left };
                        }
                        node = node.parentElement;
                      }
                      return null;
                    }).filter(Boolean).sort((a, b) => a.area - b.area || a.top - b.top || a.left - b.left);
                    if (scoped[0]) {
                      scoped[0].button.scrollIntoView({ block: 'center', inline: 'center' });
                      scoped[0].button.click();
                      return true;
                    }
                    const candidates = Array.from(document.querySelectorAll('tr,[class*="row"],[class*="Row"],[class*="card"],[class*="Card"],[class*="item"],[class*="Item"]'))
                      .filter((el) => visible(el) && terms.some((term) => textOf(el).includes(term)))
                      .sort((a, b) => {
                        const ar = a.getBoundingClientRect();
                        const br = b.getBoundingClientRect();
                        return (ar.width * ar.height) - (br.width * br.height);
                      });
                    for (const row of candidates) {
                      const btn = Array.from(row.querySelectorAll('button,[role="button"]')).find((el) => visible(el) && textOf(el).includes('\u6dfb\u52a0\u89c6\u9891'));
                      if (btn) {
                        btn.scrollIntoView({ block: 'center', inline: 'center' });
                        btn.click();
                        return true;
                      }
                    }
                  }
                  if (Number.isFinite(productIndex) && productIndex >= 0) {
                    const ordered = buttons.slice().sort((a, b) => {
                      const ar = a.getBoundingClientRect();
                      const br = b.getBoundingClientRect();
                      return ar.y - br.y || ar.x - br.x;
                    });
                    if (ordered[productIndex]) {
                      ordered[productIndex].scrollIntoView({ block: 'center', inline: 'center' });
                      ordered[productIndex].click();
                      return true;
                    }
                  }
                  const btn = buttons.sort((a, b) => {
                    const ar = a.getBoundingClientRect();
                    const br = b.getBoundingClientRect();
                    return (br.x + br.y / 1000) - (ar.x + ar.y / 1000);
                  })[0];
                  if (!btn) return false;
                  btn.scrollIntoView({ block: 'center', inline: 'center' });
                  btn.click();
                  return true;
                }
                """,
                {"productLink": product_link or {}},
            )
        )

    async def _wait_video_drawer(self, page, timeout_ms: int = 12000) -> bool:
        try:
            await page.wait_for_function(
                r"""
                () => {
                  const text = document.body.innerText || '';
                  return text.includes('\u6211\u7684\u89c6\u9891') && text.includes('\u4e0a\u4f20\u89c6\u9891') && text.includes('\u5df2\u9009\u62e9');
                }
                """,
                timeout=timeout_ms,
            )
            return True
        except Exception:
            return False

    async def _choose_video_source(self, page, source_text: str = "\u672c\u5730\u4e0a\u4f20") -> bool:
        try:
            clicked = await page.evaluate(
                r"""
                () => {
                  const visible = (el) => {
                    const r = el.getBoundingClientRect();
                    const s = getComputedStyle(el);
                    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
                  };
                  const drawers = Array.from(document.querySelectorAll('[class*="drawer"],[class*="Drawer"]')).filter(visible);
                  const videoDrawer = drawers
                    .filter((el) => {
                      const text = el.innerText || '';
                      return text.includes('\u6211\u7684\u89c6\u9891') && text.includes('\u5df2\u9009\u62e9');
                    })
                    .sort((a, b) => b.getBoundingClientRect().x - a.getBoundingClientRect().x)[0];
                  if (!videoDrawer) return false;
                  const sourceInput = Array.from(videoDrawer.querySelectorAll('input')).find((el) => visible(el) && (el.value || '').includes('\u6296\u97f3\u53f7\u4e3b\u9875\u7d20\u6750'));
                  if (!sourceInput) return true;
                  const wrapper = sourceInput.closest('.ovui-select,.oc-select,[class*="select"],[class*="Select"]') || sourceInput;
                  wrapper.click();
                  return true;
                }
                """
            )
            if not clicked:
                return False
            await page.wait_for_timeout(800)
            selected = await page.evaluate(
                r"""
                ({ sourceText }) => {
                  const visible = (el) => {
                    const r = el.getBoundingClientRect();
                    const s = getComputedStyle(el);
                    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
                  };
                  const options = Array.from(document.querySelectorAll('li,div,[role="option"]')).filter(visible);
                  const option = options.find((el) => (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim() === sourceText)
                    || options.find((el) => (el.innerText || el.textContent || '').includes(sourceText));
                  if (!option) return false;
                  option.click();
                  return true;
                }
                """,
                {"sourceText": source_text},
            )
            await page.wait_for_timeout(3500)
            return bool(selected)
        except Exception:
            return False

    async def _click_visible_text(self, page, text: str) -> bool:
        for selector in (f"button:has-text('{text}')", f"[role=button]:has-text('{text}')", f"text={text}"):
            try:
                loc = page.locator(selector)
                count = await loc.count()
                for idx in range(count):
                    target = loc.nth(idx)
                    if await target.is_visible(timeout=1000):
                        await target.click(timeout=5000)
                        return True
            except Exception:
                continue
        return bool(
            await page.evaluate(
                r"""
                ({ text }) => {
                  const visible = (el) => {
                    const r = el.getBoundingClientRect();
                    const s = getComputedStyle(el);
                    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
                  };
                  const nodes = Array.from(document.querySelectorAll('button,[role="button"],a,span,div'));
                  const node = nodes.find((el) => visible(el) && (el.innerText || el.textContent || '').includes(text));
                  if (!node) return false;
                  node.click();
                  return true;
                }
                """,
                {"text": text},
            )
        )

    async def _search_and_select_video_card(self, page, search_key: str, material: dict | None = None) -> dict:
        material = material or {}
        match_keys = [
            str(search_key or "").strip(),
            str(material.get("material_name") or "").strip(),
            str(material.get("file_name") or "").strip(),
            str(material.get("name") or "").strip(),
        ]
        for value in list(match_keys):
            for token in re.findall(r"[A-Za-z0-9]{8,}", value):
                match_keys.append(token)
        match_keys = [x for x in dict.fromkeys(match_keys) if x]
        search_term = next((x for x in match_keys if not x.isdigit() and re.search(r"[A-Za-z]", x) and len(x) >= 12), "")
        search_term = search_term or next((x for x in match_keys if not x.isdigit()), search_key)
        result = await page.evaluate(
            r"""
            async ({ key, keys, searchTerm }) => {
              const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
              const visible = (el) => {
                const r = el.getBoundingClientRect();
                const s = getComputedStyle(el);
                return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
              };
              const drawers = Array.from(document.querySelectorAll('[class*="drawer"],[class*="Drawer"]')).filter(visible);
              const videoDrawer = drawers
                .filter((el) => {
                  const text = el.innerText || '';
                  return text.includes('\u6211\u7684\u89c6\u9891') && text.includes('\u5df2\u9009\u62e9');
                })
                .sort((a, b) => b.getBoundingClientRect().x - a.getBoundingClientRect().x)[0] || document.body;
              const beforeText = videoDrawer.innerText || '';
              const beforeMatch = beforeText.match(/\u5df2\u9009\u62e9\s*(\d+)\s*\/\s*(\d+)/);
              const beforeCount = beforeMatch ? Number(beforeMatch[1]) : 0;
              const selectVisibleSearchResults = async () => {
                const inputs = Array.from(videoDrawer.querySelectorAll('input')).filter(visible);
                const search = inputs.find((el) => /(\u89c6\u9891|\u540d\u79f0|ID|\u641c\u7d22)/.test(el.getAttribute('placeholder') || ''))
                  || inputs.filter((el) => (el.getBoundingClientRect().width || 0) > 100).sort((a, b) => b.getBoundingClientRect().width - a.getBoundingClientRect().width)[0];
                if (!search || !searchTerm) return { ok: false, code: 'VIDEO_SEARCH_INPUT_NOT_FOUND' };
                search.focus();
                search.value = '';
                search.dispatchEvent(new Event('input', { bubbles: true }));
                search.value = searchTerm || key;
                search.dispatchEvent(new Event('input', { bubbles: true }));
                search.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', bubbles: true }));
                search.dispatchEvent(new KeyboardEvent('keyup', { key: 'Enter', code: 'Enter', bubbles: true }));
                await sleep(2600);
                const header = Array.from(videoDrawer.querySelectorAll('.create-material-list-select-all,label,div')).filter(visible)
                  .filter((el) => (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim().includes('\u672c\u9875\u5168\u9009'))
                  .sort((a, b) => {
                    const ar = a.getBoundingClientRect();
                    const br = b.getBoundingClientRect();
                    return (ar.width * ar.height) - (br.width * br.height);
                  })[0];
                const checkbox = header ? header.querySelector('input[type="checkbox"]') : null;
                const rowsText = videoDrawer.innerText || '';
                if (!checkbox || !keys.some((item) => item && rowsText.includes(item))) return { ok: false, code: 'VIDEO_CARD_NOT_FOUND' };
                checkbox.click();
                checkbox.dispatchEvent(new Event('change', { bubbles: true }));
                const label = checkbox.closest('label');
                if (label) label.click();
                await sleep(1000);
                const selectedMatch = (videoDrawer.innerText || '').match(/\u5df2\u9009\u62e9\s*(\d+)\s*\/\s*(\d+)/);
                const selectedCount = selectedMatch ? Number(selectedMatch[1]) : 0;
                return { ok: selectedCount > beforeCount, selected_count: selectedCount, before_count: beforeCount, text: rowsText.slice(0, 500), mode: 'search_select_all' };
              };
              const searched = await selectVisibleSearchResults();
              if (searched.ok) return searched;
              const area = (el) => {
                const r = el.getBoundingClientRect();
                return r.width * r.height;
              };
              const textOf = (el) => (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim();
              const toCard = (el) => {
                let node = el;
                let best = el;
                for (let i = 0; i < 8 && node && node !== videoDrawer; i += 1) {
                  const r = node.getBoundingClientRect();
                  const text = textOf(node);
                  if (r.width >= 80 && r.width <= 260 && r.height >= 90 && r.height <= 360 && text.length < 260) {
                    best = node;
                  }
                  node = node.parentElement;
                }
                return best;
              };
              const findCard = () => {
                const nodes = Array.from(videoDrawer.querySelectorAll('div,li,span,p,[class*="card"],[class*="Card"],[class*="item"],[class*="Item"]')).filter(visible);
                const exactMatches = nodes
                  .filter((el) => {
                    const r = el.getBoundingClientRect();
                    const text = textOf(el);
                    return r.width >= 40 && r.height >= 10 && keys.some((item) => item && text.includes(item));
                  })
                  .sort((a, b) => area(a) - area(b));
                if (exactMatches.length) return toCard(exactMatches[0]);
                const cards = nodes
                  .filter((el) => {
                    const text = textOf(el);
                    const r = el.getBoundingClientRect();
                    return r.width >= 80 && r.width <= 260 && r.height >= 120 && r.height <= 360 && /(\u7ad6\u7248|\u5ba1\u6838|\d{8,})/.test(text);
                  })
                  .sort((a, b) => a.getBoundingClientRect().y - b.getBoundingClientRect().y || a.getBoundingClientRect().x - b.getBoundingClientRect().x);
                return cards[0] || null;
              };
              let card = findCard();
              if (!card) {
                const inputs = Array.from(videoDrawer.querySelectorAll('input')).filter(visible);
                const search = inputs.find((el) => /(\u89c6\u9891|\u540d\u79f0|ID|\u641c\u7d22)/.test(el.getAttribute('placeholder') || ''))
                  || inputs.filter((el) => (el.getBoundingClientRect().width || 0) > 100).sort((a, b) => b.getBoundingClientRect().x - a.getBoundingClientRect().x)[0];
                if (!search) return { ok: false, code: 'VIDEO_SEARCH_INPUT_NOT_FOUND' };
                search.focus();
                search.value = '';
                search.dispatchEvent(new Event('input', { bubbles: true }));
                search.value = searchTerm || key;
                search.dispatchEvent(new Event('input', { bubbles: true }));
                search.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', bubbles: true }));
                search.dispatchEvent(new KeyboardEvent('keyup', { key: 'Enter', code: 'Enter', bubbles: true }));
                await sleep(2200);
                card = findCard();
              }
              if (!card) return { ok: false, code: 'VIDEO_CARD_NOT_FOUND' };
              const checkbox = Array.from(card.querySelectorAll('input[type="checkbox"],[role="checkbox"],.ovui-checkbox,[class*="checkbox"],[class*="Checkbox"]')).find(visible);
              if (checkbox) checkbox.click();
              else {
                const r = card.getBoundingClientRect();
                const points = [
                  [r.left + 14, r.top + 14],
                  [r.left + 24, r.top + 24],
                  [r.left + Math.min(60, r.width / 2), r.top + Math.min(60, r.height / 2)],
                  [r.left + r.width / 2, r.top + r.height / 2],
                ];
                for (const [x, y] of points) {
                  const target = document.elementFromPoint(x, y);
                  if (target) {
                    target.dispatchEvent(new MouseEvent('mousemove', { bubbles: true, clientX: x, clientY: y }));
                    target.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, clientX: x, clientY: y }));
                    target.dispatchEvent(new MouseEvent('mouseup', { bubbles: true, clientX: x, clientY: y }));
                    target.dispatchEvent(new MouseEvent('click', { bubbles: true, clientX: x, clientY: y }));
                    await sleep(450);
                    const m = (videoDrawer.innerText || '').match(/\u5df2\u9009\u62e9\s*(\d+)\s*\/\s*(\d+)/);
                    if (m && Number(m[1]) > beforeCount) break;
                  }
                }
              }
              await sleep(800);
              const afterMatch = (videoDrawer.innerText || '').match(/\u5df2\u9009\u62e9\s*(\d+)\s*\/\s*(\d+)/);
              const selectedCount = afterMatch ? Number(afterMatch[1]) : 0;
              const cr = card.getBoundingClientRect();
              return {
                ok: selectedCount > beforeCount,
                selected_count: selectedCount,
                before_count: beforeCount,
                text: (card.innerText || card.textContent || '').slice(0, 300),
                box: { x: cr.x, y: cr.y, width: cr.width, height: cr.height }
              };
            }
            """,
            {"key": search_key, "keys": match_keys, "searchTerm": search_term},
        )
        if isinstance(result, dict) and result.get("ok"):
            return ok(result)
        if isinstance(result, dict) and result.get("box"):
            box = result.get("box") or {}
            before_count = int(result.get("before_count") or 0)
            points = [
                (box.get("x", 0) + 16, box.get("y", 0) + 16),
                (box.get("x", 0) + box.get("width", 0) / 2, box.get("y", 0) + box.get("height", 0) / 2),
                (box.get("x", 0) + box.get("width", 0) - 18, box.get("y", 0) + 18),
                (box.get("x", 0) + box.get("width", 0) / 2, box.get("y", 0) + 34),
            ]
            for x, y in points:
                try:
                    await page.mouse.move(float(x), float(y))
                    await page.wait_for_timeout(250)
                    await page.mouse.click(float(x), float(y))
                    await page.wait_for_timeout(700)
                    selected_count = await page.evaluate(
                        r"""
                        () => {
                          const text = document.body.innerText || '';
                          const m = text.match(/\u5df2\u9009\u62e9\s*(\d+)\s*\/\s*(\d+)/);
                          return m ? Number(m[1]) : 0;
                        }
                        """
                    )
                    if int(selected_count or 0) > before_count:
                        result["ok"] = True
                        result["selected_count"] = int(selected_count or 0)
                        return ok(result)
                except Exception:
                    continue
        return fail("千川视频抽屉未搜索到目标素材", (result or {}).get("code") or "VIDEO_CARD_NOT_FOUND", {"search_key": search_key, "result": result})

    async def _confirm_video_drawer(self, page) -> bool:
        try:
            await page.evaluate(
                r"""
                () => {
                  const sels = ['.ant-modal-body', '.ant-modal-wrap', '.ovui-drawer__body', '.ovui-drawer__wrap', '[role="dialog"]'];
                  for (const sel of sels) {
                    for (const el of document.querySelectorAll(sel)) {
                      try { el.scrollTop = el.scrollHeight || 999999; } catch (_) {}
                    }
                  }
                  try { window.scrollTo(0, document.body.scrollHeight || 999999); } catch (_) {}
                }
                """
            )
        except Exception:
            pass
        candidates = [
            ".ant-modal-footer .ant-btn-primary",
            ".ovui-dialog__footer .ovui-button--primary",
            ".ovui-drawer__footer .ovui-button--primary",
            "button:has-text('\u786e\u5b9a')",
            "button:has-text('\u786e\u8ba4')",
            "button:has-text('\u6dfb\u52a0')",
            "button:has-text('\u5b8c\u6210')",
            "[role=button]:has-text('\u786e\u5b9a')",
            "[role=button]:has-text('\u6dfb\u52a0')",
        ]
        for selector in candidates:
            try:
                loc = page.locator(selector).last
                if await loc.count() and await loc.is_visible(timeout=800):
                    await loc.scroll_into_view_if_needed(timeout=1000)
                    await loc.click(timeout=5000)
                    await page.wait_for_timeout(900)
                    await self._click_secondary_video_confirm(page)
                    return True
            except Exception:
                continue
        clicked = bool(
            await page.evaluate(
                r"""
                () => {
                  const visible = (el) => {
                    if (!el) return false;
                    const r = el.getBoundingClientRect();
                    const s = getComputedStyle(el);
                    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' && s.opacity !== '0';
                  };
                  const score = (el) => {
                    const text = (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim();
                    let value = 0;
                    if (/(\u786e\u5b9a|\u786e\u8ba4|\u6dfb\u52a0|\u5b8c\u6210|\u63d0\u4ea4|\u4e0b\u4e00\u6b65)/.test(text)) value += 100;
                    if (/(primary|confirm|submit|ovui-button--primary|ant-btn-primary)/i.test(String(el.className || ''))) value += 40;
                    const r = el.getBoundingClientRect();
                    value += Math.max(0, r.bottom / 50) + Math.max(0, r.right / 80);
                    return value;
                  };
                  const buttons = Array.from(document.querySelectorAll('button,[role="button"],.ant-btn,.ovui-button'))
                    .filter(visible)
                    .filter((el) => !el.disabled && el.getAttribute('aria-disabled') !== 'true' && !/disabled/.test(String(el.className || '')))
                    .filter((el) => score(el) >= 100);
                  if (!buttons.length) return false;
                  buttons.sort((a, b) => score(b) - score(a));
                  const btn = buttons[0];
                  btn.focus && btn.focus();
                  btn.click && btn.click();
                  btn.dispatchEvent && btn.dispatchEvent(new MouseEvent('click', { bubbles: true }));
                  return true;
                }
                """
            )
        )
        if clicked:
            await page.wait_for_timeout(900)
            await self._click_secondary_video_confirm(page)
        return clicked

    async def _click_secondary_video_confirm(self, page) -> bool:
        clicked_any = False
        for _ in range(3):
            try:
                try:
                    await page.wait_for_function(
                        r"""
                        () => {
                          const text = document.body.innerText || '';
                          return /(\u786e\u8ba4\u6dfb\u52a0|\u5f00\u59cb\u6295\u653e|\u4e2a\u7d20\u6750)/.test(text);
                        }
                        """,
                        timeout=2500,
                    )
                except Exception:
                    pass
                box = await page.evaluate(
                    r"""
                    () => {
                      const visible = (el) => {
                        if (!el) return false;
                        const r = el.getBoundingClientRect();
                        const s = getComputedStyle(el);
                        return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' && s.opacity !== '0';
                      };
                      const textOf = (el) => (el && (el.innerText || el.textContent) || '').replace(/\s+/g, ' ').trim();
                      const hasConfirmText = (el) => /(\u786e\u8ba4\u6dfb\u52a0|\u5f00\u59cb\u6295\u653e|\u4e2a\u7d20\u6750)/.test(textOf(el));
                      const buttons = Array.from(document.querySelectorAll('button,[role="button"],.ant-btn,.ovui-button'))
                        .filter(visible)
                        .filter((el) => {
                          const text = textOf(el);
                          const cls = String(el.className || '');
                          return !el.disabled
                            && el.getAttribute('aria-disabled') !== 'true'
                            && !/disabled/.test(cls)
                            && /(\u786e\u5b9a|\u786e\u8ba4)/.test(text)
                            && !/(\u53d6\u6d88|\u5173\u95ed)/.test(text);
                        })
                        .map((button) => {
                          let node = button;
                          let dialog = null;
                          for (let i = 0; i < 12 && node && node !== document.body; i += 1) {
                            if (hasConfirmText(node)) {
                              const r = node.getBoundingClientRect();
                              const area = r.width * r.height;
                              if (area >= 6000 && area <= window.innerWidth * window.innerHeight * 0.75) {
                                dialog = { area, x: r.x, y: r.y, width: r.width, height: r.height };
                                break;
                              }
                            }
                            node = node.parentElement;
                          }
                          const r = button.getBoundingClientRect();
                          const cls = String(button.className || '');
                          const text = textOf(button);
                          return {
                            button,
                            dialog,
                            x: r.x,
                            y: r.y,
                            width: r.width,
                            height: r.height,
                            score:
                              (dialog ? 5000 : 0) +
                              (/(primary|confirm|submit|ovui-button--primary|ant-btn-primary)/i.test(cls) ? 1000 : 0) +
                              (text === '\u786e\u5b9a' || text === '\u786e\u8ba4' ? 300 : 0) +
                              r.right + r.bottom,
                          };
                        })
                        .filter((item) => item.dialog)
                        .sort((a, b) => b.score - a.score || a.dialog.area - b.dialog.area);
                      const picked = buttons[0];
                      if (!picked) return null;
                      picked.button.scrollIntoView({ block: 'center', inline: 'center' });
                      const r = picked.button.getBoundingClientRect();
                      return { x: r.x, y: r.y, width: r.width, height: r.height };
                    }
                    """
                )
                if not box:
                    return clicked_any
                await page.mouse.click(float(box["x"]) + float(box["width"]) / 2, float(box["y"]) + float(box["height"]) / 2)
                clicked_any = True
                await page.wait_for_timeout(900)
            except Exception:
                return clicked_any
        return clicked_any

    async def _verify_material_added_to_plan(self, page, search_key: str, material: dict | None = None, product_link: dict | None = None) -> dict:
        material = material or {}
        product_link = product_link or {}
        keys = [
            str(search_key or "").strip(),
            str(material.get("qianchuan_material_id") or "").strip(),
            str(material.get("material_id") or "").strip(),
            str(material.get("material_name") or "").strip(),
            str(material.get("file_name") or "").strip(),
            str(material.get("name") or "").strip(),
        ]
        keys = [x for x in dict.fromkeys(keys) if x]
        product_id = str(product_link.get("product_id") or product_link.get("id") or "").strip()
        result = {"verified": False}
        for _ in range(6):
            try:
                result = await page.evaluate(
                    r"""
                    ({ keys, productId }) => {
                      const visible = (el) => {
                        if (!el) return false;
                        const r = el.getBoundingClientRect();
                        const s = getComputedStyle(el);
                        return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
                      };
                      const textOf = (el) => (el && (el.innerText || el.textContent) || '').replace(/\s+/g, ' ').trim();
                      const videoDrawers = Array.from(document.querySelectorAll('[class*="drawer"],[class*="Drawer"],.ovui-drawer__wrap,[role="dialog"]'))
                        .filter(visible)
                        .filter((el) => {
                          const text = textOf(el);
                          return text.includes('\u6211\u7684\u89c6\u9891') && text.includes('\u5df2\u9009\u62e9');
                        });
                      const insideVideoDrawer = (el) => videoDrawers.some((drawer) => drawer.contains(el));
                      const rows = Array.from(document.querySelectorAll('tbody tr,tr,[role="row"],[class*="ovui-tr"],[class*="table-row"],[class*="TableRow"],[class*="semi-table-row"]'))
                        .filter(visible)
                        .filter((el) => !insideVideoDrawer(el))
                        .map((el) => ({ el, text: textOf(el) }))
                        .filter((item) => item.text && keys.some((key) => item.text.includes(key)));
                      const productRows = productId ? rows.filter((item) => item.text.includes(productId)) : rows;
                      const picked = productId ? productRows[0] : rows[0];
                      if (picked) {
                        return {
                          verified: true,
                          product_matched: !!(productId && picked.text.includes(productId)),
                          text: picked.text.slice(0, 800),
                          remaining_video_drawers: videoDrawers.length,
                        };
                      }
                      if (productId && rows[0]) {
                        return {
                          verified: false,
                          reason: 'MATERIAL_FOUND_BUT_PRODUCT_NOT_MATCHED',
                          candidate_text: rows[0].text.slice(0, 800),
                          remaining_video_drawers: videoDrawers.length,
                        };
                      }
                      const toast = Array.from(document.querySelectorAll('.ant-message-notice,.semi-toast,.ovui-message,.ovui-notification,[class*="toast"],[class*="message"]'))
                        .filter(visible)
                        .map(textOf)
                        .find((text) => /(\u6dfb\u52a0\u6210\u529f|\u64cd\u4f5c\u6210\u529f|\u5df2\u6dfb\u52a0)/.test(text));
                      return { verified: false, toast: toast || '', remaining_video_drawers: videoDrawers.length };
                    }
                    """,
                    {"keys": keys, "productId": product_id},
                )
                if isinstance(result, dict) and result.get("verified"):
                    return result
            except Exception:
                result = {"verified": False}
            await page.wait_for_timeout(1800)
        return result if isinstance(result, dict) else {"verified": False}

    async def _add_platform_video_to_plan(self, account_uuid: str, plan_id: str, material: dict, product_link: dict | None, material_cfg: dict) -> dict:
        url = (material_cfg.get("material_table") or "").replace("{plan_id}", str(plan_id)) or self._uni_prom_url(account_uuid, plan_id)
        search_key = material.get("qianchuan_material_id") or material.get("video_search_key") or material.get("file_name") or material.get("material_id") or ""
        if not search_key:
            return fail("缺少千川视频库搜索关键词或素材 ID", "VIDEO_LIBRARY_SEARCH_KEY_REQUIRED", {"material": material})

        async def action(page):
            await page.wait_for_timeout(1200)
            await self._open_plan_detail_by_id(page, plan_id, "\u7d20\u6750")
            await page.locator(material_cfg["video_library_button"]).click(timeout=15000)
            if material_cfg.get("video_search_input"):
                await page.locator(material_cfg["video_search_input"]).fill(str(search_key), timeout=10000)
                if material_cfg.get("video_search_button"):
                    await page.locator(material_cfg["video_search_button"]).click(timeout=10000)
                else:
                    await page.locator(material_cfg["video_search_input"]).press("Enter")
            await page.wait_for_timeout(1500)
            rows = page.locator(material_cfg["video_result_row"])
            if await rows.count() <= 0:
                return fail("千川视频库未搜索到目标素材", "VIDEO_LIBRARY_MATERIAL_NOT_FOUND", {"search_key": search_key, "page_url": page.url})
            row = rows.first
            if material_cfg.get("video_select_checkbox"):
                await row.locator(material_cfg["video_select_checkbox"]).click(timeout=10000)
            else:
                await row.click(timeout=10000)
            await page.locator(material_cfg["add_selected_button"]).click(timeout=15000)
            if material_cfg.get("confirm_button"):
                await page.locator(material_cfg["confirm_button"]).click(timeout=15000)
            return ok({"plan_id": plan_id, "qianchuan_material_id": str(search_key), "product_link": product_link, "source": "qianchuan_video_library", "status": "added", "page_url": page.url})

        return await self.browser_service.with_page(account_uuid, url, action)

    async def _upload_local_file_to_plan(self, account_uuid: str, plan_id: str, material: dict, product_link: dict | None, material_cfg: dict) -> dict:
        file_path = Path(material.get("file_path") or "")
        if not file_path.exists():
            return fail("素材文件不存在，无法上传", "MATERIAL_FILE_NOT_FOUND", {"file_path": str(file_path)})
        url = (material_cfg.get("material_table") or "").replace("{plan_id}", str(plan_id)) or self._uni_prom_url(account_uuid, plan_id)

        async def action(page):
            await page.wait_for_timeout(1200)
            await self._open_plan_detail_by_id(page, plan_id, "\u7d20\u6750")
            await page.locator(material_cfg["upload_button"]).click(timeout=10000)
            await page.locator(material_cfg["file_input"]).set_input_files(str(file_path), timeout=20000)
            await page.locator(material_cfg["confirm_button"]).click(timeout=10000)
            return ok({"plan_id": plan_id, "material_id": material.get("material_id"), "product_link": product_link, "source": "local_file_upload", "status": "uploaded", "page_url": page.url})

        return await self.browser_service.with_page(account_uuid, url, action)

    async def _text_or_attr(self, row, selector: str, attr: str = "") -> str:
        selector = str(selector or "").strip()
        try:
            target = row.locator(selector).first if selector else row
            if selector and not await target.count():
                return ""
            if attr:
                value = await target.get_attribute(attr)
                if value:
                    return value.strip()
            return (await target.inner_text(timeout=3000)).strip()
        except Exception:
            return ""
