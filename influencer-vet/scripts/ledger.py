"""장부 엑셀 파일을 만들고 고친다. openpyxl 이 필요하다.

사용:
  ledger.py init <xlsx>
  ledger.py upsert <xlsx> <json 파일 또는 JSON 글자> [--force]
        # [{"핸들": ..., "칸 이름": 값, ...}, ...]
  ledger.py log <xlsx> <날짜 YYYY-MM-DD> <페이지 증가> <게시물 증가> [이상 신호]
  ledger.py today <xlsx> <날짜>         # 그날 누적 열람 수
  ledger.py recent <xlsx> [일수=14]     # 최근 열람 합계와 이상 신호
  ledger.py show <xlsx> [핸들 ...]      # 핸들을 주면 그 줄만

upsert 규칙:
- 같은 핸들이 있으면 그 줄을 고치고 없으면 새 줄을 만든다. 핸들은 @, 주소, 대소문자, 공백을 정리해 견준다.
- 빈 값(null, "")은 기존 값을 지우지 않는다.
- `상태`는 앞으로만 간다(후보 → 검증 통과 → 컨택함 → 수락 → 발송함 → 게시됨). `종료`는 어디서든 갈 수 있다.
  뒤로 돌리거나 종료에서 되살리는 것은 --force 일 때만 한다.
- `담당자 수정`은 이미 값이 있으면 --force 일 때만 바꾼다.
- `처음 읽은 날`은 한 번 적히면 바꾸지 않는다.
- 반영하지 않은 값은 "건너뜀"으로 출력한다. 출력에 건너뜀이 있으면 담당자에게 알린다.
- 장부에 없는 칸 이름은 맨 뒤에 새 칸으로 추가하고 "새 칸"으로 출력한다. 오타가 아닌지 확인한다.
"""
import json
import os
import re
import sys
from datetime import date as _date, timedelta

try:
    from openpyxl import Workbook, load_workbook
except ImportError:
    sys.exit("openpyxl 이 없습니다. `pip install openpyxl` 뒤에 다시 실행하세요.")

COLS = [
    "핸들", "이름", "브랜드", "구분", "발견 경로", "처음 읽은 날",
    "팔로워", "게시물 수", "조회수 중앙값", "읽은 릴스 수", "터진 비율", "광고 비중",
    "댓글 중앙값", "좋아요 중앙값", "브랜드 게시 이력", "지표 읽은 날",
    "결 판정", "판정 이유", "개인화 메모", "적정 제안가", "담당자 수정",
    "상태", "컨택일", "컨택 경로", "연락처", "회신", "발송일", "견적", "지불액",
    "게시물 링크", "게시일", "조회수", "좋아요", "댓글", "성과 읽은 날", "실제 단가",
    "만족도", "이유", "다시 할지",
]
LOG_COLS = ["날짜", "프로필 열람", "게시물 열람", "이상 신호"]
STATUS = ["후보", "검증 통과", "컨택함", "수락", "발송함", "게시됨"]
END = "종료"


def die(msg):
    sys.exit("오류: " + msg)


