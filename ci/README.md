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
