from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any
from urllib.parse import parse_qs, urlparse

from .qianchuan_network_probe import find_account_candidates


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def parse_aavid(url: str) -> str:
    try:
        query = parse_qs(urlparse(url or "").query)
        value = query.get("aavid") or query.get("aa_id") or []
        return str(value[0]) if value else ""
    except Exception:
        return ""


def extract_account_choices(text: str) -> list[dict[str, str]]:
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    choices: list[dict[str, str]] = []
    for idx, line in enumerate(lines):
        match = re.search(r"ID[:\uff1a]\s*(\d{5,})", line)
        if not match:
            continue
        name = ""
        for prev in reversed(lines[max(0, idx - 4):idx]):
            if prev and not prev.startswith("ID") and prev not in {"\u9009\u62e9\u8d26\u6237", "\u9000\u51fa\u767b\u5f55"}:
                name = prev
                break
        choices.append({"account_name": name, "aavid": match.group(1), "advertiser_id": match.group(1)})
    return choices


def value_after_label(text: str, labels: list[str]) -> str:
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    number_pattern = r"[-+]?\d[\d,]*(?:\.\d+)?%?"
    def first_number(value: str) -> str:
        compact = re.sub(r"\s*([.,])\s*", r"\1", value or "")
        compact = re.sub(r"\s+", "", compact)
        match = re.search(number_pattern, compact)
        return clean_metric_value(match.group(0)) if match else ""
    for idx, line in enumerate(lines):
        if not any(label in line for label in labels):
            continue
        if any(word in line for word in ("目标", "投放即享", "投放机会")):
            continue
        same_line = line
        for label in labels:
            same_line = same_line.replace(label, "")
        same_line = same_line.strip(" \uff1a:\t()\uff08\uff09\u5143")
        value = first_number(same_line)
        if value:
            return value
        for next_line in lines[idx + 1: idx + 6]:
            # Skip trend lines. The account table must show the main value, not
            # "compared with last period" percentages.
            if "\u76f8\u6bd4" in next_line or "\u4e0a\u5468" in next_line or "%" in next_line or "目标" in next_line:
                continue
            value = first_number(next_line)
            if value:
                return value
    return ""


def integer_metric_value(value: Any) -> str:
    text = clean_metric_value(value)
    if not text:
        return ""
    compact = text.replace(",", "")
    if re.fullmatch(r"[-+]?\d+", compact):
        return compact
    return ""


def metric_float(value: Any) -> float | None:
    text = clean_metric_value(value).replace(",", "")
    if not text:
        return None
    try:
        return float(text.rstrip("%"))
    except Exception:
        return None


def format_ratio(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".")


def sanitize_metrics(metrics: dict[str, str]) -> dict[str, str]:
    result = dict(metrics or {})
    orders = integer_metric_value(result.get("net_orders", ""))
    if orders:
        result["net_orders"] = orders
    else:
        result.pop("net_orders", None)
    cost = metric_float(result.get("total_cost", ""))
    gmv = metric_float(result.get("net_gmv", ""))
    roi = metric_float(result.get("net_roi", ""))
    if cost and cost > 0 and gmv is not None:
        computed_roi = gmv / cost
        if roi is None or abs(roi - computed_roi) >= 0.2:
            result["net_roi"] = format_ratio(computed_roi)
    return result


def clean_metric_value(value: Any) -> str:
    if isinstance(value, dict):
        for key in ("ValueStr", "valueStr", "display_value", "displayValue", "text", "value"):
            if value.get(key) not in (None, ""):
                return clean_metric_value(value.get(key))
        return ""
    if isinstance(value, (list, tuple)):
        return clean_metric_value(value[0]) if value else ""
    text = str(value or "").strip()
    if not text:
        return ""
    text = text.replace("\u00a5", "").replace("\uffe5", "").replace("\u5143", "").strip()
    text = re.sub(r"\s*([.,])\s*", r"\1", text)
    text = re.sub(r"\s+", "", text)
    match = re.search(r"[-+]?\d[\d,]*(?:\.\d+)?%?", text)
    return match.group(0) if match else text


