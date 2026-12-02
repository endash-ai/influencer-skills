#!/usr/bin/env python3
"""계획 대비 실적 — 주간 점검(달 중간)과 월말 결산.

budget.py --plan-out 으로 만든 계획 파일과, cigro_ad_report(group_by=channel, 이번 달 1일 ~ as_of) 숫자를 받는다.
as_of 가 그 달 마지막 날이면 결산, 아니면 주간 점검으로 본다. 표준 라이브러리만 쓴다.

사용:
  python3 track.py 광고예산-2026-12.md actual.json          # 마크다운
  python3 track.py 광고예산-2026-12.md actual.json --json   # JSON(결산이면 다음 계획의 history 에 넣을 요약 포함)
  python3 track.py --example                                # actual.json 예시

actual.json: {"as_of": "2026-12-10", "channels": [{"name", "ad_cost", "conversion_value", "conversions"}],
              "actual_payment": 결제금액(선택, cigro_profit_summary current.actual_payment)}
"""
from __future__ import annotations

import calendar
import datetime as dt
import json
import re
import sys

START, END = "<!-- ad-budget-plan:start -->", "<!-- ad-budget-plan:end -->"

TH = {
    "min_days_for_roas": 7,     # 이보다 적게 지났으면 ROAS 는 판단하지 않는다(초반 변동)
    "over_pace": 1.10,          # 월말 예상 소진이 예산의 이 배 이상이면 많이 씀
    "under_pace": 0.85,         # 이 배 미만이면 덜 씀
    "roas_miss": 0.80,          # 실제 ROAS 가 목표의 이 배 미만이면 목표 미달
}

EXAMPLE = {
    "as_of": "2026-12-10",
    "_note": "channels 는 cigro_ad_report(group_by=channel, from=이번 달 1일, to=as_of) rows 의 label·metrics. "
             "as_of 는 광고 데이터가 들어온 마지막 날(보통 어제).",
    "channels": [
        {"name": "메타", "ad_cost": 7_400_000, "conversion_value": 19_000_000, "conversions": 380},
        {"name": "네이버 검색광고", "ad_cost": 3_100_000, "conversion_value": 12_500_000, "conversions": 260},
    ],
}


def load_plan(path):
    text = open(path, encoding="utf-8").read()
    m = re.search(re.escape(START) + r"\s*```json\s*(.*?)\s*```\s*" + re.escape(END), text, re.S)
    if not m:
        raise ValueError("계획 파일에서 계획 블록을 찾지 못했습니다. budget.py --plan-out 으로 만든 파일인지 확인해 주세요.")
    return json.loads(m.group(1))


