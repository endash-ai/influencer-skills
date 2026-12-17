#!/usr/bin/env python3
"""광고 예산 진단·증감 판정·다음 달 미디어믹스 계산기.

cigro MCP 툴 결과에서 옮겨 적은 숫자(JSON)를 받아 같은 규칙으로 계산한다.
표준 라이브러리만 쓴다. 네트워크 없음. 파일은 --plan-out 을 줄 때만 쓴다.

사용:
  python3 budget.py input.json                                   # 마크다운 표
  python3 budget.py input.json --json                            # 계산 결과 JSON
  python3 budget.py input.json --plan-out 광고예산-2026-12.md --month 2026-12
                                                                 # 계획 파일까지 저장(주간 점검·결산이 읽음)
  python3 budget.py --example                                    # 입력 예시 출력

입력의 context(담당자가 알려 준 매체 사정)와 history(지난 결산 요약)는 계산에 쓰지 않고 계획 파일로 그대로 넘긴다.
입력은 scripts/from_mcp.py --mode plan 으로 만든다. 그 출력의 channels[].id·uncollected[].id(채널 id)와
source(bi|fixed)도 계산에 쓰지 않고 계획 파일로 넘기기만 한다.

입력 형식은 --example 참고. 금액은 원 단위 숫자.
"""
from __future__ import annotations

import json
import os
import sys

DEFAULTS = {
    "min_spend": 300_000,        # 이보다 적게 쓴 채널은 판정 보류
    "min_conversions": 30,       # 전환 수가 이보다 적으면 판정 보류
    "increase_ratio": 1.3,       # 보정 ROAS ÷ 손익분기 ROAS 가 이 이상이면 늘림 후보
    "decrease_ratio": 0.9,       # 이 미만이면 줄임
    "deep_cut_ratio": 0.6,       # 이 미만이면 크게 줄임
    "step_up": 0.20,             # 늘림 폭
    "step_down": 0.20,           # 줄임 폭
    "step_deep_down": 0.40,      # 크게 줄임 폭
    "saturation_drop": 0.25,     # 많이 쓴 주의 ROAS 가 적게 쓴 주보다 이만큼 이상 낮으면 포화
    "increase_haircut": 0.85,    # 늘린 금액의 예상 ROAS 를 이만큼 깎아 잡는다(수확 체감)
    "max_margin_rate": 0.9,      # 광고 전 공헌이익률이 이 이상이면 데이터 이상으로 보고 판정하지 않는다
    "min_cogs_mapping": 0.5,     # 원가 매핑률이 이 미만이면 손익분기를 내지 않는다
    "warn_cogs_mapping": 0.9,    # 이 미만이면 손익분기가 낮게(판정이 후하게) 나온다고 경고
}

EXAMPLE = {
    "period": {"from": "2026-10-01", "to": "2026-10-31"},
    "brand": "전체",
    "_note": "totals 의 actual_payment·contribution_margin·pnl_ad_cost·pnl_ad_vat 는 cigro_profit_summary 의 "
             "current.actual_payment·contribution_margin·extra_revenue·ad_cost·ad_vat, cogs_mapping_rate 는 "
             "coverage.cogs_mapped_lines ÷ coverage.total_lines, totals.ad_cost 는 cigro_ad_report(group_by=channel) "
             "summary.current.ad_cost, channels 는 그 rows. daily 는 cigro_ad_report(group_by=date, channels=[매체]) rows. "
             "매체 값이 수집되지 않았으면 0을 쓰지 말고 null 로 둔다(그 매체는 보류). 실제 0만 0으로 쓴다. "
             "수집이 멈춰 행 자체가 없는 매체는 최상위 uncollected 에 이름과 이유를 넣는다"
             "(예: \"uncollected\": [{\"name\": \"틱톡\", \"reason\": \"수집 중단\"}]).",
    "totals": {"actual_payment": 120_000_000, "contribution_margin": 9_000_000, "extra_revenue": 0,
               "cogs_mapping_rate": 0.97,
               "pnl_ad_cost": 31_090_909, "pnl_ad_vat": 1_090_909, "ad_cost": 30_000_000},
    "channels": [
        {"name": "메타", "ad_cost": 18_000_000, "conversion_value": 54_000_000,
         "conversions": 1_100,
         "prev": {"ad_cost": 15_000_000, "conversion_value": 48_000_000},
         "weekly": [{"ad_cost": 3_500_000, "conversion_value": 12_000_000},
                    {"ad_cost": 4_000_000, "conversion_value": 12_500_000},
                    {"ad_cost": 4_500_000, "conversion_value": 12_800_000},
                    {"ad_cost": 3_000_000, "conversion_value": 10_200_000},
                    {"ad_cost": 3_000_000, "conversion_value": 9_900_000},
                    {"ad_cost": 2_800_000, "conversion_value": 9_600_000}]},
        {"name": "네이버 검색광고", "ad_cost": 10_000_000,
         "conversion_value": 38_000_000, "conversions": 800,
         "prev": {"ad_cost": 10_000_000, "conversion_value": 36_000_000},
         "daily": [{"date": f"2026-10-{d:02d}", "ad_cost": 300_000 + d * 5_000,
                    "conversion_value": (300_000 + d * 5_000) * (4.2 - d * 0.03)} for d in range(1, 32)]},
        {"name": "카카오 모먼트", "ad_cost": 2_000_000,
         "conversion_value": 3_000_000, "conversions": 45},
    ],
    "next_budget": 30_000_000,
    "settings": {},
}


