#!/usr/bin/env python3
"""새로 올라온 딜을 텔레그램 채널에 자동으로 올린다.

    python3 collector/telegram_post.py            # 실제 전송
    python3 collector/telegram_post.py --dry-run  # 보낼 글만 출력

환경변수 (GitHub → Settings → Secrets and variables → Actions):
    TELEGRAM_BOT_TOKEN   @BotFather 가 준 봇 토큰 (필수, 없으면 아무것도 하지 않음)
    TELEGRAM_CHANNEL     채널 아이디, 기본값 @ssagaesa (봇이 채널 관리자여야 함)
    TELEGRAM_MAX_PER_RUN 한 번에 올릴 최대 개수, 기본 5

이미 올린 딜은 data/telegram_posted.json 에 기록해 두 번 올리지 않는다.
처음 실행할 때는 지금 사이트에 있는 딜을 전부 "이미 본 것"으로 표시하고
가장 좋은 몇 개만 올린다 (채널이 수백 개 글로 도배되지 않도록).
"""
from __future__ import annotations

import argparse
import html
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEALS_PATH = os.path.join(ROOT, "data", "deals.json")
STATE_PATH = os.path.join(ROOT, "data", "telegram_posted.json")
CONFIG_PATH = os.path.join(ROOT, "config", "site.json")

API = "https://api.telegram.org/bot{token}/{method}"
FRESH_HOURS = 12          # 이보다 오래된 딜은 새 소식이 아니므로 올리지 않는다
FIRST_RUN_POSTS = 3       # 첫 실행 때 올릴 개수
POST_GAP_SECONDS = 3.0    # 채널당 분당 20개 제한을 넉넉히 지킨다
CAPTION_LIMIT = 1024      # 사진 캡션 최대 길이
PHOTO_HOSTS = ("m.media-amazon.com", "images-na.ssl-images-amazon.com")  # 다른 채널의 사진은 다시 올리지 않는다

DISCLOSURE = ("#광고 · 싸게사는 Amazon Associate로서 적격 구매 시 수수료를 받습니다.\n"
              "As an Amazon Associate we earn from qualifying purchases.")


def _load(path: str, default: Any) -> Any:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def _parse(value: Any) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def _money(value: Any) -> str:
    try:
        return f"${float(value):,.2f}"
    except (TypeError, ValueError):
        return ""


def _korean_name(deal: Dict[str, Any]) -> str:
    """'청바지 · 코드 ZF7QN3Z5' → '청바지' (없으면 빈 문자열)."""
    first = str(deal.get("card_line") or "").split("·")[0].strip()
    return "" if first.startswith("코드") else first


def build_caption(deal: Dict[str, Any]) -> str:
    """한국어 한 줄 + 영어 한 줄 형식의 채널 글 (HTML)."""
    esc = html.escape
    name = _korean_name(deal)
    try:
        pct = int(float(deal.get("discount_pct") or 0))
    except (TypeError, ValueError):
        pct = 0
    code = str(deal.get("promo_code") or "").strip()

    if name and pct:
        headline = f"{name} {pct}% 할인"
    elif name:
        headline = f"{name} 특가"
    elif pct:
        headline = f"오늘의 핫딜 {pct}% 할인"
    else:
        headline = "오늘의 핫딜"
    title = str(deal.get("title") or "").strip()
    if len(title) > 110:
        title = title[:107].rstrip() + "…"

    lines = [f"🔥 <b>{esc(headline)}</b>", esc(title), ""]
    price, was = _money(deal.get("price")), _money(deal.get("list_price"))
    if price and was and pct:
        lines.append(f"💰 <b>{price}</b>  (정가 Was {was} · {pct}% OFF)")
    elif price:
        lines.append(f"💰 <b>{price}</b>")
    if code:
        lines += [f"🎟 코드 Code: <code>{esc(code)}</code>",
                  "아마존 결제 화면에서 코드를 입력하세요",
                  "Enter the code at Amazon checkout"]
    lines += ["", DISCLOSURE]
    return "\n".join(lines)[:CAPTION_LIMIT]


def build_buttons(deal: Dict[str, Any], domain: str) -> Dict[str, Any]:
    rows = [[{"text": "🛒 아마존에서 보기 · View on Amazon", "url": deal["buy_url"]}]]
    if domain and deal.get("slug"):
        rows.append([{"text": "더 많은 딜 · More deals", "url": f"{domain.rstrip('/')}/d/{deal['slug']}"}])
    return {"inline_keyboard": rows}


def _score(deal: Dict[str, Any]) -> tuple:
    try:
        pct = float(deal.get("discount_pct") or 0)
    except (TypeError, ValueError):
        pct = 0.0
    return (1 if str(deal.get("promo_code") or "").strip() else 0, pct, str(deal.get("first_seen") or ""))


