# 싸게사 · SSAGAESA

아마존 프로모 코드 & 실시간 핫딜을 **자동으로 모아** 보여 주는 한국어 딜 사이트입니다.
(ssagaesa.com · 미국 아마존 딜만 모아 한국 직구 사용자에게 맞춰 정리)

> **아마존 전용 수집** — 피드에 섞여 오는 이베이·월마트·베스트바이·타깃 같은 다른 매장 딜은
> 수집 단계에서 버리고, 아마존(판매처가 Amazon이거나 아마존 상품 링크/ASIN이 있는 딜)만 남깁니다.
> 아마존 딜이 모자란 날에는 DealNews 아마존 전용 피드를 더 읽어 와 배치를 채웁니다.

![데스크톱](preview-desktop.png)

| 모바일 | 딜 상세 (데스크톱) | 모바일 상세 |
| --- | --- | --- |
| ![모바일](preview-mobile.png) | ![상세](preview-detail.png) | ![모바일 상세](preview-mobile-detail.png) |

---

## 1. 바로 실행하기

**필요한 것: Python 3.9 이상** (외부 패키지 0개, npm·빌드 도구 없음)

```bash
cd deals-site

# 1) 딜 수집 (처음 한 번, 이후 30분마다 자동)
python3 collector/collect.py --limit 50

# 2) 사이트 실행
python3 server.py --port 8080
#   → http://127.0.0.1:8080
```

`collector/collect.py`를 한 번도 돌리지 않아도 사이트는 `data/deals.json`을 읽어 뜨지만,
파일이 없으면 빈 화면이 나옵니다. **수집 → 실행** 순서로 한 번만 돌려 주세요.

### 폴더 구조

```
deals-site/
├── server.py                 # 의존성 없는 미리보기 서버 (정적 파일 + JSON API)
├── config/site.json          # 브랜드·도메인·카테고리·아마존 태그 설정 (여기만 고치면 리브랜딩)
├── web/                      # 프런트엔드 (HTML/CSS/JS, 빌드 없음)
│   ├── index.html            #   딜 목록 · 상세 시트
│   ├── how-it-works.html     #   수집 방식 안내
│   ├── privacy.html          #   개인정보처리방침 초안
│   └── assets/{styles.css, app.js, i18n.js, logo.png, favicon.png, apple-touch-icon.png}
├── data/
│   ├── deals.json            # 수집 결과 (사이트가 읽는 데이터)
│   ├── feedback.json         # "적용됨/만료됨" 카운터 (서버가 기록)
│   ├── promo_codes.json      # 수동으로 넣는 프로모 코드 (선택)
│   ├── ai_cache.json         # AI 보강 결과 캐시 (비용 절감)
│   ├── asin_cache.json       # 딜 페이지에서 확인한 아마존 ASIN 캐시
│   └── image_cache.json      # 아마존 이미지 URL 확인 결과 캐시
├── collector/
│   ├── collect.py            # 수집 실행 진입점 (아마존 전용 필터 + 부족분 재수집)
│   ├── normalize.py          # 가격·할인율·코드·이미지 정규화, 중복 병합, 아마존 링크 정리, 아마존 판별
│   ├── asin_resolve.py       # 딜 페이지 → 아마존 ASIN(상품 페이지) 확인 + 캐시
│   ├── classify.py           # 카테고리 자동 분류 (브랜드 + 키워드)
│   ├── korean.py             # 한국어 요약 + 스레드 홍보 문구 (API 없이도 동작)
│   ├── ai_enrich.py          # OpenAI 보강 (선택)
│   ├── send_daily_digest.py  # 데일리 딜 이메일 (Resend Broadcasts)
│   ├── content_policy.py     # 도서·성인용품·남자 잠바 제외 규칙
│   ├── sources/              # dealnews / amazon(아마존 전용) / slickdeals(+프로모 코드 검색) /
│   │                        # salesaholic(공개 텔레그램 채널) / camel(가격 추적) / creators(Amazon Creators API) / sample 피드
│   └── tests.py              # 단위 테스트 93개
├── api/
│   ├── subscribe.js          # 이메일 알림 신청 (Vercel Function → Resend)
│   └── unsubscribe.js        # 구독 해지
├── ci/                       # workflows 권한이 없어 여기에 둔 워크플로 템플릿
├── .github/workflows/collect.yml   # 30분마다 자동 수집 → 커밋
└── preview-*.png             # 화면 캡처
```

