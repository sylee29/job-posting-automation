"""이력서 작성과 검토표가 함께 쓰는 공고별 근거 대조 규칙."""

import hashlib
import json
from pathlib import Path
import re
import unicodedata

import 프로필

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / ".agents/skills/career-resume-ko"
CONTRIBUTIONS = SKILL / "references/기여기록.md"
EXPERIENCES = 프로필.current()["경험"]
# 경험문장.md의 문장 번호는 '코드 한 글자 + 두 자리 숫자'다. 지원서에 쓰지 않는 경험의 번호도 제출 문서에서는 막는다.
CODES = "".join(e["코드"] for e in EXPERIENCES)
USED = "".join(e["코드"] for e in EXPERIENCES if e["사용"])
SUBJECTS = {name: e["코드"] for e in EXPERIENCES for name in (e["이름"], *e["별칭"])}
CONTACT = re.compile(r"[\w.+-]+@[\w.-]+\.\w+|(?<!\d)01[016789][- .]?\d{3,4}[- .]?\d{4}(?!\d)")
BLOCK = re.compile("|".join([
    *(f"(?:{word})" for word in 프로필.current()["금지어"]),
    r"(?:TODO|FIXME|TBD)\b|\{\{|\[회사명\]|\[이름\]|\[확인 필요\]",
    rf"(?<![a-z0-9])[{CODES}]\d{{2}}(?![a-z0-9])",
]), re.I)


def rules(name):
    text = (SKILL / "references" / (name + ".md")).read_text(encoding="utf-8").strip()
    if not text:
        raise ValueError(f"이력서 스킬의 {name} 규칙이 비었습니다.")
    return text


def evidence(sections):
    # 설명용 주석과 제외한 프로젝트까지 번호로 다시 끌어오지 않는다.
    rows = re.findall(rf"^([{USED}]\d{{2}}) \[[^\]\n]+\] (.+)$", "\n".join(sections), re.M)
    if not rows or len(dict(rows)) != len(rows):
        raise ValueError("경험 번호가 없거나 중복됩니다.")
    return dict(rows)


def bank_gaps(sections):
    """프로필에서 쓰기로 한 경험마다 경험문장.md에 섹션과 번호 붙은 문장이 있는지 본다.

    제목에 코드가 없는 섹션과 꼬리표가 없는 줄은 오류 없이 빠지므로 여기서 짚는다. 문장 내용은 내보내지 않는다.
    """
    gaps = []
    for entry in EXPERIENCES:
        code, name = entry["코드"], entry["이름"]
        if not entry["사용"]:
            continue
        own = [s for s in sections if s.startswith(code + " ")]
        numbered = [line for s in own for line in s.splitlines() if re.match(rf"{code}\d{{2}}(?!\d)", line)]
        loose = [line for line in numbered if not re.fullmatch(rf"{code}\d{{2}} \[[^\]\n]+\] .+", line)]
        if not own:
            gaps.append(f"‘## {code} {name}’ 꼴로 시작하는 섹션이 없습니다")
        elif loose:
            gaps.append(f"{loose[0][:3]} 줄이 ‘{code}01 [꼬리표] 문장’ 꼴이 아니어서 읽히지 않습니다")
        elif not numbered:
            gaps.append(f"‘## {code} {name}’ 섹션에 ‘{code}01 [꼬리표] 문장’ 꼴의 줄이 없습니다")
    return gaps


def additions():
    if not CONTRIBUTIONS.is_file():
        raise ValueError(f"{CONTRIBUTIONS.name} 파일이 없습니다. 같은 폴더의 기여기록.예시.md를 복사해 채우세요.")
    text = CONTRIBUTIONS.read_text(encoding="utf-8")
    entries = [s for s in text.splitlines() if re.match(rf"^[{USED}]\d{{2}} \[", s)]
    if not entries:
        raise ValueError("개인 기여 기록이 비어 있습니다.")
    return "\n".join(entries)


def compact(value):
    return re.sub(r"\s+", "", unicodedata.normalize("NFC", value).replace("**", ""))


