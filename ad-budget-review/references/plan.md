# A. 월초 계획 — 다음 달 미디어믹스

지난달 실적으로 매체마다 늘림·유지·줄임을 판정하고, 다음 달 매체별 예산과 목표(전환매출·ROAS)를 정해 계획 파일로 남긴다.

## 1. 범위 (한 번만 묻는다)

대화나 지난 계획 파일에 이미 있으면 묻지 않는다. 없으면 한 메시지로 묻고, 답이 없으면 기본값으로 바로 진행한다.

| 항목 | 기본값 |
|---|---|
| 기준 기간 | 지난달. 끝난 기간만 쓴다. 기간 끝은 언제나 어제 이하다(오늘이 낀 기간은 수집이 덜 돼 있다). 결산(C)은 그 달이 끝난 뒤에만 한다 |
| 브랜드 | 전체. 예산을 브랜드별로 짠다고 하면 브랜드마다 따로 돌린다 |
| 다음 달 총예산 | 정하지 않음. 판정 폭대로 더하고 빼서 합계가 달라진다 |
| 목적 | 이익. 신규 고객 확보처럼 손익분기 아래도 감수하는 매체가 있으면 그 매체에 `accept_loss` |

지난 계획 파일을 올렸으면 그 `context`(매체별 사정)를 그대로 가져온다.

C(결산)에서 이어져 왔으면 결산 때 받은 지난달 광고(매체별) 응답을 다시 부르지 않고 쓴다.

## 2. 데이터 받기

같은 기간·같은 브랜드 필터를 유지한다. overview는 SKILL.md 0절에서 이미 불러 저장했다. 응답은 받은 그대로 파일로 저장한다(SKILL.md "응답 저장과 변환").

### BI 경로 (`cigro_bi_report`, dataset id는 catalog에서 이름으로 찾은 것)

기간은 `period: {"from": 기간 첫날, "to": 기간 끝}`이다.

| # | 저장할 파일 | 데이터셋 | 입력 |
|---|---|---|---|
| 1 | `pnl.json` | 손익 일별 | `columns: ["metric(payment_amount)", "metric(contribution_margin)", "metric(extra_revenue)", "metric(ad_cost)", "metric(ad_input_vat)"]`, `limit: 1` |
| 2 | `margin.json` | 손익 일별(빠름) | `columns: ["metric(payment_amount)", "metric(contribution_margin)", "metric(cogs_coverage_pct)"]`, `limit: 1` |
| 3 | `ad.json` | 광고 일별 | `columns: ["ad_channel_id", "ad_channel", "metric(ad_cost)", "metric(conversion_value)", "metric(conversions)"]`, `group_by: ["ad_channel_id", "ad_channel"]`, `sort: [{"property": "metric(ad_cost)", "direction": "desc"}]`, `limit: 50` |
| 4 | `ad-prev.json` | 광고 일별 | 3과 같고 기간만 바로 앞 같은 길이 기간. 매체별 ROAS 추세용 |
| 5 | `daily.json` | 광고 일별 | `columns: ["date", "ad_channel_id", "ad_channel", "metric(ad_cost)", "metric(conversion_value)"]`, `group_by: ["date", "ad_channel_id", "ad_channel"]`, `filters: [{"property": "ad_channel_id", "op": "in", "values": [상위 매체 id]}]`, 기간 끝에서 거꾸로 84일, `limit: 400` |

- 5번의 상위 매체는 3번 결과에서 광고비 상위(합쳐서 광고비의 80%까지, 최대 4개)의 `ad_channel_id`다. 포화 판정용이고 나머지 매체는 "모름"이다. 담당자가 빨리 달라고 하거나 호출이 8번에 가까우면 4·5번은 건너뛴다(포화 "모름", 늘림 폭 +20% 제한은 같다).
- **일별(5번, 고정 툴 4번)은 부르면 저장해 `--daily`(`--ad-report-daily`)로 넘긴다. 넘기지 않을 거면 부르지 않는다.** 일별 때문에 스크립트가 멈추면(서버가 줄여 보냄, 한 번에 다 오지 않음, 행 수가 `total_rows`와 다름, 키 없음) 일별을 빼고 한 번 더 돌리고, 답에 `일별 자료를 온전히 받지 못해 포화는 판단하지 않았습니다.`를 적는다. 일별을 `next_page_args`로 이어 부르지 않는다. 일별 하나 때문에 계획 전체를 멈추지 않는다.
- 브랜드별로 짤 때는 1~5번에 같은 브랜드 필터를 건다.

