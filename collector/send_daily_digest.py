#!/usr/bin/env python3
"""싸게사 · SSAGAESA — 오늘의 베스트 딜 이메일 (daily digest sender).

Reads the collected board (`data/deals.json`) and mails the day's best deals to
the subscribers on the Resend list:

    python3 collector/send_daily_digest.py --preview-html data/digest-preview.html
    python3 collector/send_daily_digest.py --dry-run
    RESEND_API_KEY=re_... RESEND_SEGMENT_ID=... python3 collector/send_daily_digest.py --send

Every card in the mail is $20+ and links to that deal's page on our own site,
where the Amazon button carries our Associates tag (Amazon's programme rules do
not allow affiliate links inside email).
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


# ---------------------------------------------------------------- design
BRAND, BRAND_DARK, INK, MUTED, LINE, PAPER, WASH = "#f4452b", "#c92c12", "#0f1115", "#7a808c", "#e8eaef", "#ffffff", "#f3f4f7"
FONT = "-apple-system,BlinkMacSystemFont,'Apple SD Gothic Neo','Malgun Gothic','Noto Sans KR','Segoe UI',Roboto,Helvetica,Arial,sans-serif"
SIGNAL = {"lowest_ever": ("역대 최저가", "Lowest ever"), "recent_low": ("최근 최저가", "Recent low"),
          "below_average": ("평균보다 저렴", "Below average"), "history": ("가격 인하", "Price drop")}
esc = html.escape



def deal_url(deal, site):
    """Mail links go to the deal's page on our own site (Amazon's programme rules
    do not allow affiliate links inside email); the page carries the buy button."""
    slug = str(deal.get("slug") or "").strip()
    base = f"{site}/d/{slug}" if slug else site
    return esc(base + "?utm_source=email&utm_medium=daily", quote=True)


def _name(deal):
    line = str(deal.get("card_line") or "")
    first = re.split(r"\s*[·|]\s*", line, maxsplit=1)[0].strip()
    return "" if first.startswith("코드") else first


def _img(deal, url, size):
    image = str(deal.get("amazon_image") or deal.get("image") or "")
    if not image.lower().startswith(("http://", "https://")):
        return ""
    return (f'<a href="{url}" target="_blank" style="text-decoration:none;">'
            f'<img src="{esc(image, quote=True)}" width="{size}" height="{size}" alt="" '
            f'style="display:block;width:{size}px;height:{size}px;object-fit:contain;border-radius:12px;'
            f'background:#ffffff;border:1px solid {LINE};" /></a>')


def _price_row(deal, big=False):
    price, was = money(deal.get("price")), money(deal.get("list_price"))
    if price and deal.get("price_approx"):
        price = "~" + price  # the source hid the cents
    pct = deal.get("discount_pct")
    size = 26 if big else 21
    out = f'<span style="font-size:{size}px;font-weight:800;color:{INK};letter-spacing:-.02em;">{price}</span>'
    if was:
        out += f' <span style="font-size:13px;color:{MUTED};text-decoration:line-through;margin-left:4px;">{was}</span>'
    if pct:
        out += (f' <span style="display:inline-block;margin-left:4px;padding:3px 8px;border-radius:999px;background:{BRAND};'
                f'color:#ffffff;font-size:12px;font-weight:800;">-{int(pct)}%</span>')
    return out


def _code_box(code):
    return (f'<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin-top:8px;"><tr>'
            f'<td style="padding:5px 11px;border:1.5px dashed {BRAND};border-radius:9px;background:#fff5f2;">'
            f'<span style="font-size:10px;font-weight:800;color:{BRAND_DARK};letter-spacing:.08em;">코드 CODE</span>'
            f'&nbsp;&nbsp;<span style="font-family:Menlo,Consolas,monospace;font-size:15px;font-weight:800;'
            f'color:{INK};letter-spacing:.06em;">{code}</span></td></tr></table>')


def _signal(deal):
    ko, en = SIGNAL.get(str(deal.get("price_signal") or ""), ("가격 인하", "Price drop"))
    return (f'<div style="margin-top:10px;"><span style="display:inline-block;padding:4px 10px;border-radius:999px;'
            f'background:#e7f7f0;color:#0b6b4a;font-size:12px;font-weight:800;">✓ {ko} · {en}</span></div>')


def _button(url, label, wide=False):
    pad = "10px 24px" if wide else "10px 18px"
    return (f'<a class="{"btn" if wide else ""}" href="{url}" target="_blank" style="display:inline-block;padding:{pad};border-radius:10px;'
            f'background:{BRAND};color:#ffffff;font-size:{15 if wide else 13}px;font-weight:800;'
            f'text-decoration:none;">{label}</a>')


def hero_card(deal, site, kind):
    url, code = deal_url(deal, site), esc(str(deal.get("promo_code") or "").strip())
    name = esc(_name(deal))
    if kind == "code" and code:
        extra = (_code_box(code) + f'<div style="margin-top:5px;font-size:11.5px;line-height:1.4;color:{MUTED};">'
                 '아마존 결제 화면에서 코드를 입력하세요<br />Enter the code at Amazon checkout</div>')
    else:
        extra = _signal(deal)
    eyebrow = f'<div style="font-size:12px;font-weight:800;color:{BRAND_DARK};">{name}</div>' if name else ""
    return (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
            f'style="background:{PAPER};border:1px solid {LINE};border-radius:16px;"><tr>'
            f'<td class="pad" style="padding:14px 16px;">'
            f'<div style="font-size:11px;font-weight:800;letter-spacing:.1em;color:{BRAND};">★ 오늘의 1위 · TOP DEAL</div>'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin-top:8px;"><tr>'
            f'<td class="stack heroimg" width="124" valign="top" style="padding-right:14px;">{_img(deal, url, 124)}</td>'
            f'<td class="stack" valign="top">{eyebrow}'
            f'<a href="{url}" target="_blank" style="display:block;margin-top:3px;font-size:18px;line-height:1.35;'
            f'font-weight:800;color:{INK};text-decoration:none;letter-spacing:-.01em;">{esc(str(deal.get("title") or "딜"))}</a>'
            f'<div style="margin-top:6px;">{_price_row(deal, big=True)}</div>{extra}'
            f'<div style="margin-top:10px;">{_button(url, "딜 보기 · View deal →", wide=True)}</div>'
            f'</td></tr></table></td></tr></table>')


def grid_card(deal, site, kind):
    """Compact card for the 3-across grid (2-across on phones)."""
    url, code = deal_url(deal, site), esc(str(deal.get("promo_code") or "").strip())
    name = esc(_name(deal))
    eyebrow = (f'<div style="height:18.3px;line-height:18.3px;overflow:hidden;font-size:11.5px;font-weight:800;'
               f'color:{BRAND_DARK};">{name}</div>') if name else ""
    image = str(deal.get("amazon_image") or deal.get("image") or "")
    img = ""
    if image.lower().startswith(("http://", "https://")):
        img = (f'<a href="{url}" target="_blank" style="display:block;text-decoration:none;">'
               f'<img class="gimg" src="{esc(image, quote=True)}" width="140" height="140" alt="" '
               f'style="display:block;width:100%;max-width:180px;height:140px;margin:0 auto;object-fit:contain;'
               f'border-radius:10px;background:#ffffff;" /></a>')
    if kind == "code" and code:
        extra = (f'<div style="margin-top:5px;padding:4px 4px;border:1.5px dashed {BRAND};border-radius:8px;'
                 f'background:#fff5f2;text-align:center;line-height:1.2;">'
                 f'<span style="font-size:9px;font-weight:800;color:{BRAND_DARK};letter-spacing:.08em;">코드 CODE</span><br />'
                 f'<span style="font-family:Menlo,Consolas,monospace;font-size:14px;font-weight:800;color:{INK};'
                 f'letter-spacing:.04em;">{code}</span></div>')
    else:
        ko, en = SIGNAL.get(str(deal.get("price_signal") or ""), ("가격 인하", "Price drop"))
        extra = (f'<div style="margin-top:5px;padding:4px 4px;border-radius:8px;background:#e7f7f0;text-align:center;'
                 f'line-height:1.2;"><span style="font-size:12px;font-weight:800;color:#0b6b4a;">✓ {ko}</span><br />'
                 f'<span style="font-size:10px;font-weight:700;color:#0b6b4a;">{en}</span></div>')
    price, was, pct = money(deal.get("price")), money(deal.get("list_price")), deal.get("discount_pct")
    badge = (f'<span style="display:inline-block;padding:2px 7px;border-radius:999px;background:{BRAND};color:#ffffff;'
             f'font-size:11px;font-weight:800;vertical-align:middle;">-{int(pct)}%</span>') if pct else ""
    was_html = f'<span style="font-size:12px;color:{MUTED};text-decoration:line-through;">{was}</span>' if was else "&nbsp;"
    return (f'<div class="gcard" style="display:inline-block;width:100%;max-width:228px;vertical-align:top;'
            f'font-size:14px;line-height:1.4;text-align:left;">'
            f'<div style="margin:4px;padding:9px 10px 10px;background:{PAPER};border:1px solid {LINE};border-radius:12px;">'
            f'{img}'
            f'<div style="margin-top:6px;height:55px;overflow:hidden;">{eyebrow}'
            f'<a href="{url}" target="_blank" style="display:block;font-size:13px;'
            f'line-height:18.3px;font-weight:700;color:{INK};text-decoration:none;">{esc(str(deal.get("title") or "딜"))}</a></div>'
            f'<div style="margin-top:4px;line-height:24px;"><span style="font-size:19px;font-weight:800;color:{INK};letter-spacing:-.02em;'
            f'vertical-align:middle;">{price}</span> {badge}</div>'
            f'<div style="height:15px;line-height:15px;">{was_html}</div>'
            f'{extra}'
            f'<a href="{url}" target="_blank" style="display:block;margin-top:6px;padding:7px 4px;border-radius:8px;'
            f'background:{BRAND};color:#ffffff;font-size:12.5px;line-height:1.3;font-weight:800;text-align:center;text-decoration:none;">'
            f'딜 보기 · View deal →</a>'
            f'</div></div>')


def grid(deals, site, kind):
    return ('<tr><td class="gridgut" align="center" style="padding:3px 14px 0;font-size:0;line-height:0;">'
            + "".join(grid_card(d, site, kind) for d in deals) + "</td></tr>")


def section(ko, en, note_ko, note_en):
    return (f'<tr><td class="gut" style="padding:18px 18px 0;">'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>'
            f'<td style="padding-bottom:4px;font-size:17px;font-weight:800;color:{INK};letter-spacing:-.01em;">{ko}'
            f'<span style="font-size:11px;font-weight:800;color:{MUTED};letter-spacing:.1em;">&nbsp;&nbsp;{en}</span></td></tr>'
            f'<tr><td style="padding-top:5px;border-top:2px solid {INK};font-size:12px;line-height:1.45;color:{MUTED};">'
            f'{note_ko}<br />{note_en}</td></tr></table></td></tr>')


def render_html(codes: List[Dict[str, Any]], drops: List[Dict[str, Any]],
                cfg: Optional[Dict[str, Any]] = None, on: Optional[date] = None) -> str:
    """Responsive HTML body for the daily digest: logo header, top deal, then a
    3-across grid of cards (2-across on phones). Inline styles, 720px column."""
    cfg = cfg or config()
    site = site_url(cfg)
    day = on or datetime.now().date()
    total = len(codes) + len(drops)
    weekday = "월화수목금토일"[day.weekday()]
    logo = f"{site}/assets/logo.png"
    if not codes and not drops:
        return ""
    lead_kind, lead = ("code", codes[0]) if codes else ("drop", drops[0])
    rest_codes = codes[1:] if codes else []
    rest_drops = drops if codes else drops[1:]
    address = esc(str(cfg.get("mailing_address") or "").strip())
    p = []
    p.append(
        '<!doctype html><html lang="ko"><head><meta charset="utf-8" />'
        '<meta name="viewport" content="width=device-width, initial-scale=1" />'
        '<meta name="color-scheme" content="light only" />'
        f'<title>{esc(subject_line(codes, drops, day))}</title>'
        '<style>'
        'a{word-break:break-word}'
        '@media (max-width:520px){'
        '.outer{padding:8px 6px !important}'
        '.gut{padding-left:10px !important;padding-right:10px !important}'
        '.band{padding:16px 14px 14px !important}'
        '.h1{font-size:22px !important}'
        '.pad{padding:12px !important}'
        '.stack{display:block !important;width:100% !important;padding-right:0 !important}'
        '.heroimg{padding-bottom:12px !important}'
        '.heroimg{padding-bottom:8px !important}'
        '.heroimg img{width:100% !important;height:150px !important}'
        '.gridgut{padding-left:6px !important;padding-right:6px !important}'
        '.gcard{width:50% !important;max-width:50% !important}'
        '.gimg{height:112px !important}'
        '.rowimg{width:76px !important;padding:12px 0 12px 12px !important}'
        '.rowimg img{width:76px !important;height:76px !important}'
        '.rowtxt{padding:12px !important}'
        '.datecell{display:none !important}'
        '.btn{display:block !important;text-align:center !important}'
        '}'
        '</style></head>'
        f'<body style="margin:0;padding:0;background:{WASH};">'
        '<div style="display:none;max-height:0;overflow:hidden;opacity:0;">'
        f'오늘의 프로모 코드 {len(codes)}개와 최저가 핫딜 {len(drops)}개 · Today&#39;s best Amazon deals for you.</div>'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="{WASH}" '
        f'style="background:{WASH};"><tr><td class="outer" align="center" style="padding:16px 10px;">'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
        f'style="max-width:720px;font-family:{FONT};">'
        # brand bar
        f'<tr><td style="padding:0 6px 10px;">'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>'
        f'<td width="52" valign="middle"><a href="{esc(site, quote=True)}" target="_blank">'
        f'<img src="{logo}" width="44" height="44" alt="싸게사" style="display:block;width:44px;height:44px;border-radius:11px;" /></a></td>'
        f'<td valign="middle"><div style="font-size:20px;font-weight:800;color:{INK};letter-spacing:-.03em;line-height:1.1;">싸게사</div>'
        f'<div style="font-size:10px;font-weight:800;color:{MUTED};letter-spacing:.22em;margin-top:2px;">SSAGAESA</div></td>'
        f'<td class="datecell" valign="middle" align="right" style="font-size:12px;color:{MUTED};line-height:1.5;">'
        f'{day.year}년 {day.month}월 {day.day}일 ({weekday})<br />Daily deals</td>'
        f'</tr></table></td></tr>'
        # main sheet
        f'<tr><td style="background:{PAPER};border-radius:20px;border:1px solid {LINE};">'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">'
        # hero band
        f'<tr><td class="band" bgcolor="{BRAND}" style="background:{BRAND};border-radius:19px 19px 0 0;padding:18px 22px 16px;">'
        f'<div style="font-size:11px;font-weight:800;letter-spacing:.16em;color:#ffd9d1;">TODAY&#39;S BEST AMAZON DEALS</div>'
        f'<div class="h1" style="margin-top:4px;font-size:25px;line-height:1.2;font-weight:800;color:#ffffff;letter-spacing:-.03em;">'
        f'오늘의 베스트 딜 {total}개</div>'
        f'<div style="margin-top:6px;font-size:13px;line-height:1.5;color:#ffe9e4;">'
        f'프로모 코드 {len(codes)}개 · 가격 인하 {len(drops)}개를 골랐어요. 모두 $20 이상, 진짜 할인만.<br />'
        f'{len(codes)} promo codes and {len(drops)} verified price drops, hand-picked today.</div>'
        f'</td></tr>'
        f'<tr><td class="gut" style="padding:14px 18px 0;">{hero_card(lead, site, lead_kind)}</td></tr>'
    )
    if rest_codes:
        p.append(section("프로모 코드", "PROMO CODES", "아마존 결제 화면에서 코드를 입력하세요.",
                         "Enter the code at Amazon checkout."))
        p.append(grid(rest_codes, site, "code"))
    if rest_drops:
        p.append(section("최저가 핫딜", "PRICE DROPS", "가격 이력으로 확인한 진짜 인하만 모았어요.",
                         "Real price cuts, checked against price history."))
        p.append(grid(rest_drops, site, "drop"))
    p.append(
        f'<tr><td class="gut" align="center" style="padding:16px 18px 18px;">'
        f'<a href="{esc(site, quote=True)}/?utm_source=email&amp;utm_medium=daily" target="_blank" style="display:block;padding:12px 18px;'
        f'border-radius:12px;background:{INK};color:#ffffff;font-size:15px;font-weight:800;text-decoration:none;">'
        f'싸게사에서 전체 딜 보기 · See all deals →</a>'
        f'<div style="margin-top:10px;font-size:12.5px;color:{MUTED};">딜을 더 빨리 받고 싶다면 · Get deals faster&nbsp;&nbsp;'
        f'<a href="https://t.me/ssagaesa" target="_blank" style="color:#229ED9;font-weight:800;text-decoration:none;">텔레그램 채널 Telegram →</a></div>'
        f'</td></tr></table></td></tr>'
        # footer
        f'<tr><td align="center" style="padding:14px 16px 0;">'
        f'<img src="{logo}" width="28" height="28" alt="" style="display:inline-block;width:28px;height:28px;border-radius:7px;" />'
        f'<div style="margin-top:6px;font-size:11px;line-height:1.6;color:{MUTED};">'
        f'싸게사 데일리 딜 알림을 신청하셔서 보내드리는 광고성 메일입니다.<br />'
        f'You are receiving this because you signed up for daily deals at ssagaesa.com.<br />'
        '<a href="{{{RESEND_UNSUBSCRIBE_URL}}}" style="color:' + MUTED + ';text-decoration:underline;">구독 해지 Unsubscribe</a>'
        f' &nbsp;·&nbsp; <a href="{esc(site, quote=True)}/privacy.html" style="color:{MUTED};text-decoration:underline;">개인정보처리방침 Privacy</a><br />'
        f'싸게사는 Amazon Associate로서 적격 구매 시 수수료를 받습니다. 가격과 코드는 발송 시점 기준이며 바뀔 수 있어요.<br />'
        f'As an Amazon Associate, SSAGAESA earns from qualifying purchases. Prices and codes can change.'
        + (f'<br />{address}' if address else '') +
        '</div></td></tr>'
        '</table></td></tr></table></body></html>'
    )
    return "".join(p)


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
            lines.append(f"  {html.unescape(deal_url(deal, site))}")
        lines.append("")
    if drops:
        lines.append("[최저가 핫딜]")
        for deal in drops:
            lines.append(f"- {deal.get('title')} — {money(deal.get('price'))}")
            lines.append(f"  {html.unescape(deal_url(deal, site))}")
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
    parser.add_argument("--codes", type=int, default=7, help="promo-code deals in the mail (1 top deal + a row-filling 6)")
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
        # a single test copy is not a broadcast: Resend has no unsubscribe link to
        # fill in, so point the footer link at the site's own unsubscribe page
        unsubscribe = site_url(cfg) + "/unsubscribe.html"
        # a time in the subject keeps each test in its own thread: Gmail folds a
        # second identical mail in the same thread behind "..."
        status, body = send_test(args.to, f"[TEST {datetime.now().strftime('%H:%M')}] " + subject,
                                 html_body.replace("{{{RESEND_UNSUBSCRIBE_URL}}}", unsubscribe),
                                 text_body.replace("{{{RESEND_UNSUBSCRIBE_URL}}}", unsubscribe), api_key)
        detail = body.get("id") or body.get("message") or body.get("error") or body.get("name") or ""
        print(f"→ test email to {args.to}: HTTP {status} {detail}")
        return 0 if 200 <= status < 300 else 1

    if not args.send:
        print("→ no --send flag: nothing sent (use --send for the broadcast)")
        return 0

    segment = segment_id()
    if not segment:
        print("! RESEND_SEGMENT_ID (or RESEND_AUDIENCE_ID) is not set — broadcast not sent.")
        return 2
    status, body = send_broadcast(subject, html_body, text_body, api_key, segment)
    print(f"→ broadcast '{subject}': HTTP {status} "
          f"{body.get('id') or body.get('message') or body.get('error') or body.get('name') or ''}")
    return 0 if 200 <= status < 300 else 1


if __name__ == "__main__":
    raise SystemExit(main())
