"""Korean copy generation for a Korean-first deal site (no API needed).

The AI pass (ai_enrich.py) writes richer Korean summaries and Threads posts when an
OpenAI key is available. Without one, these templates still give every card a natural
Korean line and every deal a ready-to-post Threads snippet - built only from numbers and
facts that the collector actually read from the feed.
"""

from __future__ import annotations

import re
from typing import Any, Dict

CATEGORY_KO = {
    "Home & Kitchen": "주방·생활",
    "Beauty": "뷰티",
    "Tech": "테크·가전",
    "Pets": "반려동물",
    "Kids": "키즈",
    "Fashion": "패션",
    "Sports & Outdoors": "스포츠·아웃도어",
    "Tools & Auto": "공구·자동차",
    "Other": "기타",
}

RETAILER_KO = {
    "amazon": "아마존",
    "walmart": "월마트",
    "target": "타깃",
    "bestbuy": "베스트바이",
    "ebay": "이베이",
    "homedepot": "홈디포",
    "lowes": "로우스",
    "chewy": "츄이",
    "woot": "우트",
}

HASHTAGS = "#아마존핫딜 #직구 #핫딜 #할인"

# English product words -> Korean noun for the summary line (longest match wins)
PRODUCT_NOUNS = [
    ("office chair", "사무용 의자"),
    ("gaming chair", "게이밍 의자"),
    ("tv stand", "TV 거치대"),
    ("coffee maker", "커피머신"),
    ("espresso machine", "에스프레소 머신"),
    ("air fryer", "에어프라이어"),
    ("stand mixer", "스탠드 믹서"),
    ("food processor", "푸드프로세서"),
    ("ice cream maker", "아이스크림 메이커"),
    ("slushie machine", "슬러시 머신"),
    ("stick vacuum", "무선 청소기"),
    ("vacuum cleaner", "청소기"),
    ("robot vacuum", "로봇청소기"),
    ("power bank", "보조배터리"),
    ("wireless charger", "무선 충전기"),
    ("charging station", "충전 스테이션"),
    ("doorbell", "비디오 도어벨"),
    ("security camera", "보안 카메라"),
    ("digital camera", "디지털 카메라"),
    ("weather station", "기상 관측기"),
    ("weather forecaster", "기상 관측기"),
    ("monitor stand", "모니터 거치대"),
    ("laptop stand", "노트북 거치대"),
    ("webcam", "웹캠"),
    ("game table", "게임 테이블"),
    ("trading cards", "트레이딩 카드"),
    ("blu-ray", "블루레이"),
    ("action camera", "액션캠"),
    ("photo frame", "디지털 액자"),
    ("monitor", "모니터"),
    ("laptop", "노트북"),
    ("keyboard", "키보드"),
    ("mouse", "마우스"),
    ("router", "공유기"),
    ("projector", "프로젝터"),
    ("soundbar", "사운드바"),
    ("earbuds", "무선 이어폰"),
    ("earpods", "이어폰"),
    ("headphones", "헤드폰"),
    ("speaker", "스피커"),
    ("smartwatch", "스마트워치"),
    ("tablet", "태블릿"),
    ("printer", "프린터"),
    ("screwdriver", "드라이버"),
    ("drill", "드릴"),
    ("impact socket", "임팩트 소켓 세트"),
    ("socket set", "소켓 세트"),
    ("tool set", "공구 세트"),
    ("utility knife", "커터칼"),
    ("pocket-hole jig", "포켓홀 지그"),
    ("jig", "지그"),
    ("blower", "송풍기"),
    ("nailer", "네일러"),
    ("stapler", "스테이플러"),
    ("grill", "그릴"),
    ("smoker", "훈연기"),
    ("cookware", "쿡웨어 세트"),
    ("knife", "주방칼"),
    ("blender", "블렌더"),
    ("beverage fridge", "음료 냉장고"),
    ("refrigerator", "냉장고"),
    ("freezer", "냉동고"),
    ("microwave", "전자레인지"),
    ("air purifier", "공기청정기"),
    ("humidifier", "가습기"),
    ("heater", "히터"),
    ("mattress", "매트리스"),
    ("pillow", "베개"),
    ("blanket", "담요"),
    ("bedding", "침구"),
    ("desk", "책상"),
    ("chair", "의자"),
    ("sofa", "소파"),
    ("couch", "소파"),
    ("rug", "러그"),
    ("lamp", "조명"),
    ("sconce", "외부 조명"),
    ("lantern", "랜턴"),
    ("storage", "정리함"),
    ("organizer", "정리함"),
    ("tumbler", "텀블러"),
    ("water bottle", "물병"),
    ("drip irrigation", "관수 키트"),
    ("fertilizer", "비료"),
    ("plant", "화분"),
    ("luggage", "캐리어"),
    ("suitcase", "캐리어"),
    ("backpack", "백팩"),
    ("sneaker", "운동화"),
    ("shoe", "신발"),
    ("slipper", "슬리퍼"),
    ("boot", "부츠"),
    ("jeans", "청바지"),
    ("sweatshirt", "스웨트셔츠"),
    ("hoodie", "후드티"),
    ("sweater", "스웨터"),
    ("jacket", "재킷"),
    ("shirt", "셔츠"),
    ("dress", "원피스"),
    ("sock", "양말"),
    ("watch", "워치"),
    ("wallet", "지갑"),
    ("sunglass", "선글라스"),
    ("basketball", "농구공"),
    ("treadmill", "러닝머신"),
    ("dumbbell", "덤벨"),
    ("yoga mat", "요가매트"),
    ("tent", "텐트"),
    ("cooler", "아이스박스"),
    ("bike", "자전거"),
    ("scooter", "전동 스쿠터"),
    ("paddle board", "패들보드"),
    ("lego", "레고"),
    ("puzzle", "퍼즐"),
    ("toy", "장난감"),
    ("dog", "반려동물 용품"),
    ("cat", "반려동물 용품"),
    ("lip mask", "립 마스크"),
    ("serum", "세럼"),
    ("essence", "에센스"),
    ("moisturizer", "보습제"),
    ("shampoo", "샴푸"),
    ("hair dryer", "헤어드라이어"),
    ("styler", "헤어 스타일러"),
    ("earplug", "귀마개"),
    ("earning", ""),
]