def clean_account_name(value: Any, aavid: str = "") -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    text = text.replace("\u200b", "").replace("\ufeff", "")
    text = re.sub(r"(?:千川|账户|广告主)?ID[:：]?\s*\d{5,}", "", text)
    text = re.sub(r"(?:advertiser[_ -]?id|aavid|aa[_ -]?id)[:：]?\s*\d{5,}", "", text, flags=re.I)
    if aavid:
        text = text.replace(str(aavid), "")
    text = re.sub(r"(?:千川|账户|广告主)?ID[:：]?\s*", "", text)
    lines = [line.strip(" \t:-：｜|") for line in re.split(r"[\r\n]+", text) if line.strip()]
    cleaned: list[str] = []
    skip_words = (
        "当前登录账户",
        "退出登录",
        "切换",
        "去账户管理",
        "账户管理",
        "资质认证",
        "抖音号授权",
        "全域投放授权",
    )
    for line in lines or [text]:
        line = re.sub(r"\s+", " ", line).strip(" \t:-：｜|")
        for word in skip_words:
            line = line.replace(word, "")
        line = line.strip(" \t:-：｜|")
        if not line:
            continue
        if re.fullmatch(r"\d{5,}", line):
            continue
        cleaned.append(line)
    candidate = cleaned[0] if cleaned else ""
    return "" if is_bad_account_name(candidate) else candidate


def extract_visible_account_name(text: str, aavid: str = "") -> str:
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    for idx, line in enumerate(lines):
        if "\u5f53\u524d\u767b\u5f55\u8d26\u6237" in line:
            for candidate in lines[idx + 1: idx + 5]:
                if candidate and not candidate.startswith("\u5343\u5dddID") and "\u9000\u51fa" not in candidate and "\u5207\u6362" not in candidate:
                    return clean_account_name(candidate, aavid)
    if aavid:
        for idx, line in enumerate(lines):
            if aavid in line and "\u5343\u5dddID" in line:
                for candidate in reversed(lines[max(0, idx - 4):idx]):
                    if candidate and "\u5f53\u524d\u767b\u5f55\u8d26\u6237" not in candidate:
                        return clean_account_name(candidate, aavid)
    return ""

def is_bad_account_name(value: Any) -> bool:
    text = str(value or "").strip()
    return (
        not text
        or text.startswith("@qianchuan-vmok")
        or "runtime-module" in text
        or "main-vmok-module" in text
        or any(word in text for word in ("\u6d88\u8017", "ROI", "\u91d1\u989d", "\u8ba2\u5355", "\u4f59\u989d", "\u76f8\u6bd4"))
        or bool(re.fullmatch(r"\d{5,}", text))
        or "ID:" in text
        or "ID\uff1a" in text
        or "\u5343\u5dddID" in text
    )

def extract_metrics(text: str) -> dict[str, str]:
    return sanitize_metrics({
        "total_cost": value_after_label(text, ["\u8d26\u6237\u6574\u4f53\u6d88\u8017", "\u6574\u4f53\u6d88\u8017", "\u5168\u57df\u6295\u653e\u6d88\u8017"]),
        "net_roi": value_after_label(text, ["\u51c0\u6210\u4ea4ROI", "\u51c0\u6210\u4ea4 ROI"]),
        "net_gmv": value_after_label(text, ["\u51c0\u6210\u4ea4\u91d1\u989d"]),
        "net_orders": value_after_label(text, ["\u51c0\u6210\u4ea4\u8ba2\u5355\u6570"]),
        "account_balance": value_after_label(text, ["\u8d26\u6237\u4f59\u989d"]),
    })


