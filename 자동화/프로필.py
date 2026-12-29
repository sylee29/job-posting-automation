"""본인 전용 값을 지원준비/프로필.json 한 파일에서 읽는다. 채워 넣을 본보기는 프로필.예시.json이다."""

import json
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
PATH = ROOT / "자동화/지원준비/프로필.json"
EXAMPLE = PATH.with_name("프로필.예시.json")
ENV = "JOB_PROFILE"
PLATFORMS = ("원티드", "그룹바이", "잡코리아", "사람인")
STAGES = ("작성", "검토", "최종검수")
REVIEW_PATTERNS = ("분야", "기획", "구현", "제품", "항상")
# 링크 · 문서별에 쓸 수 있는 문서 이름. 이력서PDF.py가 이 이름으로 링크를 찾는다.
LINKED_DOCUMENTS = ("이력서", "자기소개서", "프로젝트소개", "지정문항")
RESERVED_REASONS = ("삭제 표시", "지원 완료 표시", "발송 확인", "본인 확인")
KEYS = {
    "이름", "기본 이력서", "서체 폴더", "윤문 규칙", "링크", "경험", "교육 및 기타 이력", "조건부 이력",
    "사람인 입력본", "금지어", "작성 지시", "제외 규칙", "검색어", "재검토 패턴", "플랫폼", "지역", "모델",
    "자기소개서 기본 분량", "지원이력 메모",
}


_name = PATH.name  # 지금 읽는 파일의 이름. JOB_PROFILE로 다른 파일을 주면 그 이름으로 알린다.


def fail(detail):
    raise ValueError(f"{_name}의 {detail}")


def particle(word, pair):
    """앞말의 받침에 따라 ‘은는’, ‘이가’ 가운데 맞는 조사를 고른다. 한글로 끝나지 않으면 앞의 것을 쓴다."""
    last = word[-1:]
    return pair[1] if "가" <= last <= "힣" and (ord(last) - 0xAC00) % 28 == 0 else pair[0]


def text(value, name):
    if not isinstance(value, str) or not value.strip():
        fail(f"‘{name}’에 내용을 적으세요.")
    return value.strip()


def texts(value, name):
    if not isinstance(value, list):
        fail(f"‘{name}’{particle(name, '은는')} 목록이어야 합니다.")
    return [text(item, name) for item in value]


def table(value, name, required, optional=()):
    if not isinstance(value, dict) or not set(required) <= set(value) <= {*required, *optional}:
        fail(f"‘{name}’ 항목을 확인하세요."
             + (f" 꼭 필요한 것은 {', '.join(required)}입니다." if required else "")
             + (f" 더 쓸 수 있는 것은 {', '.join(optional)}입니다." if optional else ""))
    return value


def pattern(value, name):
    try:
        return re.compile(text(value, name), re.I)
    except re.error as exc:
        fail(f"‘{name}’ 정규식을 확인하세요 — {exc}")


def location(value, name):
    path = Path(text(value, name)).expanduser()
    return path if path.is_absolute() else ROOT / path


def links(value, name):
    if not isinstance(value, dict):
        fail(f"‘{name}’은 표시 이름과 주소의 묶음이어야 합니다.")
    for label, url in value.items():
        if not re.fullmatch(r"https?://\S+", text(url, name + " · " + label)):
            fail(f"‘{name} · {label}’은 http 주소여야 합니다.")
    return dict(value)


def lines(value, name):
    return "\n".join(texts(value, name)) if isinstance(value, list) else text(value, name)