def norm_handle(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = str(v).strip()
    m = re.search(r"instagram\.com/([^/?#\s]+)", s)
    if m:
        s = m.group(1)
    return s.strip().lstrip("@").strip("/").lower()


def norm_date(s):
    m = re.match(r"\s*(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", str(s))
    if not m:
        die(f"날짜는 YYYY-MM-DD 로 적습니다: {s}")
    return "%04d-%02d-%02d" % tuple(int(x) for x in m.groups())


def num(v):
    try:
        return int(float(str(v).replace(",", "").strip() or 0))
    except ValueError:
        return 0


def open_book(path):
    if not os.path.exists(path):
        die(f"장부 파일이 없습니다: {path}")
    try:
        return load_workbook(path)
    except Exception as e:  # 엑셀 파일이 아니거나 깨진 경우
        die(f"엑셀 파일로 열 수 없습니다: {path} ({e.__class__.__name__})")


def sheet(wb, name, cols):
    if name in wb.sheetnames:
        return wb[name]
    for ws in wb:  # 탭 이름 앞뒤 공백
        if ws.title.strip() == name:
            return ws
    if name == "열람기록":
        ws = wb.create_sheet(name)
        ws.append(cols)
        return ws
    die(f"`{name}` 탭이 없습니다. 있는 탭: {', '.join(wb.sheetnames)}")


def header(ws):
    out = {}
    for c in range(1, ws.max_column + 1):
        v = ws.cell(1, c).value
        if v is not None and str(v).strip():
            out[str(v).strip()] = c
    return out


def init(path):
    if os.path.exists(path):
        die(f"이미 있는 파일입니다. 지우지 않았습니다: {path}")
    wb = Workbook()
    ws = wb.active
    ws.title = "인플루언서"
    ws.append(COLS)
    wb.create_sheet("열람기록").append(LOG_COLS)
    wb.save(path)
    print(f"만듦: {path}")


def status_ok(old, new):
    old = (str(old).strip() if old is not None else "")
    if not old or old == new:
        return True
    if new == END:
        return True
    if old == END:
        return False
    if old in STATUS and new in STATUS:
        return STATUS.index(new) > STATUS.index(old)
    return False


def load_rows(arg):
    text = arg
    if not arg.lstrip().startswith(("[", "{")):
        if not os.path.exists(arg):
            die(f"JSON 파일이 없습니다: {arg}")
        text = open(arg, encoding="utf-8-sig").read()
    try:
        rows = json.loads(text)
    except json.JSONDecodeError as e:
        die(f"JSON 을 읽을 수 없습니다: {e}")
    if isinstance(rows, dict):
        rows = [rows]
    if not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows):
        die('줄 목록은 [{"핸들": "...", ...}] 꼴이어야 합니다.')
    return rows


def upsert(path, rows, force=False):
    wb = open_book(path)
    ws = sheet(wb, "인플루언서", COLS)
    cols = header(ws)
    if "핸들" not in cols:
        die("`인플루언서` 탭 첫 줄에 `핸들` 칸이 없습니다.")
    hc = cols["핸들"]
    index, last = {}, 1
    for r in range(2, ws.max_row + 1):
        h = norm_handle(ws.cell(r, hc).value)
        if h:
            index.setdefault(h, r)
            last = r
    new_rows = changed = 0
    skipped, new_cols = [], []
    for row in rows:
        handle = norm_handle(row.get("핸들"))
        if not handle or handle == "none":
            skipped.append("핸들 없는 줄 1개")
            continue
        r = index.get(handle)
        if r is None:
            last += 1
            r = last
            index[handle] = r
            new_rows += 1
            ws.cell(r, hc).value = handle
        for k, v in row.items():
            k = str(k).strip()
            if k == "핸들" or v is None or (isinstance(v, str) and not v.strip()):
                continue
            if k == "상태" and v not in STATUS + [END]:
                skipped.append(f"{handle}: 상태 '{v}' 는 없는 값")
                continue
            if k not in cols:
                cols[k] = ws.max_column + 1
                ws.cell(1, cols[k]).value = k
                new_cols.append(k)
            cell = ws.cell(r, cols[k])
            old = cell.value
            if not force:
                if k == "상태" and not status_ok(old, v):
                    skipped.append(f"{handle}: 상태 '{old}' → '{v}' (뒤로 가는 변경)")
                    continue
                if k == "담당자 수정" and old not in (None, "") and old != v:
                    skipped.append(f"{handle}: 담당자 수정 '{old}' 유지")
                    continue
            if k == "처음 읽은 날" and old:
                continue
            if old != v:
                cell.value = v
                # 인스타에서 읽은 글이 = + - @ 로 시작하면 엑셀이 수식으로 실행할 수 있다. 글자로 고정한다.
                if isinstance(v, str) and v[:1] in "=+-@":
                    cell.data_type = "s"
                changed += 1
    wb.save(path)
    print(f"새 줄 {new_rows}개, 고친 칸 {changed}개")
    for k in new_cols:
        print(f"새 칸: {k}")
    for s in skipped:
        print(f"건너뜀: {s}")