def _num(v, field):
    if v is None:
        return 0.0
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError(f"{field} 는 숫자여야 합니다: {v!r}")
    return float(v)


def _roas(conv, cost):
    return conv / cost * 100 if cost > 0 else None


def weekly_from_daily(daily):
    """일별 행(cigro_ad_report group_by=date)을 마지막 날부터 7일씩 묶는다. 7일이 안 되는 맨 앞 조각은 버린다."""
    rows = sorted((d for d in (daily or []) if d.get("date")), key=lambda d: str(d["date"]))
    out = []
    while len(rows) >= 7:
        chunk, rows = rows[-7:], rows[:-7]
        out.append({"ad_cost": sum(_num(d.get("ad_cost"), "daily.ad_cost") for d in chunk),
                    "conversion_value": sum(_num(d.get("conversion_value"), "daily.conversion_value") for d in chunk)})
    return out


def saturation(weekly, cfg):
    """주별 (광고비, 전환매출)로 '많이 쓴 주에 효율이 떨어지는가'를 본다."""
    rows = [(_num(w.get("ad_cost"), "weekly.ad_cost"), _num(w.get("conversion_value"), "weekly.conversion_value"))
            for w in (weekly or [])]
    rows = [r for r in rows if r[0] > 0]
    if not rows:
        return {"status": "unknown", "reason": "일별 자료를 받지 않음(광고비 상위 매체만 확인)"}
    if len(rows) < 6:
        return {"status": "unknown", "reason": f"주별 자료 {len(rows)}주(6주 미만)"}
    rows.sort(key=lambda r: r[0])
    k = len(rows) // 3
    low, high = rows[:k], rows[-k:]
    low_cost, high_cost = sum(r[0] for r in low), sum(r[0] for r in high)
    low_roas = sum(r[1] for r in low) / low_cost
    high_roas = sum(r[1] for r in high) / high_cost
    spend_gap = (high_cost / len(high)) / (low_cost / len(low))
    drop = 1 - high_roas / low_roas if low_roas > 0 else 0.0
    if spend_gap < 1.3:
        return {"status": "unknown", "reason": f"주별 광고비 차이가 작음({spend_gap:.2f}배)", "drop": drop}
    status = "saturated" if drop >= cfg["saturation_drop"] else "ok"
    return {"status": status, "drop": drop, "spend_gap": spend_gap,
            "reason": f"많이 쓴 주 ROAS가 적게 쓴 주보다 {drop * 100:.0f}% 낮음(광고비 {spend_gap:.1f}배)"
            if drop > 0 else f"많이 쓴 주에도 ROAS 유지(광고비 {spend_gap:.1f}배)"}


def _change_text(r):
    """배분 변화 폭 문구. 1% 미만은 반올림하면 '0%'로 읽히므로 실제 금액으로 적는다."""
    chg = r["proposed"] / r["ad_cost"] - 1 if r["ad_cost"] else 0.0
    if abs(chg) < 0.01:
        return f"{abs(r['proposed'] - r['ad_cost']):,.0f}원(1% 미만)"
    return f"{abs(chg) * 100:.0f}%"


def _loss_protected(r, cfg):
    """손해 감수 매체: accept_loss 때문에 줄임·크게 줄임 대신 유지로 둔 매체(담당자에게 '줄이지 않는다'고 적은 매체)."""
    return bool(r["accept_loss"] and r["margin_ratio"] is not None and r["margin_ratio"] < cfg["decrease_ratio"])


PRODUCT_MARGIN_NA = "이 기간은 원가가 입력된 판매가 없어 상품별 이익률을 반영하지 못했습니다. 회사 전체 기준으로 계산했습니다."