async def dom_visible_fields(page) -> dict[str, str]:
    script = r"""
    () => {
      const numberRe = /^[\u00a5\uffe5]?\s*[-+]?\d[\d,]*(?:\.\d+)?%?\s*(?:\u5143)?\s*$/;
      const badRe = /\u76f8\u6bd4|\u4e0a\u5468|\u66f4\u65b0\u65f6\u95f4|\u7edf\u8ba1\u5468\u671f|\u8fd17\u65e5|\u8ba1\u5212|\u68c0\u6d4b|\u8d26\u6237|ID|\u7acb\u5373|\u5145\u503c|\u8be6\u60c5/;
      const isVisible = (el) => {
        const style = window.getComputedStyle(el);
        const rect = el.getBoundingClientRect();
        return style && style.visibility !== 'hidden' && style.display !== 'none' && Number(style.opacity || 1) > 0 && rect.width > 0 && rect.height > 0;
      };
      const normalizeMetricText = (text) => String(text || '')
        .replace(/[\u00a5\uffe5\u5143]/g, '')
        .replace(/\s*([.,])\s*/g, '$1')
        .replace(/\s+/g, '')
        .trim();
      const clean = (text) => normalizeMetricText(text);
      const numberFromText = (text) => {
        const m = normalizeMetricText(text).match(/[-+]?\d[\d,]*(?:\.\d+)?%?/);
        return m ? clean(m[0]) : '';
      };
      const nodes = Array.from(document.body.querySelectorAll('*'))
        .filter(isVisible)
        .map((el) => {
          const rect = el.getBoundingClientRect();
          const text = (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim();
          const own = Array.from(el.childNodes).filter((node) => node.nodeType === Node.TEXT_NODE).map((node) => node.textContent || '').join(' ').replace(/\s+/g, ' ').trim();
          return { text, own, left: rect.left, top: rect.top, right: rect.right, bottom: rect.bottom, width: rect.width, height: rect.height, area: rect.width * rect.height };
        })
        .filter((x) => x.text && x.text.length <= 180);
      const leaves = nodes.filter((x) => (x.own || x.text) && (x.own || x.text).length <= 80);
      const numeric = leaves
        .map((x) => ({ ...x, value: clean(x.own || x.text) }))
        .filter((x) => numberRe.test(x.value) && !badRe.test(x.text));
      const findValue = (labels, mode = 'below') => {
        const labelNodes = leaves
          .filter((x) => labels.some((label) => x.text.includes(label)) && !/\u76ee\u6807|\u6295\u653e\u673a\u4f1a|\u6295\u653e\u5373\u4eab/.test(x.text))
          .sort((a, b) => a.area - b.area);
        const containerNodes = nodes
          .filter((x) => labels.some((label) => x.text.includes(label)) && x.text.length <= 260 && !/\u76ee\u6807|\u6295\u653e\u673a\u4f1a|\u6295\u653e\u5373\u4eab/.test(x.text))
          .sort((a, b) => a.area - b.area);
        for (const container of containerNodes) {
          for (const labelText of labels) {
            const idx = container.text.indexOf(labelText);
            if (idx < 0) continue;
            const after = container.text.slice(idx + labelText.length);
            const value = numberFromText(after);
            if (value && !String(value).includes('%')) return value;
          }
        }
        for (const label of labelNodes) {
          for (const labelText of labels) {
            const idx = label.text.indexOf(labelText);
            if (idx >= 0) {
              const after = label.text.slice(idx + labelText.length).replace(/[\uff1a:\s()\uff08\uff09\u5143]/g, ' ').trim();
              const value = numberFromText(after);
              if (value && !String(value).includes('%')) return value;
            }
          }
          let candidates = numeric.filter((n) => {
            if (mode === 'right') {
              return Math.abs(((n.top + n.bottom) / 2) - ((label.top + label.bottom) / 2)) <= 55 && n.left >= label.right - 30 && n.left <= label.right + 520;
            }
            return n.top >= label.bottom - 12 && n.top <= label.bottom + 160 && Math.abs(n.left - label.left) <= 320;
          });
          if (mode === 'integer') {
            candidates = candidates.filter((n) => /^[-+]?\d+$/.test(String(n.value).replace(/,/g, '')));
          }
          candidates = candidates.filter((n) => !String(n.value).includes('%')).sort((a, b) => {
            const decimalScoreA = /\.\d+/.test(String(a.value)) ? -200 : 0;
            const decimalScoreB = /\.\d+/.test(String(b.value)) ? -200 : 0;
            const da = Math.abs(a.top - label.bottom) + Math.abs(a.left - label.left) * 0.2;
            const db = Math.abs(b.top - label.bottom) + Math.abs(b.left - label.left) * 0.2;
            return (decimalScoreA + da) - (decimalScoreB + db);
          });
          if (candidates[0]) return clean(candidates[0].value);
        }
        return '';
      };
      const accountName = (() => {
        const current = leaves.find((x) => x.text.includes('\u5f53\u524d\u767b\u5f55\u8d26\u6237'));
        if (!current) return '';
        const candidates = leaves
          .filter((x) => x.top >= current.bottom - 5 && x.top <= current.bottom + 120 && x.left >= current.left - 30 && x.left <= current.left + 360)
          .map((x) => x.own || x.text)
          .filter((text) => text && !text.includes('\u5343\u5dddID') && !text.includes('\u9000\u51fa') && !text.includes('\u5207\u6362') && !text.includes('\u5f53\u524d\u767b\u5f55\u8d26\u6237') && !text.includes('@qianchuan-vmok'));
        return candidates[0] || '';
      })();
      return {
        account_name: accountName,
        total_cost: findValue(['\u8d26\u6237\u6574\u4f53\u6d88\u8017(\u5143)', '\u6574\u4f53\u6d88\u8017(\u5143)', '\u5168\u57df\u6295\u653e\u6d88\u8017(\u5143)']),
        net_roi: findValue(['\u51c0\u6210\u4ea4ROI', '\u51c0\u6210\u4ea4 ROI']),
        net_gmv: findValue(['\u51c0\u6210\u4ea4\u91d1\u989d(\u5143)', '\u51c0\u6210\u4ea4\u91d1\u989d']),
        net_orders: findValue(['\u51c0\u6210\u4ea4\u8ba2\u5355\u6570'], 'integer'),
        account_balance: findValue(['\u8d26\u6237\u4f59\u989d'], 'right'),
      };
    }
    """
    try:
        value = await page.evaluate(script)
    except Exception:
        return {}
    if not isinstance(value, dict):
        return {}
    result = {key: clean_metric_value(val) if key != "account_name" else str(val or "").strip() for key, val in value.items() if val not in (None, "")}
    return sanitize_metrics(result)