def experiences(value):
    if not isinstance(value, list) or not value:
        fail("‘경험’에 경험을 하나 이상 적으세요.")
    rows, codes, names = [], set(), set()
    for raw in value:
        entry = table(raw, "경험", ("코드", "이름"), ("별칭", "사용", "이력서"))
        code, name = text(entry["코드"], "경험 · 코드"), text(entry["이름"], "경험 · 이름")
        aliases = texts(entry.get("별칭", []), name + " · 별칭")
        used = entry.get("사용", True)
        if not re.fullmatch("[A-Z]", code) or code in codes:
            fail(f"경험 ‘{name}’의 코드는 서로 다른 영문 대문자 한 글자여야 합니다.")
        if type(used) is not bool:
            fail(f"경험 ‘{name}’의 사용은 true 또는 false입니다.")
        if names & {name, *aliases} or len({name, *aliases}) != 1 + len(aliases):
            fail(f"경험 이름과 별칭이 겹칩니다 — {name}")
        resume = None
        if "이력서" in entry:
            if not used:
                fail(f"지원서에 쓰지 않는 경험 ‘{name}’에는 이력서 항목을 둘 수 없습니다.")
            card = table(entry["이력서"], name + " · 이력서", ("설명", "기간"), ("표시", "사람인"))
            title = text(card.get("표시", name), name + " · 표시")
            about, period = text(card["설명"], name + " · 설명"), text(card["기간"], name + " · 기간")
            resume = {"표시": title, "설명": about, "기간": period,
                      "사람인": text(card.get("사람인", f"{title} | {about} | {period}"), name + " · 사람인")}
        codes.add(code)
        names.update((name, *aliases))
        rows.append({"코드": code, "이름": name, "별칭": aliases, "사용": used, "이력서": resume})
    if names & {"소개", "기술"}:
        fail("경험 이름으로 ‘소개’와 ‘기술’은 쓸 수 없습니다. 이력서의 고정 제목입니다.")
    if not any(row["사용"] for row in rows):
        fail("지원서에 쓰는 경험이 하나 이상 필요합니다.")
    return rows


def history(value, name, extra=()):
    rows = []
    for raw in value if isinstance(value, list) else fail(f"‘{name}’은 목록이어야 합니다."):
        entry = table(raw, name, (*extra, "구분", "내용", "기간"))
        row = tuple(text(entry[k], name + " · " + k) for k in ("구분", "내용", "기간"))
        rows.append((pattern(entry[extra[0]], name + " · " + extra[0]), row) if extra else row)
    return rows


def site_form(value):
    form = table(value, "사람인 입력본", (), ("이력 항목", "링크 항목"))
    result = {"이력 항목": [], "링크 항목": []}
    for group, optional in (("이력 항목", ()), ("링크 항목", ("제외 분류",))):
        rows = form.get(group, [])
        for raw in rows if isinstance(rows, list) else fail(f"‘사람인 입력본 · {group}’은 목록이어야 합니다."):
            entry = table(raw, "사람인 입력본 · " + group, ("제목", "내용"), optional)
            result[group].append((text(entry["제목"], group + " · 제목"), lines(entry["내용"], group + " · 내용"),
                                  frozenset(texts(entry.get("제외 분류", []), group + " · 제외 분류"))))
    return result


def role_rules(value):
    rules = []
    for raw in value if isinstance(value, list) else fail("‘제외 규칙’은 목록이어야 합니다."):
        entry = table(raw, "제외 규칙", ("사유", "패턴"), ("예외",))
        reason = text(entry["사유"], "제외 규칙 · 사유")
        if reason in RESERVED_REASONS or reason.startswith(("기지원", "예전에")) or reason in [r[0] for r in rules]:
            fail(f"제외 규칙의 사유 ‘{reason}’{particle(reason, '은는')} 다른 제외 사유와 겹칩니다.")
        rules.append((reason, pattern(entry["패턴"], reason + " · 패턴"),
                      pattern(entry["예외"], reason + " · 예외") if entry.get("예외") else None))
    return rules


def stages(value):
    settings = table(value, "모델", STAGES)
    result = {}
    for stage in STAGES:
        entry = table(settings[stage], "모델 · " + stage, ("모델", "effort"))
        result[stage] = (text(entry["모델"], stage + " · 모델"), text(entry["effort"], stage + " · effort"))
    return result


def cover_range(value):
    limits = table(value, "자기소개서 기본 분량", ("최소", "최대"))
    low, high = limits["최소"], limits["최대"]
    if type(low) is not int or type(high) is not int or not 1 <= low <= high:
        fail("‘자기소개서 기본 분량’의 최소와 최대는 양의 정수이고 최소가 최대보다 클 수 없습니다.")
    return low, high


