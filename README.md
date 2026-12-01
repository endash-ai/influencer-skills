# 인플루언서 마케팅 스킬

인스타그램 인플루언서 시딩·유가 광고와 보도자료 초안을 Claude와 대화로 처리하는 플러그인입니다. 스킬 다섯 개가 들어 있습니다.

| 스킬 | 하는 일 |
|---|---|
| brand-setup | 브랜드 계정을 읽어 결 초안을 잡고, 브랜드 프로필과 장부 파일을 만든다 |
| influencer-discover | 브랜드 태그 탭과 "비슷한 계정"에서 후보 핸들을 모은다 |
| influencer-vet | 후보 계정을 읽어 결 판정, 조회수 중앙값, 적정 제안가를 낸다 |
| influencer-outreach | DM·메일 문안, 진행 상황 반영, 성과 기록, 견적 판정, 만족도 피드백 |
| press-release-draft | 보도자료 초안 |

인스타그램은 보기만 합니다. 좋아요·팔로우·댓글·DM을 누르지 않고, 하루 열람 상한(페이지 30·게시물 30)을 지킵니다. 메시지 발송과 보도자료 배포는 담당자가 직접 합니다.

## 설치 (claude.ai, Claude 데스크톱 앱)

Pro 이상 요금제가 필요합니다.

1. claude.ai 왼쪽 아래 이름 → **Customize** → **Plugins** → **Add** → **Add marketplace**
2. **Add from a repository**를 고르고 `endash-ai/influencer-skills` 를 입력
3. 목록에 뜬 **influencer-marketing**을 **Add**
4. **설정 → Capabilities**에서 **코드 실행 및 파일 생성**을 켬 (장부 엑셀을 고칠 때 필요)
5. 인스타를 읽는 스킬을 쓰려면 크롬에 [Claude in Chrome](https://claude.ai/chrome)을 설치하고, 같은 Claude 계정으로 로그인한 뒤 인스타그램에도 로그인해 둠

## 설치 (Claude Code)

```
/plugin marketplace add endash-ai/influencer-skills
/plugin install influencer-marketing@cigro-marketing
```

## 처음 쓸 때

새 대화에서 이렇게 시작하면 됩니다.

```
우리 브랜드 인플루언서 시딩 시작하려고 해. 브랜드 인스타는 @브랜드핸들 이야.
이번 달엔 시딩 ○명에게 ○○ 제품을 보낼 거야. 브랜드 설정부터 해 줘.
```

그다음부터는 대화를 새로 열 때마다 `브랜드프로필-<브랜드>.md`와 `장부-<브랜드>.xlsx` 두 파일을 올리고 하고 싶은 일을 말하면 됩니다. 끝나면 Claude가 돌려준 파일로 바꿔 두세요. 이 두 파일이 Claude의 기억입니다.

- "시딩할 사람 30명 찾아 줘"
- "이 계정들 봐 줘: @a @b @c"
- "검증 통과한 사람들한테 보낼 DM 써 줘"
- "하나한테 어제 보냈고 민지는 수락했어"
- "견적 300만 원 왔는데 어때?"
- "이번 달 시딩 어땠어?"
- "팝업 오픈 보도자료 써 줘"

## 주의

- 인스타그램 자동 조회는 인스타그램 약관에 어긋날 수 있습니다. 상한을 낮게 잡았지만 계정 제한이 전혀 없다고 보장하지는 못합니다. 브랜드 본계정 대신 조회 전용 계정을 쓰는 것을 권합니다.
- 광고·협찬 표시 안내는 참고용입니다. 세부 기준은 공정거래위원회 추천·보증 심사지침을 확인하세요.

## 광고 예산 플러그인 (ad-budget)

같은 마켓플레이스에 있는 두 번째 플러그인입니다. 인하우스 마케터의 한 달 광고 예산 업무를 cigro에 쌓인 판매·광고·손익 데이터로 돕습니다.

| 언제 | 이렇게 말하면 | 받는 것 |
|---|---|---|
| 월초 | "이번 달 미디어믹스 짜 줘, 예산 5억" | 매체별 늘림·유지·줄임 판정, 매체별 예산과 목표 ROAS, 계획 파일, 보고용 요약 |
| 달 중간 | 계획 파일을 올리고 "이번 달 광고 잘 가고 있어?" | 소진 속도, 목표 대비 ROAS, 손볼 매체와 남은 하루 예산 |
| 월말 | 계획 파일을 올리고 "결산해 줘" | 계획 대비 실적, 다음 달에 반영할 점, 이어서 다음 달 계획 |
| 수시 | "메타 늘려도 돼?", "광고가 매출 몇 %야?" | 짧은 판단과 근거 숫자 |

월초에 받은 `광고예산-YYYY-MM.md` 파일이 한 달을 잇습니다. 점검·결산 때 이 파일을 올려 주세요. 답할 때마다 어떻게 판단했는지와 함께 질문을 두세 개 드립니다. "메타는 세트 상품 위주야"처럼 한 줄로 답해 주시면 그 사정을 반영해 다시 계산하고, 계획 파일에도 기억해 둡니다.

cigro 커넥터(`https://v2.cigro.io/mcp`)가 플러그인에 같이 들어 있습니다. 설치 뒤 한 번은 직접 연결해야 합니다.

- claude.ai: Customize → Plugins → **ad-budget** → **Connectors** 탭 → cigro **연결** → cigro 계정으로 로그인. 판매·광고·손익 권한을 모두 허용합니다. 계획 파일을 만들려면 **코드 실행 및 파일 생성**도 켭니다.
- Claude Code: `/plugin install ad-budget@cigro-marketing` 후 `/mcp`에서 cigro 로그인

판정 기준은 `ad-budget-review/references/method.md`에 있습니다. 광고 플랫폼의 예산을 직접 바꾸지는 않습니다. 연간 계획은 아직 지원하지 않습니다.

## 개발

원본은 각 스킬 폴더와 `shared/`입니다. 고친 뒤 `./build.sh`를 돌리면 `plugins/influencer-marketing/`와 `dist/`(업로드용 zip)가 다시 만들어집니다. 배포할 때는 `plugins/influencer-marketing/.claude-plugin/plugin.json`과 `.claude-plugin/marketplace.json`의 `version`을 함께 올립니다.
