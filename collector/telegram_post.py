#!/usr/bin/env python3
"""새로 올라온 딜을 텔레그램 채널에 자동으로 올린다.

    python3 collector/telegram_post.py            # 실제 전송
    python3 collector/telegram_post.py --dry-run  # 보낼 글만 출력

환경변수 (GitHub → Settings → Secrets and variables → Actions):
    TELEGRAM_BOT_TOKEN   @BotFather 가 준 봇 토큰 (필수, 없으면 아무것도 하지 않음)
    TELEGRAM_CHANNEL     채널 아이디, 기본값 @ssagaesa (봇이 채널 관리자여야 함)
    TELEGRAM_MAX_PER_RUN 한 번에 올릴 최대 개수, 기본 5
    TELEGRAM_BATCH_GAP_MINUTES 묶음 사이 최소 간격(분), 기본 40 → 수집이 45~60분마다 돌 때 매번 한 묶음
    TELEGRAM_MAX_PER_DAY 하루(24시간) 총량 제한, 기본 0(없음). 값을 주면 조용한 시간을 뺀
                         나머지 시간에 고르게 나눠 한 번에 1개씩 올린다
    TELEGRAM_QUIET_HOURS 올리지 않는 시간대 "시작-끝" (24시간제), 기본 2-6 (새벽 2시~6시)
    TELEGRAM_TIMEZONE    위 시간대의 기준, 기본 America/New_York

조용한 시간에 들어온 딜은 버리지 않고 대기열에 남겨, 아침 6시 이후 수집 때마다
몇 개씩 나눠 올린다 (한꺼번에 쏟아지지 않도록 글 사이 간격도 둔다).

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
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEALS_PATH = os.path.join(ROOT, "data", "deals.json")
STATE_PATH = os.path.join(ROOT, "data", "telegram_posted.json")
CONFIG_PATH = os.path.join(ROOT, "config", "site.json")

API = "https://api.telegram.org/bot{token}/{method}"
FRESH_HOURS = 12          # 이보다 오래된 딜은 새 소식이 아니므로 올리지 않는다
FIRST_RUN_POSTS = 3       # 첫 실행 때 올릴 개수
POST_GAP_SECONDS = 40.0   # 글 사이 간격: 알림이 한꺼번에 울리지 않게 띄운다
CAPTION_LIMIT = 1024      # 사진 캡션 최대 길이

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


def build_caption(deal: Dict[str, Any], domain: str = "") -> str:
    """Channel post in the proven deal-channel layout (HTML):

        $12.98 • was $25.49 • 49% off
        Product title
        코드 Code: ABC123          (tap to copy)
        결제 화면에서 코드 입력 · Enter code at checkout
        https://www.amazon.com/dp/...
        더 많은 딜 More deals: https://ssagaesa.com
        #광고 #ad
    """
    esc = html.escape
    try:
        pct = int(float(deal.get("discount_pct") or 0))
    except (TypeError, ValueError):
        pct = 0
    code = str(deal.get("promo_code") or "").strip()
    price, was = _money(deal.get("price")), _money(deal.get("list_price"))
    if price and deal.get("price_approx"):
        price = "~" + price  # the source hid the cents
    head = f"<b>{price}</b>" if price else "<b>오늘의 핫딜</b>"
    if price and was:
        head += f" • was <s>{was}</s>"
    if pct:
        head += f" • {pct}% off"
    name = _korean_name(deal)
    title = str(deal.get("title") or "").strip()
    if len(title) > 120:
        title = title[:117].rstrip() + "…"
    lines = [head, esc(f"{name} · {title}" if name else title)]
    if code:
        lines += [f"코드 Code: <code>{esc(code)}</code>",
                  "결제 화면에서 코드 입력 · Enter code at checkout"]
    lines.append(esc(str(deal.get("buy_url") or "")))
    if domain:
        lines.append(f"더 많은 딜 More deals: {esc(domain.rstrip('/'))}")
    lines.append("#광고 #ad")
    return "\n".join(lines)[:CAPTION_LIMIT]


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
    waiting = set() if first_run else {d["id"] for d in fresh}
    for d in live:
        # fresh deals that did not fit this run wait for the next one; only what
        # is already old news (or the whole board on the first run) is closed out
        if d["id"] not in seen and d["id"] not in waiting and d not in chosen:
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
         opener: Callable[..., Any] = urllib.request.urlopen,
         sleep: Callable[[float], None] = time.sleep) -> Dict[str, Any]:
    """Post one deal: a photo with the caption, then (for a promo code) a second
    short message holding only the code, so it can be copied with one tap."""
    caption = build_caption(deal, domain)
    image = str(deal.get("amazon_image") or deal.get("image") or "")  # Amazon's own photo first
    result: Dict[str, Any] = {}
    if image.lower().startswith("https://"):
        result = _call(token, "sendPhoto", {"chat_id": channel, "photo": image, "caption": caption,
                                            "parse_mode": "HTML"}, opener)
    if not result.get("ok") and result.get("error_code") != 429:
        # no usable photo (or Telegram could not fetch it): the text still goes out
        result = _call(token, "sendMessage", {"chat_id": channel, "text": caption, "parse_mode": "HTML",
                                              "link_preview_options": {"is_disabled": True}}, opener)
    code = str(deal.get("promo_code") or "").strip()
    if result.get("ok") and code:
        sleep(1.0)
        _call(token, "sendMessage", {"chat_id": channel, "text": f"<code>{html.escape(code)}</code>",
                                     "parse_mode": "HTML", "disable_notification": True}, opener)
    return result


def in_quiet_hours(now: datetime) -> bool:
    """True during the no-posting window (default 2-6 AM US Eastern)."""
    spec = (os.environ.get("TELEGRAM_QUIET_HOURS") or "").strip() or "2-6"
    try:
        start, end = (int(part) % 24 for part in spec.split("-", 1))
        zone = ZoneInfo((os.environ.get("TELEGRAM_TIMEZONE") or "").strip() or "America/New_York")
    except Exception:
        start, end, zone = 2, 6, ZoneInfo("America/New_York")
    hour = now.astimezone(zone).hour
    if start == end:
        return False
    return start <= hour < end if start < end else (hour >= start or hour < end)


def _quiet_length() -> int:
    spec = (os.environ.get("TELEGRAM_QUIET_HOURS") or "").strip() or "2-6"
    try:
        start, end = (int(part) % 24 for part in spec.split("-", 1))
    except Exception:
        start, end = 2, 6
    return (end - start) % 24


def daily_allowance(state: Dict[str, Any], per_day: int, now: datetime) -> int:
    """How many posts the daily pace allows right now: 0 or 1.

    The day's posts are spread evenly over the hours outside the quiet window
    (5 a day with a 2-6 AM pause is one about every 4 hours), so a run posts
    one deal when enough time has passed since the last and the last 24 hours
    are still under the cap.
    """
    sent = [t for t in (_parse(v) for v in state.get("sent", [])) if t]
    recent = [t for t in sent if t > now - timedelta(hours=24)]
    if len(recent) >= per_day:
        return 0
    gap = timedelta(hours=(24 - _quiet_length()) / per_day) * 0.9  # collections run a little late or early
    if recent and now - max(recent) < gap:
        return 0
    return 1


def run(dry_run: bool = False, opener: Callable[..., Any] = urllib.request.urlopen,
        sleep: Callable[[float], None] = time.sleep, log: Callable[[str], None] = print,
        deals_path: str = DEALS_PATH, state_path: str = STATE_PATH,
        now: Optional[datetime] = None) -> int:
    token = (os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip()
    channel = (os.environ.get("TELEGRAM_CHANNEL") or "").strip() or "@ssagaesa"
    now = now or datetime.now(timezone.utc)
    if not token and not dry_run:
        log("telegram: skipped (TELEGRAM_BOT_TOKEN not set)")
        return 0
    if in_quiet_hours(now) and not dry_run:
        log("telegram: quiet hours, new deals wait for the morning")
        return 0
    try:
        limit = max(0, int(os.environ.get("TELEGRAM_MAX_PER_RUN") or 5))
    except ValueError:
        limit = 5
    deals = (_load(deals_path, {}) or {}).get("deals") or []
    domain = str((_load(CONFIG_PATH, {}) or {}).get("domain") or "")
    state = _load(state_path, {}) or {}
    try:
        per_day = max(0, int(os.environ.get("TELEGRAM_MAX_PER_DAY") or 0))
    except ValueError:
        per_day = 0
    try:
        batch_gap = max(0, int(os.environ.get("TELEGRAM_BATCH_GAP_MINUTES") or 40))
    except ValueError:
        batch_gap = 40
    sent = [t for t in (_parse(v) for v in state.get("sent", [])) if t]
    if not per_day and sent and now - max(sent) < timedelta(minutes=batch_gap) and not dry_run:
        log("telegram: last batch went out under an hour ago, waiting")
        return 0
    if per_day:
        limit = daily_allowance(state, per_day, now)
        if not limit and not dry_run:
            log("telegram: on pace for the day, nothing to post this run")
            return 0
        limit = limit or 1  # a dry run still shows what would go next
    chosen = pick(deals, state, limit, now=now)
    posted = 0
    for index, deal in enumerate(chosen):
        if dry_run:
            log("-" * 40 + "\n" + build_caption(deal, domain) + "\n[photo: " + str(deal.get("amazon_image") or deal.get("image") or "-")[:70] + "]")
            continue
        if index:
            sleep(POST_GAP_SECONDS)
        result = send(token, channel, deal, domain, opener, sleep)
        if result.get("ok"):
            stamp = (now + timedelta(seconds=index)).strftime("%Y-%m-%dT%H:%M:%SZ")
            state["ids"][deal["id"]] = stamp
            state["sent"] = [t for t in state.get("sent", [])
                             if (_parse(t) or now) > now - timedelta(hours=48)] + [stamp]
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