async def reveal_account_menu(page) -> None:
    script = r"""
    () => {
      const isVisible = (el) => {
        const style = window.getComputedStyle(el);
        const rect = el.getBoundingClientRect();
        return style && style.visibility !== 'hidden' && style.display !== 'none' && Number(style.opacity || 1) > 0 && rect.width > 0 && rect.height > 0;
      };
      const bodyText = document.body ? document.body.innerText || '' : '';
      if (bodyText.includes('\u5f53\u524d\u767b\u5f55\u8d26\u6237')) return false;
      const nodes = Array.from(document.body.querySelectorAll('*'))
        .filter(isVisible)
        .map((el) => {
          const rect = el.getBoundingClientRect();
          const text = (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim();
          return { el, text, left: rect.left, top: rect.top, right: rect.right, width: rect.width, height: rect.height, area: rect.width * rect.height };
        })
        .filter((x) => x.text && x.text.length <= 120);
      const candidates = nodes
        .filter((x) => (/\bID[:\uff1a]\s*\d{5,}/.test(x.text) || /\u5343\u5dddID/.test(x.text)) && x.left > window.innerWidth * 0.55 && x.top < 120)
        .sort((a, b) => (a.area - b.area) || (b.left - a.left));
      const target = candidates[0];
      if (!target) return false;
      const clickable = target.el.closest('[role="button"],button,[class*="dropdown"],[class*="avatar"],[class*="account"],[class*="user"]') || target.el;
      clickable.dispatchEvent(new MouseEvent('mouseover', { bubbles: true, cancelable: true, view: window }));
      clickable.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true, view: window }));
      clickable.dispatchEvent(new MouseEvent('mouseup', { bubbles: true, cancelable: true, view: window }));
      clickable.click();
      return true;
    }
    """
    try:
        opened = await page.evaluate(script)
        if opened:
            await page.wait_for_timeout(500)
    except Exception:
        return


