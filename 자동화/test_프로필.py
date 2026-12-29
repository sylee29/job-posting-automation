import 시험환경  # 가장 먼저: 가상 프로필과 임시 자료를 준비한다.

import copy
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import 공고필터 as filt
import 지원이력
import 프로필

CODE = Path(__file__).resolve().parent
MINIMUM = {
    "이름": "홍길동",
    "기본 이력서": "output/pdf/기본이력서.pdf",
    "경험": [{"코드": "P", "이름": "산책로"}],
    "모델": {stage: {"모델": "claude-test-1", "effort": "high"} for stage in 프로필.STAGES},
}


class ProfileTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "프로필.json"

    def load(self, data):
        self.path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return 프로필.load(self.path)

    def run_with(self, profile, *args):
        return subprocess.run([sys.executable, "-B", *args], cwd=CODE, text=True, capture_output=True,
                              env={**os.environ, 프로필.ENV: str(profile)}, timeout=60)

    def test_missing_file_says_what_to_copy(self):
        with self.assertRaisesRegex(ValueError, r"프로필\.예시\.json을 프로필\.json으로 복사"):
            프로필.load(self.path)
        self.path.write_text('{\n "이름": "홍길동"\n "모델": 1}')
        with self.assertRaisesRegex(ValueError, "3번째 줄의 JSON 형식"):
            프로필.load(self.path)
        # JOB_PROFILE로 다른 이름의 파일을 주면 오류 문구도 그 파일 이름을 짚는다.
        other = self.path.with_name("프로필_다른판.json")
        other.write_text(json.dumps({**MINIMUM, "연락처": "비공개"}, ensure_ascii=False), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, r"^프로필_다른판\.json의 알 수 없는 항목 — 연락처"):
            프로필.load(other)
        done = self.run_with(self.path.with_name("없음.json"), "직무재검토.py", "--queries")
        self.assertEqual((done.returncode, done.stdout), (1, ""))
        self.assertIn("프로필 설정 필요 — ", done.stderr)
        self.assertIn("프로필.예시.json", done.stderr)
        self.assertNotIn("Traceback", done.stderr)

    def test_optional_items_fall_back_to_defaults(self):
        profile = self.load(MINIMUM)
        self.assertEqual(profile["플랫폼"], 프로필.PLATFORMS)
        self.assertEqual(profile["기본 이력서"], 프로필.ROOT / "output/pdf/기본이력서.pdf")
        self.assertEqual(profile["윤문 규칙"], 프로필.ROOT / "자동화/지원준비/윤문규칙.md")
        self.assertEqual(profile["서체 폴더"], 프로필.ROOT / "자동화/결과/.서체")
        self.assertEqual(profile["자기소개서 기본 분량"], (1000, 1400))
        self.assertEqual(profile["모델"]["검토"], ("claude-test-1", "high"))
        self.assertEqual(profile["경험"], [{"코드": "P", "이름": "산책로", "별칭": [], "사용": True, "이력서": None}])
        self.assertEqual(profile["링크"], {"기본": {}, "문서별": {}})
        self.assertEqual(profile["사람인 입력본"], {"이력 항목": [], "링크 항목": []})
        self.assertEqual(set(profile["재검토 패턴"].values()), {None})
        for empty in ("금지어", "작성 지시", "제외 규칙", "검색어", "지역", "교육 및 기타 이력", "조건부 이력", "지원이력 메모"):
            self.assertFalse(profile[empty], empty)

    def test_values_are_normalized_for_the_code(self):
        profile = self.load({
            **MINIMUM,
            "_메모": "밑줄로 시작하는 항목은 읽지 않는다",
            "윤문 규칙": "~/rules/korean.md",
            "서체 폴더": "/fonts",
            "플랫폼": ["사람인", "원티드"],
            "경험": [{"코드": "K", "이름": "가나상사", "별칭": ["GANA"],
                    "이력서": {"설명": "영업관리", "기간": "2023 – 2024"}},
                   {"코드": "X", "이름": "실험노트", "사용": False}],
            "제외 규칙": [{"사유": "인턴 제외", "패턴": "인턴|intern"},
                      {"사유": "야간 제외", "패턴": "야간", "예외": "관리자"}],
            "조건부 이력": [{"직무 패턴": "데이터", "구분": "수상", "내용": "장려상", "기간": "2021"}],
            "사람인 입력본": {"링크 항목": [{"제목": "코드", "내용": ["a", "b"], "제외 분류": ["이커머스"]}]},
        })
        self.assertEqual(profile["윤문 규칙"], Path.home() / "rules/korean.md")
        self.assertEqual(profile["서체 폴더"], Path("/fonts"))
        self.assertEqual(profile["플랫폼"], ("사람인", "원티드"))
        self.assertEqual(profile["경험"][0]["이력서"], {
            "표시": "가나상사", "설명": "영업관리", "기간": "2023 – 2024", "사람인": "가나상사 | 영업관리 | 2023 – 2024"})
        reason, pattern, exception = profile["제외 규칙"][0]
        self.assertEqual((reason, exception), ("인턴 제외", None))
        self.assertTrue(pattern.search("마케팅 INTERN"))
        self.assertTrue(profile["제외 규칙"][1][2].search("야간 관리자"))
        pattern, row = profile["조건부 이력"][0]
        self.assertEqual((bool(pattern.search("데이터 분석가")), row), (True, ("수상", "장려상", "2021")))
        self.assertEqual(profile["사람인 입력본"]["링크 항목"], [("코드", "a\nb", frozenset({"이커머스"}))])

    def test_mistakes_are_reported_by_item(self):
        def changed(**items):
            return {**copy.deepcopy(MINIMUM), **items}
        cases = [
            ({k: v for k, v in MINIMUM.items() if k != "모델"}, "필수 항목 ‘모델’"),
            (changed(이름=" "), "‘이름’"),
            (changed(이름="홍/길동"), "경로 문자"),
            (changed(연락처="비공개"), "알 수 없는 항목 — 연락처"),
            (changed(경험=[]), "경험을 하나 이상"),
            (changed(경험=[{"코드": "p", "이름": "산책로"}]), "영문 대문자 한 글자"),
            (changed(경험=[{"코드": "P", "이름": "산책로"}, {"코드": "P", "이름": "모임장부"}]), "영문 대문자 한 글자"),
            (changed(경험=[{"코드": "P", "이름": "산책로"}, {"코드": "T", "이름": "모임", "별칭": ["산책로"]}]), "겹칩니다"),
            (changed(경험=[{"코드": "P", "이름": "소개"}]), "고정 제목"),
            (changed(경험=[{"코드": "P", "이름": "산책로", "사용": False}]), "하나 이상 필요"),
            (changed(경험=[{"코드": "P", "이름": "산책로"},
                         {"코드": "X", "이름": "실험", "사용": False, "이력서": {"설명": "a", "기간": "b"}}]), "쓰지 않는 경험"),
            (changed(경험=[{"코드": "P", "이름": "산책로", "이력서": {"설명": "a"}}]), "설명, 기간"),
            (changed(모델={"작성": {"모델": "m", "effort": "max"}}), "작성, 검토, 최종검수"),
            (changed(모델={**MINIMUM["모델"], "검토": {"모델": "m"}}), "모델 · 검토"),
            (changed(플랫폼=["링크드인"]), "원티드, 그룹바이, 잡코리아, 사람인"),
            (changed(플랫폼=[]), "원티드, 그룹바이, 잡코리아, 사람인"),
            (changed(금지어=["(열린 괄호"]), "‘금지어’ 정규식"),
            (changed(**{"제외 규칙": [{"사유": "삭제 표시", "패턴": "MD"}]}), "‘삭제 표시’는 다른 제외 사유와 겹칩니다"),
            (changed(**{"제외 규칙": [{"사유": "MD 제외", "패턴": "MD", "예외패턴": "개발"}]}), "‘제외 규칙’ 항목"),
            (changed(**{"재검토 패턴": {"직무": "기획"}}), "분야, 기획, 구현, 제품, 항상"),
            (changed(링크={"기본": {"포트폴리오": "portfolio.example.com"}}), "http 주소"),
            (changed(**{"자기소개서 기본 분량": {"최소": 1400, "최대": 1000}}), "자기소개서 기본 분량"),
            (changed(검색어="디자이너"), "‘검색어’는 목록"),
            (changed(**{"제외 규칙": [{"사유": "본인 확인", "패턴": "MD"}]}), "‘본인 확인’은 다른 제외 사유와 겹칩니다"),
            (changed(링크={"문서별": {"자소서": {"포트폴리오": "https://portfolio.example.com/"}}}),
             "알 수 없는 문서 이름 — 자소서. 쓸 수 있는 이름은 이력서, 자기소개서, 프로젝트소개, 지정문항"),
            ([MINIMUM], "JSON 객체"),
        ]
        for data, message in cases:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                self.load(data)

    def test_test_profile_reaches_every_module(self):
        import 문서작성 as writer
        import 이력서검토 as check
        import 지원서정리
        self.assertEqual(프로필.current()["이름"], "홍길동")
        self.assertEqual((check.CODES, check.USED), ("PTKEX", "PTKE"))
        self.assertEqual(check.SUBJECTS["가나상사 영업관리"], "K")
        self.assertEqual(writer.RESUME_TITLES, ["소개", "기술", "산책로", "모임장부", "가나상사"])
        self.assertEqual(writer.BANK_SECTIONS, ("P ", "T ", "K ", "E ", "기타 이력"))
        self.assertEqual(writer.COVER_RANGE, (1000, 1400))
        self.assertEqual(writer.RULES, 시험환경.BASE / "윤문규칙.md")
        self.assertEqual(list(지원서정리.SITE_FIELDS), ["산책로", "모임장부", "가나상사", "소개", "기술"])
        self.assertEqual(filt.ROLE_REASONS, ("MD 직무 제외",))
        self.assertNotIn("{", writer.INSTRUCTIONS)

    def test_example_profile_is_valid_and_matches_the_example_materials(self):
        raw = json.loads(프로필.EXAMPLE.read_text(encoding="utf-8"))
        profile = 프로필.load(프로필.EXAMPLE)
        self.assertEqual(set(raw) - {"_설명"}, 프로필.KEYS)
        used = {e["코드"] for e in profile["경험"] if e["사용"]}
        self.assertTrue(used and any(not e["사용"] for e in profile["경험"]))
        self.assertIn("MD 직무 제외", [rule[0] for rule in profile["제외 규칙"]])
        # 다른 예시 파일이 쓰는 경험 코드는 예시 프로필에 있어야 한다.
        for example in (프로필.ROOT / "자동화/지원준비/경험문장.예시.md",
                        프로필.ROOT / ".agents/skills/career-resume-ko/references/기여기록.예시.md"):
            if not example.is_file():
                continue
            text = example.read_text(encoding="utf-8")
            codes = set(re.findall(r"(?m)^## ([A-Z]) ", text)) | set(re.findall(r"(?m)^([A-Z])\d{2} \[", text))
            with self.subTest(example=example.name):
                self.assertTrue(codes)
                self.assertLessEqual(codes, used)
        # 실제 사람의 연락처를 적는 자리가 아니다.
        import 이력서검토 as check
        self.assertIsNone(check.CONTACT.search(프로필.EXAMPLE.read_text(encoding="utf-8")))

    def test_example_profile_drives_the_tools(self):
        raw = json.loads(프로필.EXAMPLE.read_text(encoding="utf-8"))
        for flag, key in (("--queries", "검색어"), ("--platforms", "플랫폼")):
            done = self.run_with(프로필.EXAMPLE, "직무재검토.py", flag)
            self.assertEqual((done.returncode, done.stdout.splitlines(), done.stderr), (0, raw[key], ""))
        script = (
            "import 직무재검토 as m, 공고필터 as f, 이력서검토 as c, 문서작성 as w\n"
            "assert all(map(m.needs_review, m.QUERIES)), [q for q in m.QUERIES if not m.needs_review(q)]\n"
            "assert f.excluded_role({'role': '패션 MD'}) == 'MD 직무 제외'\n"
            "assert f.excluded_role({'role': 'MD 어드민 제품 디자이너'}) is None\n"
            "assert not m.needs_review('패션 MD') and not m.needs_review('회계 담당')\n"
            "assert f.ACTIVE == {'w', 's', 'j'}, f.ACTIVE\n"
            "assert c.BLOCK.search('졸업 전시 작품') and c.BLOCK.search('G01') and not c.BLOCK.search('동네책장')\n"
            "assert w.RESUME_TITLES == ['소개', '기술', '예시커머스', '동네책장'], w.RESUME_TITLES\n"
        )
        done = self.run_with(프로필.EXAMPLE, "-c", script)
        self.assertEqual((done.returncode, done.stderr), (0, ""))


class LedgerReportTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.results = root / "자동화" / "결과"
        self.receipts = root / "지원" / "접수기록.csv"
        (self.results / "2026-12-16").mkdir(parents=True)
        self.receipts.parent.mkdir()
        self.receipts.write_text(시험환경.RECEIPT_HEADER)
        rows = [{"id": "w111", "company": "가나다", "role": "서비스 기획"},
                {"id": "j222", "company": "라마바", "role": "패션 MD"}]
        (self.results / "2026-12-16" / "검토표.html").write_text(
            "<script>const data=" + json.dumps({"items": rows}, ensure_ascii=False) + ",all=data.items;</script>")
        for name, value in (("RESULTS", self.results), ("RECEIPTS", self.receipts)):
            patcher = patch.object(filt, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_report_for_a_new_user_and_profile_notes(self):
        report = 지원이력.render()
        self.assertIn("마지막 접수 내역 확인일 없음", report)
        self.assertIn("원장에 기록한 접수가 아직 없습니다.", report)
        self.assertIn("## 직무 제외 규칙으로 뺀 공고 1건", report)
        self.assertIn("라마바 · 패션 MD · MD 직무 제외 (j222)", report)
        self.assertIn("\n- 2026년 1월 5일 네 플랫폼의 지원 내역 화면을 확인했습니다.\n- 재지원은 기본 보류입니다.", report)

    def test_report_lists_declared_companies_and_mentions_mail_only_when_sent(self):
        report = 지원이력.render()
        self.assertNotIn("보낸편지함", report)
        self.assertIn("## 접수 기록 없이 본인이 지원했다고 확인한 회사 0건\n\n현재 해당 기록이 없습니다.", report)
        self.receipts.with_name(filt.DECLARED).write_text(
            "회사,확인일,근거\n보기회사코리아 / 보기회사,2026-12-23,본인이 지원했다고 말함\n")
        self.receipts.write_text(시험환경.RECEIPT_HEADER + "2026-12-16,이메일,w111,가나다,서비스 기획,발송,2026-12-18,,\n")
        report = 지원이력.render()
        self.assertIn("이메일은 보낸편지함에서 발송만 확인했습니다. 아래 체크와 패스, 본인 확인 회사는 접수 건수에 더하지 않습니다.", report)
        self.assertIn("## 접수 기록 없이 본인이 지원했다고 확인한 회사 1건\n\n"
                      "- 보기회사코리아 / 보기회사 · 2026-12-23 확인 · 본인이 지원했다고 말함\n", report)
        self.assertIn("원장에 기록한 1건은 이메일 1건입니다.", report)

    def test_report_counts_receipts(self):
        self.receipts.write_text(시험환경.RECEIPT_HEADER + "2026-12-16,원티드,w111,가나다,서비스 기획,접수,2026-12-18,,\n")
        report = 지원이력.render()
        self.assertIn("마지막 접수 내역 확인일 2026-12-18", report)
        self.assertIn("원장에 기록한 1건은 원티드 1건입니다.", report)
        self.assertIn("| 2026-12-16 | 가나다 | 서비스 기획 | 원티드 | 접수 | 2026-12-18 | [w111](https://www.wanted.co.kr/wd/111) |", report)


if __name__ == "__main__":
    unittest.main()
