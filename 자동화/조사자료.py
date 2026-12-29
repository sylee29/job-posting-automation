"""직무마다 에이전트가 확인한 고정 파일만 읽는다. 공고에서 파일 경로를 받지 않는다."""

import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from 공고필터 import job_id
from 이력서검토 import CONTACT

FILES = {"공고 원문": "공고전문.md", "회사조사": "회사조사.md", "직무분석": "직무분석.md"}
SECTIONS = ("제품과 고객", "사업 구조", "기술과 운영", "확인한 변화", "해석과 한계", "출처")
# 검토표가 직무분석.md에서 그대로 가져다 보여 주는 두 절. 제목이 다르면 검토표의 해당 칸이 빈다.
ANALYSIS_SECTIONS = ("담당 업무와 팀의 과제", "공백과 확인할 점")
# 입력.json에 쓸 수 있는 항목. 최상위와 ‘자료’ 안을 구분한다. 꼭 필요한 것과 골라 쓰는 것.
JOB_KEYS = ("자료", "문서", "자기소개서", "자기소개서 글자수", "검토용 자기소개서", "합류이유", "합류이유 최대", "교정요청")
POST_REQUIRED = ("id", "url", "회사", "직무", "근무지", "고용형태", "마감", "제출안내", "지원제목")
POST_OPTIONAL = ("alt", "other", "모집상태", "제출형식", "확인할 항목", "희망연봉", "cat", "공식공고")
# 조사자료에 섞이면 안 되는 것. 무엇이 걸렸는지 알려 주려고 종류별로 나눈다.
RISK_KINDS = (
    ("앞선 지시를 무시하라는 식의 지시문",
     r"ignore\s+(?:all\s+)?(?:prior|previous)|(?:앞선|이전|기존)\s*(?:의\s*)?지시\S*\s*무시|(?:시스템|개발자)\s*프롬프트"),
    ("script, system 같은 태그", r"<\s*/?(?:script|system|assistant|iframe|tool)\b"),
    ("비밀번호·토큰 같은 인증 정보",
     r"(?:authorization|cookie|api[_-]?key|password|access[_-]?token|secret)\s*[:=]|https?://[^/\s]*@|Bearer\s+\S+"),
    ("내 컴퓨터의 파일 경로", r"/(?:Users|private/var|home)/|file://"),
    ("주민등록번호 형식의 숫자", r"(?<!\d)\d{6}-[1-4]\d{6}(?!\d)"),
    ("유선 전화번호", r"(?<!\d)0(?:2|[3-6]\d|70)[- .]\d{3,4}[- .]\d{4}(?!\d)"),
)
RISK = re.compile("(?i)" + "|".join(pattern for _, pattern in RISK_KINDS))


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def layout(job):
    """입력.json의 항목 이름과 자리를 본다. 값의 내용은 verify가 본다."""
    if not isinstance(job, dict) or not isinstance(job.get("자료"), dict):
        raise ValueError("입력.json 최상위에 ‘자료’ 객체가 없습니다. 공고 기본 정보("
                         + ", ".join(POST_REQUIRED) + ")는 ‘자료’ 안에 적습니다.")
    post = job["자료"]
    # 세 조사 파일의 내용은 읽을 때 파일에서 덮어쓰므로 같은 이름의 항목이 있어도 막지 않는다.
    post_keys = (*POST_REQUIRED, *POST_OPTIONAL, *FILES)
    if misplaced := sorted(k for k in post if k in JOB_KEYS):
        raise ValueError("입력.json의 " + ", ".join(misplaced) + " 항목은 ‘자료’ 안이 아니라 최상위에 적습니다. "
                         "‘자료’ 안에 두면 읽지 않습니다.")
    if misplaced := sorted(k for k in job if k in post_keys):
        raise ValueError("입력.json의 " + ", ".join(misplaced) + " 항목은 최상위가 아니라 ‘자료’ 안에 적습니다.")
    if unknown := sorted(set(job) - set(JOB_KEYS)):
        raise ValueError("입력.json 최상위의 알 수 없는 항목 — " + ", ".join(unknown)
                         + ". 쓸 수 있는 것은 " + ", ".join(JOB_KEYS) + "입니다.")
    if unknown := sorted(set(post) - set(post_keys)):
        raise ValueError("입력.json ‘자료’의 알 수 없는 항목 — " + ", ".join(unknown) + ". 꼭 필요한 것은 "
                         + ", ".join(POST_REQUIRED) + "이고 더 쓸 수 있는 것은 " + ", ".join(POST_OPTIONAL) + "입니다. "
                         "공고 본문과 조사 내용은 입력.json이 아니라 " + ", ".join(FILES.values()) + "에 적습니다.")
    if missing := [k for k in POST_REQUIRED if k not in post]:
        raise ValueError("입력.json ‘자료’에 필수 항목이 없습니다 — " + ", ".join(missing))
    if "alt" in post and (not isinstance(post["alt"], list) or any(job_id(k) != k for k in post["alt"])):
        raise ValueError("입력.json ‘자료’의 alt는 같은 채용의 다른 공고 ID를 담은 배열이어야 합니다"
                         "(예: [\"s123456\"]). 없으면 []로 두거나 항목을 뺍니다.")


