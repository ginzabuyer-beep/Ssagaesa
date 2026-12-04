#!/usr/bin/env python3
"""싸게사 · SSAGAESA — 오늘의 베스트 딜 이메일 (daily digest sender).

Reads the collected board (`data/deals.json`) and mails the day's best deals to
the subscribers on the Resend list:

    python3 collector/send_daily_digest.py --preview-html data/digest-preview.html
    python3 collector/send_daily_digest.py --dry-run
    RESEND_API_KEY=re_... RESEND_SEGMENT_ID=... python3 collector/send_daily_digest.py --send

Every card in the mail is $20+ and links to Amazon with our own Associates tag.
Sending uses Resend Broadcasts, so Resend's own one-click unsubscribe link
(`{{{RESEND_UNSUBSCRIBE_URL}}}`) is in the footer of every mail.

Environment:
    RESEND_API_KEY     re_... (required to send)
    RESEND_SEGMENT_ID  segment (formerly audience) to broadcast to
    RESEND_AUDIENCE_ID legacy fallback for RESEND_SEGMENT_ID
    RESEND_FROM        default: 싸게사 <deals@ssagaesa.com>
    SITE_URL           default: https://ssagaesa.com
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import normalize  # noqa: E402

CONFIG_PATH = os.path.join(ROOT, "config", "site.json")
DEALS_PATH = os.path.join(ROOT, "data", "deals.json")
API_BASE = "https://api.resend.com"
DEFAULT_FROM = "싸게사 <deals@ssagaesa.com>"
DEFAULT_SITE = "https://ssagaesa.com"
MIN_PRICE = 20.0

_SIGNAL_RANK = {
    "lowest_ever": 5,
    "recent_low": 4,
    "below_average": 3,
    "history": 2,
    "discount": 1,
}


def load_json(path: str, default: Any) -> Any:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def config() -> Dict[str, Any]:
    return load_json(CONFIG_PATH, {})


def min_price(cfg: Dict[str, Any]) -> float:
    try:
        value = float((cfg.get("collector") or {}).get("min_price") or 0)
    except (TypeError, ValueError):
        value = 0
    return value if value > 0 else MIN_PRICE


def site_url(cfg: Optional[Dict[str, Any]] = None) -> str:
    return (os.environ.get("SITE_URL") or (cfg or {}).get("domain") or DEFAULT_SITE).rstrip("/")


def _price(value: Any) -> Optional[float]:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _tagged(deal: Dict[str, Any], tag: str) -> str:
    """The deal's Amazon link, rebuilt with only our Associates tag."""
    url = deal.get("buy_url") or deal.get("url") or ""
    if not url.startswith("http"):
        return ""
    if "amazon." in url and tag:
        url = normalize.merge_amazon_tag(url, tag)
    return url


def _carries_tag(url: str, tag: str) -> bool:
    return bool(url) and bool(tag) and f"tag={tag}" in url


