# 인플루언서 마케팅 플러그인

스킬 다섯 개가 들어 있다.

| 스킬 | 하는 일 |
|---|---|
| brand-setup | 브랜드 계정을 읽어 결 초안을 잡고, 브랜드 프로필과 장부 파일을 만든다 |
| influencer-discover | 브랜드 태그 탭과 "비슷한 계정"에서 후보 핸들을 모은다 |
| influencer-vet | 후보 계정을 읽어 결 판정, 조회수 중앙값, 적정 제안가를 낸다 |
| influencer-outreach | DM·메일 문안, 진행 상황 반영, 성과 기록, 견적 판정, 만족도 피드백 |
| press-release-draft | 보도자료 초안 |

## 쓰기 전에

- Claude 설정 → 기능에서 "코드 실행 및 파일 생성"을 켠다. 장부(엑셀)를 고칠 때 필요하다.
- 인스타를 읽는 스킬은 Claude in Chrome 확장이 필요하다. 크롬에서 Claude와 같은 계정으로 claude.ai에 로그인하고, 인스타에도 로그인해 둔다.
- 대화가 바뀌면 Claude는 이전 내용을 기억하지 못한다. 매번 `브랜드프로필-<브랜드>.md`와 `장부-<브랜드>.xlsx` 두 파일을 올리고, 끝나면 돌려받은 파일로 바꿔 둔다.

## 개발 메모

원본은 저장소 루트의 각 스킬 폴더와 `shared/`다. 이 폴더는 `build.sh`가 만든다. 직접 고치지 않는다.

## 설치

```
/plugin install influencer-marketing --marketplace endash-ai/influencer-skills
```

claude.ai는 저장소 README의 설치 순서를 따른다.
