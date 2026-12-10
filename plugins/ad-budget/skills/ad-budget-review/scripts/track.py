#!/usr/bin/env python3
"""계획 대비 실적 — 주간 점검(달 중간)과 월말 결산.

budget.py --plan-out 으로 만든 계획 파일과, cigro_ad_report(group_by=channel, 이번 달 1일 ~ as_of) 숫자를 받는다.
as_of 가 그 달 마지막 날이면 결산, 아니면 주간 점검으로 본다. 표준 라이브러리만 쓴다.

사용:
  python3 track.py 광고예산-2026-12.md actual.json          # 마크다운
  python3 track.py 광고예산-2026-12.md actual.json --json   # JSON(결산이면 다음 계획의 history 에 넣을 요약 포함)
  python3 track.py --example                                # actual.json 예시

actual.json: {"as_of": "2026-12-10", "channels": [{"name", "ad_cost", "conversion_value", "conversions"}],
              "actual_payment": 결제금액(선택, cigro_profit_summary current.actual_payment),
              "uncollected": [{"name": 매체, "reason": 이유}](선택),
              "source": "bi"|"fixed"(선택, from_mcp.py 가 넣는다. 계획 파일의 source 와 다르면 결산에 한 줄)}
actual.json 은 scripts/from_mcp.py --mode track 으로 만든다(툴 응답을 옮겨 적지 않는다).

값이 없으면 0이 아니라 "미수집"이다. 숫자(0 포함)만 수집된 값으로 본다.
  - 계획 매체인데 channels 에 행이 없거나, ad_cost 가 null·없음, 또는 uncollected 에 있음 → 미수집(매체 전체)
  - ad_cost 는 있고 conversion_value 가 null·없음 → 전환 미수집
실제로 집행이 없었던 매체는 ad_cost·conversion_value·conversions 를 0으로 명시한 행으로 넣는다.
미수집 매체는 판단하지 않고, 합계·ROAS 는 수집된 매체끼리만 낸다.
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


def _has(v):
    """수집된 값인가: 숫자(0 포함)만 수집된 값이다. null·키 없음은 미수집."""
    return isinstance(v, (int, float)) and not isinstance(v, bool)


UNCOLLECTED, CONV_UNCOLLECTED, PLANNED_UNCOLLECTED = "미수집", "전환 미수집", "계획 때 미수집"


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
    # 미수집을 명시한 매체(이유 포함). 행이 있어도 이쪽이 우선한다.
    declared = {}
    for u in actual.get("uncollected") or []:
        if isinstance(u, dict) and u.get("name"):
            declared[str(u["name"])] = str(u.get("reason") or "").strip()
        elif isinstance(u, str):
            declared[u] = ""
    rows, seen = [], set()

    for c in plan["channels"]:
        name = c["name"]
        seen.add(name)
        a = got.get(name)
        budget = _n(c.get("budget"))
        target = c.get("target_roas")
        be = c.get("breakeven_roas")
        status, reason = None, None
        if name in declared:
            status, reason = UNCOLLECTED, declared[name] or "미수집으로 표시됨"
        elif a is None:
            status, reason = UNCOLLECTED, "실적에 행이 없음"
        elif not _has(a.get("ad_cost")):
            status, reason = UNCOLLECTED, "광고비 값이 비어 있음"
        elif not _has(a.get("conversion_value")):
            status, reason = CONV_UNCOLLECTED, "전환매출 값이 비어 있음"
        if status == UNCOLLECTED:
            # 판단하지 않는다. 쓴 돈·ROAS·월말 예상·남은 하루 예산은 모른다.
            rows.append({
                "name": name, "decision": c.get("decision"), "budget": budget, "spent": None,
                "spent_ratio": None, "projected": None, "pace": None,
                "roas": None, "platform_roas": None, "target_roas": target, "breakeven_roas": be,
                "conversion_value": None, "target_conversion_value": c.get("target_conversion_value"),
                "daily_budget_left": None, "flags": [UNCOLLECTED], "uncollected_reason": reason,
            })
            continue
        a = a or {}
        spent = _n(a.get("ad_cost"))
        projected = spent / elapsed * days
        pace = projected / budget if budget > 0 else None
        remaining_days = days - elapsed
        daily_left = (budget - spent) / remaining_days if remaining_days > 0 else None
        if status == CONV_UNCOLLECTED:
            # 광고비는 쓴 돈 합계에 넣고, ROAS 는 판단하지 않는다(합계 ROAS 의 분자·분모에서도 뺀다).
            rows.append({
                "name": name, "decision": c.get("decision"), "budget": budget, "spent": spent,
                "spent_ratio": spent / budget if budget > 0 else None, "projected": projected, "pace": pace,
                "roas": None, "platform_roas": None, "target_roas": target, "breakeven_roas": be,
                "conversion_value": None, "target_conversion_value": c.get("target_conversion_value"),
                "daily_budget_left": daily_left, "flags": [CONV_UNCOLLECTED], "uncollected_reason": reason,
            })
            continue
        platform_conv = _n(a.get("conversion_value"))
        conv = platform_conv * scale
        roas = conv / spent * 100 if spent > 0 else None
        platform_roas = platform_conv / spent * 100 if spent > 0 else None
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
        rows.append({
            "name": name, "decision": c.get("decision"), "budget": budget, "spent": spent,
            "spent_ratio": spent / budget if budget > 0 else None, "projected": projected, "pace": pace,
            "roas": roas, "platform_roas": platform_roas, "target_roas": target, "breakeven_roas": be,
            "conversion_value": conv, "target_conversion_value": c.get("target_conversion_value"),
            "daily_budget_left": daily_left, "flags": flags or ["정상"],
        })
    # 월초 계획 때 수집되지 않아 계획에서 빠진 매체(계획 파일 uncollected). 예산은 0이 아니라 "없음"이다.
    planned_unc = {}
    for u in plan.get("uncollected") or []:
        if isinstance(u, dict) and u.get("name"):
            planned_unc[str(u["name"])] = str(u.get("reason") or "").strip()
        elif isinstance(u, str):
            planned_unc[u] = ""
    for name, plan_reason in planned_unc.items():
        if name in seen:
            continue
        seen.add(name)
        a = got.get(name)
        if name in declared or a is None or not _has(a.get("ad_cost")):
            # 실적이 밝힌 이유 → 없으면 계획 파일의 이유(행이 없을 때) → 일반 문구 (QA-E3-4)
            reason = declared.get(name) or ((plan_reason or "실적에 행이 없음") if a is None else "광고비 값이 비어 있음")
            rows.append({
                "name": name, "decision": None, "budget": None, "spent": None, "spent_ratio": None,
                "projected": None, "pace": None, "roas": None, "platform_roas": None,
                "target_roas": None, "breakeven_roas": None, "conversion_value": None,
                "target_conversion_value": None, "daily_budget_left": None, "flags": [UNCOLLECTED],
                "uncollected_reason": reason, "planned_uncollected": True,
            })
            continue
        spent = _n(a.get("ad_cost"))
        conv_ok = _has(a.get("conversion_value"))
        platform_conv = _n(a.get("conversion_value"))
        conv = platform_conv * scale if conv_ok else None
        rows.append({
            "name": name, "decision": None, "budget": None, "spent": spent, "spent_ratio": None,
            "projected": spent / elapsed * days, "pace": None,
            "roas": conv / spent * 100 if conv_ok and spent else None,
            "platform_roas": platform_conv / spent * 100 if conv_ok and spent else None,
            "target_roas": None, "breakeven_roas": None, "conversion_value": conv,
            "target_conversion_value": None, "daily_budget_left": None,
            # 전환매출까지 비었으면 v1 의 전환 미수집 규칙(경고·잠정 결산)을 그대로 쓴다.
            "flags": [PLANNED_UNCOLLECTED] + ([] if conv_ok else [CONV_UNCOLLECTED]),
            "planned_uncollected": True, "planned_reason": plan_reason,
            **({} if conv_ok else {"uncollected_reason": "전환매출 값이 비어 있음"}),
        })
    # 실적 uncollected 에 계획에도 실적 행에도 없는 매체: 판단할 수 없지만 알린다.
    unplanned_declared = [(n, r) for n, r in declared.items() if n not in seen]
    for name, a in got.items():
        if name not in seen and name not in declared and _n(a.get("ad_cost")) > 0:
            spent = _n(a.get("ad_cost"))
            conv_ok = _has(a.get("conversion_value"))
            platform_conv = _n(a.get("conversion_value"))
            conv = platform_conv * scale if conv_ok else None
            rows.append({"name": name, "decision": None, "budget": 0.0, "spent": spent, "spent_ratio": None,
                         "projected": spent / elapsed * days, "pace": None,
                         "roas": conv / spent * 100 if conv_ok and spent else None,
                         "platform_roas": platform_conv / spent * 100 if conv_ok and spent else None,
                         "target_roas": None, "breakeven_roas": None,
                         "conversion_value": conv, "target_conversion_value": None, "daily_budget_left": None,
                         # 계획에 없는 매체라도 전환매출이 비었으면 v1 의 전환 미수집 규칙(경고·잠정 결산)을 쓴다.
                         "flags": ["계획에 없음"] + ([] if conv_ok else [CONV_UNCOLLECTED]),
                         **({} if conv_ok else {"uncollected_reason": "전환매출 값이 비어 있음"})})

    missing = [r for r in rows if r["flags"] == [UNCOLLECTED]]
    conv_missing = [r for r in rows if CONV_UNCOLLECTED in r["flags"]]
    incomplete = bool(missing or conv_missing or unplanned_declared)
    # 쓴 돈·예산·월말 예상은 예산이 있고 광고비가 수집된 매체끼리(계획 때 미수집 매체는 예산이 없어 뺀다),
    # ROAS 는 광고비와 전환매출이 모두 수집된 매체끼리.
    unbudgeted = [r for r in rows if PLANNED_UNCOLLECTED in r["flags"]]
    spend_rows = [r for r in rows if r["spent"] is not None and r not in unbudgeted]
    roas_rows = [r for r in spend_rows + unbudgeted if r["conversion_value"] is not None]
    tot_budget = sum(r["budget"] for r in spend_rows)
    tot_spent = sum(r["spent"] for r in spend_rows)
    # 월초 계획에서 값 미수집으로 보류해 목표가 없는 계획 매체는 합계 ROAS·목표 ROAS 양쪽에서 뺀다(분자·분모를 맞춘다).
    # 뺐다는 사실과 "포함하면 ROAS"는 따로 적는다(조용히 빼지 않는다). 실적은 온전하므로 잠정으로 올리지 않는다.
    all_roas_rows = roas_rows
    no_target = [r for r in all_roas_rows if (r["decision"] is not None or r in unbudgeted)
                 and not _has(r["target_conversion_value"])]
    roas_rows = [r for r in all_roas_rows if r not in no_target]
    tot_conv = sum(r["conversion_value"] for r in roas_rows)
    roas_spent = sum(r["spent"] for r in roas_rows)
    tot_target_conv = sum(_n(r["target_conversion_value"]) for r in roas_rows)
    tot_target_budget = sum(r["budget"] for r in roas_rows)
    mode = "결산" if closing else "주간 점검"
    summary = {
        "month": month, "as_of": actual["as_of"], "mode": f"{mode}(잠정)" if closing and incomplete else mode,
        "elapsed_days": elapsed, "days": days, "elapsed_ratio": ratio,
        "budget": tot_budget, "spent": tot_spent, "projected": tot_spent / elapsed * days,
        "roas": tot_conv / roas_spent * 100 if roas_spent else None,
        "target_roas": tot_target_conv / tot_target_budget * 100 if tot_target_budget else None,
        "roas_judged": elapsed >= TH["min_days_for_roas"],
        "attribution_scale": scale,
        "actual_payment": actual.get("actual_payment"),
        "notes": [],
    }
    if incomplete:
        summary["incomplete"] = True
        summary["uncollected"] = [r["name"] for r in missing + conv_missing] + [n for n, _ in unplanned_declared]
        summary["uncollected_budget"] = sum(r["budget"] for r in missing if r["budget"] is not None)
        summary["uncollected_count"] = len([r for r in missing if not r.get("planned_uncollected")])
        summary["uncollected_unbudgeted_count"] = len([r for r in missing if r.get("planned_uncollected")])
        summary["uncollected_unplanned"] = [n for n, _ in unplanned_declared]
        budgeted_missing = [r for r in missing if not r.get("planned_uncollected")]
        planned_missing = [r for r in missing if r.get("planned_uncollected")]
        # 계획 때도 미수집이던 매체는 매체마다 줄을 만들지 않고 이유별로 묶어 한 줄로 알린다(QA-E3-4).
        # 이유를 앞에 둔다(ADB-007 v1.7 7.4): "… 않았습니다. {이유 1}: A, B. {이유 2}: C."
        by_reason = {}
        for r in planned_missing:
            by_reason.setdefault(r["uncollected_reason"], []).append(r["name"])
        planned_line = ([f"계획 때도 미수집이던 {len(planned_missing)}개 매체가 이번에도 수집되지 않아 판단하지 않았습니다. "
                         + " ".join(f"{why}: {', '.join(ns)}." for why, ns in by_reason.items())]
                        if planned_missing else [])
        summary["warnings"] = [
            f"{r['name']} 실적이 수집되지 않았습니다({r['uncollected_reason']}). 이 매체는 판단하지 않았고 합계에서 뺐습니다. "
            "수집을 복구한 뒤 다시 점검하세요." for r in budgeted_missing] + planned_line + [
            f"{r['name']} 전환매출이 수집되지 않았습니다({r['uncollected_reason']}). 이 매체의 ROAS는 판단하지 않았고 "
            "합계 ROAS에서 뺐습니다" + ("(광고비는 계획 때 미수집 매체로 따로 적었습니다)" if r in unbudgeted
                                     else "(광고비는 쓴 돈 합계에 넣었습니다)") +
            ". 수집을 복구한 뒤 다시 점검하세요." for r in conv_missing] + [
            f"{n} 실적이 수집되지 않았습니다({r or '미수집으로 표시됨'}). 계획에 없는 매체라 판단하지 않았습니다."
            for n, r in unplanned_declared]
    if unbudgeted:
        summary["unbudgeted"] = [r["name"] for r in unbudgeted]
        summary["unbudgeted_spent"] = sum(r["spent"] for r in unbudgeted)
    if no_target:
        all_spent = sum(r["spent"] for r in all_roas_rows)
        summary["no_target"] = [r["name"] for r in no_target]
        summary["roas_all"] = sum(r["conversion_value"] for r in all_roas_rows) / all_spent * 100 if all_spent else None
        summary["notes"] += [f"{r['name']}은(는) 계획 때 값이 수집되지 않아 목표가 없습니다. 목표 대비 합계에서 뺐습니다."
                             for r in no_target]
    if not summary["roas_judged"]:
        summary["notes"].append(f"이번 달이 {elapsed}일밖에 지나지 않아 ROAS는 판단하지 않고 소진 속도만 봤습니다.")
    if scale < 1.0:
        summary["notes"].append(f"ROAS는 계획 때처럼 겹친 전환을 깎은 값(플랫폼 보고 × {scale:.2f})입니다. "
                                f"광고 관리자 화면 숫자와 견주려면 {1 / scale:.2f}배 하세요.")

    # 계획과 실적을 서로 다른 리포트 툴(BI·고정)에서 읽은 달의 결산에는 한 줄을 붙인다(ADB-007 v1.3 2.4).
    if closing and plan.get("source") and actual.get("source") and plan["source"] != actual["source"]:
        summary["notes"].append("이번 달 계획과 실적은 서로 다른 리포트 툴에서 읽었습니다.")

    if closing:
        # 결산: 판정별로 목표를 얼마나 맞혔는지 → 다음 계획의 기준을 고칠지 판단 근거
        by_decision = {}
        for r in roas_rows:
            if r["decision"] and r["target_conversion_value"]:
                d = by_decision.setdefault(r["decision"], {"target": 0.0, "actual": 0.0})
                d["target"] += _n(r["target_conversion_value"])
                d["actual"] += r["conversion_value"]
        hints = []
        up = by_decision.get("늘림")
        if up and up["target"] > 0 and up["actual"] / up["target"] < 0.85:
            hints.append(f"늘린 매체의 전환매출이 목표의 {up['actual'] / up['target'] * 100:.0f}%였습니다. "
                         "늘린 돈의 효율을 더 낮게 잡도록 settings.increase_haircut 을 0.85에서 0.7로 낮출지 담당자에게 묻습니다.")
        for r in roas_rows:
            if r["target_roas"] and r["roas"] and r["spent"] > 0 and abs(r["roas"] / r["target_roas"] - 1) > 0.2:
                hints.append(f"{r['name']}: ROAS가 목표 {r['target_roas']:.0f}% 대비 {r['roas']:.0f}%로 크게 빗나갔습니다. 원인(소재·시즌·행사)을 담당자에게 묻습니다.")
        summary["hints"] = hints
        # history 맨 위 숫자는 서로 나눠도 되는 것만 둔다. budget·spent 는 광고비가 수집된 매체 범위이고,
        # conversion_value·target_conversion_value 는 그와 같은 범위일 때만 숫자다. 범위가 다르면 null 로 두고
        # ROAS·목표 대비용 숫자는 roas_scope(광고비·전환매출·목표가 다 있는 계획 매체끼리)에 묶는다.
        plan_spend = [r for r in spend_rows if r["decision"] is not None]
        conv_top = (sum(r["conversion_value"] for r in spend_rows)
                    if all(r["conversion_value"] is not None for r in spend_rows) else None)
        target_top = (sum(_n(r["target_conversion_value"]) for r in plan_spend)
                      if conv_top is not None and all(_has(r["target_conversion_value"]) for r in plan_spend) else None)
        summary["history_entry"] = {
            "month": month, "budget": tot_budget, "spent": tot_spent,
            "target_conversion_value": target_top, "conversion_value": conv_top,
            "by_decision": by_decision,
            "channels": {r["name"]: {"budget": r["budget"], "spent": r["spent"], "target_roas": r["target_roas"],
                                     "roas": r["roas"]} for r in rows},
        }
        if conv_top is None or target_top is None:
            # 계획에 없는 매체는 목표가 없어도 전환매출이 있으면 범위에 남는다(예산 0·목표 0).
            scope = [r for r in spend_rows if r["conversion_value"] is not None
                     and (r["decision"] is None or _has(r["target_conversion_value"]))]

            def why(r):
                if r["decision"] is None:
                    return "계획에 없음 · " + CONV_UNCOLLECTED
                return CONV_UNCOLLECTED if r["conversion_value"] is None else "목표 없음"
            summary["history_entry"]["roas_scope"] = {
                "budget": sum(r["budget"] for r in scope), "spent": sum(r["spent"] for r in scope),
                "conversion_value": sum(r["conversion_value"] for r in scope),
                "target_conversion_value": sum(_n(r["target_conversion_value"]) for r in scope),
                # 맨 위 spent 범위에는 있는데 roas_scope 에 없는 매체를 모두 적는다
                # (맨 위 spent − roas_scope.spent = excluded 매체들의 쓴 돈 합).
                "excluded": [{"name": r["name"], "why": why(r)} for r in spend_rows if r not in scope],
            }
        if unbudgeted:
            h = summary["history_entry"]
            h["unbudgeted"] = [{"name": r["name"], "spent": r["spent"], "conversion_value": r["conversion_value"],
                                "reason": r.get("planned_reason") or ""} for r in unbudgeted]
            for r in unbudgeted:
                h["channels"][r["name"]] = {"budget": None, "spent": r["spent"], "target_roas": None,
                                            "roas": r["roas"], "status": ", ".join(r["flags"])}
        if incomplete:
            # 잠정 결산: 미수집 매체는 판정별 집계·힌트에서 뺐다. 다음 계획이 이 달을 온전한 달로 읽지 않도록 표시한다.
            h = summary["history_entry"]
            h["incomplete"] = True
            h["uncollected"] = list(summary["uncollected"])
            for r in missing:
                h["channels"][r["name"]] = {"budget": r["budget"], "spent": None, "roas": None, "status": UNCOLLECTED}
            for r in conv_missing:
                if r in unbudgeted:
                    continue
                h["channels"][r["name"]] = {"budget": r["budget"], "spent": r["spent"], "target_roas": r["target_roas"],
                                            "roas": None, "status": ", ".join(r["flags"])}
    return {"summary": summary, "channels": rows}


def _w(v):
    return "-" if v is None else f"{v:,.0f}"


def _r(v):
    return "-" if v is None else f"{v:.0f}%"


def _p(v):
    return "-" if v is None else f"{v * 100:.0f}%"


def to_markdown(res):
    s, rows = res["summary"], res["channels"]
    out = [f"## {s['month']} {s['mode']} ({s['as_of']}까지, {s['elapsed_days']}/{s['days']}일)", ""]
    if s.get("warnings"):
        out += [f"> ⚠ {w}" for w in s["warnings"]] + [""]
    head = f"- 쓴 돈 {_w(s['spent'])}원 / "
    if s.get("uncollected_count") or s.get("uncollected_unbudgeted_count"):
        head += f"수집된 매체 예산 {_w(s['budget'])}원"
    else:
        head += f"예산 {_w(s['budget'])}원"
    if s.get("uncollected_count"):
        head += f" · 미수집 {s['uncollected_count']}개 매체(예산 {_w(s['uncollected_budget'])}원) 제외"
    if s.get("uncollected_unbudgeted_count"):
        head += f" · 미수집 {s['uncollected_unbudgeted_count']}개 매체(계획 때도 미수집이라 예산 없음) 제외"
    if s.get("unbudgeted"):
        head += (f" · 계획 때 미수집 {len(s['unbudgeted'])}개 매체({', '.join(s['unbudgeted'])}, "
                 f"쓴 돈 {_w(s['unbudgeted_spent'])}원) 제외")
    out.append(head + f" (기간 경과 {_p(s['elapsed_ratio'])})")
    out += [f"- 이 속도면 월말 {_w(s['projected'])}원 (예산의 {_p(s['projected'] / s['budget'] if s['budget'] else None)})",
            f"- ROAS {_r(s['roas'])} / 목표 {_r(s['target_roas'])}" + (
                f" · 목표가 없는 매체 {len(s['no_target'])}개({', '.join(s['no_target'])}) 제외, 포함하면 ROAS {_r(s['roas_all'])}"
                if s.get("no_target") else "")]
    # 광고비가 빠진 매체가 있으면 결제금액 대비 광고비 비중은 낮게 나오므로 내지 않는다.
    # 계획 때 미수집 매체의 광고비도 실제로 쓴 돈이므로 비중에는 넣는다.
    if s.get("actual_payment") and not (s.get("uncollected_count") or s.get("uncollected_unbudgeted_count")
                                        or s.get("uncollected_unplanned")):
        ad_spent = s["spent"] + (s.get("unbudgeted_spent") or 0)
        out.append(f"- 같은 기간 결제금액 {_w(s['actual_payment'])}원, 광고비 비중 {_p(ad_spent / s['actual_payment'])}")
    out += [""] + [f"> {n}" for n in s["notes"]] + ([""] if s["notes"] else [])
    out += ["| 매체 | 예산 | 쓴 돈(소진율) | 월말 예상 | 보정 ROAS / 목표 | 상태 | 남은 하루 예산 |", "|---|---|---|---|---|---|---|"]
    order = {UNCOLLECTED: -2, CONV_UNCOLLECTED: -1,
             "손익분기 아래": 0, "목표 미달": 1, "많이 씀": 2, "계획에 없음": 3, PLANNED_UNCOLLECTED: 3,
             "집행 없음": 4, "덜 씀": 5, "정상": 9}
    for r in sorted(rows, key=lambda r: min(order.get(f, 8) for f in r["flags"])):
        spent = ("-" if r["spent"] is None else _w(r["spent"]) if r["budget"] is None
                 else f"{_w(r['spent'])} ({_p(r['spent_ratio'])})")
        roas = ("-" if r["flags"][0] in (UNCOLLECTED, CONV_UNCOLLECTED) or CONV_UNCOLLECTED in r["flags"]
                else f"{_r(r['roas'])} / {_r(r['target_roas'])}")
        out.append(f"| {r['name']} | {_w(r['budget'])} | {spent} | {_w(r['projected'])} | "
                   f"{roas} | {', '.join(r['flags'])} | {_w(r['daily_budget_left'])} |")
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