def compute(data):
    cfg = {**DEFAULTS, **(data.get("settings") or {})}
    t = data.get("totals") or {}
    payment = _num(t.get("actual_payment"), "totals.actual_payment")
    cm = _num(t.get("contribution_margin"), "totals.contribution_margin")
    # 기타수익은 광고와 무관한 수익이라 광고 전 이익률에서 뺀다.
    extra_revenue = _num(t.get("extra_revenue"), "totals.extra_revenue")
    # cigro 손익 공식: 공헌이익에서 광고비를 빼고, 광고 매입VAT(ad_vat)는 공제로 돌려받는다 → 실부담 = 둘의 차.
    pnl_ad_cost = _num(t.get("pnl_ad_cost"), "totals.pnl_ad_cost")
    pnl_ad_vat = _num(t.get("pnl_ad_vat"), "totals.pnl_ad_vat")
    if payment <= 0:
        raise ValueError("totals.actual_payment(결제금액)가 0 이하라 계산할 수 없습니다.")
    # 미수집: 없는 값에서 0을 추론하지 않는다. uncollected 로 명시했거나 광고비가 없는 매체는 계산에서 빼고
    # 판정 표에 '미수집' 행으로만 남긴다(행이 있어도 uncollected 가 우선한다).
    declared = {}
    for u in data.get("uncollected") or []:
        if isinstance(u, dict) and u.get("name"):
            declared[str(u["name"])] = str(u.get("reason") or "").strip()
        elif isinstance(u, str):
            declared[u] = ""
    channels_in, uncollected = [], []
    for c in data.get("channels") or []:
        name = str(c.get("name") or "이름 없음")
        if name in declared:
            continue
        if c.get("ad_cost") is None:
            uncollected.append({"name": name, "reason": "광고비가 수집되지 않음"})
            continue
        channels_in.append(c)
    uncollected = [{"name": n, "reason": r} for n, r in declared.items()] + uncollected
    # 매체별 광고비는 광고 리포트의 세전 광고비. 합계는 광고 리포트 summary 값을 우선한다.
    ad_cost = _num(t.get("ad_cost"), "totals.ad_cost") if t.get("ad_cost") is not None else \
        sum(_num(c.get("ad_cost"), "ad_cost") for c in channels_in)
    burden = pnl_ad_cost - pnl_ad_vat if pnl_ad_cost > 0 else ad_cost
    # 광고 리포트 광고비 1원당 손익상 실부담(cigro 손익 공식과 같은 기준)
    burden_factor = burden / ad_cost if ad_cost > 0 else 1.0

    # 광고 전 공헌이익 = 공헌이익에 광고 실부담을 되돌린 값
    cm_pre = cm + burden - extra_revenue
    m_pre = cm_pre / payment
    # 기여 보정 계수는 수집된 전환매출만으로 계산한다.
    sum_conv = sum(_num(c.get("conversion_value"), "conversion_value") for c in channels_in
                   if c.get("conversion_value") is not None)
    conv_missing = bool(uncollected) or any(c.get("conversion_value") is None for c in channels_in)
    attribution_share = sum_conv / payment
    # 플랫폼 전환매출 합이 실제 결제금액보다 크면 중복 기여가 확실하므로 그 비율만큼 깎는다.
    scale = min(1.0, 1 / attribution_share) if attribution_share > 0 else 1.0

    summary = {
        "period": data.get("period"),
        "brand": data.get("brand"),
        "actual_payment": payment,
        "ad_cost": ad_cost,
        "contribution_margin": cm,
        "extra_revenue": extra_revenue,
        "contribution_margin_pre_ad": cm_pre,
        "pre_ad_margin_rate": m_pre,
        "ad_cost_share": ad_cost / payment,
        "attribution_share": attribution_share,
        "attribution_scale": scale,
        "ad_burden": burden,
        "blended_roas": _roas(payment, ad_cost),
        "breakeven_blended_roas": (burden_factor / m_pre * 100) if ad_cost > 0 and m_pre > 0 else None,
        "warnings": [],
    }
    mapping = t.get("cogs_mapping_rate")
    mapping = _num(mapping, "totals.cogs_mapping_rate") if mapping is not None else None
    summary["cogs_mapping_rate"] = mapping
    if mapping is not None and mapping < cfg["min_cogs_mapping"] and m_pre > 0:
        summary["warnings"].append(
            f"원가 매핑률이 {mapping * 100:.0f}%라 이익률을 믿을 수 없어 손익분기 ROAS를 내지 않았습니다. 원가를 먼저 입력해야 합니다.")
        m_pre = 0.0
        summary["breakeven_blended_roas"] = None
    elif mapping is not None and mapping < cfg["warn_cogs_mapping"]:
        summary["warnings"].append(
            f"원가 매핑률 {mapping * 100:.1f}%: 원가가 빠진 만큼 이익률이 부풀어 손익분기 ROAS가 실제보다 낮게, 판정이 후하게 나옵니다.")
    # 설계 v1.7 3절 4번(ADB-007 QA-R7-1): 원가 매핑률 0 = 원가가 입력된 판매가 없는 기간. 상품별 이익률은 반영되지 않는다
    # (위에서 m_pre 를 0 으로 두므로 products_margin_rate 를 넣었어도 쓰이지 않는다). 정해진 문장을 스크립트가 내서
    # 모델이 문장을 지어내지 않게 한다. 스킬은 이 경고를 고치지 않고 전한다.
    if mapping == 0:
        summary["warnings"].append(PRODUCT_MARGIN_NA)
    if m_pre <= 0 and summary["breakeven_blended_roas"] is not None:
        summary["warnings"].append("광고 전 공헌이익이 0 이하입니다. 광고 효율 이전에 원가·수수료 구조부터 점검해야 하며, 손익분기 ROAS를 낼 수 없습니다.")
    elif m_pre >= cfg["max_margin_rate"]:
        summary["warnings"].append(
            f"광고 전 공헌이익률이 {m_pre * 100:.0f}%로 현실적이지 않습니다. 원가 미입력이나 결제금액 누락이 의심되어 손익분기 ROAS를 내지 않았습니다. "
            "원가 매핑률과 수집 상태부터 확인해야 합니다.")
        m_pre = 0.0
        summary["breakeven_blended_roas"] = None
    if attribution_share > 1:
        summary["warnings"].append(
            f"플랫폼 전환매출 합이 실제 결제금액의 {attribution_share * 100:.0f}%입니다. 같은 주문을 여러 매체가 자기 성과로 잡고 있어, 매체별 ROAS를 {scale * 100:.0f}% 수준으로 깎아 판정했습니다.")
    if conv_missing:
        summary["warnings"].append("미수집 매체가 있어 광고 기여 비중은 실제보다 낮게 나옵니다.")
    # 행이 없는 미수집 매체 경고는 총예산이 남는지·모자라는지 본 뒤(배분 계산 뒤) 이 자리에 넣는다.
    unc_warn_at = len(summary["warnings"])

    rows = []
    for c in channels_in:
        name = str(c.get("name") or "이름 없음")
        cost = _num(c.get("ad_cost"), f"{name}.ad_cost")
        missing = [label for key, label in (("conversion_value", "전환매출"), ("conversions", "전환수"))
                   if c.get(key) is None]
        conv = _num(c.get("conversion_value"), f"{name}.conversion_value") if c.get("conversion_value") is not None else None
        n_conv = _num(c.get("conversions"), f"{name}.conversions") if c.get("conversions") is not None else None
        roas = _roas(conv, cost) if conv is not None else None
        adj = roas * scale if roas is not None else None
        # 매체가 파는 상품의 이익률을 알면(담당자 답 + cigro_sales_report 상품별) 회사 평균 대신 그 비율로 m 을 조정한다.
        # 판매 단계 이익률끼리의 비율만 빌려 쓴다(광고 전 이익률과 기준이 달라서).
        m_ch, margin_basis = m_pre, "회사 평균"
        pm, sm = c.get("products_margin_rate"), t.get("sales_stage_margin_rate")
        if pm is not None and m_pre > 0:
            if not sm:
                raise ValueError(f"{name}.products_margin_rate 를 쓰려면 totals.sales_stage_margin_rate 가 필요합니다.")
            m_ch = m_pre * _num(pm, f"{name}.products_margin_rate") / _num(sm, "totals.sales_stage_margin_rate")
            margin_basis = str(c.get("products_label") or "지정 상품")
        be = (burden_factor / m_ch * 100) if cost > 0 and m_ch > 0 else None
        ratio = adj / be if adj is not None and be and not missing else None
        est_margin = conv * scale * m_ch - cost * burden_factor if m_ch > 0 and not missing else None
        accept_loss = bool(c.get("accept_loss"))
        prev = c.get("prev") or None
        prev_roas = _roas(_num(prev.get("conversion_value"), "prev.conversion_value"),
                          _num(prev.get("ad_cost"), "prev.ad_cost")) if prev else None
        sat = saturation(c.get("weekly") or weekly_from_daily(c.get("daily")), cfg)

        if missing:
            # 값이 수집되지 않은 매체는 판정하지 않고 지금 금액을 유지한다(재배분 대상에서도 빠진다).
            decision, change = "보류", 0.0
            josa = "가" if missing[-1] == "전환수" else "이"
            why = f"{'·'.join(missing)}{josa} 수집되지 않아 판정하지 않았습니다. 지금 금액을 유지합니다."
        elif cost < cfg["min_spend"] or n_conv < cfg["min_conversions"]:
            decision, change = "보류", 0.0
            why = f"표본이 작음(광고비 {cost:,.0f}원·전환 {n_conv:,.0f}건). 지금 금액을 유지하며 한 달 더 쌓습니다."
        elif ratio is None:
            decision, change = "보류", 0.0
            why = "손익분기 ROAS를 낼 수 없음(진단 경고 참고)."
        elif ratio < cfg["deep_cut_ratio"]:
            decision, change = "크게 줄임", -cfg["step_deep_down"]
            why = f"보정 ROAS가 손익분기의 {ratio * 100:.0f}%. 쓸수록 손해가 큽니다. 캠페인·소재 단위로 원인을 봅니다."
        elif ratio < cfg["decrease_ratio"]:
            decision, change = "줄임", -cfg["step_down"]
            why = f"보정 ROAS가 손익분기의 {ratio * 100:.0f}%로 손익분기 아래입니다."
        elif ratio >= cfg["increase_ratio"] and sat["status"] == "saturated":
            decision, change = "유지", 0.0
            why = f"이익은 남지만(손익분기의 {ratio * 100:.0f}%) 많이 쓴 주에 효율이 떨어집니다(포화). 늘리기 전에 소재·타깃을 넓힙니다."
        elif ratio >= cfg["increase_ratio"]:
            decision, change = "늘림", cfg["step_up"]
            why = f"보정 ROAS가 손익분기의 {ratio * 100:.0f}%로 여유가 큽니다."
            if sat["status"] == "unknown":
                why += " 포화 여부는 자료가 부족해 확인하지 못했으니 한 번에 크게 늘리지 않습니다."
        elif ratio < 1:
            decision, change = "유지", 0.0
            why = (f"보정 ROAS가 손익분기의 {ratio * 100:.0f}%로 손익분기 바로 아래입니다. 플랫폼이 못 잡는 기여가 있을 수 있어 "
                   "줄이지는 않지만, 늘리지 않고 효율 낮은 캠페인부터 정리합니다.")
        else:
            decision, change = "유지", 0.0
            why = f"보정 ROAS가 손익분기의 {ratio * 100:.0f}%로 남지만 여유가 크지 않습니다."
        if accept_loss and decision in ("줄임", "크게 줄임"):
            decision, change = "유지", 0.0
            # 효율 판정 문구("쓸수록 손해가 큽니다…")를 그대로 두면 "줄이지 않습니다"와 부딪치므로 새로 쓴다.
            why = (f"보정 ROAS가 손익분기의 {ratio * 100:.0f}%로 손익분기 아래입니다. "
                   "담당자가 손해를 감수하는 매체(신규 고객 확보 등)로 정해 줄이지 않고 유지합니다.")
            if est_margin is not None:
                why += f" 이번 기간 손해 추정 {-est_margin:,.0f}원."
        if prev_roas is not None and roas is not None and decision == "늘림" and roas < prev_roas * 0.85:
            decision, change = "유지", 0.0
            why += f" 다만 지난 기간 ROAS {prev_roas:.0f}%에서 {roas:.0f}%로 떨어지는 중이라 이번 달은 유지합니다."

        rows.append({
            "name": name, "ad_cost": cost, "ad_cost_share": cost / ad_cost if ad_cost else None,
            "conversion_value": conv, "conversion_share_of_payment": conv / payment if conv is not None else None,
            "conversions": n_conv, "roas": roas, "prev_roas": prev_roas, "adjusted_roas": adj,
            "breakeven_roas": be, "margin_ratio": ratio, "saturation": sat,
            "margin_rate": m_ch if m_ch > 0 else None, "margin_basis": margin_basis,
            "estimated_contribution": est_margin, "accept_loss": accept_loss,
            "decision": decision, "change": change, "reason": why,
            **({"uncollected_fields": missing} if missing else {}),
        })

    # 다음 달 배분: 판정 폭을 적용한 뒤, 총예산이 주어지면 그 합에 맞춘다(보류 채널은 고정).
    # 판정(decision)은 효율 판정 그대로 두고, 배분이 판정 폭과 달라지면 allocation_note·allocation_change 로 따로 적는다.
    for r in rows:
        r["proposed"] = r["ad_cost"] * (1 + r["change"])
        r["_base"] = r["proposed"]
    budget = data.get("next_budget")
    summary["unallocated"] = 0.0
    shortfall_before_protected = None
    if budget is not None:
        budget = _num(budget, "next_budget")
        diff = budget - sum(r["proposed"] for r in rows)
        surplus = diff
        if diff > 0 and uncollected:
            # 행이 없는 미수집 매체가 있으면 남는 돈은 그 매체 몫일 수 있어 어느 매체에도 더 주지 않는다.
            summary["unallocated"] = diff
        elif diff > 0:
            # 남는 돈은 손익분기 위에서 여유가 큰 채널에만, 이번 기간 대비 최대 +cap 까지.
            cap = 2 * cfg["step_up"]
            takers = sorted([r for r in rows if r["margin_ratio"] is not None and r["margin_ratio"] >= 1
                             and r["decision"] in ("늘림", "유지") and r["saturation"]["status"] != "saturated"],
                            key=lambda r: -r["margin_ratio"])
            for r in takers:
                room = r["ad_cost"] * (1 + cap) - r["proposed"]
                add = min(room, diff)
                if add > 0:
                    r["proposed"] += add
                    diff -= add
            if diff > 0:
                summary["unallocated"] = diff
                summary["warnings"].append(
                    f"총예산 중 {diff:,.0f}원은 손익분기 위에서 더 받을 여유가 있는 매체가 없어 배분하지 않았습니다. "
                    "새 매체 시험이나 소재 제작에 쓸지 담당자가 정합니다.")
        elif diff < 0:
            need = -diff
            # 1) 먼저 늘림 폭을 같은 비율로 줄인다(줄임 매체에서 나온 돈만큼만 늘린다).
            ups = [r for r in rows if r["proposed"] > r["ad_cost"]]
            up_total = sum(r["proposed"] - r["ad_cost"] for r in ups)
            if up_total > 0:
                keep = max(0.0, 1 - need / up_total)
                for r in ups:
                    r["proposed"] = r["ad_cost"] + (r["proposed"] - r["ad_cost"]) * keep
                need = max(0.0, need - up_total)

            def cut_down(group, need):
                # 여유가 작은 매체부터 더 줄이되, 한 달 최대 폭(−step_deep_down)은 넘지 않는다.
                for r in sorted(group, key=lambda r: r["margin_ratio"] if r["margin_ratio"] is not None else -1):
                    if need <= 0:
                        break
                    floor = r["ad_cost"] * (1 - cfg["step_deep_down"])
                    cut = min(max(0.0, r["proposed"] - floor), need)
                    r["proposed"] -= cut
                    need -= cut
                return need

            # 2) 그래도 모자라면 보류도 손해 감수도 아닌 매체를 줄인다.
            # 3) 그래도 모자랄 때만 손해 감수 매체(accept_loss)를 줄인다 — 담당자에게 "줄이지 않는다"고 한 약속을 마지막까지 지킨다.
            protected = [r for r in rows if r["decision"] != "보류" and _loss_protected(r, cfg)]
            others = [r for r in rows if r["decision"] != "보류" and not _loss_protected(r, cfg)]
            spared = 0.0
            if need > 0:
                before = need
                need = cut_down(others, need)
                spared = before - need
            cut_protected = []
            if need > 0 and protected:
                shortfall_before_protected = need
                kept = {id(r): r["proposed"] for r in protected}
                need = cut_down(protected, need)
                cut_protected = [r for r in protected if r["proposed"] < kept[id(r)] - 0.5]
            if cut_protected:
                # ③까지 갔으면 "지키느라"가 아니다: 마지막까지 남겼지만 결국 줄였다고 적는다.
                names = ", ".join(f"{r['name']} {_change_text(r)}" for r in cut_protected)
                msg = f"손해 감수 매체({names})를 마지막까지 남겼지만 총예산이 모자라 결국 줄였습니다."
                if spared > 0:
                    msg += f" 그 전에 다른 매체에서 {spared:,.0f}원을 먼저 줄였습니다."
                summary["warnings"].append(msg)
            elif protected and spared > 0:
                summary["warnings"].append(
                    f"손해 감수 매체({', '.join(r['name'] for r in protected)})를 지키느라 "
                    f"다른 매체에서 {spared:,.0f}원을 줄였습니다.")
            if need > 0:
                summary["warnings"].append(
                    f"한 달 변경 폭(최대 −{cfg['step_deep_down'] * 100:.0f}%) 안에서는 총예산에 맞추려면 {need:,.0f}원이 더 줄어야 합니다. "
                    "어느 매체를 더 뺄지 담당자가 정합니다.")
    if uncollected:
        if budget is None:
            tail = "이 매체 예산은 따로 정해야 합니다."
        elif surplus > 0:
            tail = (f"총예산에서 남는 {surplus:,.0f}원은 이 매체 몫일 수 있어 다른 매체에 배분하지 않았습니다. "
                    "이 매체 예산을 정한 뒤 다시 계산하세요.")
        else:
            tail = "총예산에 이 매체 몫이 들어 있다면 다른 매체를 더 줄여야 합니다."
        summary["warnings"][unc_warn_at:unc_warn_at] = [
            f"{u['name']}은(는) 수집되지 않아 이 계획에서 빠졌습니다. {tail}" for u in uncollected]
    for r in rows:
        base = r.pop("_base")
        if abs(r["proposed"] - base) < 0.5:
            continue
        chg = r["proposed"] / r["ad_cost"] - 1 if r["ad_cost"] else 0.0
        if _loss_protected(r, cfg) and r["proposed"] < base:
            note = (f"다만 다른 매체를 한 달 최대 폭까지 줄여도 총예산에 {shortfall_before_protected or 0:,.0f}원이 "
                    f"모자라 {_change_text(r)} 줄였습니다.")
        elif r["proposed"] > base:
            note = f"총예산이 남아 {_change_text(r)} 늘렸습니다."
        elif chg > 0.00005:
            note = f"총예산에 맞추느라 {_change_text(r)}만 늘렸습니다."
        elif chg >= -0.00005:
            note = "총예산에 맞추느라 늘리지 못했습니다."
        else:
            note = f"총예산에 맞추느라 {_change_text(r)} 줄였습니다."
        r["allocation_note"] = note
        r["allocation_change"] = round(chg, 4)
    for r in rows:
        base_roas = (r["adjusted_roas"] or 0) / 100
        extra = max(0.0, r["proposed"] - r["ad_cost"])
        kept = r["proposed"] - extra
        r["expected_conversion_value"] = kept * base_roas + extra * base_roas * cfg["increase_haircut"]
        r["target_roas"] = _roas(r["expected_conversion_value"], r["proposed"])
        if r.get("uncollected_fields"):
            r["expected_conversion_value"] = r["target_roas"] = None
    total_proposed = sum(r["proposed"] for r in rows)
    summary["next_total"] = total_proposed
    summary["next_expected_conversion_value"] = sum(r["expected_conversion_value"] for r in rows
                                                    if r["expected_conversion_value"] is not None)
    summary["settings"] = cfg
    if uncollected or any(r.get("uncollected_fields") for r in rows):
        summary["incomplete"] = True
        summary["uncollected"] = uncollected + [
            {"name": r["name"], "reason": "·".join(r["uncollected_fields"]) + " 미수집"}
            for r in rows if r.get("uncollected_fields")]
    unc_rows = [{
        "name": u["name"], "ad_cost": None, "ad_cost_share": None, "conversion_value": None,
        "conversion_share_of_payment": None, "conversions": None, "roas": None, "prev_roas": None,
        "adjusted_roas": None, "breakeven_roas": None, "margin_ratio": None,
        "saturation": {"status": "unknown", "reason": "수집되지 않음"}, "margin_rate": None, "margin_basis": None,
        "estimated_contribution": None, "accept_loss": False, "decision": "미수집", "change": None,
        "reason": f"수집되지 않아 판정하지 않았습니다({u['reason'] or '이유 없음'}). 이 계획에서 빠졌습니다.",
        "proposed": None, "expected_conversion_value": None, "target_roas": None,
    } for u in uncollected]
    return {"summary": summary, "channels": unc_rows + rows}


