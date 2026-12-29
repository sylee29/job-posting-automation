"""테스트가 쓰는 가상의 프로필과 지원준비 자료. 인물, 회사, 주소는 모두 지어낸 것이다.

실제 프로필.json, 경험 문장, 접수 기록이 없어도 테스트가 같은 값으로 돌고, 있어도 읽지 않게 한다.
코드 모듈이 처음 불릴 때 프로필을 읽으므로 각 test_*.py는 이 모듈을 가장 먼저 import한다.
"""

import atexit
import json
import os
from pathlib import Path
import tempfile

_temp = tempfile.TemporaryDirectory(prefix="job-automation-test-")
atexit.register(_temp.cleanup)
HOME = Path(_temp.name)
BASE = HOME / "자동화" / "지원준비"
RESULTS = HOME / "자동화" / "결과"
RECEIPTS = HOME / "지원" / "접수기록.csv"
RECEIPT_HEADER = "지원일,경로,공고ID,회사,직무,상태,확인일,동일공고ID,공식공고\n"

PROFILE = {
    "이름": "홍길동",
    "기본 이력서": "output/pdf/홍길동_기본이력서.pdf",
    "윤문 규칙": str(BASE / "윤문규칙.md"),
    "링크": {"기본": {"포트폴리오": "https://portfolio.example.com/"},
           "문서별": {"프로젝트소개": {"산책로 시연": "https://portfolio.example.com/walk"}}},
    "지역": ["서울"],
    "플랫폼": ["원티드", "그룹바이", "잡코리아", "사람인"],
    "검색어": ["AI Product Engineer", "Product Engineer", "AI Builder", "AI 개발자", "AI Agent", "FDE",
            "서비스 기획·개발", "업무 자동화", "AI 서비스 기획", "AI PM", "SaaS 기획", "플랫폼 기획", "바이브코딩"],
    "재검토 패턴": {
        "분야": r"(?<![a-z])(?:ai|ax|llm|saas|b2b|it|클라우드|cloud|security|technical)(?![a-z])"
              r"|인공지능|소프트웨어|솔루션|플랫폼|보안|에이전트|자동화|바이브\s*코딩",
        "기획": r"기획|프로덕트\s*(?:매니저|오너)|product\s*(?:manager|owner|planner)|\b(?:pm|po)\b",
        "구현": r"개발자?|엔지니어|빌더|구현|자동화|코딩|engineer|developer|builder|\bfde\b",
        "제품": r"제품|서비스|프로덕트|product|기획|도구|풀스택|full.?stack",
        "항상": r"AI\s*(?:Agent|에이전트)|업무\s*자동화|\bFDE\b|forward deployed|바이브\s*코딩",
    },
    "제외 규칙": [{
        "사유": "MD 직무 제외",
        "패턴": r"(?<![a-z0-9.])(?:a?md|merchandisers?)(?![a-z0-9])|머천다이저|엠디",
        "예외": r"엔지니어|개발자|프론트엔드|백엔드|풀스택|데이터\s*분석|engineer|developer|\bFDE\b"
              r"|AI\s*(?:빌더|builder)|(?:툴|도구|서비스|플랫폼|시스템|솔루션|자동화)\s*개발",
    }],
    "경험": [
        {"코드": "P", "이름": "산책로",
         "이력서": {"설명": "산책 기록 앱   /   개인 개발", "기간": "2025.03 – 현재"}},
        {"코드": "T", "이름": "모임장부",
         "이력서": {"설명": "회비 정산 웹 서비스   /   2인 팀", "기간": "2025.09 – 현재"}},
        {"코드": "K", "이름": "가나상사", "별칭": ["가나상사 영업관리"],
         "이력서": {"표시": "GANA", "설명": "영업관리   /   정규직", "기간": "2023.01 – 2024.06",
                 "사람인": "가나상사 | 영업관리, 정규직 | 2023.01~2024.06"}},
        {"코드": "E", "이름": "새싹과정"},
        {"코드": "X", "이름": "실험노트", "사용": False},
    ],
    "교육 및 기타 이력": [
        {"구분": "교육", "내용": "새싹 데이터 과정 수료", "기간": "2024.07 – 2024.12"},
        {"구분": "학력", "내용": "가나다대학교 경영학과 졸업", "기간": "2022.02"},
    ],
    "조건부 이력": [{"직무 패턴": "데이터|분석", "구분": "수상", "내용": "교내 데이터 분석 대회 장려상", "기간": "2021.11"}],
    "사람인 입력본": {
        "이력 항목": [{"제목": "학력", "내용": ["가나다대학교 경영학과 · 2022.02 졸업"]}],
        "링크 항목": [{"제목": "포트폴리오", "내용": "https://portfolio.example.com/"},
                  {"제목": "공개 코드", "내용": ["https://code.example.com/hong"], "제외 분류": ["이커머스"]}],
    },
    "금지어": [r"실험[\s_-]*노트", r"lab[\s_-]*note", r"code\.example\.com/private", r"(?:모의\s*)?투자\s*프로젝트"],
    "작성 지시": ["가나상사 경험을 억지로 연결하지 않는다.", "새싹과정은 교육만 쓴다."],
    "자기소개서 기본 분량": {"최소": 1000, "최대": 1400},
    "모델": {"작성": {"모델": "claude-opus-5-6", "effort": "max"},
           "검토": {"모델": "claude-sonnet-5-6", "effort": "high"},
           "최종검수": {"모델": "claude-fable-5-2", "effort": "medium"}},
    "지원이력 메모": ["2026년 1월 5일 네 플랫폼의 지원 내역 화면을 확인했습니다."],
}

