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

## 개발

원본은 각 스킬 폴더와 `shared/`입니다. 고친 뒤 `./build.sh`를 돌리면 `plugins/influencer-marketing/`와 `dist/`(업로드용 zip)가 다시 만들어집니다. 배포할 때는 `plugins/influencer-marketing/.claude-plugin/plugin.json`과 `.claude-plugin/marketplace.json`의 `version`을 함께 올립니다.