def _signed_pct(chg, amount=None):
    """증감 칸. 0이 아닌 변화(1원 이상)가 반올림으로 0%·0.0%로 보이지 않게 한다:
    정수 %가 0이면 소수 첫째 자리, 그것도 0이면 '+0.1% 미만'/'-0.1% 미만'."""
    text = f"{chg * 100:+.0f}%"
    if amount is not None and abs(amount) < 0.5:
        return text                      # 실제로 변화가 없음(부동소수점 오차 포함) — 지금 표기 그대로
    if chg != 0 and float(text[:-1]) == 0:
        text = f"{chg * 100:+.1f}%"
        if float(text[:-1]) == 0:
            text = f"{'+' if chg > 0 else '-'}0.1% 미만"
    return text


def _w(v):
    return "-" if v is None else f"{v:,.0f}"


def _p(v, digits=0):
    return "-" if v is None else f"{v * 100:.{digits}f}%"


def _r(v):
    return "-" if v is None else f"{v:.0f}%"


def to_markdown(res):
    s, rows = res["summary"], res["channels"]
    per = s.get("period") or {}
    out = [f"## 진단 ({per.get('from', '?')} ~ {per.get('to', '?')}, {s.get('brand') or '전체'})", "",
           "| 지표 | 값 |", "|---|---|",
           f"| 결제금액 | {_w(s['actual_payment'])}원 |",
           f"| 광고비 | {_w(s['ad_cost'])}원 (결제금액의 {_p(s['ad_cost_share'], 1)}) |",
           f"| 플랫폼 전환매출 합 ÷ 결제금액 (광고 기여 비중) | {_p(s['attribution_share'])} |",
           f"| Blended ROAS (결제금액 ÷ 광고비) | {_r(s['blended_roas'])} |",
           f"| 손익분기 Blended ROAS | {_r(s['breakeven_blended_roas'])} |",
           f"| 광고 전 공헌이익률 | {_p(s['pre_ad_margin_rate'], 1)} |",
           f"| 공헌이익 | {_w(s['contribution_margin'])}원 |", ""]
    for w in s["warnings"]:
        out.append(f"> ⚠ {w}")
    if s["warnings"]:
        out.append("")
    out += ["## 매체별 판정", "",
            "| 매체 | 광고비(비중) | 플랫폼 ROAS | 보정 ROAS | 손익분기 ROAS | 손익분기 대비 | 공헌이익 추정 | 이익률 기준 | 포화 | 판정 |",
            "|---|---|---|---|---|---|---|---|---|---|"]
    sat_label = {"saturated": "있음", "ok": "없음", "unknown": "모름"}
    for r in rows:
        if r["decision"] == "미수집":
            out.append(f"| {r['name']} | - | - | - | - | - | - | - | - | **미수집** |")
            continue
        out.append(f"| {r['name']} | {_w(r['ad_cost'])} ({_p(r['ad_cost_share'])}) | {_r(r['roas'])} | "
                   f"{_r(r['adjusted_roas'])} | {_r(r['breakeven_roas'])} | {_p(r['margin_ratio'])} | "
                   f"{_w(r['estimated_contribution'])} | {r['margin_basis']} ({_p(r['margin_rate'], 1)}) | "
                   f"{sat_label[r['saturation']['status']]} | **{r['decision']}** |")
    out.append("")
    for r in rows:
        if r["decision"] == "미수집":
            out.append(f"- **{r['name']}**: {r['reason']}")
            continue
        note = f" {r['allocation_note']}" if r.get("allocation_note") else ""
        out.append(f"- **{r['name']}**: {r['reason']}{note} 포화: {r['saturation']['reason']}.")
    out += ["", "## 다음 달 미디어믹스", "",
            "| 매체 | 이번 기간 | 다음 달 제안 | 증감 | 비중 | 목표 전환매출 | 목표 ROAS |",
            "|---|---|---|---|---|---|---|"]
    tot = s["next_total"] or 0
    for r in rows:
        if r["decision"] == "미수집":
            out.append(f"| {r['name']} | - |  | - | - | - | - |")
            continue
        chg = (r["proposed"] / r["ad_cost"] - 1) if r["ad_cost"] else None
        mark = " (배분 조정)" if r.get("allocation_note") else ""
        out.append(f"| {r['name']} | {_w(r['ad_cost'])} | {_w(r['proposed'])} | "
                   f"{'-' if chg is None else _signed_pct(chg, r['proposed'] - r['ad_cost'])}{mark} | {_p(r['proposed'] / tot if tot else None)} | "
                   f"{_w(r['expected_conversion_value'])} | {_r(r['target_roas'])} |")
    # 목표 전환매출을 낼 수 없는 매체(값 미수집)는 합계 목표 ROAS 의 분모에서 뺀다.
    target_base = sum(r["proposed"] for r in rows if r["expected_conversion_value"] is not None)
    out.append(f"| **합계** | {_w(s['ad_cost'])} | {_w(tot)} | | 100% | {_w(s['next_expected_conversion_value'])} | "
               f"{_r(_roas(s['next_expected_conversion_value'], target_base))} |")
    adjusted = [r for r in rows if r.get("allocation_note")]
    if adjusted:
        out += ["", "배분 조정(판정 폭과 다르게 배분한 매체, 판정은 효율 판정 그대로):"]
        out += [f"- {r['name']}: {r['allocation_note']}" for r in adjusted]
    return "\n".join(out)


