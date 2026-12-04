# 자동 수집 워크플로 (수동으로 옮겨야 하는 파일)

`ci/collect-deals.workflow.yml` 은 원래 `.github/workflows/collect.yml` 에 있어야 하는
GitHub Actions 워크플로 정의입니다. 30분마다 아마존 딜을 다시 수집해 `data/deals.json` 을
갱신하고 자동으로 커밋합니다.

## 왜 여기 있나요?

이 저장소의 첫 푸시를 수행한 도구(GitHub App)에 **`workflows` 권한이 없어서**
`.github/workflows/` 경로에 파일을 만들 수 없었습니다. GitHub 이 다음처럼 거부합니다.

```
refusing to allow a GitHub App to create or update workflow `.github/workflows/collect.yml`
without `workflows` permission
```

## 켜는 방법 (GitHub 웹에서 1회, 1분)

1. 이 파일을 연다: `ci/collect-deals.workflow.yml` → 오른쪽 위 **Copy raw file**(복사 버튼)
2. `https://github.com/ginzabuyer-beep/Ssagaesa/actions/new` 를 연다
   (= **Actions** 탭 → **New workflow** → **set up a workflow yourself**)
3. 파일 이름을 `collect.yml` 로 바꾸고, 1에서 복사한 내용을 붙여넣은 뒤 **Commit changes**

그다음부터는 30분마다 자동으로 돌아갑니다. `Actions` 탭 → `collect-deals` → **Run workflow**
로 바로 한 번 테스트할 수 있습니다.

## 데일리 딜 이메일 워크플로 (`daily-digest.workflow.yml`)

매일 아침 `collector/send_daily_digest.py --send` 를 돌려 Resend 로 오늘의 베스트 딜을
보내는 워크플로입니다. 같은 이유로 `ci/` 에 있으니, 위와 같은 방법으로
`daily-digest.yml` 이라는 이름으로 `.github/workflows/` 에 한 번 붙여 주세요.

필요한 GitHub Secrets:

| 이름 | 값 |
| --- | --- |
| `RESEND_API_KEY` | Resend 대시보드 → API Keys 에서 만든 `re_...` 키 |
| `RESEND_SEGMENT_ID` | Resend → Contacts → Segments 의 데일리 딜 세그먼트 id |

(선택) Variables: `RESEND_FROM` — 기본값은 `싸게사 <deals@ssagaesa.com>` 입니다.

## 참고

- 시크릿은 없어도 됩니다. 아마존 어소시에이트 태그 `leahtoyou0e-20` 은
  `config/site.json` 에 들어 있어 수집기가 그 값을 씁니다.
- 워크플로 커밋은 `data/deals.json`, `data/ai_cache.json`, `data/asin_cache.json`,
  `data/image_cache.json`, `web/data/deals.json` 만 건드립니다.

## Amazon Creators API (공식 딜 수집·검증)

Associates Central 에서 받은 Creators API 자격증명을 넣으면 30분마다 도는 수집기가
공식 API 로 딜을 찾고, 이미 올라온 카드의 가격·정가·할인율·이미지도 검증합니다.
필요한 GitHub Secrets (이미 등록됨):

| 이름 | 값 |
| --- | --- |
| `AMAZON_CREATORS_CREDENTIAL_ID` | Associates Central → Creators API 자격증명의 ID |
| `AMAZON_CREATORS_CREDENTIAL_SECRET` | 같은 자격증명의 Secret |
| `AMAZON_CREATORS_VERSION` | 자격증명과 함께 발급된 버전. 보통 `3.1`(LWA, 북미) 또는 `2.1`(Cognito, 북미) |

워크플로 `.github/workflows/collect.yml` 의 `Run collector` 스텝 `env:` 에 아래 3줄을
넣어야 시크릿이 수집기까지 전달됩니다 (이 파일의 버전에는 이미 들어 있습니다):

```yaml
          AMAZON_CREATORS_CREDENTIAL_ID: ${{ secrets.AMAZON_CREATORS_CREDENTIAL_ID }}
          AMAZON_CREATORS_CREDENTIAL_SECRET: ${{ secrets.AMAZON_CREATORS_CREDENTIAL_SECRET }}
          AMAZON_CREATORS_VERSION: ${{ secrets.AMAZON_CREATORS_VERSION }}
```

선택 환경변수: `AMAZON_CREATORS_MARKETPLACE` (기본 `www.amazon.com`),
`AMAZON_CREATORS_MIN_PRICE_CENTS` (기본 `2000` = $20),
`AMAZON_CREATORS_MIN_SAVING_PERCENT` (기본 `20`),
`AMAZON_CREATORS_MAX_ITEMS` (한 번에 새로 찾을 최대 딜 수, 기본 `40`).

시크릿이 없으면 이 소스는 아무 요청도 보내지 않고 조용히 건너뜁니다.