def has_batchim(word: str) -> bool:
    """Korean particle helper: True when the last syllable ends with a final consonant."""
    if not word:
        return False
    ch = word[-1]
    if not ("가" <= ch <= "힣"):
        return False
    return (ord(ch) - 0xAC00) % 28 != 0


def josa(word: str, with_batchim: str, without: str) -> str:
    return with_batchim if has_batchim(word) else without


def product_noun(title: str) -> str:
    low = " " + (title or "").lower() + " "
    for key, noun in PRODUCT_NOUNS:
        if not noun:
            continue
        if key in low:
            return noun
    return ""


def money(value: Any) -> str:
    """$86.32 style, dropping trailing zeros like the US sites do."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return ""
    if v == int(v):
        return f"${int(v):,}"
    return f"${v:,.2f}"


def retailer_ko(name: str) -> str:
    key = re.sub(r"[^a-z]", "", (name or "").lower())
    for k, v in RETAILER_KO.items():
        if k in key:
            return v
    return name or "판매처"


def summary_ko(deal: Dict[str, Any]) -> str:
    """Two short Korean sentences: what it is, then price/discount/shipping/code."""
    price = money(deal.get("price"))
    list_price = money(deal.get("list_price"))
    pct = deal.get("discount_pct")
    store = retailer_ko(deal.get("retailer", ""))
    code = deal.get("promo_code")
    free_ship = deal.get("free_shipping")
    noun = product_noun(deal.get("title", ""))

    if list_price and pct:
        first = f"정가 {list_price}에서 {pct}% 할인된 {price}예요."
    elif pct:
        first = f"{price}에 {pct}% 할인가로 나왔어요."
    elif price:
        first = f"지금 {price} 특가예요."
    else:
        first = "지금 특가로 판매 중이에요."
    if noun:
        first = f"{noun}{josa(noun, '이에요', '예요')}. " + first

    second = ""
    if free_ship:
        second = f"{store}에서 무료배송으로 받을 수 있어요."
    elif price:
        second = f"{store}에서 판매 중이에요."
    if code:
        second += f" 프로모 코드 {code}{josa(code.upper()[-1:], '을', '를')} 결제할 때 입력하세요."
    return (first + " " + second).strip()


def threads_post(deal: Dict[str, Any], brand: str = "싸게사", domain: str = "ssagaesa.com") -> str:
    """Ready-to-paste Threads promo copy."""
    price = money(deal.get("price"))
    list_price = money(deal.get("list_price"))
    pct = deal.get("discount_pct")
    code = deal.get("promo_code")
    title = (deal.get("title") or "").strip()
    slug = deal.get("slug") or deal.get("id", "")
    store = retailer_ko(deal.get("retailer", ""))

    lines = [f"{brand}에서 찾은 오늘의 핫딜 🏷️", ""]
    lines.append(title if len(title) <= 90 else title[:88].rstrip() + "…")

    if price and list_price and pct:
        lines.append(f"💰 {price} (정가 {list_price}, {pct}% OFF)")
    elif price and pct:
        lines.append(f"💰 {price} ({pct}% 할인)")
    elif price:
        lines.append(f"💰 {price}")
    if store and "아마존" not in store:
        lines.append(f"🛒 {store}")
    if deal.get("free_shipping"):
        lines.append("🚚 무료배송")
    if code:
        lines.append(f"🎟️ 코드: {code} (결제할 때 입력)")
    lines += ["", f"👉 {domain}/d/{slug}", HASHTAGS]
    return "\n".join(lines)


def card_line(deal: Dict[str, Any]) -> str:
    """Short meta line for the grid card (the price is already shown above it)."""
    noun = product_noun(deal.get("title", ""))
    parts = [noun] if noun else []
    if deal.get("free_shipping"):
        parts.append("무료배송")
    if deal.get("promo_code"):
        parts.append(f"코드 {deal['promo_code']}")
    elif deal.get("coupon"):
        parts.append("쿠폰 클립")
    if not parts:
        parts.append(CATEGORY_KO.get(deal.get("category", ""), "특가 상품"))
    return " · ".join(parts)


def attach_copy(deal: Dict[str, Any], brand: str, domain: str) -> None:
    """Fill the Korean fields unless the AI pass already wrote them."""
    if not deal.get("summary_ko"):
        deal["summary_ko"] = summary_ko(deal)
    if not deal.get("threads_post"):
        deal["threads_post"] = threads_post(deal, brand=brand, domain=domain)
    deal["card_line"] = card_line(deal)