PLAN_START, PLAN_END = "<!-- ad-budget-plan:start -->", "<!-- ad-budget-plan:end -->"


def plan_document(res, data, month):
    """계획 파일: 사람이 읽는 요약 + 스크립트가 읽는 JSON 블록(track.py 가 읽는다)."""
    s, rows = res["summary"], res["channels"]
    per = s.get("period") or {}
    # from_mcp.py 가 붙인 매체 id(채널 id)와 출처(source: bi|fixed)는 계산에 쓰지 않고 계획 파일로 넘기기만 한다.
    ids = {str(c["name"]): c["id"] for c in (data.get("channels") or []) + (data.get("uncollected") or [])
           if isinstance(c, dict) and c.get("name") and c.get("id")}
    plan = {
        "version": 1,
        "month": month,
        "brand": s.get("brand") or "전체",
        "basis_period": per,
        "total_budget": s["next_total"],
        "breakeven_blended_roas": s["breakeven_blended_roas"],
        "attribution_scale": s["attribution_scale"],
        "channels": [{
            "name": r["name"], "basis_ad_cost": r["ad_cost"], "budget": r["proposed"],
            "decision": r["decision"], "target_roas": r["target_roas"],
            "target_conversion_value": r["expected_conversion_value"],
            "breakeven_roas": r["breakeven_roas"], "margin_basis": r["margin_basis"],
            **({"allocation_note": r["allocation_note"]} if r.get("allocation_note") else {}),
            **({"id": ids[r["name"]]} if r["name"] in ids else {}),
        } for r in rows if r["decision"] != "미수집"],
        "context": data.get("context") or {},
        "history": data.get("history") or [],
        "settings": {k: v for k, v in s["settings"].items() if DEFAULTS.get(k) != v},
    }
    declared = [u for u in (s.get("uncollected") or []) if u["name"] in {r["name"] for r in rows if r["decision"] == "미수집"}]
    if declared:
        plan["uncollected"] = [dict(u, **({"id": ids[u["name"]]} if u["name"] in ids else {})) for u in declared]
    if data.get("source"):
        plan["source"] = data["source"]
    lines = [f"# 광고 예산 계획 {month}", "",
             f"- 브랜드: {plan['brand']} / 기준 기간: {per.get('from', '?')} ~ {per.get('to', '?')}",
             f"- 총예산: {_w(plan['total_budget'])}원 / 손익분기 ROAS: {_r(plan['breakeven_blended_roas'])}", "",
             "| 매체 | 기준 기간 광고비 | 이번 달 예산 | 판정 | 목표 ROAS | 목표 전환매출 |", "|---|---|---|---|---|---|"]
    for c in plan["channels"]:
        lines.append(f"| {c['name']} | {_w(c['basis_ad_cost'])} | {_w(c['budget'])} | {c['decision']} | "
                     f"{_r(c['target_roas'])} | {_w(c['target_conversion_value'])} |")
    if plan.get("uncollected"):
        lines += ["", "수집되지 않아 이 계획에서 빠진 매체: " +
                  ", ".join(f"{u['name']}({u['reason']})" if u["reason"] else u["name"] for u in plan["uncollected"])]
    if plan["context"]:
        lines += ["", "## 담당자가 알려 준 사정", ""]
        for k, v in plan["context"].items():
            lines.append(f"- {k}: {v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)}")
    lines += ["", "이 파일을 지우거나 고치지 말고, 주간 점검·월말 결산 때 대화에 올려 주세요.", "",
              PLAN_START, "```json", json.dumps(plan, ensure_ascii=False, indent=1), "```", PLAN_END, ""]
    return "\n".join(lines)