def log_row(ws, date):
    for r in range(2, ws.max_row + 1):
        v = ws.cell(r, 1).value
        if v is not None and str(v)[:10].replace("/", "-").replace(".", "-") == date:
            return r
    return None


def log(path, date, pages, posts, signal=None):
    date = norm_date(date)
    pages, posts = num(pages), num(posts)
    if pages < 0 or posts < 0:
        die("열람 수는 0 이상이어야 합니다.")
    wb = open_book(path)
    ws = sheet(wb, "열람기록", LOG_COLS)
    r = log_row(ws, date)
    if r is None:
        r = max(ws.max_row, 1) + 1
        ws.cell(r, 1).value = date
    ws.cell(r, 2).value = num(ws.cell(r, 2).value) + pages
    ws.cell(r, 3).value = num(ws.cell(r, 3).value) + posts
    if signal:
        ws.cell(r, 4).value = signal
    wb.save(path)
    print(json.dumps({"날짜": date, "프로필 열람": ws.cell(r, 2).value,
                      "게시물 열람": ws.cell(r, 3).value, "이상 신호": ws.cell(r, 4).value},
                     ensure_ascii=False))


def today(path, date):
    date = norm_date(date)
    ws = sheet(open_book(path), "열람기록", LOG_COLS)
    r = log_row(ws, date)
    p, q, s = (num(ws.cell(r, 2).value), num(ws.cell(r, 3).value), ws.cell(r, 4).value) if r else (0, 0, None)
    print(json.dumps({"날짜": date, "프로필 열람": p, "게시물 열람": q, "이상 신호": s}, ensure_ascii=False))


def recent(path, days=14):
    ws = sheet(open_book(path), "열람기록", LOG_COLS)
    since = (_date.today() - timedelta(days=int(days))).isoformat()
    n = p = q = 0
    signals = []
    for r in range(2, ws.max_row + 1):
        v = ws.cell(r, 1).value
        if v is None:
            continue
        d = str(v)[:10].replace("/", "-").replace(".", "-")
        if d < since:
            continue
        n += 1
        p += num(ws.cell(r, 2).value)
        q += num(ws.cell(r, 3).value)
        if ws.cell(r, 4).value:
            signals.append(f"{d} {ws.cell(r, 4).value}")
    print(json.dumps({"기간": f"최근 {days}일", "작업한 날": n, "프로필 열람": p,
                      "게시물 열람": q, "이상 신호": signals}, ensure_ascii=False))


def show(path, handles):
    wb = open_book(path)
    want = {norm_handle(h) for h in handles}
    for ws in wb:
        if want and ws.title.strip() != "인플루언서":
            continue
        print(f"## {ws.title}")
        hc = header(ws).get("핸들", 1) - 1
        for i, row in enumerate(ws.iter_rows(values_only=True)):
            if all(v is None for v in row):
                continue
            if want and i > 0 and norm_handle(row[hc] if hc < len(row) else None) not in want:
                continue
            print(" | ".join("" if v is None else str(v) for v in row))


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--force"]
    force = "--force" in sys.argv[1:]
    if len(args) < 2:
        sys.exit(__doc__)
    cmd, path, *rest = args
    need = {"upsert": 1, "log": 2, "today": 1}
    if len(rest) < need.get(cmd, 0):
        sys.exit(__doc__)
    if cmd == "init":
        init(path)
    elif cmd == "upsert":
        upsert(path, load_rows(rest[0]), force)
    elif cmd == "log":
        log(path, *rest[:4])
    elif cmd == "today":
        today(path, rest[0])
    elif cmd == "recent":
        recent(path, *(rest[:1]))
    elif cmd == "show":
        show(path, rest)
    else:
        sys.exit(__doc__)
