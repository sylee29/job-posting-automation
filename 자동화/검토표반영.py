"""검토표의 기존 공고에 동일 버전의 맞춤 근거와 PDF 검사 결과만 연결한다."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from urllib.parse import unquote

from 공고필터 import load_exclusions
from 이력서검토 import EXPERIENCES, compact, fingerprint

TEMPLATE = Path(__file__).with_name("검토표.html.in")


# 처음 만들 때 공고 한 건(items의 원소)에 꼭 있어야 하는 항목. 화면과 공고검토.py가 바로 읽는다.
ITEM_TEXTS = ("id", "platform", "company", "role", "area", "url", "kind", "day", "deadline")
ITEM_LISTS = ("alt", "other", "docs")


def existing(run):
    """날짜 폴더의 검토표 경로. 없으면 무엇을 주어야 하는지 알린다."""
    page = Path(run) / "검토표.html"
    if not page.is_file():
        raise ValueError(f"{page} 파일이 없습니다. 날짜만 적지 말고 날짜 폴더 경로(예: 자동화/결과/2027-01-05)를 주세요. "
                         "그날의 검토표를 아직 만들지 않았으면 먼저 "
                         "python3 -B 자동화/검토표반영.py <날짜 폴더>/검토표.html --data <자료.json> 으로 만듭니다.")
    return page


def layout(data):
    """새 검토표에 넣을 자료에서 빠지거나 형식이 다른 항목을 이름으로 알린다."""
    def fail(detail):
        raise ValueError("검토표 자료 확인 — " + detail + " 형식은 docs/예시/검토표_자료.json을 보세요.")
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        fail("가장 바깥은 객체이고 items(검토할 공고 목록)가 배열이어야 합니다.")
    if not isinstance(data.get("rows"), list) or not all(isinstance(r, list) and len(r) == 7 for r in data["rows"]):
        fail("rows는 [플랫폼, 회사, 공고 제목, 게시일, 지역, 판단, 원문 주소] 일곱 칸짜리 배열의 목록이어야 합니다.")
    if not isinstance(data.get("notes"), list) or not all(isinstance(n, list) and len(n) == 2 for n in data["notes"]):
        fail("notes는 [제목, 내용] 두 칸짜리 배열의 목록이어야 합니다. 없으면 []로 둡니다.")
    stats = data.get("stats")
    if (not isinstance(data.get("plat"), dict) or not isinstance(stats, dict)
            or not isinstance(stats.get("platform"), dict) or set(stats["platform"]) != set(data["plat"])):
        fail("plat은 {\"w\": \"원티드\"}처럼 플랫폼 글자와 이름의 묶음이고, stats.platform에는 같은 글자마다 "
             "그날 본 공고 수를 적습니다.")
    for number, row in enumerate(data["items"], 1):
        name = f"items {number}번째({row.get('id', '') if isinstance(row, dict) else ''})"
        if not isinstance(row, dict):
            fail(f"{name}는 객체여야 합니다.")
        lacking = [k for k in (*ITEM_TEXTS, *ITEM_LISTS, "ready") if k not in row]
        if lacking:
            fail(f"{name}에 필수 항목이 없습니다 — " + ", ".join(lacking) + ".")
        if wrong := [k for k in ITEM_TEXTS if not isinstance(row[k], str)]:
            fail(f"{name}의 " + ", ".join(wrong) + " 항목은 문자열이어야 합니다. 모르는 값은 \"\"로 둡니다.")
        if wrong := [k for k in ITEM_LISTS if not isinstance(row[k], list)]:
            fail(f"{name}의 " + ", ".join(wrong) + " 항목은 배열이어야 합니다. 없으면 []로 둡니다.")
        if not re.fullmatch(r"[wgsj]\d+", row["id"]) or not row["company"] or not row["role"] or not row["url"]:
            fail(f"{name}의 id는 w, g, j, s 뒤에 공고 번호를 붙인 값이고 company, role, url은 비울 수 없습니다.")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}|상시", row["deadline"]) or not re.fullmatch(r"(\d{4}-\d{2}-\d{2})?", row["day"]):
            fail(f"{name}의 deadline은 YYYY-MM-DD나 \"상시\", day(게시일)는 YYYY-MM-DD나 \"\"로 적습니다.")
        if not all(isinstance(z, list) and len(z) == 2 for z in row["other"]):
            fail(f"{name}의 other는 [표시 이름, 주소] 두 칸짜리 배열의 목록이어야 합니다.")
        if row["ready"] is not False:
            fail(f"{name}의 ready는 처음에는 false여야 합니다. 원고 검토가 끝나면 공고검토.py가 true로 바꿉니다.")


def read_board(html):
    prefix = "const data="
    if prefix not in html:
        raise ValueError("검토표.html에서 공고 자료를 찾지 못했습니다. 검토표반영.py --data로 만든 파일인지 확인하세요.")
    start = html.index(prefix) + len(prefix)
    data, end = json.JSONDecoder().raw_decode(html, start)
    if not html.startswith(",all=data.items", end):
        raise ValueError("검토표의 데이터 경계가 다릅니다.")
    return data


def render(data, previous=""):
    template = TEMPLATE.read_text(encoding="utf-8")
    if previous:
        for pattern in [r"<title>[^<]*</title>", r"<div class=mark id=reviewDate>[^<]*</div>"]:
            original = re.search(pattern, previous)
            if original:
                template = re.sub(pattern, lambda _: original[0], template, count=1)
    raw = json.dumps(data, ensure_ascii=False, allow_nan=False).replace("<", r"\u003c")
    if template.count("__DATA__") != 1 or template.count("__EXPERIENCES__") != 1:
        raise ValueError("검토표 데이터 위치가 다릅니다.")
    # 경험 번호의 첫 글자를 프로필의 경험 이름으로 보여 준다.
    names = json.dumps({e["코드"]: e["이름"] for e in EXPERIENCES}, ensure_ascii=False).replace("<", r"\u003c")
    html = template.replace("__EXPERIENCES__", names).replace("__DATA__", raw)
    if read_board(html) != data:
        raise ValueError("검토표 재구성 결과가 원자료와 다릅니다.")
    return html


def attach(row, result, *, checks=None, board_dir=None, source=None, notes=None):
    """자료를 선택한 공고와 대조한다. 기존 지원 상태·서류·경로는 건드리지 않는다."""
    key = row["id"]
    if row.get("sentAt") or not row.get("ready") or key not in result["공고키"]:
        raise ValueError(f"{key} 공고 또는 작업 상태 불일치")
    if (compact(row["company"]) != compact(result["회사"]) or
            compact(row["role"]) != compact(result["직무"])):
        raise ValueError(f"{key} 회사명 또는 직무명 불일치")
    if "이력서" not in result["원고"]:
        from 최종검수 import verify_stamp
        verify_stamp(result)
    elif result["상태"] != "Codex 최종 확인 대기" or result["원고버전"] != fingerprint(result["원고"]):
        raise ValueError(f"{key} 수정 또는 재검토가 필요합니다.")
    for label, text in result["원고"].items():
        if row["body"].get(label, "").strip() != text.strip():
            raise ValueError(f"{key} {label} 버전 불일치")
    if not result["원고"]:
        raise ValueError("지원 문안이 없습니다.")
    if checks is not None:
        if checks["원고버전"] != result["원고버전"]:
            raise ValueError(f"{key} PDF 원고 버전이 다릅니다.")
        labels = set(result["원고"]) & {"이력서", "자기소개서", "프로젝트소개", "지정문항"}
        if {p["문서"] for p in checks["검사"]} != labels:
            raise ValueError(f"{key} 검사한 서류가 다릅니다.")
        for check in checks["검사"]:
            path = board_dir / unquote(row["files"][check["문서"]])
            if hashlib.sha256(path.read_bytes()).hexdigest() != check["sha256"]:
                raise ValueError(f"{key} 검토표의 PDF가 검사한 파일과 다릅니다.")
        row["pdfChecks"] = checks["검사"]
    else:
        row.pop("pdfChecks", None)
    row["tailoring"] = result["맞춤검토"]
    row["proofSource"] = source or "공고와 이력서 대조"
    if notes:
        row["proofNotes"] = notes
    else:
        row.pop("proofNotes", None)


def publish(path, data, previous):
    html = render(data, previous)
    with NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        f.write(html)
    try:
        if (path.read_text(encoding="utf-8") if path.exists() else "") != previous:
            raise ValueError("작업 중 검토표가 바뀌었습니다. 최신 검토표를 다시 읽으세요.")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("board", type=Path, help="날짜별 검토표.html")
    parser.add_argument("--data", type=Path, help="처음 만들 때 사용할 템플릿용 JSON")
    parser.add_argument("--add", nargs=3, action="append", default=[],
                        metavar=("공고ID", "검토결과.json", "검사.json"), help="PDF가 없으면 마지막에 - 사용")
    args = parser.parse_args()
    previous = args.board.read_text(encoding="utf-8") if args.board.exists() else ""
    if args.data and not previous:
        if not args.data.is_file():
            raise ValueError(f"{args.data} 파일이 없습니다. 검토표에 넣을 자료 JSON의 경로를 주세요.")
        args.board.parent.mkdir(parents=True, exist_ok=True)
        try:
            data = json.loads(args.data.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"{args.data.name} {exc.lineno}번째 줄의 JSON 형식을 확인하세요.") from None
        layout(data)
    elif previous and not args.data and args.add:
        data = read_board(previous)
    elif previous and args.data:
        parser.error("이미 있는 검토표에는 --data를 쓸 수 없습니다. 공고를 더하거나 빼려면 기존 검토표.html을 다른 이름으로 "
                     "옮긴 뒤 고친 자료로 다시 만들고 공고검토.py를 실행하세요. 맞춤 근거만 붙일 때는 --add를 씁니다.")
    else:
        parser.error("새 검토표에는 --data, 기존 검토표에는 --add가 필요합니다.")
    rows = {row["id"]: row for row in data["items"]}
    if len(rows) != len(data["items"]):
        raise ValueError("검토표에 중복 공고 ID가 있습니다.")
    excluded = load_exclusions()
    for key, result, report in args.add:
        if excluded.match(rows[key]):
            raise ValueError(f"{key}는 지원 완료 또는 삭제된 공고입니다.")
        doc = json.loads(Path(result).read_text(encoding="utf-8"))
        checks = json.loads(Path(report).read_text(encoding="utf-8")) if report != "-" else None
        attach(rows[key], doc, checks=checks, board_dir=args.board.parent)
    publish(args.board, data, previous)
    print(f"검토표 {len(rows)}건 중 {len(args.add)}건의 맞춤 근거 반영")


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise SystemExit(f"검토표 반영 보류 — {exc}")