def merge_fields(*items: dict[str, Any]) -> dict[str, str]:
    result: dict[str, str] = {}
    keys = (
        "account_name",
        "advertiser_id",
        "aavid",
        "shop_name",
        "total_cost",
        "net_roi",
        "net_gmv",
        "net_orders",
        "account_balance",
    )
    for item in items:
        for key in keys:
            value = item.get(key) if isinstance(item, dict) else ""
            if value not in (None, "", [], {}) and not result.get(key):
                if key == "account_name":
                    cleaned_name = clean_account_name(value)
                    if not cleaned_name:
                        continue
                    result[key] = cleaned_name
                elif key == "net_orders":
                    orders = integer_metric_value(value)
                    if orders:
                        result[key] = orders
                elif key in {"total_cost", "net_roi", "net_gmv", "net_orders", "account_balance"}:
                    result[key] = clean_metric_value(value)
                else:
                    result[key] = str(value)
    return result


async def storage_fields(page) -> dict[str, str]:
    script = """
    () => {
      const dump = {};
      for (const storeName of ['localStorage', 'sessionStorage']) {
        const store = window[storeName];
        for (let i = 0; i < store.length; i += 1) {
          const key = store.key(i);
          const value = store.getItem(key);
          if (/account|advertiser|aavid|shop|user|profile|qianchuan|metric|cost|roi/i.test(key + ' ' + value)) {
            dump[storeName + '.' + key] = value;
          }
        }
      }
      dump.initialState = window.__INITIAL_STATE__ || window.__initialState || window.__NEXT_DATA__ || null;
      return dump;
    }
    """
    try:
        value = await page.evaluate(script)
    except Exception:
        return {}
    candidate = find_account_candidates(value).get("fields") or {}
    text = json.dumps(value, ensure_ascii=False)
    candidate.setdefault("advertiser_id", regex_first(text, r"(?:advertiser[_-]?id|account[_-]?id|adv[_-]?id)[\"':\s]+(\d{5,})"))
    candidate.setdefault("aavid", regex_first(text, r"aavid[\"':\s]+(\d{5,})"))
    return {k: str(v) for k, v in candidate.items() if v}