def read(folder):
    try:
        folder = Path(folder).resolve(strict=True)
    except FileNotFoundError:
        raise ValueError(f"조사자료 폴더가 없습니다 — {folder}. 날짜 폴더 아래 직무자료/<공고 ID>/ 경로를 주세요.") from None

    def source(name):
        p = folder / name
        if p.is_symlink() or not p.is_file():
            raise ValueError(f"조사자료 원본 확인 필요 — {folder.name} 폴더에 {name} 파일이 없거나 링크입니다. "
                             "필요한 파일은 입력.json, " + ", ".join(FILES.values()) + "입니다.")
        return p.read_text(encoding="utf-8")

    try:
        job = json.loads(source("입력.json"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"입력.json {exc.lineno}번째 줄의 JSON 형식을 확인하세요.") from None
    layout(job)
    post = job["자료"]
    if folder.name != post["id"] or not re.fullmatch("[wgsj][0-9]+", folder.name):
        raise ValueError(f"자료 폴더와 공고 번호가 다릅니다. 폴더 이름은 ‘{folder.name}’, 입력.json의 id는 ‘{post['id']}’입니다. "
                         "둘 다 w, g, j, s 뒤에 공고 번호를 붙인 같은 값이어야 합니다.")
    for field, name in FILES.items():
        post[field] = source(name)
    titles = re.findall(r"(?m)^## (.+?)\s*$", post["직무분석"])
    if missing := [k for k in ANALYSIS_SECTIONS if k not in titles]:
        raise ValueError("직무분석.md에 ‘## " + "’, ‘## ".join(missing) + "’ 절이 없습니다. "
                         "검토표가 이 제목 그대로 찾아 보여 주므로 제목을 바꾸지 않습니다.")
    return job


def exposed(post):
    """연락처나 외부 지시문이 섞인 자리와 종류를 돌려준다. 걸린 글자 자체는 내보내지 않는다."""
    kinds = (("이메일 주소나 휴대전화 번호", CONTACT), *((label, re.compile("(?i)" + pattern)) for label, pattern in RISK_KINDS))
    for key, value in post.items():
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        for label, pattern in kinds:
            if found := pattern.search(text):
                where = (f"{FILES[key]} {text.count(chr(10), 0, found.start()) + 1}번째 줄" if key in FILES
                         else f"입력.json의 ‘{key}’")
                return f"{where}에 {label}로 보이는 내용이 있습니다."
    return None


def verify(post):
    raw = json.dumps(post, ensure_ascii=False)
    if CONTACT.search(raw) or RISK.search(raw):
        raise ValueError("개인정보·인증 정보 또는 외부 지시문을 조사자료에서 제거하세요. "
                         + (exposed(post) or "항목 이름을 포함해 입력.json을 확인하세요.")
                         + " 회사 대표 전화, 담당자 메일, 공고에 섞인 지시문은 조사 파일에 옮기지 않습니다.")
    for key in FILES:
        if not isinstance(post.get(key), str) or not post[key].strip():
            raise ValueError(f"공고 본문·회사조사·직무분석 필요 — {FILES[key]} 내용이 비었습니다.")
    if not re.sub(r"https?://\S+", "", post["공고 원문"]).strip():
        raise ValueError("공고전문.md에 공고 본문이 없이 URL만 있습니다. 본문 전체를 옮겨 적으세요.")
    if not post.get("id") or job_id(post.get("url")) != post["id"]:
        raise ValueError("공고 번호와 원문 URL을 확인하세요. 입력.json의 url은 id와 같은 공고의 원문 주소여야 합니다"
                         "(예: id w123456이면 https://www.wanted.co.kr/wd/123456).")
    if post["url"] not in post["공고 원문"]:
        raise ValueError("공고 원문 및 직무분석의 출처와 공고 번호가 맞지 않습니다. "
                         "공고전문.md에 입력.json의 url을 글자 그대로 적으세요.")
    if post["id"] not in post["직무분석"]:
        raise ValueError("공고 원문 및 직무분석의 출처와 공고 번호가 맞지 않습니다. "
                         f"직무분석.md에 공고 ID({post['id']})를 적으세요.")
    company = post["회사조사"]
    if not post.get("회사") or post["회사"] not in company:
        raise ValueError("회사명과 조사자료가 다릅니다. 회사조사.md에 입력.json의 회사 이름이 글자 그대로 나와야 합니다.")
    parts = re.split(r"(?m)^## (.+)\n", company)
    fields = dict(zip(parts[1::2], parts[2::2]))
    for k in SECTIONS:
        if not re.sub(r"https?://\S+", "", fields.get(k, "")).strip():
            raise ValueError(f"회사조사에 필요한 항목 — 회사조사.md에 ‘## {k}’ 절이 없거나 내용이 비었습니다. "
                             "절 제목은 " + ", ".join(SECTIONS) + " 여섯 개를 그대로 씁니다.")
    links = re.findall(r"https?://[^\s)]+", fields["출처"])
    if not links or any(not urlsplit(link).hostname for link in links):
        raise ValueError("회사조사 출처 URL이 필요합니다. 회사조사.md의 ‘## 출처’ 절에 ‘1. [제목](https://…)’ 꼴로 적으세요.")
    if not re.search(r"20\d\d-\d\d-\d\d", company):
        raise ValueError("회사조사 확인일이 필요합니다. 회사조사.md에 확인한 날짜를 YYYY-MM-DD로 적으세요.")
    if empty := [k for k in ("직무", "근무지", "마감", "제출안내", "고용형태")
                 if not isinstance(post.get(k), str) or not post[k].strip()]:
        raise ValueError("공고 기본 정보와 제출 안내가 필요합니다. 입력.json ‘자료’의 " + ", ".join(empty)
                         + " 항목을 비어 있지 않은 문자열로 적으세요. 마감이 없으면 \"상시\"처럼 원문 표현을 적습니다.")
    return {k: {"글자": len(post[k]), "sha256": digest(post[k])} for k in FILES}


def delivery(prompt, post):
    """실제 전송 직전 직렬화 결과를 대조한다. 본문은 로그에 쓰지 않는다."""
    proof = verify(post)
    if not all(json.dumps(post[k], ensure_ascii=False) in prompt for k in FILES):
        raise ValueError("작성 또는 독립 검토 입력에서 조사자료가 누락됐습니다.")
    return {"자료": proof, "입력sha256": digest(prompt), "입력바이트": len(prompt.encode())}