def load(path=PATH):
    """형식이 다르면 어느 항목인지 알려 주고 멈춘다. 빈 선택 항목은 기본값으로 채운다."""
    global _name
    path = Path(path)
    _name = path.name
    if not path.is_file():
        raise ValueError(f"{path} 파일이 없습니다. 같은 폴더의 {EXAMPLE.name}을 {PATH.name}으로 복사해 본인 값으로 채우세요.")
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path.name} {exc.lineno}번째 줄의 JSON 형식을 확인하세요.") from None
    if not isinstance(raw, dict):
        fail("가장 바깥은 JSON 객체여야 합니다.")
    raw = {k: v for k, v in raw.items() if not k.startswith("_")}
    if unknown := sorted(set(raw) - KEYS):
        fail("알 수 없는 항목 — " + ", ".join(unknown))
    for required in ("이름", "기본 이력서", "경험", "모델"):
        if required not in raw:
            fail(f"필수 항목 ‘{required}’{particle(required, '이가')} 없습니다.")
    name = text(raw["이름"], "이름")
    if re.search(r"[/\\\x00-\x1f]", name):
        fail("‘이름’에는 경로 문자를 쓸 수 없습니다.")
    link = table(raw.get("링크", {}), "링크", (), ("기본", "문서별"))
    by_document = link.get("문서별", {})
    if not isinstance(by_document, dict):
        fail("‘링크 · 문서별’은 문서 이름별 묶음이어야 합니다.")
    if unknown := sorted(set(by_document) - set(LINKED_DOCUMENTS)):
        fail("‘링크 · 문서별’의 알 수 없는 문서 이름 — " + ", ".join(unknown)
             + ". 쓸 수 있는 이름은 " + ", ".join(LINKED_DOCUMENTS) + "입니다.")
    watch = raw.get("재검토 패턴", {})
    if not isinstance(watch, dict) or set(watch) - set(REVIEW_PATTERNS):
        fail("‘재검토 패턴’에는 " + ", ".join(REVIEW_PATTERNS) + "만 쓸 수 있습니다.")
    platforms = texts(raw.get("플랫폼", list(PLATFORMS)), "플랫폼")
    if not platforms or set(platforms) - set(PLATFORMS) or len(set(platforms)) != len(platforms):
        fail("‘플랫폼’에는 " + ", ".join(PLATFORMS) + " 가운데 쓸 곳을 한 번씩 적으세요.")
    blocked = texts(raw.get("금지어", []), "금지어")
    for word in blocked:
        pattern(word, "금지어")
    return {
        "이름": name,
        "기본 이력서": location(raw["기본 이력서"], "기본 이력서"),
        "서체 폴더": location(raw.get("서체 폴더", "자동화/결과/.서체"), "서체 폴더"),
        "윤문 규칙": location(raw.get("윤문 규칙", "자동화/지원준비/윤문규칙.md"), "윤문 규칙"),
        "링크": {"기본": links(link.get("기본", {}), "링크 · 기본"),
               "문서별": {text(k, "링크 · 문서별"): links(v, "링크 · 문서별 · " + k) for k, v in by_document.items()}},
        "경험": experiences(raw["경험"]),
        "교육 및 기타 이력": history(raw.get("교육 및 기타 이력", []), "교육 및 기타 이력"),
        "조건부 이력": history(raw.get("조건부 이력", []), "조건부 이력", ("직무 패턴",)),
        "사람인 입력본": site_form(raw.get("사람인 입력본", {})),
        "금지어": blocked,
        "작성 지시": texts(raw.get("작성 지시", []), "작성 지시"),
        "제외 규칙": role_rules(raw.get("제외 규칙", [])),
        "검색어": tuple(texts(raw.get("검색어", []), "검색어")),
        "재검토 패턴": {k: pattern(watch[k], "재검토 패턴 · " + k) if watch.get(k) else None
                    for k in REVIEW_PATTERNS},
        "플랫폼": tuple(platforms),
        "지역": tuple(texts(raw.get("지역", []), "지역")),
        "모델": stages(raw["모델"]),
        "자기소개서 기본 분량": cover_range(raw.get("자기소개서 기본 분량", {"최소": 1000, "최대": 1400})),
        "지원이력 메모": texts(raw.get("지원이력 메모", []), "지원이력 메모"),
    }


_current = None


def current():
    """각 모듈이 처음 불러올 때 한 번 읽는다. 다른 파일을 쓰려면 환경 변수 JOB_PROFILE에 경로를 준다."""
    global _current
    if _current is None:
        try:
            _current = load(os.environ.get(ENV) or PATH)
        except ValueError as exc:
            sys.exit(f"프로필 설정 필요 — {exc}")
    return _current