### 고정 툴 경로 (`cigro_bi_report`가 없는 연결)

1. `cigro_profit_summary` — 정한 기간, `brands` → `profit.json`
2. `cigro_ad_report` — 같은 기간, `group_by: channel`, `limit: 50` → `ad.json`
3. `cigro_ad_report` — 바로 앞 같은 길이 기간, `group_by: channel` → `ad-prev.json`. 매체별 ROAS 추세용이다.
4. 광고비 상위 매체(합쳐서 광고비의 80%까지, 최대 4개)마다 `cigro_ad_report` — `group_by: date`, `channels: [그 매체 행의 label]`, 기간 끝에서 거꾸로 84일, `limit: 92` → `daily-1.json` … `channels`에는 2번 응답의 매체별 행에 나온 `label`을 **글자 그대로** 넣는다. 스크립트는 일별 응답을 이 label로만 매체에 맞추므로, id(`key`)나 다른 이름으로 부르면 그 일별은 쓰이지 않고 포화가 "모름"이 된다. 포화 판정용이고, 나머지 매체는 "모름"이다. 담당자가 빨리 달라고 하거나 호출이 11번에 가까우면 건너뛴다.

### 수집 확인

- 수집 중단은 스크립트가 overview로 정한다. 연결된 계정 중 하나라도 마지막 수집일이 기간 끝보다 이르면 그 매체는 미수집이다(하루라도). 광고 행이 없으면 `uncollected`에 들어가고, 행이 있으면 행은 두고 알림이 나온다.
- `알림: 광고 데이터는 …까지 있습니다`가 나오거나 수집 중단 매체가 있으면, 광고·판매가 둘 다 온전한 **마지막 한 달**로 기간을 바꿔 다시 부른다. 바꾼 이유를 결론에 적는다.
- 기간을 바꿔도 같은 매체가 계속 빠지면(오래전에 멈춘 연결) 그대로 계산하고, 결론 첫 줄에 빠진 매체를 적는다.
- 수집이 정상인데 집행이 없던 매체는 광고 행이 없다. 계획에 넣지 않는다(지금까지와 같다).

## 3. 계산

저장한 응답을 변환하고 계산한다. 두 명령을 **따로 한 번씩** 부른다. `{스킬}`은 이 스킬 폴더, `{임시}`는 응답을 저장한 임시 폴더, `{작업}`은 작업 폴더의 전체 경로다.

```
python3 {스킬}/scripts/from_mcp.py --mode plan --overview {임시}/overview.json --pnl {임시}/pnl.json --margin {임시}/margin.json --ad {임시}/ad.json [--ad-prev {임시}/ad-prev.json] [--daily {임시}/daily.json] --out {임시}/input.json
```

```
python3 {스킬}/scripts/budget.py {임시}/input.json --plan-out {작업}/광고예산-YYYY-MM.md --month YYYY-MM
```

계획 파일은 작업 폴더에, 나머지는 임시 폴더에 둔다. 같은 이름의 계획 파일이 있으면 덮어쓰기 전에 묻고, 답 끝에 `계획 파일: {전체 경로}. 다음 점검·결산 때 이 파일이 필요합니다.`를 적는다(SKILL.md 3절).

고정 툴 경로는 첫 줄의 응답 인자만 다르다: `--profit-summary profit.json --ad-report ad.json [--ad-report-prev ad-prev.json] [--ad-report-daily daily-1.json …]`. 두 경로의 인자를 섞으면 스크립트가 멈춘다.