def posting_text(post):
    if isinstance(post, str):
        return post
    fields = ("원문 요건", "공고 원문", "원문요약", "요건", "주요 업무", "자격요건", "우대사항",
              "본문", "JD", "jd", "description", "requirements", "main_tasks", "preferred_points", "공고", "원문")
    def flatten(item):
        if isinstance(item, dict):
            return "\n".join(flatten(value) for value in item.values())
        if isinstance(item, list):
            return "\n".join(map(flatten, item))
        return str(item)
    return "\n".join(flatten(post[key]) for key in fields if post.get(key))


def validate_draft(docs, reports, limit=400):
    for name, text in docs.items():
        if name in reports:
            continue
        if BLOCK.search(text) or CONTACT.search(text):
            raise ValueError(f"{name}에 제외 사례·연락처·내부 표식 또는 미완성 문구가 있습니다.")
        if name.replace(" ", "") in ("합류이유", "합류하고싶은이유") and len(text.strip()) > limit:
            raise ValueError(f"합류 이유가 {limit}자를 넘습니다.")


def fingerprint(docs):
    data = json.dumps(docs, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def validate_review(review, post, resume, bank, *, brief=False):
    """공고 → 제출 문구 → 경험 번호를 문자열로 재확인한다. 의미와 역할은 독립 검토와 사람이 확인한다."""
    def fields(record, keys):
        if not isinstance(record, dict) or set(record) != set(keys):
            raise ValueError("맞춤검토 형식 오류 — " + ", ".join(keys))
        for key in keys:
            if not isinstance(record[key], str) or not record[key].strip():
                raise ValueError(f"맞춤검토 {key} 내용이 비었습니다.")

    required = {"강조", "공백"} if brief else {"강조", "축소", "공백", "대조", "면접"}
    if not isinstance(review, dict) or set(review) != required:
        raise ValueError("맞춤검토 항목을 확인하세요.")
    if CONTACT.search(json.dumps(review, ensure_ascii=False)):
        raise ValueError("검토 자료에 연락처가 있습니다.")
    if not isinstance(review["공백"], str) or not review["공백"].strip():
        raise ValueError("미검증 조건을 명시하세요.")
    focus = review["강조"]
    if not isinstance(focus, list) or not 1 <= len(focus) <= 3:
        raise ValueError("공고와 연결한 경험을 1~3개 확인하세요.")
    jd, body = compact(posting_text(post)), compact(resume)
    units = re.split(r"(?m)^#{1,4}\s+([^\n]+)\n", resume)
    for entry in focus:
        fields(entry, ["구분", "요건", "근거", "인용", "이유"])
        if entry["구분"] not in {"업무", "필수", "우대"} or compact(entry["요건"]) not in jd:
            raise ValueError("구분 또는 원문 대조 실패 — " + entry["요건"][:60])
        if len(entry["인용"].strip()) < 12 or compact(entry["인용"]) not in body:
            raise ValueError("이력서 인용 대조 실패 — " + entry["인용"][:60])
        owners = {SUBJECTS.get(name.strip()) for name, text in zip(units[1::2], units[2::2])
                  if compact(entry["인용"]) in compact(text)}
        if owners and None not in owners and entry["근거"][0] not in owners:
            raise ValueError("이력서 경험과 근거 번호의 프로젝트가 다릅니다.")
    for key in ("요건", "인용"):
        if len({compact(t[key]) for t in focus}) != len(focus):
            raise ValueError(f"맞춤검토의 {key} 중복")
    entries = list(focus)
    if not brief:
        fields(review["대조"], ["회사", "지원자", "문서"])
        fields(review["축소"], ["근거", "이유"])
        if review["축소"]["근거"] in {t["근거"] for t in focus}:
            raise ValueError("강조와 축소 근거가 같습니다.")
        questions = review["면접"]
        if not isinstance(questions, list) or len(questions) != 5:
            raise ValueError("면접 질문은 다섯 개가 필요합니다.")
        for question in questions:
            fields(question, ["질문", "근거"])
        if len({compact(q["질문"]).rstrip("?.") for q in questions}) != 5:
            raise ValueError("면접 질문이 중복됩니다.")
        entries.extend([review["축소"], *questions])
    ids = dict.fromkeys(x["근거"] for x in entries)
    if not all(code in bank for code in ids):
        raise ValueError("등록되지 않은 경험 번호 — " + ", ".join(code for code in ids if code not in bank))
    return {**review, "경험": {code: bank[code] for code in ids}}