BANK = """# 홍길동 | 경험 문장

번호는 내부 검토용이다. 메모 #12는 문장이 아니다.

## P 산책로 | 개인 개발 · 2025.03–현재

P01 [기록] 통신이 끊겨도 산책 기록이 남도록 기기에 먼저 저장했습니다.
P02 [화면] 산책을 끝내면 지나온 길과 걸린 시간을 한 화면에 보여 주도록 바꿨습니다.
P03 [로그인] 이메일 인증을 마치면 앱으로 바로 돌아오도록 연결을 고쳤습니다.

## T 모임장부 | 2인 팀 · 2025.09–현재

T01 [정산] 회비 입금 내역을 모임별로 나눠 보여 주는 화면을 맡았습니다.

## K 가나상사 | 영업관리 정규직 · 2023.01–2024.06

K01 [거래처] 거래처 세 곳의 납기 일정을 표로 정리해 주간 회의에서 공유했습니다.

## X 실험노트 | 지원서에 쓰지 않는 개인 실험

X01 [실험] 실험노트의 자동화 스크립트를 정리했습니다.

## E 새싹과정 | 교육 · 2024.07–2024.12

E01 [교육] 새싹 데이터 과정에서 SQL과 통계 기초를 배웠습니다.

## 기타 이력

- 가나다대학교 경영학과 2022.02 졸업.
"""

CONTRIBUTIONS = """# 개인 기여 기록

출처 메모 #108은 문장으로 옮기지 않는다.

P21 [검증] 산책로의 저장 실패는 본인이 직접 재현하고 고쳤다.
T21 [역할] 모임장부의 정산 화면은 본인이 맡고 서버는 팀원이 맡았다.
"""

MASTER = """# 마스터 자기소개서

산책로를 만들며 기록이 사라지는 불편부터 고쳤습니다. 모임장부에서는 정산 화면을 맡았습니다.

---
편집 메모: 여기부터는 제출하지 않는다.
"""

STYLE = """# 지원자가 정한 글 기준

직접 느낀 불편에서 글을 시작한다. 숫자는 확인한 것만 쓴다.
"""

PREFERENCES = """# 홍길동의 지원 기준

## 인터뷰에서 확인한 맥락

- 가나상사 퇴사 이유는 지원서에 쓰지 않는다.

## 모델과 승인

- 제출은 건마다 승인한다.
"""

# 검토표가 직무분석.md에서 찾는 두 절. 조사자료를 파일로 만드는 테스트가 붙여 쓴다.
ANALYSIS = "\n\n## 담당 업무와 팀의 과제\n\n기록 화면 개선.\n\n## 공백과 확인할 점\n\n없음.\n"

POLISH = """# 한국어 윤문 규칙

번역투를 줄인다. 서법 보존: 평서문을 명령문으로 바꾸지 않는다.
"""

BASE.mkdir(parents=True)
RESULTS.mkdir()
RECEIPTS.parent.mkdir()
RECEIPTS.write_text(RECEIPT_HEADER, encoding="utf-8")
for name, text in (("경험문장.md", BANK), ("기여기록.md", CONTRIBUTIONS), ("마스터_자기소개서.md", MASTER),
                   ("글기준.md", STYLE), ("사용자선호.md", PREFERENCES), ("윤문규칙.md", POLISH)):
    (BASE / name).write_text(text, encoding="utf-8")
(HOME / "프로필.json").write_text(json.dumps(PROFILE, ensure_ascii=False, indent=2), encoding="utf-8")
os.environ["JOB_PROFILE"] = str(HOME / "프로필.json")

import 프로필  # noqa: E402

if 프로필._current is not None:
    raise RuntimeError("시험환경을 코드 모듈보다 먼저 import하세요.")

import 공고필터  # noqa: E402
import 문서작성  # noqa: E402
import 이력서검토  # noqa: E402

# 개인 자료와 접수 기록의 고정 경로를 임시 폴더로 돌린다.
공고필터.RESULTS, 공고필터.RECEIPTS = RESULTS, RECEIPTS
문서작성.BASE = BASE
이력서검토.CONTRIBUTIONS = BASE / "기여기록.md"