---

## 2. 화면 기능

- **두 가지 탭** — 🏷️ 프로모 코드 딜 / 📉 최저가 핫딜(코드 없음, 가격 인하 근거가 있는 딜만) / 전체
- **딜 그리드** — 할인가, 취소선 정가, `-68%` 배지, 카테고리·판매처, 한국어 한 줄 요약
- **아마존 바로가기 버튼** — 카드마다 `아마존에서 보기` 버튼. 누르면 상세 화면을 거치지 않고
  새 탭에서 아마존 상품 페이지(`/dp/ASIN?tag=…`)로 바로 갑니다. ASIN을 확인하지 못한 딜은
  `아마존에서 찾기`로 아마존 검색 결과에 연결됩니다 (코드 복사·상세 열기와 겹치지 않게 분리)
- **데일리 딜 이메일 신청** — 첫 화면의 `데일리 핫딜 이메일 알림` 바에서 이메일만 넣으면 신청,
  신청 중·완료·이미 구독·잘못된 주소 상태를 그대로 보여 줍니다. 해지는 `unsubscribe.html` 또는 메일 하단 링크
- **프로모 코드 원클릭 복사** — 카드의 `코드 복사` 버튼(코드가 함께 보임)을 누르면 클립보드 복사 + 토스트
- **왜 싼지 보이는 카드** — 코드가 없으면 `역대 최저가`·`최근 최저가`·`평균 대비 인하`·`가격 추적 인하`·`가격 인하` 칩과 원래 가격을 함께 표시
- **적용됨 / 만료됨** — 방문자 피드백 카운터 (서버 JSON 저장, 브라우저별 중복 방지)
- **검색 / 카테고리 탭 / 정렬** — 최신순·할인율순·낮은 가격순
- **저장한 딜** — 하트로 담아 두고 모아 보기 (localStorage)
- **상세 시트** — 큰 이미지, 정가·할인가, 코드 박스, **아마존/판매처 바로가기**, 원문 설명
- **스레드 문구 복사** — 딜마다 바로 올릴 수 있는 홍보 문구 생성 (`👉 ssagaesa.com/d/...`)
- **한/영 토글** — 우측 상단 `EN` 버튼
- **모바일 우선** — 2열 카드 그리드, 하단 시트형 상세, 가로 스크롤 없음

---

## 3. 자동 수집이 하는 일

```bash
python3 collector/collect.py                     # 기본: amazon + dealnews + slickdeals-promo + salesaholic + camel + creators
python3 collector/collect.py --source amazon      # 아마존 전용 피드만
python3 collector/collect.py --source dealnews,slickdeals-promo
python3 collector/collect.py --source sample     # 네트워크 없이 데모 데이터로 테스트
python3 collector/collect.py --dry-run           # 파일 쓰지 않고 결과만 확인
python3 collector/collect.py --refresh-copy      # 한국어 요약/스레드 문구 다시 생성
```

1. **수집** — 공개 피드에서 최근 딜을 가져옵니다. DealNews 아마존 피드, Slickdeals 프로모 코드 검색,
   세일즈어홀릭 공개 텔레그램 채널(t.me/s/Salesaholic), camelcamelcamel 가격 추적 피드.
   세일즈어홀릭 사이트 자체는 Vercel 봇 챌린지(HTTP 429)로 막혀 있어, 같은 딜이 올라오는 공개 채널을 읽습니다.
2. **아마존 전용 필터** — 판매처가 아마존이 아니고 링크도 아마존(ASIN)이 아닌 딜은 버립니다.
   걸러진 뒤 아마존 딜이 `collector.min_amazon_items`(기본 40)보다 적으면, DealNews 아마존 전용
   피드와 Slickdeals의 아마존 검색 피드를 더 읽어 와 배치를 채웁니다. 예전에 저장된 다른 매장 딜도
   다음 수집 때 아카이브에서 지워집니다.
3. **정리** — 제목에서 가격·배송 문구를 떼어내고, 원문에 적힌 숫자만으로   현재가/정가/할인율을 계산합니다. **없는 할인율은 만들지 않습니다.**
4. **프로모 코드 추출** — `promo code "VIPNOVTAKE8"`, `with code CYBER50`,
   `code: SAVE2026` 같은 문장에서 코드를 뽑고, `clip the 20% coupon` 같은
   **클립형 쿠폰 문구**는 `coupon` 필드로 따로 표시합니다.
