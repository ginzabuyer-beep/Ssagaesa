"""Optional AI enrichment pass (OpenAI-compatible Chat Completions API).

Rewrites messy marketplace titles, writes a Korean one-line summary, confirms the
category and drafts a ready-to-post Threads promo snippet. Everything is optional:
without OPENAI_API_KEY the collector keeps the rule-based output (collector/korean.py),
and any API failure degrades to that same result.
"""

from __future__ import annotations

import hashlib
import json
import os
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, List, Tuple

DEFAULT_MODEL = "gpt-4o-mini"
DEFAULT_BASE_URL = "https://api.openai.com/v1"
BATCH = 8

SYSTEM_PROMPT = (
    "You are the Korean editor of 싸게사 (ssagaesa.com), a Korean-language site that "
    "curates US Amazon deals for Korean shoppers. You receive raw English deal-feed items "
    "and return clean listing copy. Never invent prices, discounts, specs, brands or promo "
    "codes: use only what the item text and fields state. Amazon product names stay in "
    "English. Reply with JSON only."
)

USER_TEMPLATE = """Normalize these deals for Korean shoppers browsing on mobile.

For each item return:
- "i": the index, unchanged (integer)
- "title": English product name only, max 90 characters: brand + model + key spec.
  Strip price text, shipping text, promo-code text, store names, "w/ Prime" and deal words.
- "summary_ko": Korean, 1-2 short sentences (max 100 characters total), 해요체.
  Say what the product is and why the price is good, using only the given facts.
  Example: "초슬림 보조배터리예요. 정가 $59에서 $29.99로 내려 49% 저렴해요."
- "category": exactly one of {categories}
- "tags_ko": up to 3 Korean keywords (e.g. "보조배터리", "아이폰", "무선충전")
- "threads_post": Korean Threads promo snippet, 4-6 short lines, no markdown:
  line 1 = "{brand}에서 찾은 오늘의 아마존 특가 🏷️", then the English product name,
  then price line using the given price/list price/discount, then the promo code line
  when a code exists, then "{domain}/d/{slug}" and the hashtags #아마존핫딜 #직구 #핫딜 #할인.
  Keep it under 280 characters and never add claims that are not in the item.

Items:
{items}"""


def _key(deal: Dict[str, Any]) -> str:
    basis = f"{deal.get('title','')}|{deal.get('description','')}|{deal.get('price','')}"
    return hashlib.sha1(basis.encode("utf-8")).hexdigest()[:16]


def _post(url: str, api_key: str, payload: Dict[str, Any], timeout: int = 60) -> Dict[str, Any]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def enrich(
    deals: List[Dict[str, Any]],
    categories: List[str],
    cache: Dict[str, Any],
    limit: int = 40,
    brand: str = "싸게사",
    domain: str = "ssagaesa.com",
    log: Callable[[str], None] = print,
) -> Tuple[int, List[str]]:
    """Enrich up to `limit` deals. Returns (count_enriched, warnings)."""
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    warnings: List[str] = []
    if not api_key:
        log("  AI 보강 건너뜀: OPENAI_API_KEY 없음 (규칙 기반 한국어 문구 유지).")
        return 0, ["no_api_key"]

    model = os.environ.get("OPENAI_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL
    base = os.environ.get("OPENAI_BASE_URL", DEFAULT_BASE_URL).rstrip("/")
    endpoint = f"{base}/chat/completions"

    pending = [d for d in deals if _key(d) not in cache][:limit]
    if not pending:
        log("  AI 보강: 새로 처리할 딜이 없습니다.")
        return 0, warnings

    enriched = 0
    for start in range(0, len(pending), BATCH):
        chunk = pending[start : start + BATCH]
        items = [
            {
                "i": i,
                "title": d.get("title", ""),
                "description": (d.get("description") or "")[:400],
                "retailer": d.get("retailer", ""),
                "price": d.get("price"),
                "list_price": d.get("list_price"),
                "discount_pct": d.get("discount_pct"),
                "promo_code": d.get("promo_code"),
                "slug": d.get("slug"),
                "source_category": d.get("source_category") or "",
            }
            for i, d in enumerate(chunk)
        ]
        payload = {
            "model": model,
            "temperature": 0.3,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": USER_TEMPLATE.format(
                        categories=", ".join(categories),
                        items=json.dumps(items, ensure_ascii=False),
                        brand=brand,
                        domain=domain,
                    ),
                },
            ],
        }
        try:
            resp = _post(endpoint, api_key, payload)
            parsed = json.loads(resp["choices"][0]["message"]["content"])
        except urllib.error.HTTPError as exc:
            body = ""
            try:
                body = exc.read().decode("utf-8", "replace")[:300]
            except Exception:  # noqa: BLE001 - diagnostics only
                pass
            warnings.append(f"ai http {exc.code}: {body.strip() or exc.reason}")
            log(f"  AI 보강 실패 (HTTP {exc.code}); 규칙 기반 문구를 유지합니다.")
            break
        except (urllib.error.URLError, KeyError, IndexError, json.JSONDecodeError, TimeoutError) as exc:
            warnings.append(f"ai error: {exc.__class__.__name__}: {exc}")
            log(f"  AI 보강 실패 ({exc.__class__.__name__}); 규칙 기반 문구를 유지합니다.")
            break

        results = parsed.get("items") or parsed.get("results") or []
        by_index = {int(r.get("i", -1)): r for r in results if isinstance(r, dict)}
        for i, deal in enumerate(chunk):
            res = by_index.get(i)
            if not res:
                continue
            title = (res.get("title") or "").strip()
            summary = (res.get("summary_ko") or "").strip()
            category = (res.get("category") or "").strip()
            tags = res.get("tags_ko") or res.get("tags") or []
            post = (res.get("threads_post") or "").strip()

            if 8 <= len(title) <= 120:
                deal["title"] = title
                deal["slug"] = f"{_slug(title)}-{deal['id'][:4]}"
            if 10 <= len(summary) <= 220:
                deal["summary_ko"] = summary
            if category in categories:
                deal["category"] = category
            if isinstance(tags, list) and tags:
                deal["tags_ko"] = [str(t)[:20] for t in tags][:3]
            if 40 <= len(post) <= 400:
                deal["threads_post"] = post

            deal["enriched_by"] = "openai"
            cache[_key(deal)] = {
                "title": deal["title"],
                "summary_ko": deal.get("summary_ko"),
                "threads_post": deal.get("threads_post"),
                "category": deal.get("category"),
                "tags_ko": deal.get("tags_ko", []),
                "model": model,
            }
            enriched += 1
        log(f"  AI 보강 {enriched}/{len(pending)} …")

    return enriched, warnings


def _slug(text: str) -> str:
    import re

    text = text.encode("ascii", "ignore").decode("ascii").lower()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return text[:60].rstrip("-") or "deal"


def load_cache(path: str) -> Dict[str, Any]:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_cache(path: str, cache: Dict[str, Any]) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(cache, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