def pick(deals: List[Dict[str, Any]], state: Dict[str, Any], limit: int,
         now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """Deals to post this run, best first. Marks everything it looked at as seen."""
    now = now or datetime.now(timezone.utc)
    seen: Dict[str, str] = state.setdefault("ids", {})
    stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    live = [d for d in deals if d.get("id") and d.get("buy_url") and not d.get("expired")]
    fresh = [d for d in live if d["id"] not in seen]
    first_run = not state.get("seeded")
    if first_run:
        limit = min(limit, FIRST_RUN_POSTS)
    else:
        cutoff = now - timedelta(hours=FRESH_HOURS)
        fresh = [d for d in fresh if (_parse(d.get("first_seen")) or now) >= cutoff]
    chosen = sorted(fresh, key=_score, reverse=True)[:max(0, limit)]
    chosen_ids = {d["id"] for d in chosen}
    for d in live:  # anything not chosen now is old news by the next run
        if d["id"] not in seen and d["id"] not in chosen_ids:
            seen[d["id"]] = "skipped " + stamp
    state["seeded"] = True
    return chosen


def _call(token: str, method: str, payload: Dict[str, Any],
          opener: Callable[..., Any] = urllib.request.urlopen) -> Dict[str, Any]:
    req = urllib.request.Request(
        API.format(token=token, method=method),
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"})
    try:
        with opener(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        try:
            return json.loads(err.read().decode("utf-8"))
        except Exception:
            return {"ok": False, "description": f"HTTP {err.code}"}
    except Exception as err:  # network trouble: never echo the token-bearing URL
        return {"ok": False, "description": err.__class__.__name__}


def send(token: str, channel: str, deal: Dict[str, Any], domain: str,
         opener: Callable[..., Any] = urllib.request.urlopen) -> Dict[str, Any]:
    caption, buttons = build_caption(deal), build_buttons(deal, domain)
    image = str(deal.get("image") or "")
    if any(f"//{host}/" in image for host in PHOTO_HOSTS):
        result = _call(token, "sendPhoto", {"chat_id": channel, "photo": image, "caption": caption,
                                            "parse_mode": "HTML", "reply_markup": buttons}, opener)
        if result.get("ok") or result.get("error_code") == 429:
            return result
    return _call(token, "sendMessage", {"chat_id": channel, "text": caption, "parse_mode": "HTML",
                                        "reply_markup": buttons,
                                        "link_preview_options": {"is_disabled": True}}, opener)


def run(dry_run: bool = False, opener: Callable[..., Any] = urllib.request.urlopen,
        sleep: Callable[[float], None] = time.sleep, log: Callable[[str], None] = print,
        deals_path: str = DEALS_PATH, state_path: str = STATE_PATH) -> int:
    token = (os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip()
    channel = (os.environ.get("TELEGRAM_CHANNEL") or "").strip() or "@ssagaesa"
    if not token and not dry_run:
        log("telegram: skipped (TELEGRAM_BOT_TOKEN not set)")
        return 0
    try:
        limit = max(0, int(os.environ.get("TELEGRAM_MAX_PER_RUN") or 5))
    except ValueError:
        limit = 5
    deals = (_load(deals_path, {}) or {}).get("deals") or []
    domain = str((_load(CONFIG_PATH, {}) or {}).get("domain") or "")
    state = _load(state_path, {}) or {}
    chosen = pick(deals, state, limit)
    posted = 0
    for index, deal in enumerate(chosen):
        if dry_run:
            log("-" * 40 + "\n" + build_caption(deal) + "\n[" + deal["buy_url"] + "]")
            continue
        if index:
            sleep(POST_GAP_SECONDS)
        result = send(token, channel, deal, domain, opener)
        if result.get("ok"):
            state["ids"][deal["id"]] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            posted += 1
        else:
            log(f"telegram: stopped — {result.get('description', 'unknown error')}")
            break  # the rest stay unposted and are retried next run while still fresh
    if dry_run:
        log(f"telegram: dry run, {len(chosen)} deals would be posted to {channel}")
        return 0
    # keep the record small: ids of deals still on the board, plus the newest 2,000
    live_ids = {d.get("id") for d in deals}
    ids = state.get("ids", {})
    if len(ids) > 2000:
        keep = sorted(ids.items(), key=lambda kv: kv[1].split(" ")[-1], reverse=True)[:2000]
        state["ids"] = {k: v for k, v in ids.items() if k in live_ids or (k, v) in keep}
    with open(state_path, "w", encoding="utf-8") as fh:
        json.dump(state, fh, ensure_ascii=False, indent=1, sort_keys=True)
        fh.write("\n")
    log(f"telegram: posted {posted} of {len(chosen)} new deals to {channel}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--dry-run", action="store_true", help="print the posts instead of sending them")
    sys.exit(run(dry_run=parser.parse_args().dry_run))