5. **아마존 링크 정리** — 기존 `?tag=`를 지우고, ASIN을 찾으면
   `https://www.amazon.com/dp/{ASIN}?tag={내 태그}`로 통일합니다.
   ASIN은 피드에 있으면 그대로 쓰고(예: Slickdeals 게시물의 `data-aps-asin`), 없으면 딜 페이지의
   아마존 나가기 링크를 한 단계씩 따라가 확인해 `data/asin_cache.json`에 저장합니다.
   그래도 확인하지 못하면 상품명 검색 링크에 태그를 붙입니다.
6. **분류·번역 문구** — 카테고리 자동 분류, 한국어 한 줄 요약, 스레드 홍보 문구 생성.
7. **근거 게이트** — 카드마다 “왜 싼지”가 있어야 올립니다. 프로모 코드가 있으면 코드 딜, 없으면
   정가 대비 20% 이상 할인, 30일·최근 최저가, 평균가 대비 인하, camelcamelcamel 가격 추적 인하 중
   하나가 있어야 `최저가 핫딜`로 올라갑니다(근거에 맞는 이름을 붙입니다 — 역대 최저가/최근 최저가/
   평균 대비 인하/가격 추적 인하). **가격만 있는 카드($2.56)는 올리지 않습니다.**
   가격 하한(`collector.min_price`) 아래인 $20 미만 상품도 뺍니다.
8. **병합** — ASIN이 같으면 여러 피드의 카드를 한 장으로 합치고(코드·할인율·이미지를 한 장에 모음),
   종료된 딜 제외, 7일 지난 딜 정리.
9. **콘텐츠 정책** — 책(ISBN-10 ASIN, hardcover/paperback/kindle/audiobook 같은 신호), 성인용품,
   남자 잠바/자켓/코트는 새 수집에서도, 이미 저장된 아카이브에서도 뺍니다. `MacBook`·`Galaxy Book`·`Chromebook`·`bookshelf`,
   손/목 마사저·TENS EMS, 여성·아동용 잠바, 남성 셔츠·후디·조끼·신발 같은 정상 딜은 막지 않습니다(`collector/content_policy.py`).
10. **이미지** — Slickdeals 게시물의 `content:encoded`에 있는 상품 사진을 카드에 올리고(600×600),
    사진이 없으면 ASIN으로 아마존 이미지를 확인해 붙입니다(1×1 픽셀은 걸러 냄).
11. **Amazon Creators API (선택)** — `AMAZON_CREATORS_CREDENTIAL_ID` / `_SECRET`(과 발급받은
    `AMAZON_CREATORS_VERSION`)이 환경변수로 있으면 공식 API 로 ① 이미 올라온 카드의 ASIN을
    `GetItems` 로 검증해 비어 있던 정가·할인율·이미지를 채우고, 품절·종료된 딜은 내리며,
    ② 전자·주방·패션·스포츠·공구 카테고리에서 $20 이상 20% 이상 할인 상품을 `SearchItems` 로 찾아 옵니다.
    자격증명이 없으면 아무 요청도 보내지 않고 조용히 건너뜁니다. 토큰은 OAuth 2.0 client_credentials
    로 받아 1시간 재사용하고, 3.x(LWA)·2.x(Cognito) 자격증명에 맞는 토큰 엔드포인트를 씁니다
    (`collector/sources/creators_api.py`).

### 아마존 어소시에이트 태그 설정

```bash
# 환경변수 (우선 적용)
AMAZON_ASSOC_TAG=leahtoyou0e-20 python3 collector/collect.py

# 또는 config/site.json
"amazon_assoc_tag": "leahtoyou0e-20"
```

태그가 비어 있거나 `YOUR_TAG-20`이면 링크에 태그를 붙이지 않습니다.
현재 **아마존 어소시에이트 태그 `leahtoyou0e-20`이 설정되어 있어** 모든 아마존 링크가
`https://www.amazon.com/dp/{ASIN}?tag=leahtoyou0e-20` 형태로 나갑니다.
태그를 바꾸면 `python3 collector/collect.py`를 다시 돌리는 것만으로 보관 중인 딜까지 한 번에 다시 태깅됩니다.

### OpenAI 보강 (선택)

```bash
OPENAI_API_KEY=sk-... python3 collector/collect.py --ai-limit 40
```