async def analyze_qianchuan_page(page, network_fields: dict | None = None, remembered_choices: list[dict] | None = None) -> dict:
    url = page.url
    parsed = urlparse(url)
    aavid = parse_aavid(url)
    title = await page.title()
    await reveal_account_menu(page)
    body = ""
    try:
        body = await page.locator("body").inner_text(timeout=4000)
    except Exception:
        pass

    choices = extract_account_choices(body)
    remembered_choices = remembered_choices or []
    matched_choice = next((x for x in remembered_choices + choices if aavid and str(x.get("aavid") or x.get("advertiser_id")) == aavid), {})

    text_metrics = extract_metrics(body)
    dom_fields = await dom_visible_fields(page)
    dom_account_name = dom_fields.get("account_name", "")
    visible_account_name = dom_account_name if not is_bad_account_name(dom_account_name) else extract_visible_account_name(body, aavid)
    visible_fields = {"account_name": visible_account_name, **{k: v for k, v in dom_fields.items() if k != "account_name"}, **text_metrics}
    storage = await storage_fields(page)
    url_fields = {"aavid": aavid, "advertiser_id": aavid} if aavid else {}
    # Visible page text wins. API payloads often contain nested metric objects
    # or rounded values, while the user expects exactly what Qianchuan shows.
    merged = merge_fields(visible_fields, matched_choice, url_fields, storage, network_fields or {})
    if not merged.get("account_name") and merged.get("shop_name"):
        fallback_name = clean_account_name(merged.get("shop_name"))
        if fallback_name:
            merged["account_name"] = fallback_name

    # Important: Qianchuan successful login URL includes from_qc_login=1.
    # Judge /home?aavid=... as logged in before generic login keyword checks.
    is_home = bool(aavid and parsed.path.rstrip("/") == "/home") or ("\u6570\u636e\u6982\u89c8" in body and "\u8d26\u6237\u6574\u4f53\u6d88\u8017" in body)
    if is_home:
        return {
            "status": "logged_in",
            "adapter_status": "ok" if merged.get("aavid") else "partial",
            "message": "\u5343\u5ddd\u9996\u9875\u8bc6\u522b\u6210\u529f",
            "page_url": url,
            "page_title": title,
            "qianchuan": {
                "account_name": merged.get("account_name", ""),
                "advertiser_id": merged.get("advertiser_id", ""),
                "aavid": merged.get("aavid", ""),
                "shop_name": merged.get("shop_name", ""),
                "total_cost": merged.get("total_cost", ""),
                "net_roi": merged.get("net_roi", ""),
                "net_gmv": merged.get("net_gmv", ""),
                "net_orders": merged.get("net_orders", ""),
                "account_balance": merged.get("account_balance", ""),
                "source": "qianchuan_home",
                "page_url": url,
                "page_title": title,
                "last_fetch_at": now_str(),
            },
            "account_choices": choices,
        }

    if "\u9009\u62e9\u8d26\u6237" in body and choices:
        return {
            "status": "account_select",
            "adapter_status": "waiting_account_select",
            "message": "\u5df2\u767b\u5f55\uff0c\u7b49\u5f85\u9009\u62e9\u5343\u5ddd\u8d26\u6237",
            "page_url": url,
            "page_title": title,
            "account_choices": choices,
        }

    low_text = f"{url} {title} {body}".lower()
    if "passport" in low_text or re.search(r"(^|[/?#&])login([=&/#]|$)", low_text) or "\u626b\u7801\u767b\u5f55" in body or "\u8bf7\u8f93\u5165\u624b\u673a\u53f7" in body:
        return {
            "status": "login_required",
            "adapter_status": "unknown",
            "message": "\u7b49\u5f85\u4eba\u5de5\u767b\u5f55\u5343\u5ddd",
            "page_url": url,
            "page_title": title,
        }

    if any(word in body for word in ("\u9a8c\u8bc1\u7801", "\u5b89\u5168\u9a8c\u8bc1", "\u98ce\u63a7", "\u9a8c\u8bc1\u8eab\u4efd")) or "captcha" in low_text:
        return {
            "status": "need_manual_verify",
            "adapter_status": "unknown",
            "message": "\u7b49\u5f85\u4eba\u5de5\u5b8c\u6210\u9a8c\u8bc1",
            "page_url": url,
            "page_title": title,
        }

    return {
        "status": "unknown",
        "adapter_status": "unknown",
        "message": "\u6682\u672a\u8bc6\u522b\u5230\u5343\u5ddd\u767b\u5f55\u6210\u529f\u9875",
        "page_url": url,
        "page_title": title,
        "account_choices": choices,
        "qianchuan": merge_fields(visible_fields, matched_choice, url_fields, storage, network_fields or {}),
    }


def regex_first(text: str, pattern: str) -> str:
    match = re.search(pattern, text or "", re.I)
    return match.group(1) if match else ""


