#!/usr/bin/env python3
"""cigro MCP 리포트 응답을 budget.py 입력 / track.py 실적(actual.json)으로 바꾼다.

모델이 숫자를 옮겨 적지 않게, 툴 응답을 파일로 저장해 이 스크립트에 넘긴다. 표준 라이브러리만 쓴다.
네트워크 없음. 파일은 --out 을 줄 때만 쓰고, 오류로 멈추면 쓰지 않는다(같은 경로의 예전 파일도 지운다).
알림·경고는 표준 오류로 낸다. 멈출 때는 `변환 중단: …` 한 줄만 내고 알림은 내지 않는다.

경로 둘 중 하나의 인자만 준다(섞으면 오류).
  BI 경로 (cigro_bi_report 응답, JSON 또는 받은 글 그대로):
    --pnl 손익 일별 · --margin 손익 일별(빠름) · --ad 광고 일별(매체별)
    --ad-prev 지난 기간 광고 일별(매체별, 선택) · --daily 광고 일별(날짜×매체, 선택)
  고정 툴 경로 (JSON 만):
    --profit-summary cigro_profit_summary · --ad-report cigro_ad_report(group_by=channel)
    --ad-report-prev 지난 기간(선택) · --ad-report-daily group_by=date, 매체마다 하나(선택, 여러 번)
공통:
  --mode plan|track    plan: budget.py 입력 / track: track.py 실적
  --overview 파일      cigro_workspace_overview 응답(JSON, 필수)
  --plan 파일          track 모드의 계획 파일(광고예산-YYYY-MM.md)
  --today YYYY-MM-DD   오늘 날짜 덮어쓰기(시험용). 없으면 overview 의 today_kst
  --out 파일           결과 JSON 을 쓸 파일(없으면 표준 출력)

사용:
  python3 from_mcp.py --mode plan --overview ov.json --pnl pnl.json --margin margin.json --ad ad.json --out input.json
  python3 from_mcp.py --mode track --plan 광고예산-2026-12.md --overview ov.json --ad ad.json --pnl pay.json --out actual.json
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
from decimal import ROUND_HALF_UP, Decimal

# 광고 매입 VAT 칸(설계 ADB-007 v1.7 4절: 손익 일별의 정식 지표). 옛 수식 칸 이름은 받지 않는다.
AD_VAT_COLUMN = "metric(ad_input_vat)"
# 수집 중단: connected 계정 중 하나라도 마지막 수집일(KST)이 기간 끝보다 이르면 미수집(여유 없음, 재훈님 결정
# 2026-12-07, 설계 v1.5 1절). 마지막 수집일이 기간 끝과 같은 날이면 정상으로 본다(True). False 로 바꾸면
# 기간 끝 다음 날 이후에 수집된 매체만 정상이다.
COLLECTION_SAME_DAY_OK = True

PAYMENT, CM, EXTRA, AD_COST = ("metric(payment_amount)", "metric(contribution_margin)",
                              "metric(extra_revenue)", "metric(ad_cost)")
COGS_PCT, CONV_VALUE, CONVERSIONS = "metric(cogs_coverage_pct)", "metric(conversion_value)", "metric(conversions)"
CH_ID, CH_CODE, DATE = "ad_channel_id", "ad_channel", "date"
BI_ARGS = ("--pnl", "--margin", "--ad", "--ad-prev", "--daily")
AD_ARGS = ("--ad", "--ad-prev", "--daily")  # 광고 행: metric(ad_cost) 는 숫자만(v1.7 2절)
# v1.6.3 3절: 스크립트가 읽는 금액·수량 칸은 숫자 또는 null 만(참·거짓·문자열·배열·객체는 멈춤)
NUM_COLUMNS = {PAYMENT, CM, EXTRA, AD_COST, AD_VAT_COLUMN, COGS_PCT, CONV_VALUE, CONVERSIONS}
STR_COLUMNS = {CH_ID, CH_CODE}
# 고정 툴의 금액 필드(v1.6.3 3절): 손익 요약 current·coverage, 광고 리포트 행 metrics
PS_NUM_FIELDS = ("actual_payment", "contribution_margin", "extra_revenue", "ad_cost", "ad_vat")
COV_NUM_FIELDS = ("cogs_mapped_lines", "total_lines")
AR_NUM_FIELDS = ("ad_cost", "conversion_value", "conversions")
FIXED_ARGS = ("--profit-summary", "--ad-report", "--ad-report-prev", "--ad-report-daily")
KST = dt.timezone(dt.timedelta(hours=9))
PLAN_START, PLAN_END = "<!-- ad-budget-plan:start -->", "<!-- ad-budget-plan:end -->"
SHAPE_MISMATCH = "인자와 응답 모양이 맞지 않습니다"
# 개요의 개수 표식(v1.6.2 1.3, MCP 팀 확정 2026-12-07). 있으면 실제 개수와 견주고 다르면 멈춘다.
# 없으면 지금은 알림 한 줄만 내고 계속한다(서버 반영 전, v1.6.2 보정).
# 이름이 바뀌면 이 두 줄만 고친다.
OV_CHANNELS_TOTAL = "ad_channels_total"   # ad_channels 배열 길이
OV_ACCOUNTS_TOTAL = "ad_accounts_total"   # 모든 매체 accounts 길이의 합(연결 상태와 상관없이)
FIXED_TEXT = "고정 리포트 툴의 응답 데이터(JSON)를 받지 못해 광고 부가세와 원가 매핑률을 읽을 수 없습니다."
# v1.7 1.1: 서버가 응답이 길어(약 6만 자) 행을 줄이면 붙이는 칸. 줄이지 않으면 아예 없다.
TRIM_KEYS = ("rows_trimmed_for_size", "rows_field", "rows_returned", "rows_before_trim", "next_page_args")
OV_TRIMMED = ("개요 응답이 너무 길어 서버가 일부만 보냈습니다. 광고 매체 목록이 온전한지 확인할 수 없어 멈췄습니다. "
              "Cigro 담당자에게 확인해 주세요.")
CM_NULL_NOTE = "판매 단계 공헌이익이 비어 왔습니다(원가가 입력되지 않은 기간일 수 있습니다). 상품별 이익률 보정은 할 수 없습니다."
NO_PLAN_RETRY = "이 기간으로는 계획을 계산할 수 없습니다. 기간을 바꾸거나 Cigro 담당자에게 확인해 주세요."
MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
# v1.7 6.3: 맨 바깥 잡기에서 어느 입력을 읽던 중인지(알면 문장에 넣는다)
READING: list = [None]


class Stop(Exception):
    """변환을 멈춘다. 메시지는 그대로 담당자에게 전한다."""


NOTES: list[str] = []


def note(msg):
    NOTES.append(msg)


# ---------- 공통: 반올림·날짜 ----------

def won(v):
    """원 단위 사사오입(0.5 는 올림). 파이썬 round 는 짝수 쪽으로 가므로 쓰지 않는다."""
    if v is None:
        return None
    return int(Decimal(repr(float(v))).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def day(s, what):
    try:
        return dt.date.fromisoformat(str(s)[:10])
    except ValueError:
        raise Stop(f"{what}의 날짜({s})를 읽지 못했습니다.")


def kst_date(ts):
    t = str(ts).strip().replace("Z", "+00:00")
    t = re.sub(r"\.\d+(?=[+-]\d\d:\d\d$|$)", "", t)
    d = dt.datetime.fromisoformat(t)
    if d.tzinfo is None:
        d = d.replace(tzinfo=dt.timezone.utc)
    return d.astimezone(KST).date()


def months(p):
    a, b = day(p["from"], "기간"), day(p["to"], "기간")
    out, y, m = [], a.year, a.month
    while (y, m) <= (b.year, b.month):
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


# ---------- 공통: 파일 읽기 ----------

class ErrorResponse(Exception):
    pass


def unwrap(obj):
    """{content, structuredContent} 전체, {result: …} 전체, 또는 structuredContent 객체를 받는다.
    툴 오류 응답(isError: true, structuredContent 없음)을 통째로 저장했으면 ErrorResponse."""
    for _ in range(3):
        if isinstance(obj, dict) and obj.get("isError") is True:
            raise ErrorResponse()
        if isinstance(obj, dict) and isinstance(obj.get("structuredContent"), dict):
            obj = obj["structuredContent"]
        elif isinstance(obj, dict) and isinstance(obj.get("result"), dict):
            obj = obj["result"]
        else:
            break
    return obj


def missing_key(arg, key):
    """v1.6.2 1.1: 서버가 늘 주는 키가 저장 파일에 없으면 줄여 저장한 것으로 보고 멈춘다."""
    return Stop(f"저장한 {arg} 응답에 {key}가 없습니다. 응답을 줄이지 말고 다시 저장해 주세요.")


def bad_value(arg, key):
    """dev 6회차(리더 결정 2026-12-07): 판정에 값이 쓰이는 필수 키는 값 모양이 틀려도 멈춘다.
    키 없음과 문장을 가른다. 서버가 정상 응답에 null 을 주는 키(계정 last_collected_at,
    data_freshness.reflected_at)와 광고 응답의 data_freshness 는 여기에 넣지 않는다."""
    return Stop(f"저장한 {arg} 응답의 {key} 값이 올바르지 않습니다. 응답을 고치지 말고 다시 저장해 주세요.")


def is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def trimmed(obj, arg):
    """v1.7 1.1: 서버가 크기 때문에 줄인 응답인가. 줄임 칸 다섯 가운데 하나라도 있으면 참이다(행 수는 견주지 않는다).
    rows_trimmed_for_size 가 false 이고 나머지 넷이 없으면 거짓. text_trimmed_for_size 는 여기서 보지 않는다(값 모양만)."""
    for k in ("rows_trimmed_for_size", "text_trimmed_for_size"):
        if k in obj and not isinstance(obj[k], bool):
            raise bad_value(arg, k)
    return obj.get("rows_trimmed_for_size") is True or any(k in obj for k in TRIM_KEYS[1:])


def size_trim_stop(arg, got, totals):
    """v1.7 1.2 의 1번(1.5 의 (가)). 전체는 total_rows·rows_before_trim(고정 리포트는 total_groups) 가운데 큰 정수.
    쓸 수 있는 값이 없으면 괄호를 뺀다."""
    ns = [n for n in totals if is_int(n)]
    nums = f"(받은 행 {got}개, 전체 {max(ns)}개)" if ns and got is not None else ""
    return Stop(f"{arg} 응답이 너무 길어 서버가 일부만 보냈습니다{nums}. 일부만으로 계산하면 합계가 틀리므로 멈췄습니다. "
                "조회 기간을 줄여 다시 요청해 주세요.")


def short_stop(arg, got, total):
    """v1.7 1.2 의 2번: limit 이 전체 행보다 작았다."""
    return Stop(f"{arg} 응답이 한 번에 다 오지 않았습니다(받은 행 {got}개, 전체 {total}개). 일부만으로는 계산하지 않습니다. "
                f"limit 을 {total} 이상으로 주고 한 번 다시 불러 주세요.")


def require_int(obj, key, arg):
    """0 이상의 정수(bool·실수·문자열·null 은 아님)."""
    if not (is_int(obj[key]) and obj[key] >= 0):
        raise bad_value(arg, key)


YMD = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def is_ymd(v):
    if not (isinstance(v, str) and YMD.match(v)):
        return False
    try:
        dt.date.fromisoformat(v)
        return True
    except ValueError:
        return False


def is_num_or_null(v):
    return v is None or is_num(v)


def is_timestamp(v):
    if not isinstance(v, str):
        return False
    try:
        kst_date(v)
        return True
    except (ValueError, OverflowError):
        return False


def require(obj, keys, arg, prefix=""):
    for k in keys:
        if not isinstance(obj, dict) or k not in obj:
            raise missing_key(arg, prefix + k)


def read_file(path, arg):
    READING[0] = arg
    try:
        with open(path, encoding="utf-8-sig") as f:
            text = f.read()
    except OSError as e:
        raise Stop(f"{arg} 파일을 열지 못했습니다({path}: {e.strerror}).")
    if text.lstrip().startswith("{"):
        try:
            return "json", unwrap(json.loads(text))
        except ErrorResponse:
            raise Stop(f"{arg} 는 오류 응답입니다. 저장하지 말고 툴이 낸 오류를 담당자에게 전하세요.")
        except json.JSONDecodeError as e:
            raise Stop(f"{arg} 파일의 JSON 을 읽지 못했습니다({path}: {e.msg}).")
    return "text", text


def shape(obj):
    if not isinstance(obj, dict):
        return None
    if isinstance(obj.get("columns"), list) and isinstance(obj.get("rows"), list):
        return "bi"
    if isinstance(obj.get("current"), dict):
        return "profit"
    if isinstance(obj.get("rows"), list) and isinstance(obj.get("summary"), dict):
        return "adreport"
    if isinstance(obj.get("ad_channels"), list):
        return "overview"
    return None


HEAD = re.compile(r"^\s*(\d+)행 / 전체 (\d+)행")
PERIOD = re.compile(r"기간 (\d{4}-\d{2}-\d{2}) ~ (\d{4}-\d{2}-\d{2})")
NUM = re.compile(r"^-?\d+(\.\d+)?([eE][-+]?\d+)?$")


def _cell(s):
    s = s.strip()
    if s == "":
        return None
    if NUM.match(s):
        f = float(s)
        return int(f) if re.match(r"^-?\d+$", s) else f
    return s


def parse_bi_text(text, arg):
    lines = [l for l in text.splitlines() if l.strip()]
    first = lines[0] if lines else ""
    m = HEAD.match(first)
    if not m:
        if first.lstrip().startswith("#"):
            raise Stop(f"{SHAPE_MISMATCH}: {arg} 에는 cigro_bi_report 응답을 주세요.")
        raise Stop(f"{arg}: BI 리포트 응답이 아닙니다(머리줄 'N행 / 전체 N행'과 표가 없습니다).")
    shown, total = int(m.group(1)), int(m.group(2))
    p = PERIOD.search(first)
    table = [l.strip() for l in lines[1:] if l.strip().startswith("|")]
    if not table:
        raise Stop(f"{arg}: BI 리포트 응답이 아닙니다(표가 없습니다).")
    split = lambda l: [c for c in l.strip().strip("|").split("|")]
    columns = [c.strip() for c in split(table[0])]
    body = [l for l in table[1:] if not re.match(r"^\|[\s:|-]+\|$", l)]
    rows = [[_cell(c) for c in split(l)] for l in body]
    return {"form": "text", "arg": arg, "columns": columns, "rows": rows,
            "period": {"from": p.group(1), "to": p.group(2)} if p else None,
            "shown": shown, "total": total, "reflected_header": "최근 반영" in first,
            "coverage": None, "data_freshness": None, "redacted_columns": []}


def read_bi(path, arg):
    form, obj = read_file(path, arg)
    if form == "text":
        t = parse_bi_text(obj, arg)
        if t["shown"] < t["total"]:  # 글 머리줄 'k행 / 전체 N행' (1.2 의 2번)
            raise short_stop(arg, len(t["rows"]), t["total"])
        return t
    kind = shape(obj)
    if kind in ("profit", "adreport"):
        raise Stop(f"{SHAPE_MISMATCH}: {arg} 에는 cigro_bi_report 응답을 주세요(고정 리포트 툴 응답이 왔습니다).")
    if kind != "bi":
        raise Stop(f"{arg}: BI 리포트 응답이 아닙니다(columns·rows 가 없습니다).")
    require(obj, ("total_rows", "period"), arg)
    require(obj["period"], ("from", "to"), arg, "period.")
    require_int(obj, "total_rows", arg)
    check_period(obj["period"], arg)
    check_bi_rows(obj, arg)
    p = obj["period"]
    total, got = obj["total_rows"], len(obj["rows"])
    # v1.7 1.2: 위에서부터 보고 먼저 걸리는 줄에서 멈춘다.
    if trimmed(obj, arg):  # 1) 서버가 크기 때문에 줄였다
        raise size_trim_stop(arg, got, (total, obj.get("rows_before_trim")))
    if obj.get("truncated"):
        if got < total:  # 2) limit 이 전체 행보다 작았다
            raise short_stop(arg, got, total)
        raise bad_value(arg, "truncated")  # 3) 행이 다 있는데 잘렸다고 한다(이어 붙였거나 고쳐 적음)
    if total != got:
        # 4) 서버는 잘랐다고 하지 않았는데 행 수가 다르다 → 저장하면서 행이 빠졌다(v1.6.2 1.1 행 수 대조)
        raise Stop(f"저장한 {arg} 응답이 잘렸습니다(행 {got}개, total_rows {total}). "
                   "응답을 줄이지 말고 다시 저장해 주세요.")
    return {"form": "json", "arg": arg, "columns": [str(c) for c in obj["columns"]], "rows": obj["rows"],
            "period": {"from": p["from"], "to": p["to"]} if p.get("from") and p.get("to") else None,
            "keys": set(obj), "raw_freshness": obj.get("data_freshness"),
            "reflected_header": None, "coverage": obj.get("coverage"),
            "data_freshness": obj.get("data_freshness"), "redacted_columns": obj.get("redacted_columns") or []}


def check_period(p, arg, need=True):
    """v1.6.3: period.from·to 는 YYYY-MM-DD 문자열(아니면 "기간이 다릅니다"가 아니라 값 모양 문장)."""
    if not isinstance(p, dict):
        raise bad_value(arg, "period")
    for k in ("from", "to"):
        if (need or p.get(k) is not None) and not is_ymd(p.get(k)):
            raise bad_value(arg, f"period.{k}")


def check_bi_rows(obj, arg):
    """v1.6.3: 행마다 칸 수 = columns, 읽는 금액·수량 칸은 숫자 또는 null, id·이름은 문자열, date 는 YYYY-MM-DD."""
    cols = obj["columns"]
    if not all(isinstance(c, str) for c in cols):
        raise bad_value(arg, "columns")
    checks = [(i, c) for i, c in enumerate(cols) if c in NUM_COLUMNS or c in STR_COLUMNS or c == DATE]
    # v1.7 2절: 광고 행의 광고비는 숫자만(행이 있으면 늘 숫자, null 이면 합계가 틀린다). 전환은 null 허용.
    strict = {AD_COST} if arg in AD_ARGS else set()
    for n, r in enumerate(obj["rows"]):
        if not isinstance(r, list) or len(r) != len(cols):
            raise bad_value(arg, f"rows[{n}]")
        for i, c in checks:
            v = r[i]
            good = is_num(v) if c in strict else is_num_or_null(v) if c in NUM_COLUMNS else \
                is_ymd(v) if c == DATE else isinstance(v, str)
            if not good:
                raise bad_value(arg, f"rows[{n}] 의 {c}")


def check_fixed_values(obj, arg, want):
    """v1.6.3: 고정 툴 금액 필드는 숫자 또는 null."""
    if want == "profit":
        cur = obj["current"]
        for k in PS_NUM_FIELDS:
            if not is_num_or_null(cur.get(k)):
                raise bad_value(arg, f"current.{k}")
        cov = obj.get("coverage")
        if isinstance(cov, dict):
            for k in COV_NUM_FIELDS:
                if not is_num_or_null(cov.get(k)):
                    raise bad_value(arg, f"coverage.{k}")
        return
    # v1.7 6.1: 행 안의 키까지 본다. 매체별 행은 key·label·metrics, metrics 의 ad_cost(숫자)·conversion_value·conversions.
    # 일별 행(--ad-report-daily)은 날짜(key 또는 label 이 YYYY-MM-DD)와 metrics.
    daily = arg == "--ad-report-daily"
    for n, r in enumerate(obj["rows"]):
        w = f"rows[{n}]"
        if not isinstance(r, dict):
            raise bad_value(arg, w)
        if daily:
            require(r, ("metrics",), arg, w + ".")
            if not (is_ymd(r.get("key")) or is_ymd(r.get("label"))):
                raise bad_value(arg, w + ".key")
        else:
            require(r, ("key", "label", "metrics"), arg, w + ".")
            if not isinstance(r["key"], str):
                raise bad_value(arg, w + ".key")
            if not (isinstance(r["label"], str) and r["label"].strip()):
                raise bad_value(arg, w + ".label")
        m = r["metrics"]
        if not isinstance(m, dict):
            raise bad_value(arg, w + ".metrics")
        if not daily:
            require(m, AR_NUM_FIELDS, arg, w + ".metrics.")
            if not is_num(m["ad_cost"]):
                raise bad_value(arg, w + ".metrics.ad_cost")
        for k in AR_NUM_FIELDS:
            if not is_num_or_null(m.get(k)):
                raise bad_value(arg, f"{w}.metrics.{k}")
    if arg == "--ad-report":  # 스크립트가 읽는 합계: summary.current.ad_cost 는 숫자
        require(obj["summary"], ("current",), arg, "summary.")
        cur = obj["summary"]["current"]
        if not isinstance(cur, dict):
            raise bad_value(arg, "summary.current")
        require(cur, ("ad_cost",), arg, "summary.current.")
        if not is_num(cur["ad_cost"]):
            raise bad_value(arg, "summary.current.ad_cost")


def read_fixed(path, arg, want):
    form, obj = read_file(path, arg)
    if form == "text":
        if HEAD.match(obj.lstrip().splitlines()[0] if obj.strip() else ""):
            raise Stop(f"{SHAPE_MISMATCH}: {arg} 에는 고정 리포트 툴 응답을 주세요(BI 리포트 응답이 왔습니다).")
        raise Stop(FIXED_TEXT)
    kind = shape(obj)
    # 고정 광고 리포트로 보이는 표식(group_by·total_groups·next_offset·summary·rows 중 하나)이 있고 다른 툴 모양이 아니면
    # 키만 빠진 것으로 보고 키 없음으로 멈춘다(QA-R3-2). 다른 툴 응답 판정은 그대로.
    if want == "adreport" and kind is None and isinstance(obj, dict) and \
            any(k in obj for k in ("group_by", "total_groups", "next_offset", "summary", "rows")):
        kind = "adreport"
    if kind != want:
        raise Stop(f"{SHAPE_MISMATCH}: {arg} 에 " +
                   ("BI 리포트 응답이 왔습니다." if kind == "bi" else "다른 툴의 응답이 왔습니다."))
    if want == "adreport":
        require(obj, ("rows", "summary", "total_groups"), arg)
        if not isinstance(obj["rows"], list):
            raise bad_value(arg, "rows")
        if not isinstance(obj["summary"], dict):
            raise bad_value(arg, "summary")
        require_int(obj, "total_groups", arg)
    if trimmed(obj, arg):  # v1.7 1.2: 고정 리포트에 줄임 칸이 붙어 오면 1번과 같이 멈춘다
        rows = obj.get("rows")
        raise size_trim_stop(arg, len(rows) if isinstance(rows, list) else None,
                             (obj.get("total_groups"), obj.get("rows_before_trim")))
    check_fixed_values(obj, arg, want)
    if obj.get("period") is not None:
        check_period(obj["period"], arg, need=False)
    p = obj.get("period") or {}
    obj["_period"] = {"from": p["from"], "to": p["to"]} if p.get("from") and p.get("to") else None
    obj["_arg"] = arg
    return obj


def read_overview(path, today_arg):
    form, obj = read_file(path, "--overview")
    if form != "json":
        raise Stop("--overview 파일이 JSON 이 아닙니다. 툴이 오류를 냈다면 저장하지 말고 그 오류를 전하세요. "
                   "아니면 응답의 JSON 을 그대로 다시 저장해 주세요.")
    if shape(obj) != "overview":
        raise Stop("overview 응답 데이터(JSON)를 받지 못했습니다. cigro_workspace_overview 결과를 그대로 저장해 주세요.")
    # v1.7 1.4: 줄임 칸이 하나라도 있으면 멈춘다. 긴 글만 줄었으면(text_trimmed_for_size) 개수 대조가 맞을 때만 계속.
    if trimmed(obj, "--overview"):
        raise Stop(OV_TRIMMED)
    text_cut = obj.get("text_trimmed_for_size") is True
    if not today_arg:
        require(obj, ("today_kst",), "--overview")
    chans, n_accounts = {}, 0
    for i, c in enumerate(obj["ad_channels"]):
        where = f"ad_channels[{i}]."
        require(c, ("channel_id", "channel", "accounts"), "--overview", where)
        for k in ("channel_id", "channel"):
            if not isinstance(c[k], str):
                raise bad_value("--overview", where + k)
        if not isinstance(c["accounts"], list):
            raise bad_value("--overview", where + "accounts")
        for j, a in enumerate(c["accounts"]):
            aw = f"{where}accounts[{j}]."
            require(a, ("status", "last_collected_at"), "--overview", aw)
            if not isinstance(a["status"], str):
                raise bad_value("--overview", aw + "status")
            # null 은 정상(한 번도 수집되지 않은 계정). 그 밖에는 시각으로 읽히는 문자열만
            if a["last_collected_at"] is not None and not is_timestamp(a["last_collected_at"]):
                raise bad_value("--overview", aw + "last_collected_at")
        n_accounts += len(c["accounts"])
        cid = c["channel_id"]
        if cid:
            chans[str(cid)] = {"name": str(c["channel"] or cid), "accounts": c["accounts"]}
    absent = [k for k in (OV_CHANNELS_TOTAL, OV_ACCOUNTS_TOTAL) if k not in obj]
    if absent and text_cut:
        raise Stop(OV_TRIMMED)
    if absent:
        # 지금은 서버에 표식이 없을 수 있어 멈추지 않고 알린다(v1.6.2 보정, 리더 msg_3dfe58c4ed92).
        note(f"개요에 개수 표식({', '.join(absent)})이 없어 매체·계정이 빠짐없이 저장됐는지 확인하지 못했습니다.")
    for key, actual in ((OV_CHANNELS_TOTAL, len(obj["ad_channels"])), (OV_ACCOUNTS_TOTAL, n_accounts)):
        if key in obj:
            require_int(obj, key, "--overview")
        if key in obj and obj[key] != actual:
            raise Stop(f"저장한 --overview 응답의 개수가 맞지 않습니다({key} {obj[key]}, 실제 {actual}). "
                       "매체·계정을 하나도 빼지 않고 다시 저장해 주세요.")
    if text_cut:
        note("개요 응답의 긴 글이 줄어 왔습니다. 광고 매체·계정 수는 대조해 확인했습니다.")
    # today_kst 가 null 이면 예전 문장("오늘 날짜를 확인하지 못했습니다", 4회차), 값이 있으면 YYYY-MM-DD 여야 한다
    if not today_arg and obj["today_kst"] is not None and not is_ymd(obj["today_kst"]):
        raise bad_value("--overview", "today_kst")
    today = today_arg or obj["today_kst"]
    if not today:
        raise Stop("오늘 날짜를 확인하지 못했습니다.")
    return {"channels": chans, "today": day(today, "오늘 날짜")}


def read_plan(path):
    READING[0] = "--plan"
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError as e:
        raise Stop(f"--plan 파일을 열지 못했습니다({path}: {e.strerror}).")
    if PLAN_START not in text or PLAN_END not in text:
        raise Stop("계획 파일에서 계획 블록을 찾지 못했습니다. budget.py --plan-out 으로 만든 파일을 주세요.")
    block = text.split(PLAN_START, 1)[1].split(PLAN_END, 1)[0]
    m = re.search(r"```json\s*(.*?)```", block, re.S)
    try:
        return json.loads(m.group(1) if m else block)
    except json.JSONDecodeError as e:
        raise Stop(f"계획 블록의 JSON 을 읽지 못했습니다({e.msg}).")


def check_plan(plan):
    """v1.7 6.3·7.2 (track): 계획 블록의 최소 값 모양과 같은 이름 매체. 응답이 아니라서 "다시 저장"이 아니다."""
    def bad(where):
        return Stop(f"계획 파일의 {where} 값이 올바르지 않습니다. 계획 파일을 확인해 주세요.")
    if not isinstance(plan, dict):
        raise bad("계획 블록")
    if plan.get("source") is not None and plan["source"] not in ("bi", "fixed"):
        raise bad("source")
    lists = {}
    for key in ("channels", "uncollected"):
        v = plan.get(key)
        if v is None and key == "uncollected":
            v = []
        if not isinstance(v, list):
            raise bad(key)
        lists[key] = v
    for key, lst in lists.items():
        for i, e in enumerate(lst):
            w = f"{key}[{i}]"
            if not isinstance(e, dict):
                raise bad(w)
            if not (isinstance(e.get("name"), str) and e["name"].strip()):
                raise bad(w + ".name")
            if e.get("id") is not None and not isinstance(e["id"], str):
                raise bad(w + ".id")
            if e.get("source") is not None and e["source"] not in ("bi", "fixed"):
                raise bad(w + ".source")
            if key == "channels" and not (is_num(e.get("budget")) and e["budget"] >= 0):
                raise bad(w + ".budget")
    names = [e["name"] for e in lists["channels"] + lists["uncollected"]]
    dup = next((n for n in names if names.count(n) > 1), None)
    if dup is not None:
        raise Stop(f"계획 파일에 이름이 같은 매체가 둘 있습니다(\"{dup}\"). "
                   "계획 파일에서 두 매체의 이름을 서로 다르게 고친 뒤 다시 시도하세요.")


# ---------- 공통: 기간·결제금액 검사 (규칙 9·10·11, 다른 검사보다 먼저) ----------

def check_periods(today, responses, compared):
    for arg, p in responses:
        if p is None:
            raise Stop(f"{arg} 응답에서 조회 기간을 읽지 못했습니다.")
    yesterday = today - dt.timedelta(days=1)
    for arg, p in responses:
        end = day(p["to"], f"{arg} 기간")
        if end >= today:
            raise Stop(f"조회 기간 끝({end})이 아직 끝나지 않은 날입니다. "
                       f"기간 끝을 {yesterday} 이하로 바꿔 다시 불러 주세요.")
    fmt = lambda p: f"{p['from']} ~ {p['to']}"
    ad = [(a, p) for a, p in compared if a in ("--ad", "--ad-report")]
    for arg, p in compared:
        if ad and (p["from"], p["to"]) != (ad[0][1]["from"], ad[0][1]["to"]):
            raise Stop(f"손익({fmt(p)})과 광고({fmt(ad[0][1])})의 기간이 다릅니다.")


def check_reflected(t):
    """손익·손익(빠름) BI 응답: 반영 전이면 멈춘다(v1 규칙 5, v1.2 3.2). 기간 검사 뒤에 한다."""
    ms = months(t["period"])
    stop = f"판매 숫자가 아직 반영되지 않았습니다({', '.join(ms)}). 반영이 끝난 뒤 다시 시도하세요."
    fr = t["data_freshness"]
    if isinstance(fr, dict):
        pending = [m for m in (fr.get("pending_months") or []) if m in ms]
        if fr.get("status") == "not_ready" or pending:
            raise Stop(stop.replace(", ".join(ms), ", ".join(pending or ms)))
    if not t["rows"]:
        raise Stop(stop)
    if t["form"] == "text":
        if not t["reflected_header"]:
            raise Stop(stop)
        msg = "판매 숫자의 반영 상태는 확인하지 못했습니다."
        if msg not in NOTES:
            note(msg)


# ---------- BI 표에서 값 꺼내기 ----------

def col(t, name, why):
    if name in t["columns"]:
        return t["columns"].index(name)
    raise Stop(f"{name}을 받지 못했습니다. {why}")


def one_row(t):
    if len(t["rows"]) != 1:
        raise Stop(f"{t['arg']} 응답이 {len(t['rows'])}행입니다. 묶지 않고(group_by 없이) 한 행으로 다시 불러 주세요.")
    return t["rows"][0]


def payment_of(value):
    """규칙 11 재료: 결제금액이 숫자이고 0보다 크면 그 값, 아니면 None."""
    return value if is_num(value) and value > 0 else None


def bi_totals(pnl, margin):
    perm = "손익(원가) 권한을 확인하세요."
    row = one_row(pnl)
    for c in (CM, EXTRA, AD_COST):  # 가려진 칸은 권한 문장(칸이 없을 때와 같다)
        if c in pnl["redacted_columns"]:
            raise Stop(f"{c}을 받지 못했습니다. {perm}")
    idx = {c: col(pnl, c, perm) for c in (PAYMENT, CM, EXTRA, AD_COST)}
    if AD_VAT_COLUMN in pnl["redacted_columns"]:
        raise Stop(f"광고 매입 VAT 칸({AD_VAT_COLUMN})을 받지 못했습니다. 광고 부가세를 0으로 두고 계산하지 않습니다.")
    vat_i = col(pnl, AD_VAT_COLUMN, "광고 부가세를 0으로 두고 계산하지 않습니다.")
    per = f"{pnl['period']['from']} ~ {pnl['period']['to']}" if pnl.get("period") else "기간 모름"
    # v1.7 2절: 손익 한 행 합계 칸이 null 이면 "비어 왔습니다"(권한 탓이 아니다). 숫자가 아닌 그 밖의 값은 예전 문장.
    for c, i in [(c, i) for c, i in idx.items() if c != PAYMENT] + [(AD_VAT_COLUMN, vat_i)]:
        if row[i] is None:
            raise Stop(f"손익의 {c} 값이 비어 왔습니다({per}). {NO_PLAN_RETRY}")
    for c, i in idx.items():
        if c != PAYMENT and not is_num(row[i]):
            raise Stop(f"{c}을 받지 못했습니다. {perm}")
    if not is_num(row[vat_i]):
        raise Stop(f"광고 매입 VAT 칸({AD_VAT_COLUMN})이 숫자가 아닙니다. 광고 부가세를 0으로 두고 계산하지 않습니다.")
    rate = cogs_rate(margin)
    # v1.7 3절: 손익(빠름) 공헌이익 null 은 정상 값(원가 미입력 기간). 멈추지 않고 알린다. 계산에는 쓰지 않는다.
    if CM in margin["columns"] and len(margin["rows"]) == 1 and margin["rows"][0][margin["columns"].index(CM)] is None:
        note(CM_NULL_NOTE)
    return {"actual_payment": won(row[idx[PAYMENT]]), "contribution_margin": won(row[idx[CM]]),
            "extra_revenue": won(row[idx[EXTRA]]), "cogs_mapping_rate": rate,
            "pnl_ad_cost": won(row[idx[AD_COST]]), "pnl_ad_vat": won(row[vat_i])}


def cogs_rate(margin):
    """원가 매핑률은 칸에서 읽는다. JSON 이면 coverage 값이 함께 오고, 칸이 없으면 그 값을 쓴다(v1.2 3.2)."""
    cov = (margin.get("coverage") or {}).get("cogs_coverage_pct") if isinstance(margin.get("coverage"), dict) else None
    v = None
    if COGS_PCT in margin["columns"] and margin["rows"]:
        v = one_row(margin)[margin["columns"].index(COGS_PCT)]
    if is_num(v):
        if is_num(cov) and abs(round(v, 2) - cov) > 0.01:
            note(f"원가 매핑률이 표({v:.2f}%)와 coverage({cov:.2f}%)에서 다르게 왔습니다. 표 값을 썼습니다.")
    elif is_num(cov):
        v = cov
    else:
        raise Stop("원가 매핑률을 받지 못했습니다.")
    return round(v / 100, 4)


def bi_channel_rows(t, need_conv=True):
    why = "광고 일별 호출의 columns 에 이 칸을 넣었는지 확인하세요."
    ii = col(t, CH_ID, why)
    ic = col(t, CH_CODE, why) if need_conv else (t["columns"].index(CH_CODE) if CH_CODE in t["columns"] else None)
    ia, iv = col(t, AD_COST, why), col(t, CONV_VALUE, why)
    ik = col(t, CONVERSIONS, why) if need_conv else None
    out = []
    for r in t["rows"]:
        out.append({"id": str(r[ii]), "aliases": [str(r[ic])] if ic is not None and r[ic] is not None else [],
                    "ad_cost": r[ia] if is_num(r[ia]) else None,
                    "conversion_value": r[iv] if is_num(r[iv]) else None,
                    "conversions": (r[ik] if is_num(r[ik]) else None) if ik is not None else None})
    return out


def bi_daily(t):
    why = "일별 호출의 columns 에 이 칸을 넣었는지 확인하세요."
    i_d, ii = col(t, DATE, why), col(t, CH_ID, why)
    ia, iv = col(t, AD_COST, why), col(t, CONV_VALUE, why)
    out = {}
    for r in t["rows"]:
        out.setdefault(str(r[ii]), []).append({"date": str(r[i_d])[:10], "ad_cost": won(r[ia]) if is_num(r[ia]) else None,
                                               "conversion_value": won(r[iv]) if is_num(r[iv]) else None})
    return out


# ---------- 고정 툴 응답에서 값 꺼내기 ----------

def fixed_period(ps):
    p = ps.get("_period")
    return f"{p['from']} ~ {p['to']}" if p else "기간 모름"


def fixed_totals(ps):
    cur, cov = ps["current"], ps.get("coverage") or {}
    # v1.7.1 1절: 손익 요약 금액이 null 이면 BI(v1.7 2절)와 같은 꼴로 "비어 왔습니다"(권한 탓이 아니다).
    # 키가 없거나 숫자가 아닌 그 밖의 값은 예전 문장 그대로.
    for k in ("contribution_margin", "extra_revenue", "ad_cost", "ad_vat"):
        if k in cur and cur[k] is None:
            raise Stop(f"손익 요약의 {k} 값이 비어 왔습니다({fixed_period(ps)}). {NO_PLAN_RETRY}")
    for k in ("contribution_margin", "extra_revenue", "ad_cost"):
        if not is_num(cur.get(k)):
            raise Stop(f"손익 요약의 {k}을 받지 못했습니다. 손익(원가) 권한을 확인하세요.")
    if not is_num(cur.get("ad_vat")):
        raise Stop("손익 요약의 광고 부가세(ad_vat)를 받지 못했습니다. 광고 부가세를 0으로 두고 계산하지 않습니다.")
    mapped, total = cov.get("cogs_mapped_lines"), cov.get("total_lines")
    if not (is_num(mapped) and is_num(total)) or total <= 0:
        raise Stop("원가 매핑률을 받지 못했습니다.")
    return {"actual_payment": won(cur["actual_payment"]) if is_num(cur.get("actual_payment")) else None,
            "contribution_margin": won(cur["contribution_margin"]), "extra_revenue": won(cur["extra_revenue"]),
            "cogs_mapping_rate": round(mapped / total, 4),
            "pnl_ad_cost": won(cur["ad_cost"]), "pnl_ad_vat": won(cur["ad_vat"])}


def fixed_channel_rows(ar, ov):
    """고정 광고 툴 매체별 행. id 는 key(채널 id). key 가 overview 에 없고 label 이 overview 이름과
    글자 그대로 같으면 그 channel_id 를 쓴다(v1.3 2.3, 가정 14 대비)."""
    n, got = ar["total_groups"], len(ar["rows"])
    if n > got:  # v1.7 1.2 의 2번 꼴
        raise short_stop(ar["_arg"], got, n)
    if got > n:  # v1.7.1 3절: 행이 전체보다 많다
        raise bad_value(ar["_arg"], "total_groups")
    if ar.get("next_offset") is not None:  # 행이 다 있는데 다음 쪽이 있다고 한다(1.2 의 3번 꼴)
        raise bad_value(ar["_arg"], "next_offset")
    by_name = {}
    for cid, c in ov["channels"].items():
        by_name.setdefault(c["name"], []).append(cid)
    out = []
    for r in ar["rows"]:
        key, label, m = str(r.get("key") or ""), str(r.get("label") or ""), r.get("metrics") or {}
        cid = key
        if key not in ov["channels"] and len(by_name.get(label, [])) == 1:
            cid = by_name[label][0]
        out.append({"id": cid or label, "aliases": [x for x in (label, key) if x],
                    "ad_cost": m.get("ad_cost") if is_num(m.get("ad_cost")) else None,
                    "conversion_value": m.get("conversion_value") if is_num(m.get("conversion_value")) else None,
                    "conversions": m.get("conversions") if is_num(m.get("conversions")) else None})
    return out


def fixed_daily(files, rows):
    out = {}
    for f in files:
        target = ((f.get("filters") or {}).get("channels") or [None])[0]
        hit = [r for r in rows if target is not None and str(target) in r["aliases"][:1]]
        if len(hit) != 1:
            note(f"{f['_arg']}: 일별 응답의 매체({target})를 매체별 행과 맞추지 못해 쓰지 않았습니다. 그 매체의 포화는 '모름'입니다.")
            continue
        days = []
        for r in f.get("rows") or []:
            d = str(r.get("key") or r.get("label") or "")[:10]
            m = r.get("metrics") or {}
            days.append({"date": d, "ad_cost": won(m.get("ad_cost")) if is_num(m.get("ad_cost")) else None,
                         "conversion_value": won(m.get("conversion_value")) if is_num(m.get("conversion_value")) else None})
        out[hit[0]["id"]] = days
    return out


# ---------- 공통: 매체 이름·수집 상태 ----------

def display_name(row, ov):
    if row["id"] in ov["channels"]:
        return ov["channels"][row["id"]]["name"]
    code = row["aliases"][0] if row["aliases"] else row["id"]
    note(f"{code}: 연결 목록에서 찾지 못한 매체입니다. 수집 상태를 확인하지 못했습니다.")
    return code


def collection(cid, ov, end):
    """('ok'|'stopped'|'none'|'unknown', 마지막 수집일). connected 계정만 본다(v1 규칙 1·4, v1.5 1절)."""
    c = ov["channels"].get(cid)
    if c is None:
        return "unknown", None
    connected = [a for a in c["accounts"] if a.get("status") == "connected"]
    if not connected:
        return "none", None
    if any(not a.get("last_collected_at") for a in connected):
        return "stopped", None
    last = min(kst_date(a["last_collected_at"]) for a in connected)
    if last < end or (last == end and not COLLECTION_SAME_DAY_OK):
        return "stopped", last
    return "ok", last


def stop_reason(last):
    return f"수집 중단(마지막 수집 {last})" if last else "수집 중단(마지막 수집 기록 없음)"


def other_accounts(cid, ov):
    c = ov["channels"].get(cid)
    others = [a.get("status") for a in (c["accounts"] if c else []) if a.get("status") != "connected"]
    if others:
        note(f"{c['name']}: 연결 중이 아닌 계정이 있습니다({', '.join(str(s) for s in others)}). 그 계정의 광고비는 들어오지 않습니다.")


def note_collection(name, status, last, has_row):
    if status == "stopped" and has_row:
        note(f"{name}: {stop_reason(last)}. 행은 그대로 두었지만 값이 일부만 수집됐을 수 있습니다.")
    # v1.7.1 2절: 연결된 계정이 하나도 없는데(accounts: [] 이거나 모두 연결 중 아님) 행이 있으면 행은 두고 알린다.
    if status == "none" and has_row:
        note(f"{name}: 지금 연결된 계정이 없습니다. 이 기간 광고비는 그대로 두었지만, "
             "계정을 다시 연결하기 전까지 새 실적은 수집되지 않습니다.")


def zero_conv(name, row):
    if is_num(row["ad_cost"]) and row["ad_cost"] > 0 and row["conversion_value"] == 0:
        note(f"{name}: 광고비 {won(row['ad_cost']):,}원에 전환이 0입니다. 전환 수집이 되는 매체인지 확인하세요.")


def channel_out(name, row):
    return {"name": name, "ad_cost": won(row["ad_cost"]), "conversion_value": won(row["conversion_value"]),
            "conversions": row["conversions"], "id": row["id"]}


# ---------- plan / track ----------

def build_plan(src, ov, period, rows, prev, daily):
    end = day(period["to"], "광고 기간")
    out_rows, seen = [], set()
    for r in rows:
        name = display_name(r, ov)
        status, last = collection(r["id"], ov, end)
        note_collection(name, status, last, True)
        zero_conv(name, r)
        c = channel_out(name, r)
        if r["id"] in prev:
            c["prev"] = prev[r["id"]]
        if r["id"] in daily:
            c["daily"] = daily[r["id"]]
        out_rows.append(c)
        seen.add(r["id"])
    unc = []
    for cid, c in ov["channels"].items():
        if cid in seen:
            continue
        status, last = collection(cid, ov, end)
        if status == "stopped":
            unc.append({"name": c["name"], "reason": stop_reason(last), "id": cid})
        # v1 규칙 4: 광고 행이 없는 매체는 연결 중이 아닌 계정을 알린다(연결된 계정이 하나도 없을 때도).
        other_accounts(cid, ov)
        if not c["accounts"]:  # v1.7 7.5: 계정이 하나도 없는 매체(accounts: [])
            note(f"{c['name']}: 연결된 계정이 없습니다.")
    total_ad = won(sum(r["ad_cost"] for r in rows if is_num(r["ad_cost"]))) if src["ad_total"] is None else src["ad_total"]
    totals = dict(src["totals"])
    totals["ad_cost"] = total_ad
    dedupe_names(out_rows, taken=[u["name"] for u in unc])
    out = {"period": {"from": period["from"], "to": period["to"]}, "totals": totals, "channels": out_rows}
    if unc:
        out["uncollected"] = unc
    out["source"] = src["source"]
    return out


def known_id(cid, ov, rows):
    return cid in ov["channels"] or any(r["id"] == cid for r in rows)


def resolve_plan_entry(e, ov, rows, claimed=frozenset()):
    """계획 매체 → (채널 id 또는 None, 어떻게 맞췄나: 'id'|'name'|'rename'|'stale').

    id 가 있고 overview 나 광고 행에 있으면 그 id. id 가 없으면 이름을 overview 이름·광고 행 코드/label 과
    글자 그대로 견준다. id 가 있는데 어디에도 없으면(v1.6.1 5-가) 같은 방법으로 이름으로 한 번 더 찾되,
    다른 계획 매체가 id 로 차지한 매체(claimed)는 뺀다. 후보가 정확히 하나일 때만 맞춘다."""
    cid = str(e["id"]) if e.get("id") else None
    if cid and known_id(cid, ov, rows):
        return cid, "id"
    name = str(e.get("name") or "")
    ids = {k for k, c in ov["channels"].items() if c["name"] == name}
    ids |= {r["id"] for r in rows if name in r["aliases"]}
    if cid:
        ids -= set(claimed)
        return (ids.pop(), "rename") if len(ids) == 1 else (None, "stale")
    return (ids.pop(), "name") if len(ids) == 1 else (None, "name")


def id_tail(cid, n=4):
    return f"(id …{str(cid)[-n:]})" if n else f"(id {cid})"


def dedupe_names(rows, taken=(), fixed=0):
    """v1.6.1 5-다·5-라: 한 파일 안에서 이름이 겹치지 않게 한다. rows[:fixed](계획과 맞은 행)는 건드리지 않는다.
    나머지 행의 이름이 taken(미수집 이름 등)·맞은 행 이름·다른 행 이름과 같으면 이름 뒤에 id 끝 네 글자를 붙인다.
    v1.7 7.1: 붙인 뒤에도 같은 이름이 남으면 그 이름들만 끝 여덟 글자로, 그래도 같으면 id 전체로 붙인다."""
    names = [r["name"] for r in rows]
    fixed_names = set(names[:fixed]) | set(taken)
    clash = [i for i in range(fixed, len(rows)) if names[i] in fixed_names or names[fixed:].count(names[i]) > 1]
    for n in (4, 8, None):
        for i in clash:
            rows[i]["name"] = f"{names[i]} {id_tail(rows[i]['id'], n)}"
        now = [r["name"] for r in rows]
        clash = [i for i in clash if now[i] in fixed_names or now.count(now[i]) > 1]
        if not clash:
            break
    return rows


def build_track(src, ov, plan, period, rows):
    end = day(period["to"], "광고 기간")
    by_id = {r["id"]: r for r in rows}
    used, out_rows, unc, unmatched = set(), [], [], []
    budgeted = [(e, True) for e in plan.get("channels") or []]
    planned_unc = [(e, False) for e in plan.get("uncollected") or [] if isinstance(e, dict)]
    claimed = {str(e["id"]) for e, _ in budgeted + planned_unc
               if e.get("id") and known_id(str(e["id"]), ov, rows)}
    for e, is_budgeted in budgeted + planned_unc:
        name = str(e.get("name") or "")
        cid, how = resolve_plan_entry(e, ov, rows, claimed)
        if cid is None or cid in used:
            if is_budgeted:
                unmatched.append(name)
                if how == "stale":  # v1.6.1 5-나: id 가 사라졌고 이름으로도 못 맞춤
                    unc.append({"name": name, "reason": "연결을 찾지 못함", "id": str(e["id"])})
                else:
                    unc.append({"name": name, "reason": "매체 이름을 맞추지 못함"})
            continue
        if how == "rename":
            note(f"계획의 \"{name}\"은 매체 id 가 바뀌어 이름으로 맞췄습니다.")
        used.add(cid)
        r = by_id.get(cid)
        status, last = collection(cid, ov, end)
        if r is not None:
            note_collection(name, status, last, True)
            zero_conv(name, r)
            c = channel_out(name, r)
            c["id"] = cid
            out_rows.append(c)
            continue
        if not is_budgeted and status == "ok":
            # 계획 때 미수집 매체가 이제 수집되는데 행이 없으면 집행이 없던 것이다(예산 없는 0 행).
            note_collection(name, status, last, False)
            other_accounts(cid, ov)  # v1 규칙 4: 행이 없는 매체의 비연결 계정 알림(QA-R2-3)
            out_rows.append({"name": name, "ad_cost": 0, "conversion_value": 0, "conversions": 0, "id": cid})
            continue
        # 계획 때 미수집 매체도 이번 수집 상태로 이유를 넘긴다(track.py 가 그 이유로 한 번만 알린다, QA-E3-4).
        if status == "unknown":
            unc.append({"name": name, "reason": "연결을 찾지 못함", "id": cid})
        elif status == "none":
            unc.append({"name": name, "reason": "연결된 계정이 없음", "id": cid})
            other_accounts(cid, ov)
        elif status == "stopped":
            unc.append({"name": name, "reason": stop_reason(last), "id": cid})
            other_accounts(cid, ov)
        else:
            note_collection(name, status, last, False)
            other_accounts(cid, ov)  # v1 규칙 4: 행이 없는 매체의 비연결 계정 알림(QA-R2-3)
            out_rows.append({"name": name, "ad_cost": 0, "conversion_value": 0, "conversions": 0, "id": cid})
    extra = []
    for r in rows:
        if r["id"] in used:
            continue
        name = display_name(r, ov)
        status, last = collection(r["id"], ov, end)
        note_collection(name, status, last, True)
        zero_conv(name, r)
        extra.append(channel_out(name, r))
    # v1.6.1 5-다: 계획에 없는 행의 이름이 미수집·맞은 행·다른 행 이름과 겹치면 id 끝 네 글자를 붙인다(track.py 가 이름으로 묶지 않게)
    merged = dedupe_names(out_rows + extra, taken=[u["name"] for u in unc], fixed=len(out_rows))
    extra = merged[len(out_rows):]
    for name in unmatched:
        note(f"계획의 \"{name}\"을 지금 매체 목록에서 찾지 못했습니다. 계획에 없는 매체로 잡힌 것 중에 같은 매체가 있는지 "
             f"확인하세요: {', '.join(c['name'] for c in extra) or '없음'}.")
    out = {"as_of": period["to"], "channels": out_rows + extra}
    pay = src.get("payment")
    if pay is not None:
        out["actual_payment"] = pay
    if unc:
        out["uncollected"] = unc
    out["source"] = src["source"]
    return out


# ---------- 인자 ----------

def parse_args(argv):
    multi = {"--ad-report-daily"}
    flags = {"--mode", "--overview", "--plan", "--today", "--out", *BI_ARGS, *FIXED_ARGS}
    opts, i = {"--ad-report-daily": []}, 0
    while i < len(argv):
        a = argv[i]
        if a in ("-h", "--help"):
            return None
        if a not in flags or i + 1 >= len(argv):
            raise Stop(f"알 수 없는 인자이거나 값이 없습니다: {a}")
        if a in multi:
            opts[a].append(argv[i + 1])
        elif a in opts:
            raise Stop(f"{a} 를 두 번 주었습니다.")
        else:
            opts[a] = argv[i + 1]
        i += 2
    return opts


def convert(opts):
    mode = opts.get("--mode")
    if mode not in ("plan", "track"):
        raise Stop("--mode 는 plan 또는 track 이어야 합니다.")
    bi = [a for a in BI_ARGS if a in opts]
    fixed = [a for a in FIXED_ARGS if opts.get(a)]
    if bi and fixed:
        raise Stop(f"두 경로의 응답을 섞을 수 없습니다({', '.join(bi)} 와 {', '.join(fixed)}). "
                   "cigro_bi_report 응답만, 또는 고정 리포트 툴 응답만 주세요.")
    if not bi and not fixed:
        raise Stop("리포트 응답이 없습니다. BI 경로는 --ad, 고정 툴 경로는 --ad-report 가 필요합니다.")
    path = "bi" if bi else "fixed"
    need = (["--pnl", "--margin", "--ad"] if mode == "plan" else ["--ad"]) if path == "bi" else \
        (["--profit-summary", "--ad-report"] if mode == "plan" else ["--ad-report"])
    need += ["--overview"] + (["--plan"] if mode == "track" else [])
    missing = [a for a in need if not opts.get(a)]
    if missing:
        raise Stop(f"{mode} 모드에 필요한 인자가 없습니다: {', '.join(missing)}")
    if opts.get("--today"):
        day(opts["--today"], "--today")
    plan = read_plan(opts["--plan"]) if mode == "track" else None
    if plan is not None:
        check_plan(plan)

    # 1) 파일 읽기와 모양 검사
    if path == "bi":
        resp = {a: read_bi(opts[a], a) for a in BI_ARGS if opts.get(a)}
    else:
        resp = {a: read_fixed(opts[a], a, "profit" if a == "--profit-summary" else "adreport")
                for a in ("--profit-summary", "--ad-report", "--ad-report-prev") if opts.get(a)}
        resp_daily = [read_fixed(f, "--ad-report-daily", "adreport") for f in opts["--ad-report-daily"]]
    ov = read_overview(opts["--overview"], opts.get("--today"))
    READING[0] = None  # 이제부터의 오류는 어느 한 입력 탓이라고 할 수 없다

    # 2) 규칙 9·10 (기간), 다른 검사보다 먼저
    if path == "bi":
        periods = [(a, t["period"]) for a, t in resp.items()]
        compared = [(a, resp[a]["period"]) for a in ("--pnl", "--margin", "--ad") if a in resp]
    else:
        periods = [(a, o["_period"]) for a, o in resp.items()] + [(o["_arg"], o["_period"]) for o in resp_daily]
        compared = [(a, resp[a]["_period"]) for a in ("--profit-summary", "--ad-report") if a in resp]
    check_periods(ov["today"], periods, compared)
    ad_period = (resp["--ad"]["period"] if path == "bi" else resp["--ad-report"]["_period"])

    # 3) 반영 상태(손익 BI 응답) → 규칙 11(결제금액) → 나머지
    src = {"source": path, "ad_total": None}
    if path == "bi":
        for a in ("--pnl", "--margin"):
            if a in resp and resp[a]["form"] == "json":
                # v1.6.2 1.1 + dev 6회차: 손익·손익(빠름)은 data_freshness 가 객체여야 한다(null 포함 아니면 멈춤,
                # QA-R3-1). 객체 안 status 는 문자열, pending_months 는 배열(빈 배열 정상). reflected_at 은 보지 않는다
                # (not_ready 면 null 이 정상). 광고 응답의 data_freshness 는 보지 않는다(늘 null).
                if "data_freshness" not in resp[a]["keys"]:
                    raise missing_key(a, "data_freshness")
                fr = resp[a]["raw_freshness"]
                if not isinstance(fr, dict):
                    raise bad_value(a, "data_freshness")
                require(fr, ("status", "pending_months"), a, "data_freshness.")
                if not isinstance(fr["status"], str):
                    raise bad_value(a, "data_freshness.status")
                if not isinstance(fr["pending_months"], list) or \
                        not all(isinstance(m, str) and MONTH.match(m) for m in fr["pending_months"]):
                    raise bad_value(a, "data_freshness.pending_months")  # 원소는 YYYY-MM(v1.7 6.3)
        for a in ("--pnl", "--margin"):
            if a in resp:
                check_reflected(resp[a])
    pay, pay_null = None, False
    if path == "bi":
        if "--pnl" in resp:
            pnl = resp["--pnl"]
            raw = one_row(pnl)[col(pnl, PAYMENT, "손익(원가) 권한을 확인하세요.")]
            if raw is None:  # v1.7 2절: 손익의 결제금액 null 은 0 과 다르다(plan 멈춤, track 알림 후 빼기)
                if mode == "plan":
                    p = pnl["period"]
                    raise Stop(f"결제금액이 비어 왔습니다({p['from']} ~ {p['to']}). {NO_PLAN_RETRY}")
                note("결제금액이 비어 와서 매출 대비 판단은 하지 않았습니다.")
                pay_null = True
            pay = payment_of(raw)
    elif "--profit-summary" in resp:
        ps = resp["--profit-summary"]
        raw = ps["current"].get("actual_payment")
        if "actual_payment" in ps["current"] and raw is None:  # v1.7.1 1절: BI(v1.7 2절)와 같은 동작·문장
            if mode == "plan":
                raise Stop(f"결제금액이 비어 왔습니다({fixed_period(ps)}). {NO_PLAN_RETRY}")
            note("결제금액이 비어 와서 매출 대비 판단은 하지 않았습니다.")
            pay_null = True
        pay = payment_of(raw)
    has_payment_source = "--pnl" in resp or "--profit-summary" in resp
    if has_payment_source and pay is None and not pay_null:
        if mode == "plan":
            raise Stop("이 기간의 결제금액이 0입니다. 판매가 있는 기간으로 다시 불러 주세요.")
        note("결제금액이 0으로 와서 넣지 않았습니다.")
    src["payment"] = won(pay)

    if path == "bi":
        if mode == "plan":
            src["totals"] = bi_totals(resp["--pnl"], resp["--margin"])
        rows = bi_channel_rows(resp["--ad"])
        prev = {r["id"]: {"ad_cost": won(r["ad_cost"]), "conversion_value": won(r["conversion_value"])}
                for r in bi_channel_rows(resp["--ad-prev"], need_conv=False)} if "--ad-prev" in resp else {}
        daily = bi_daily(resp["--daily"]) if "--daily" in resp else {}
        cov = resp["--ad"]["coverage"]
        data_to = cov.get("data_to") if isinstance(cov, dict) else None
    else:
        if mode == "plan":
            src["totals"] = fixed_totals(resp["--profit-summary"])
        ar = resp["--ad-report"]
        rows = fixed_channel_rows(ar, ov)
        cur = (ar.get("summary") or {}).get("current") or {}
        src["ad_total"] = won(cur["ad_cost"]) if is_num(cur.get("ad_cost")) else None
        prev = {r["id"]: {"ad_cost": won(r["ad_cost"]), "conversion_value": won(r["conversion_value"])}
                for r in fixed_channel_rows(resp["--ad-report-prev"], ov)} if "--ad-report-prev" in resp else {}
        daily = fixed_daily(resp_daily, rows)
        data_to = (ar.get("data_coverage") or {}).get("to")
    if data_to and day(data_to, "광고 데이터 끝") < day(ad_period["to"], "광고 기간"):
        note(f"광고 데이터는 {str(data_to)[:10]}까지 있습니다.")

    if mode == "plan":
        return build_plan(src, ov, ad_period, rows, prev, daily)
    return build_track(src, ov, plan, ad_period, rows)


def out_path(argv):
    """--out 값(인자 해석이 실패해도 지울 수 있도록 argv 에서 직접 찾는다)."""
    for i, a in enumerate(argv[:-1]):
        if a == "--out":
            return argv[i + 1]
    return None


def remove_stale_out(argv):
    """멈추면 출력 파일이 없어야 한다(설계). 예전 --out 파일이 남아 다음 단계가 읽지 않게 지운다.
    --out 이 입력 파일과 같은 파일이면 지우지 않는다."""
    path = out_path(argv)
    if not path or not os.path.isfile(path):
        return
    for i, a in enumerate(argv):
        if a != "--out" and (i == 0 or argv[i - 1] != "--out") and os.path.exists(a):
            try:
                if os.path.samefile(a, path):
                    return
            except OSError:
                pass
    try:
        os.remove(path)
    except OSError:
        pass


def main(argv):
    NOTES.clear()
    READING[0] = None
    try:
        opts = parse_args(argv)
        if opts is None:
            print(__doc__)
            return 0
        out = convert(opts)
    except Stop as e:
        # 멈출 때는 멈춤 문장 한 줄만 낸다. 그때까지 모인 알림(반영 미확인 등)은 계산이 없으니 전하지 않는다.
        remove_stale_out(argv)
        print(f"변환 중단: {e}", file=sys.stderr)
        return 1
    except Exception as e:  # v1.6.3 2절 (나)·v1.7 6.3: 어떤 입력에도 파이썬 추적 출력으로 끝나지 않는다
        remove_stale_out(argv)
        what = f"{READING[0]} 입력" if READING[0] else "입력"
        print(f"변환 중단: {what}을 읽지 못했습니다({type(e).__name__}).", file=sys.stderr)
        return 1
    text = json.dumps(out, ensure_ascii=False, indent=1) + "\n"
    if opts.get("--out"):
        tmp_out = opts["--out"] + ".tmp"
        try:  # v1.7 6.2: 출력 쓰기도 잡는다. 예전 --out 과 .tmp 가 남지 않게 한다.
            with open(tmp_out, "w", encoding="utf-8") as f:
                f.write(text)
            os.replace(tmp_out, opts["--out"])
        except Exception as e:
            for leftover in (tmp_out,):
                try:
                    os.remove(leftover)
                except OSError:
                    pass
            remove_stale_out(argv)
            print(f"변환 중단: 출력 파일을 쓰지 못했습니다({type(e).__name__}).", file=sys.stderr)
            return 1
    else:
        sys.stdout.write(text)
    for n in NOTES:
        print(f"알림: {n}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