def normalize_context(ctx):
    """context(담당자가 알려 준 사정)는 {"이름": "사정"} 객체다(ADB-007 QA-R6-1).
    plan.md 대로 적다 보면 "메타: 진정 앰플 위주" 같은 글이나 그런 글의 목록으로 오기도 한다. 그때는 첫 ": " 앞을 이름,
    뒤를 사정으로 읽어 객체로 바꾼다(": " 가 없으면 이름 "메모"). 같은 이름이 또 오면 " / " 로 잇는다.
    그 밖의 모양(숫자·참거짓, 글이 아닌 것이 섞인 목록)은 ValueError."""
    if ctx is None:
        return {}
    if isinstance(ctx, dict):
        return ctx
    items = [ctx] if isinstance(ctx, str) else ctx if isinstance(ctx, list) else None
    if items is None or not all(isinstance(x, str) for x in items):
        raise ValueError('context 는 {"매체 이름": "사정"} 모양이어야 합니다(예: {"메타": "진정 앰플 위주(검색어 진정 앰플)"}).')
    out = {}
    for x in items:
        for line in x.splitlines():
            line = line.strip().lstrip("-•* ").strip()
            if not line:
                continue
            k, sep, v = line.partition(": ")
            k, v = (k.strip(), v.strip()) if sep and k.strip() else ("메모", line)
            out[k] = f"{out[k]} / {v}" if k in out else v
    return out