- `--month`는 **계획할 달**(보통 이번 달 또는 다음 달)이다. 기준 기간이 아니다.
- 스크립트가 원 단위로 한 번 반올림한다. `input.json`의 숫자는 고치지 않는다.
- 매체 이름은 overview의 표시 이름으로 나온다. 계획 파일에는 매체 id(`id`)와 출처(`source`)가 함께 남아 다음 점검 때 매체를 id로 맞춘다.
- 대화에서 정해진 것은 `input.json`에 더한다: `brand`, `next_budget`(총예산), 매체의 `accept_loss`, `context`(담당자가 알려 준 사정. 이름을 키로 하는 객체다: `"context": {"메타": "진정 앰플 위주(검색어 진정 앰플)", "cigro 밖 광고비": "인플루언서 300만 원"}`. 목록이나 글 한 줄로 넣지 않는다), `history`(지난 계획 파일의 `history`와 직전 결산 요약), `settings`.
- 원가 매핑률이 50% 미만이면 `budget.py`가 손익분기를 내지 않는다. 그때는 판정 대신 원가 입력부터 권한다.
- 코드 실행을 못 쓰는 환경이면 `method.md`의 식으로 직접 계산하고 중간값(m, 손익분기 ROAS, 보정 계수)을 보여 준다. 계획 파일은 사람이 읽는 표만 만든다.
- 스크립트가 멈추면 `SKILL.md` '응답 저장과 변환'의 대응을 따른다. 오류를 숨기고 결과를 지어내지 않는다.
- **없는 값은 0으로 쓰지 않는다.** 스크립트는 받지 못한 값을 `null`로, 수집이 멈춘 매체를 `uncollected`로 넣는다. `budget.py`는 값이 빠진 매체를 `보류`("…이(가) 수집되지 않아 판정하지 않았습니다. 지금 금액을 유지합니다.")로, `uncollected` 매체를 판정 표의 `미수집` 행으로 두고(예산은 빈칸, 계획 파일의 `uncollected`에도 남는다) 나머지 매체만 계산한다.
- 미수집 매체가 있으면 총예산이 남아도 `budget.py`는 남는 돈을 다른 매체에 더 주지 않는다(그 매체 몫일 수 있어서다). 남는 금액은 `summary.unallocated`와 경고에 나온다. 답에서 그 매체 예산을 먼저 정하자고 하고, 정해지면 다시 계산한다. 총예산이 모자라면 삭감은 평소대로 하되, 총예산에 그 매체 몫이 들어 있다면 다른 매체를 더 줄여야 한다고 알린다.
- 미수집이 있으면 결론 첫 줄에 빠진 매체를 적고, "광고 기여 비중이 실제보다 낮게 나온다"는 경고를 그대로 전한다.

## 4. 답

SKILL.md 2절 모양대로 쓴다. 핵심 표는 **다음 달 미디어믹스**다. 매체, 지난달 광고비, 다음 달 예산, 증감, 판정, 목표 ROAS를 넣는다. 금액은 억·만 원으로 읽기 쉽게 쓴다.

결론 셋째 줄에는 배분의 핵심 변화를 쓴다. 예: "검색광고 3곳 +20%, 카카오모먼트·틱톡 −20%".

질문 예시(두세 개만 고른다):

- "{매체}는 주로 어떤 상품을 광고하나요? 상품 이름만 알려 주셔도 그 상품 이익률로 다시 계산합니다."
- "{매체}는 손해를 보더라도 신규 고객을 모으는 용도인가요?"
- "다음 달 광고 예산 총액이 정해져 있나요?"
- "cigro에 안 잡히는 광고비(인플루언서·오프라인 등)가 있나요?"

이어서 **보고용 요약**을 줄지 묻는다. 담당자가 원하면 아래 모양으로 쓰고, 계획 파일 맨 위에도 붙인다.

> **{월} 광고 예산안** — 총 {금액}(전월 대비 {±%})
> - 늘림: {매체}(+20%) — 광고비 1만 원당 매출 {ROAS×100}원, 남는 기준의 {배}배
> - 줄임: {매체}(−20%) — 손익분기 아래, 지난달 약 {손해}원 모자람
> - 기대 성과: 광고 전환매출 {금액}, ROAS {%}
> - 전제: {원가 매핑률·수집 상태 등 판정을 바꿀 수 있는 것 한 줄}