- 하는 일: 상품명 다듬기, **한국어 요약**(해요체 1~2문장), 카테고리 확인, **스레드 홍보 문구** 작성
- 모델: `OPENAI_MODEL`(기본 `gpt-4o-mini`), 다른 호환 API는 `OPENAI_BASE_URL`
- 키가 없거나 호출이 실패하면 **자동으로 규칙 기반 문구**로 동작합니다 (사이트는 그대로 정상)
- 결과는 `data/ai_cache.json`에 캐시되어 같은 딜을 두 번 과금하지 않습니다
- 비용 감각: 40개 딜 × 30분 주기여도 하루 수십 원 수준 (gpt-4o-mini 기준). **ChatGPT 구독과 API는 별도 과금**입니다.

---

## 4. 배포

### A. 정적 배포 + GitHub Actions (추천, 무료)

1. 이 폴더를 GitHub 저장소에 올립니다.
2. 저장소 **Settings → Secrets**에 `AMAZON_ASSOC_TAG`, (선택) `OPENAI_API_KEY` 추가
3. **Actions** 탭에서 `collect-deals` 워크플로를 활성화 (30분마다 `data/deals.json` 갱신 후 커밋)
   - 워크플로 파일이 아직 `.github/workflows/` 에 없으면 `ci/README.md` 안내대로 `ci/collect-deals.workflow.yml` 을
     `.github/workflows/collect.yml` 로 한 번 옮겨 주세요 (푸시를 대행한 GitHub App 토큰에 `workflows` 권한이 없어 생긴 제한입니다)
4. Vercel / Netlify / GitHub Pages에 연결 — 빌드 명령 없이 **`web` 폴더를 루트로** 배포
   - 정적 배포용 데이터가 `web/data/`에 함께 생성됩니다 (`collect.py`가 자동으로 복사)
   - Vercel: Framework `Other`, Output Directory `web`
   - Netlify: Publish directory `web`
   - 도메인 `ssagaesa.com` 연결

> 정적 배포에서는 `web/data/runtime.json`이 `api:false`라서 프런트가 JSON 파일만 읽습니다.
> 이때 “적용됨/만료됨”은 **방문자 브라우저에만** 저장됩니다.
> 모두에게 같은 카운터를 보여 주려면 B 방식으로 배포하거나, 카운터만 Supabase·Vercel KV 같은
> 작은 DB로 옮기면 됩니다 (프런트는 `/api/feedback`만 호출하므로 교체가 쉽습니다).

### B. 서버로 배포 (카운터 공유)

```bash
python3 server.py --host 0.0.0.0 --port 8080    # Render / Fly.io / 작은 VPS
```
`data/` 폴더가 쓰기 가능해야 하며, `collect.yml`처럼 cron으로 수집을 돌려 주면 됩니다.

---

## 5. 데일리 딜 이메일 (Resend)

매일 아침 오늘의 베스트 딜(프로모 코드 6개 + 최저가 핫딜 6개, 모두 $20 이상·`?tag=leahtoyou0e-20`)을
한 통으로 보냅니다. 발송은 Resend **Broadcasts**라서 메일 하단에 원클릭 해지 링크가 자동으로 들어갑니다.

```bash
# 미리보기 HTML 만들기 (발송 없음)
python3 collector/send_daily_digest.py --dry-run --preview-html data/digest-preview.html

# 실제 발송 (Resend 환경변수 필요)
RESEND_API_KEY=re_... RESEND_SEGMENT_ID=... python3 collector/send_daily_digest.py --send

# 한 주소로 테스트 메일
RESEND_API_KEY=re_... python3 collector/send_daily_digest.py --to you@example.com
```

필요한 환경변수 (Vercel과 GitHub Actions 양쪽):

| 이름 | 설명 |
| --- | --- |
| `RESEND_API_KEY` | Resend → API Keys 에서 만든 `re_...` |
| `RESEND_SEGMENT_ID` | Resend → Contacts → Segments 의 데일리 딜 세그먼트 id (예전 Audience id도 `RESEND_AUDIENCE_ID`로 허용) |
| `RESEND_FROM` | (선택) 기본 `싸게사 <deals@ssagaesa.com>` |

Vercel에는 `RESEND_API_KEY`·`RESEND_SEGMENT_ID`를 넣으면 `/api/subscribe`가 살아나고,
그전에는 503 `not_configured`로 답해 화면이 “준비 중”을 보여 줍니다.
매일 발송은 `ci/daily-digest.workflow.yml`을 `.github/workflows/`에 한 번 옮겨 켜면 됩니다.