def _opt(argv, name):
    if name in argv:
        i = argv.index(name)
        if i + 1 < len(argv):
            return argv[i + 1]
    return None


def main(argv):
    if "--example" in argv:
        print(json.dumps(EXAMPLE, ensure_ascii=False, indent=2))
        return 0
    plan_out, month = _opt(argv, "--plan-out"), _opt(argv, "--month")
    if plan_out and not (month and len(month) == 7 and month[4] == "-"):
        print("--plan-out 에는 --month YYYY-MM 이 필요합니다.", file=sys.stderr)
        return 2
    argv = [a for i, a in enumerate(argv) if a not in ("--plan-out", "--month")
            and (i == 0 or argv[i - 1] not in ("--plan-out", "--month"))]
    paths = [a for a in argv if not a.startswith("--")]
    if len(paths) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    # 입력 검사와 계산을 모두 끝낸 뒤에만 계획 파일을 쓴다. 실패하면 같은 이름의 예전 계획 파일은 그대로 둔다(QA-R6-1).
    try:
        with open(paths[0], encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError("입력은 JSON 객체여야 합니다.")
        data["context"] = normalize_context(data.get("context"))
        res = compute(data)
        doc = plan_document(res, data, month) if plan_out else None
        text = json.dumps(res, ensure_ascii=False, indent=2) if "--json" in argv else to_markdown(res)
    except ValueError as e:  # json.JSONDecodeError 도 여기로 온다
        print(f"입력 오류: {e}", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"입력 오류: 입력 파일을 열지 못했습니다({paths[0]}: {e.strerror}).", file=sys.stderr)
        return 1
    except Exception as e:  # 어떤 입력에도 파이썬 추적 출력으로 끝나지 않는다
        print(f"입력 오류: 입력을 읽지 못했습니다({type(e).__name__}).", file=sys.stderr)
        return 1
    if plan_out:
        tmp = plan_out + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(doc)
            os.replace(tmp, plan_out)
        except OSError as e:
            try:
                os.remove(tmp)
            except OSError:
                pass
            print(f"계획 파일을 쓰지 못했습니다({plan_out}: {e.strerror or type(e).__name__}).", file=sys.stderr)
            return 1
    print(text)
    if plan_out:
        print(f"\n계획 파일 저장: {plan_out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