## 5. 답을 받으면

| 담당자 답 | 하는 일 |
|---|---|
| "{매체}는 주로 ○○ 상품" | 0) BI 경로에서 `margin.json`의 `metric(contribution_margin)`이 `null`이거나 `metric(payment_amount)`가 0 이하·`null`이면(원가가 입력된 판매가 없는 기간) `sales_stage_margin_rate`와 `products_margin_rate`를 **넣지 않는다**. 0이나 어림값을 넣지 않는다. 원가 매핑률이 0%면 `budget.py` 표의 경고에 `이 기간은 원가가 입력된 판매가 없어 상품별 이익률을 반영하지 못했습니다. 회사 전체 기준으로 계산했습니다.`가 나온다. 이 문장을 고치거나 풀어 쓰지 말고 **그대로** 답에 넣는다. 그 경고가 없으면(매핑률은 0이 아닌데 공헌이익만 `null`) 담당자에게 같은 문장을 그대로 말한다. 1) 회사 전체의 판매 단계 이익률을 `totals.sales_stage_margin_rate`에 넣는다. BI 경로는 `margin.json`(손익 일별(빠름))의 `metric(contribution_margin) ÷ metric(payment_amount)`, 고정 툴 경로는 `cigro_sales_report` `group_by: total`(같은 기간)의 `contribution_margin ÷ actual_payment`다. 2) 상품을 받는다. BI 경로는 손익 일별(빠름)에 `columns: ["product_id", "product_name", "metric(payment_amount)", "metric(gross_profit)", "metric(margin_rate)", "metric(contribution_margin)"]`, `group_by: ["product_id", "product_name"]`, `filters: [{"property": "product_name", "op": "contains", "values": ["○○"]}]`, `limit: 200`. 고정 툴 경로는 `cigro_sales_report` `group_by: product`, `search: ○○`, `limit: 200`. 결제금액 가중 `contribution_margin ÷ payment`를 그 매체의 `products_margin_rate`에, 상품 이름을 `products_label`에 넣는다(이 값들은 스크립트가 아니라 받은 응답에서 그대로 옮긴다). 원가 매핑률이 100%가 아니면 1)과 2) 모두 **원가가 입력된 매출끼리**로 나눈다. 원가 입력분 결제금액은 `gross_profit ÷ margin_rate`로 구한다. 이렇게 해야 원가 누락 비율 차이로 판정이 흔들리지 않는다. 결과가 200행으로 잘렸으면 "상위 200개 상품 기준"이라고 적는다. 상위 상품 몇 개를 이름으로 보여 주고 맞는지 묻는다. `context`에도 `{"{매체}": "○○ 위주(검색어 ○○)"}`로 남긴다(매체 이름이 키, 이미 있는 키는 덮어쓴다) |
| "{매체}는 신규 고객용, 손해 괜찮아" | 그 매체에 `accept_loss: true`를 넣고 `context`에 남긴다. 줄이지 않지만 손해 추정액은 보여 준다 |
| 총예산 | `input.json`의 `next_budget`에 넣는다. 줄인 매체에서 나온 돈만큼만 늘림 매체에 나눈다(늘림 폭이 +20%보다 작아질 수 있다) |
| cigro 밖 광고비 | `context`에 금액을 남기고 결론 아래에 따로 적는다. 판정에는 넣지 않는다 |

다시 돌린 뒤에는 **바뀐 판정부터** 말한다. 예: "메타가 유지 → 줄임으로 바뀌었습니다. 세트 상품 이익률이 32%라 손익분기가 300%로 올라갔기 때문입니다." 계획 파일도 다시 만든다.

판정이 나온 뒤에 할 만한 다음 일: 줄임 매체가 있으면 "{매체} 캠페인별로 어디서 새는지 볼까요?"라고 묻는다. 이때는 BI 경로면 광고 일별을 그 매체의 `ad_channel_id`로 거르고 캠페인 칸으로 묶어(칸 이름은 catalog에서 확인), 고정 툴 경로면 `cigro_ad_report` `group_by: campaign`, `channels: [매체]`로 본다.