def select_deals(deals: List[Dict[str, Any]], tag: str, floor: float = MIN_PRICE,
                 code_limit: int = 6, drop_limit: int = 6) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Pick the mail's promo-code deals and verified price drops.

    Every pick is a live Amazon card at or above the price floor whose link
    carries our Associates tag. Code deals rank by discount, then recency;
    price drops rank by the strength of their price evidence.
    """
    eligible: List[Dict[str, Any]] = []
    for deal in deals or []:
        if deal.get("expired"):
            continue
        price = _price(deal.get("price"))
        if price is None or price < floor:
            continue
        url = _tagged(deal, tag)
        if not _carries_tag(url, tag):
            continue
        copy = dict(deal)
        copy["buy_url"] = url
        eligible.append(copy)

    def newest(deal: Dict[str, Any]) -> str:
        return str(deal.get("published_at") or "")

    codes = [d for d in eligible if str(d.get("promo_code") or "").strip()]
    codes.sort(key=lambda d: (int(d.get("discount_pct") or 0), newest(d)), reverse=True)

    drops = [d for d in eligible if not str(d.get("promo_code") or "").strip()
             and (d.get("deal_kind") == "drop" or d.get("price_signal") or d.get("list_price"))]
    drops.sort(key=lambda d: (_SIGNAL_RANK.get(str(d.get("price_signal") or "discount"), 1),
                              int(d.get("discount_pct") or 0), newest(d)), reverse=True)

    seen = set()
    picked_codes: List[Dict[str, Any]] = []
    for deal in codes:
        key = deal.get("asin") or deal.get("id")
        if key in seen:
            continue
        seen.add(key)
        picked_codes.append(deal)
        if len(picked_codes) >= code_limit:
            break

    picked_drops: List[Dict[str, Any]] = []
    for deal in drops:
        key = deal.get("asin") or deal.get("id")
        if key in seen:
            continue
        seen.add(key)
        picked_drops.append(deal)
        if len(picked_drops) >= drop_limit:
            break
    return picked_codes, picked_drops


def money(value: Any) -> str:
    price = _price(value)
    if price is None:
        return ""
    if price == int(price):
        return f"${int(price):,}"
    return f"${price:,.2f}"


def subject_line(codes: List[Dict[str, Any]], drops: List[Dict[str, Any]],
                 on: Optional[date] = None) -> str:
    day = on or datetime.now().date()
    count = len(codes) + len(drops)
    return f"싸게사 오늘의 베스트 딜 {count}개 · {day.month}월 {day.day}일"


def _card(deal: Dict[str, Any], site: str, kind: str) -> str:
    title = html.escape(str(deal.get("title") or "딜"))
    url = html.escape(str(deal.get("buy_url") or site), quote=True)
    price = money(deal.get("price"))
    was = money(deal.get("list_price"))
    pct = deal.get("discount_pct")
    code = html.escape(str(deal.get("promo_code") or "").strip())
    summary_text = str(deal.get("card_line") or deal.get("summary_ko") or "")
    # the card line sometimes ends with the code ("프로젝터 · 코드 GBZRNBLU");
    # the mail already shows the code as its own chip
    if code:
        summary_text = re.split(r"\s*[·|]\s*코드", summary_text, maxsplit=1)[0]
    summary = html.escape(summary_text.strip())
    image = str(deal.get("image") or "")
    if image and image.lower().startswith(("http://", "https://")):
        image_cell = (
            f'<td width="92" valign="top" style="padding:0 12px 0 0;">'
            f'<a href="{url}" target="_blank" style="text-decoration:none;">'
            f'<img src="{html.escape(image, quote=True)}" width="92" height="92" alt="" '
            f'style="display:block;width:92px;height:92px;object-fit:contain;border:1px solid #e8eaef;'
            f'border-radius:10px;background:#ffffff;" /></a></td>'
        )
    else:
        image_cell = ""
    badge = ""
    if kind == "code" and code:
        badge = (
            f'<div style="margin-top:8px;"><span style="display:inline-block;padding:4px 9px;'
            f'border-radius:7px;background:#fff1ed;color:#c92c12;font-size:13px;font-weight:800;'
            f'letter-spacing:.03em;">코드 {code}</span></div>'
        )
    elif kind == "drop":
        label = {
            "lowest_ever": "역대 최저가",
            "recent_low": "최근 최저가",
            "below_average": "평균 대비 인하",
            "history": "가격 추적 인하",
        }.get(str(deal.get("price_signal") or ""), "가격 인하")
        badge = (
            f'<div style="margin-top:8px;"><span style="display:inline-block;padding:4px 9px;'
            f'border-radius:7px;background:#e7f7f0;color:#0e7a55;font-size:12px;font-weight:800;">'
            f'{html.escape(label)}</span></div>'
        )
    pct_html = f'<span style="color:#c92c12;font-size:13px;font-weight:800;">-{int(pct)}%</span>' if pct else ""
    was_html = f'<span style="color:#8b919d;font-size:13px;text-decoration:line-through;">{was}</span>' if was else ""
    summary_html = f'<div style="margin-top:4px;color:#8b919d;font-size:12px;line-height:1.5;">{summary}</div>' if summary else ""
    return (
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
        'style="border:1px solid #e8eaef;border-radius:14px;margin:0 0 12px;background:#ffffff;">'
        '<tr><td style="padding:14px;">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>'
        f'{image_cell}'
        '<td valign="top">'
        f'<a href="{url}" target="_blank" style="color:#0f1115;font-size:15px;font-weight:700;'
        f'line-height:1.4;text-decoration:none;">{title}</a>'
        f'{summary_html}'
        '<div style="margin-top:8px;">'
        f'<span style="color:#0f1115;font-size:19px;font-weight:800;">{price}</span> '
        f'<span style="margin-left:5px;">{was_html}</span> '
        f'<span style="margin-left:5px;">{pct_html}</span>'
        '</div>'
        f'{badge}'
        '</td></tr></table>'
        '<div style="margin-top:12px;">'
        f'<a href="{url}" target="_blank" style="display:inline-block;padding:10px 16px;border-radius:10px;'
        'background:#ff3b1f;color:#ffffff;font-size:13px;font-weight:800;text-decoration:none;">'
        '아마존에서 보기 →</a>'
        '</div>'
        '</td></tr></table>'
    )


def render_html(codes: List[Dict[str, Any]], drops: List[Dict[str, Any]],
                cfg: Optional[Dict[str, Any]] = None, on: Optional[date] = None) -> str:
    """Responsive HTML body for the daily digest (inline styles, 640px column)."""
    cfg = cfg or config()
    site = site_url(cfg)
    day = on or datetime.now().date()
    date_label = f"{day.month}월 {day.day}일"
    total = len(codes) + len(drops)

    parts: List[str] = []
    parts.append(
        '<!doctype html><html lang="ko"><head><meta charset="utf-8" />'
        '<meta name="viewport" content="width=device-width, initial-scale=1" />'
        f'<title>{html.escape(subject_line(codes, drops, day))}</title></head>'
        '<body style="margin:0;padding:0;background:#f5f6f8;">'
        '<div style="display:none;max-height:0;overflow:hidden;opacity:0;">'
        f'오늘의 프로모 코드 {len(codes)}개와 최저가 핫딜 {len(drops)}개를 모았어요.</div>'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
        'style="background:#f5f6f8;padding:24px 12px;">'
        '<tr><td align="center">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
        'style="max-width:640px;background:#f5f6f8;font-family:-apple-system,BlinkMacSystemFont,'
        "'Apple SD Gothic Neo','Noto Sans KR',Segoe UI,Roboto,sans-serif;\">"
        '<tr><td style="padding:0 4px 18px;">'
        '<div style="font-size:13px;font-weight:800;color:#ff3b1f;letter-spacing:.02em;">싸게사 · SSAGAESA</div>'
        f'<h1 style="margin:6px 0 0;font-size:24px;line-height:1.3;color:#0f1115;letter-spacing:-.02em;">'
        f'오늘의 베스트 딜 <span style="color:#ff3b1f;">{total}개</span></h1>'
        f'<div style="margin-top:6px;font-size:13px;color:#8b919d;">{date_label} · 아마존 프로모 코드 &amp; 최저가</div>'
        '</td></tr>'
    )
    if codes:
        parts.append(
            '<tr><td style="padding:0 4px 8px;">'
            '<div style="font-size:15px;font-weight:800;color:#0f1115;">🏷️ 프로모 코드</div>'
            '<div style="font-size:12px;color:#8b919d;margin-top:2px;">결제할 때 코드를 입력하면 할인돼요.</div>'
            '</td></tr><tr><td style="padding:0 4px 10px;">'
        )
        parts.extend(_card(deal, site, "code") for deal in codes)
        parts.append("</td></tr>")
    if drops:
        parts.append(
            '<tr><td style="padding:8px 4px;">'
            '<div style="font-size:15px;font-weight:800;color:#0f1115;">📉 최저가 핫딜</div>'
            '<div style="font-size:12px;color:#8b919d;margin-top:2px;">가격 이력으로 확인한 진짜 인하만 모았어요.</div>'
            '</td></tr><tr><td style="padding:0 4px 10px;">'
        )
        parts.extend(_card(deal, site, "drop") for deal in drops)
        parts.append("</td></tr>")
    parts.append(
        '<tr><td style="padding:10px 4px 4px;">'
        f'<a href="{html.escape(site, quote=True)}" target="_blank" style="display:block;text-align:center;'
        'padding:13px 16px;border-radius:12px;background:#0f1115;color:#ffffff;font-size:14px;'
        'font-weight:800;text-decoration:none;">싸게사에서 전체 딜 보기 →</a>'
        '</td></tr>'
        '<tr><td style="padding:18px 4px 0;border-top:1px solid #e8eaef;margin-top:16px;">'
        '<div style="font-size:11.5px;line-height:1.7;color:#8b919d;">'
        '받은 편지함에 매일 아침 도착해요. '
        '<a href="{{{RESEND_UNSUBSCRIBE_URL}}}" style="color:#8b919d;text-decoration:underline;">구독 해지</a>'
        ' · <a href="' + html.escape(site, quote=True) + '/privacy.html" style="color:#8b919d;'
        'text-decoration:underline;">개인정보처리방침</a><br />'
        'As an Amazon Associate, SSAGAESA earns from qualifying purchases.'
        '</div></td></tr>'
        '</table></td></tr></table></body></html>'
    )
    return "".join(parts)


def render_text(codes: List[Dict[str, Any]], drops: List[Dict[str, Any]],
                cfg: Optional[Dict[str, Any]] = None, on: Optional[date] = None) -> str:
    cfg = cfg or config()
    site = site_url(cfg)
    day = on or datetime.now().date()
    lines = [f"싸게사 오늘의 베스트 딜 · {day.month}월 {day.day}일", ""]
    if codes:
        lines.append("[프로모 코드]")
        for deal in codes:
            lines.append(f"- {deal.get('title')} — {money(deal.get('price'))} (코드 {deal.get('promo_code')})")
            lines.append(f"  {deal.get('buy_url')}")
        lines.append("")
    if drops:
        lines.append("[최저가 핫딜]")
        for deal in drops:
            lines.append(f"- {deal.get('title')} — {money(deal.get('price'))}")
            lines.append(f"  {deal.get('buy_url')}")
        lines.append("")
    lines.append(f"전체 딜: {site}")
    lines.append("구독 해지: {{{RESEND_UNSUBSCRIBE_URL}}}")
    return "\n".join(lines)


def _post(path: str, payload: Dict[str, Any], api_key: str, timeout: int = 20) -> Tuple[int, Dict[str, Any]]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        API_BASE + path,
        data=body,
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "ssagaesa-digest/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        try:
            payload = json.loads(exc.read().decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            payload = {}
        return exc.code, payload
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return 0, {"error": {"message": f"{exc.__class__.__name__}: {exc}"}}


def send_broadcast(subject: str, html_body: str, text_body: str,
                   api_key: str, segment_id: str) -> Tuple[int, Dict[str, Any]]:
    """Create and immediately send a Resend broadcast to the segment."""
    return _post("/broadcasts", {
        "segment_id": segment_id,
        "from": os.environ.get("RESEND_FROM") or DEFAULT_FROM,
        "subject": subject,
        "html": html_body,
        "text": text_body,
        "send": True,
    }, api_key)


def send_test(to: str, subject: str, html_body: str, text_body: str,
              api_key: str) -> Tuple[int, Dict[str, Any]]:
    """Send one copy of the digest to a single address (transactional API)."""
    return _post("/emails", {
        "from": os.environ.get("RESEND_FROM") or DEFAULT_FROM,
        "to": [to],
        "subject": subject,
        "html": html_body,
        "text": text_body,
    }, api_key)


def segment_id() -> str:
    return (os.environ.get("RESEND_SEGMENT_ID") or os.environ.get("RESEND_AUDIENCE_ID") or "").strip()


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Send 싸게사's daily best-deals email via Resend.")
    parser.add_argument("--data", default=DEALS_PATH, help="deals.json to read")
    parser.add_argument("--codes", type=int, default=6, help="promo-code deals in the mail")
    parser.add_argument("--drops", type=int, default=6, help="price-drop deals in the mail")
    parser.add_argument("--dry-run", action="store_true", help="print the picks, send nothing")
    parser.add_argument("--preview-html", metavar="PATH", help="write the rendered HTML to PATH")
    parser.add_argument("--send", action="store_true", help="send the broadcast to the Resend segment")
    parser.add_argument("--to", metavar="EMAIL", help="send one copy to this address instead")
    args = parser.parse_args(argv)

    cfg = config()
    payload = load_json(args.data, {})
    deals = payload.get("deals") or []
    tag = (os.environ.get("AMAZON_ASSOC_TAG") or cfg.get("amazon_assoc_tag")
           or cfg.get("affiliate_tag") or "").strip()
    floor = min_price(cfg)
    codes, drops = select_deals(deals, tag, floor=floor,
                                code_limit=max(args.codes, 0), drop_limit=max(args.drops, 0))
    subject = subject_line(codes, drops)
    html_body = render_html(codes, drops, cfg)
    text_body = render_text(codes, drops, cfg)

    print(f"싸게사 다이제스트 · {len(codes)} codes + {len(drops)} drops (floor ${floor:,.0f})")
    for deal in codes:
        print(f"  [code] {deal.get('promo_code'):<10} {money(deal.get('price')):>8}  "
              f"-{deal.get('discount_pct') or 0}%  {str(deal.get('title'))[:60]}")
    for deal in drops:
        print(f"  [drop] {str(deal.get('price_signal'))[:12]:<12} {money(deal.get('price')):>8}  "
              f"-{deal.get('discount_pct') or 0}%  {str(deal.get('title'))[:60]}")

    if args.preview_html:
        os.makedirs(os.path.dirname(os.path.abspath(args.preview_html)), exist_ok=True)
        with open(args.preview_html, "w", encoding="utf-8") as fh:
            fh.write(html_body)
        print(f"→ preview written to {args.preview_html}")

    if args.dry_run:
        print("→ dry run: nothing sent")
        return 0
    if not codes and not drops:
        print("! no deals to send — skipping")
        return 1

    api_key = os.environ.get("RESEND_API_KEY", "").strip()
    if not api_key:
        print("! RESEND_API_KEY is not set — nothing sent. "
              "Set it in the environment (and RESEND_SEGMENT_ID for a broadcast).")
        return 2

    if args.to:
        status, body = send_test(args.to, subject, html_body, text_body, api_key)
        print(f"→ test email to {args.to}: HTTP {status} {body.get('id') or body.get('error') or ''}")
        return 0 if 200 <= status < 300 else 1

    if not args.send:
        print("→ no --send flag: nothing sent (use --send for the broadcast)")
        return 0

    segment = segment_id()
    if not segment:
        print("! RESEND_SEGMENT_ID (or RESEND_AUDIENCE_ID) is not set — broadcast not sent.")
        return 2
    status, body = send_broadcast(subject, html_body, text_body, api_key, segment)
    print(f"→ broadcast '{subject}': HTTP {status} {body.get('id') or body.get('error') or ''}")
    return 0 if 200 <= status < 300 else 1


if __name__ == "__main__":
    raise SystemExit(main())