## 6. 검증 상태

- `python3 collector/tests.py` → **119개 테스트 통과** (가격/정가·할인율 추론/코드/쿠폰/ASIN/아마존 전용 필터/
  근거 게이트/가격 하한/세일즈어홀릭·camel 파싱/분류/문구/병합/도서·성인용품 제외/Slickdeals 이미지/
  Creators API 인증(v3 LWA·v2 Cognito)·GetItems·SearchItems·검증/다이제스트)
  - 비아마존 판매처(이베이·월마트·베스트바이·타깃·로우스·우트)는 `build_deal`이 `None`을 돌려주는지 검증
  - 아카이브에 남은 비아마존 딜이 제거되는지, ASIN이 있으면 `/dp/ASIN` 링크가 되는지 확인
- 실제 피드 수집 확인(2026-12-04): amazon 72 + dealnews 50 + slickdeals-promo 50 + salesaholic 38 + camel 20
  → 비아마존 51건 제외, 도서 3건 제외 → 아카이브 **54개 딜** = **프로모 코드 + 최저가 핫딜**,
  **판매처 100% Amazon**, 모든 아마존 링크에 `?tag=leahtoyou0e-20`, **이미지 54/54장**
  (Slickdeals 게시물 사진 13장 포함, 모든 URL 200·1KB 이상 확인)
- 브라우저 자동 점검: **콘솔 오류 0, 페이지 오류 0, 실패 요청 0**
  (카드의 `아마존에서 보기` 클릭 → 아마존 새 탭 `/dp/ASIN`, 상세 시트가 열리지 않음 /
  코드 칩 복사 → 토스트 + 상세 시트가 열리지 않음 / 상세 시트·한/영 전환·모바일 390px)
- 모바일 가로 스크롤 없음 (`scrollWidth == clientWidth`)

---

## 7. 알아 두어야 할 점

- **가격·재고는 언제든 바뀝니다.** 피드는 “작성 시점 가격”이므로, 결제 직전 아마존에서 최종 가격과
  코드 적용 여부를 확인하라고 사이트에도 안내하고 있습니다.
- **아마존 상품 데이터의 정식 경로는 Product Advertising API(PA-API)입니다.** 아마존 어소시에이트
  승인 후 PA-API를 붙이면 ASIN 단위 가격·이미지·재고를 정확히 받을 수 있습니다. 지금은 피드에 있는
  정보만 사용하며, 아마존 이미지를 재호스팅하지 않습니다(아마존 이미지 서버 URL을 그대로 사용).
- **직링크(ASIN)는 시간이 걸려 채워집니다.** 딜 페이지에서 아마존 상품 페이지까지 한 단계씩 확인하는
  과정이라 한 번에 전부 되지 않을 때가 있습니다. 확인한 결과는 `data/asin_cache.json`에 남아 다음
  수집 때 다시 쓰이고, 확인 전까지는 `아마존에서 찾기`(아마존 검색)로 연결됩니다.
- **클립보드 복사**는 `https` 또는 `localhost`에서 동작합니다(브라우저 보안 정책).
- **ChatGPT Business 요금제에는 API 크레딧이 포함되지 않습니다.** 자동화에 쓰려면
  platform.openai.com에서 별도 API 키를 발급받아 소액을 충전하면 됩니다.
- 프로모 코드가 없는 딜은 가격 인하 근거가 확인된 것만 `최저가 핫딜` 탭에 올라갑니다. 근거 없는
  단순 특가는 싣지 않습니다(싼지 아닌지 알 수 없기 때문입니다).
- 세일즈어홀릭 링크는 `link.amazon` 단축 링크라, ASIN을 확인해 우리 태그가 붙은 `/dp/ASIN` 링크로
  바꿔서만 게시합니다(그쪽 태그가 붙은 링크는 그대로 노출하지 않습니다).

## 다음에 붙이면 좋은 것

1. 아마존 PA-API 연동 → ASIN 단위 정확한 가격·정가·이미지
2. 관리자 화면(딜 직접 추가/수정, `promo_codes.json` 편집 UI)
3. 스레드 자동 포스팅 (생성된 문구를 Threads API로 예약 발행)
4. 카운터를 DB로 이전 (정적 배포에서도 공유)
5. 검색 유입용 딜 상세 페이지 정적 생성 (`/d/{slug}` 프리렌더 + OG 이미지)