def _n(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0


def track(plan, actual):
    month = plan["month"]
    y, mo = map(int, month.split("-"))
    days = calendar.monthrange(y, mo)[1]
    as_of = dt.date.fromisoformat(actual["as_of"])
    if (as_of.year, as_of.month) != (y, mo):
        raise ValueError(f"as_of({as_of})가 계획 달({month})이 아닙니다.")
    elapsed = as_of.day
    ratio = elapsed / days
    closing = elapsed == days
    # 계획의 목표 ROAS·목표 전환매출은 겹친 전환을 깎은(보정) 값이다. 실적도 같은 비율로 깎아 견준다.
    scale = plan.get("attribution_scale") or 1.0
    got = {str(c.get("name")): c for c in actual.get("channels") or []}
    rows, seen = [], set()

    for c in plan["channels"]:
        name = c["name"]
        seen.add(name)
        a = got.get(name) or {}
        spent, platform_conv = _n(a.get("ad_cost")), _n(a.get("conversion_value"))
        conv = platform_conv * scale
        budget = _n(c.get("budget"))
        roas = conv / spent * 100 if spent > 0 else None
        platform_roas = platform_conv / spent * 100 if spent > 0 else None
        projected = spent / elapsed * days
        pace = projected / budget if budget > 0 else None
        target = c.get("target_roas")
        be = c.get("breakeven_roas")
        flags = []
        if budget > 0 and spent == 0:
            flags.append("집행 없음")
        elif pace is not None and pace >= TH["over_pace"]:
            flags.append("많이 씀")
        elif pace is not None and pace < TH["under_pace"]:
            flags.append("덜 씀")
        judge_roas = elapsed >= TH["min_days_for_roas"] and roas is not None
        # 계획 때 이미 손익분기 아래로 알고 둔 매체(줄임 등)는 목표 대비로만 본다 — 매주 같은 경고를 되풀이하지 않는다.
        planned_above = bool(be and target and target >= be)
        if judge_roas and planned_above and roas < be:
            flags.append("손익분기 아래")
        elif judge_roas and target and roas < target * TH["roas_miss"]:
            flags.append("목표 미달")
        remaining_days = days - elapsed
        daily_left = (budget - spent) / remaining_days if remaining_days > 0 else None
        rows.append({
            "name": name, "decision": c.get("decision"), "budget": budget, "spent": spent,
            "spent_ratio": spent / budget if budget > 0 else None, "projected": projected, "pace": pace,
            "roas": roas, "platform_roas": platform_roas, "target_roas": target, "breakeven_roas": be,
            "conversion_value": conv, "target_conversion_value": c.get("target_conversion_value"),
            "daily_budget_left": daily_left, "flags": flags or ["정상"],
        })
    for name, a in got.items():
        if name not in seen and _n(a.get("ad_cost")) > 0:
            spent, platform_conv = _n(a.get("ad_cost")), _n(a.get("conversion_value"))
            conv = platform_conv * scale
            rows.append({"name": name, "decision": None, "budget": 0.0, "spent": spent, "spent_ratio": None,
                         "projected": spent / elapsed * days, "pace": None,
                         "roas": conv / spent * 100 if spent else None,
                         "platform_roas": platform_conv / spent * 100 if spent else None,
                         "target_roas": None, "breakeven_roas": None,
                         "conversion_value": conv, "target_conversion_value": None, "daily_budget_left": None,
                         "flags": ["계획에 없음"]})

    tot_budget = sum(r["budget"] for r in rows)
    tot_spent = sum(r["spent"] for r in rows)
    tot_conv = sum(r["conversion_value"] for r in rows)
    tot_target_conv = sum(_n(r["target_conversion_value"]) for r in rows)
    summary = {
        "month": month, "as_of": actual["as_of"], "mode": "결산" if closing else "주간 점검",
        "elapsed_days": elapsed, "days": days, "elapsed_ratio": ratio,
        "budget": tot_budget, "spent": tot_spent, "projected": tot_spent / elapsed * days,
        "roas": tot_conv / tot_spent * 100 if tot_spent else None,
        "target_roas": tot_target_conv / tot_budget * 100 if tot_budget else None,
        "roas_judged": elapsed >= TH["min_days_for_roas"],
        "attribution_scale": scale,
        "actual_payment": actual.get("actual_payment"),
        "notes": [],
    }
    if not summary["roas_judged"]:
        summary["notes"].append(f"이번 달이 {elapsed}일밖에 지나지 않아 ROAS는 판단하지 않고 소진 속도만 봤습니다.")
    if scale < 1.0:
        summary["notes"].append(f"ROAS는 계획 때처럼 겹친 전환을 깎은 값(플랫폼 보고 × {scale:.2f})입니다. "
                                f"광고 관리자 화면 숫자와 견주려면 {1 / scale:.2f}배 하세요.")

    if closing:
        # 결산: 판정별로 목표를 얼마나 맞혔는지 → 다음 계획의 기준을 고칠지 판단 근거
        by_decision = {}
        for r in rows:
            if r["decision"] and r["target_conversion_value"]:
                d = by_decision.setdefault(r["decision"], {"target": 0.0, "actual": 0.0})
                d["target"] += _n(r["target_conversion_value"])
                d["actual"] += r["conversion_value"]
        hints = []
        up = by_decision.get("늘림")
        if up and up["target"] > 0 and up["actual"] / up["target"] < 0.85:
            hints.append(f"늘린 매체의 전환매출이 목표의 {up['actual'] / up['target'] * 100:.0f}%였습니다. "
                         "늘린 돈의 효율을 더 낮게 잡도록 settings.increase_haircut 을 0.85에서 0.7로 낮출지 담당자에게 묻습니다.")
        for r in rows:
            if r["target_roas"] and r["roas"] and r["spent"] > 0 and abs(r["roas"] / r["target_roas"] - 1) > 0.2:
                hints.append(f"{r['name']}: ROAS가 목표 {r['target_roas']:.0f}% 대비 {r['roas']:.0f}%로 크게 빗나갔습니다. 원인(소재·시즌·행사)을 담당자에게 묻습니다.")
        summary["hints"] = hints
        summary["history_entry"] = {
            "month": month, "budget": tot_budget, "spent": tot_spent,
            "target_conversion_value": tot_target_conv, "conversion_value": tot_conv,
            "by_decision": by_decision,
            "channels": {r["name"]: {"budget": r["budget"], "spent": r["spent"], "target_roas": r["target_roas"],
                                     "roas": r["roas"]} for r in rows},
        }
    return {"summary": summary, "channels": rows}


def _w(v):
    return "-" if v is None else f"{v:,.0f}"


def _r(v):
    return "-" if v is None else f"{v:.0f}%"


def _p(v):
    return "-" if v is None else f"{v * 100:.0f}%"


def to_markdown(res):
    s, rows = res["summary"], res["channels"]
    out = [f"## {s['month']} {s['mode']} ({s['as_of']}까지, {s['elapsed_days']}/{s['days']}일)", "",
           f"- 쓴 돈 {_w(s['spent'])}원 / 예산 {_w(s['budget'])}원 (기간 경과 {_p(s['elapsed_ratio'])})",
           f"- 이 속도면 월말 {_w(s['projected'])}원 (예산의 {_p(s['projected'] / s['budget'] if s['budget'] else None)})",
           f"- ROAS {_r(s['roas'])} / 목표 {_r(s['target_roas'])}"]
    if s.get("actual_payment"):
        out.append(f"- 같은 기간 결제금액 {_w(s['actual_payment'])}원, 광고비 비중 {_p(s['spent'] / s['actual_payment'])}")
    out += [""] + [f"> {n}" for n in s["notes"]] + ([""] if s["notes"] else [])
    out += ["| 매체 | 예산 | 쓴 돈(소진율) | 월말 예상 | 보정 ROAS / 목표 | 상태 | 남은 하루 예산 |", "|---|---|---|---|---|---|---|"]
    order = {"손익분기 아래": 0, "목표 미달": 1, "많이 씀": 2, "계획에 없음": 3, "집행 없음": 4, "덜 씀": 5, "정상": 9}
    for r in sorted(rows, key=lambda r: min(order.get(f, 8) for f in r["flags"])):
        out.append(f"| {r['name']} | {_w(r['budget'])} | {_w(r['spent'])} ({_p(r['spent_ratio'])}) | {_w(r['projected'])} | "
                   f"{_r(r['roas'])} / {_r(r['target_roas'])} | {', '.join(r['flags'])} | {_w(r['daily_budget_left'])} |")
    for h in s.get("hints") or []:
        out.append(f"- {h}")
    return "\n".join(out)


def main(argv):
    if "--example" in argv:
        print(json.dumps(EXAMPLE, ensure_ascii=False, indent=2))
        return 0
    paths = [a for a in argv if not a.startswith("--")]
    if len(paths) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        plan = load_plan(paths[0])
        actual = json.load(open(paths[1], encoding="utf-8"))
        res = track(plan, actual)
    except (ValueError, KeyError) as e:
        print(f"입력 오류: {e}", file=sys.stderr)
        return 1
    print(json.dumps(res, ensure_ascii=False, indent=2) if "--json" in argv else to_markdown(res))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
