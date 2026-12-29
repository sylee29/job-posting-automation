import 시험환경  # 가장 먼저: 가상 프로필과 임시 자료를 준비한다.

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import 공고필터 as filt
import 문서작성


class ReceiptTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.results = root / "자동화" / "결과"
        self.results.mkdir(parents=True)
        self.path = root / "지원" / "접수기록.csv"
        self.path.parent.mkdir()
        self.row = ("2026-12-16,원티드,w111,가나다,개발자,불합격,2026-12-18,"
                    "g123 j234,https://example.career.greetinghr.com/ko/o/90\n")
        self.path.write_text("지원일,경로,공고ID,회사,직무,상태,확인일,동일공고ID,공식공고\n" + self.row)

    def test_rejected_even_without_board_or_browser(self):
        rules = filt.load_exclusions(self.results)
        for candidate in ({"id": "w111"}, {"alt": ["g123"]}, {"공고": "잡코리아 234"},
                          {"url": "https://example.career.greetinghr.com/ko/o/90/apply?ref=list"},
                          {"other": [["공식", "https://example.career.greetinghr.com/ko/o/90/"]]}):
            with self.subTest(candidate=candidate):
                self.assertEqual(rules.match(candidate)["reason"], "기지원 · 불합격")
        for candidate in ({"id": "g111"}, {"회사": "가나다", "직무": "PM"},
                          {"url": "https://else.career.greetinghr.com/ko/o/90/apply"},
                          {"url": "https://example.career.greetinghr.com/ko/o/901"}):
            self.assertIsNone(rules.match(candidate))

    def test_other_roles_at_an_applied_company_leave_only_the_candidates(self):
        header = self.path.read_text().splitlines()[0] + "\n"
        self.path.write_text(header + self.row
                             + "2026-12-17,잡코리아,j300,SIHEOM(시험랩),AI 빌더,열람,2026-12-18,,\n"
                             + "2025-04-04,원티드,w301,가상테크(gasangInc.),MD,불합격,2026-12-18,,\n")
        self.path.with_name(filt.DECLARED).write_text(
            "회사,확인일,근거\n보기회사코리아 / 보기회사,2026-12-23,본인이 지원했다고 말함\n")
        rules = filt.load_exclusions(self.results)
        for company in ("가나다", "(주)가나다", "㈜ 가 나 다", "주식회사 가나다", "가나다(GND Inc.)", "시험랩",
                        "Siheom Co., Ltd.", "GASANG", "보기회사", "보기회사코리아"):
            row = {"id": "w999", "company": company, "role": "PM"}
            with self.subTest(company=company):
                self.assertIsNone(rules.match(row))
                kept, dropped = rules.filter([row])
                self.assertEqual(kept, [])
                self.assertIn("예전에 지원한 회사", dropped[0]["match"]["reason"])
        for company in ("가나다라", "가나", "코리아", "라마바(Korea)", "주식회사", ""):
            with self.subTest(company=company):
                self.assertEqual(len(rules.filter([{"id": "w999", "company": company, "role": "PM"}])[0]), 1)
        self.path.with_name(filt.DECLARED).write_text("회사,확인일,근거\n보기회사,2026-12-23,\n")
        with self.assertRaisesRegex(ValueError, "근거"):
            filt.load_exclusions(self.results)

    def test_receipt_outweighs_old_pass_and_untick(self):
        history = {"2026-12-12": {"g123": {"id": "g123", "alt": ["s789"]}}}
        for mark in ({"applied": False}, {"deleted": True}):
            rules = filt.Exclusions(history, {"2026-12-12/g123": mark}, filt.receipt_rows(self.path))
            self.assertEqual(len(rules.records), 1)
            self.assertEqual(rules.match({"id": "s789"})["id"], "w111")
            self.assertEqual(rules.match({"id": "g123"})["reason"], "기지원 · 불합격")

    @patch.object(문서작성, "ask")
    def test_corporate_application_url_also_stops_before_writing(self, ask):
        rules = filt.load_exclusions(self.results)
        job = {"자료": {"공고": "https://example.career.greetinghr.com/ko/o/90/apply"},
               "문서": ["이력서"], "자기소개서": "미기재"}
        with patch.object(filt, "load_exclusions", return_value=rules):
            self.assertEqual(문서작성.run(job, auto=True)["근거"]["id"], "w111")
        ask.assert_not_called()

    def test_new_ledger_with_only_the_header_is_valid_but_a_blank_or_missing_one_is_not(self):
        header = self.path.read_text().splitlines()[0] + "\n"
        self.path.write_text(header)
        self.assertEqual(filt.load_exclusions(self.results).records, [])
        self.path.write_text("")
        with self.assertRaisesRegex(ValueError, "첫 줄"):
            filt.load_exclusions(self.results)
        self.path.write_text(header.replace("공식공고", "비고") + self.row)
        with self.assertRaisesRegex(ValueError, "첫 줄"):
            filt.load_exclusions(self.results)
        self.path.unlink()
        with patch.object(filt, "RESULTS", self.results), self.assertRaisesRegex(ValueError, "접수기록.예시.csv"):
            filt.load_exclusions()

    def test_ledger_mistakes_name_the_line_and_the_column(self):
        header = self.path.read_text().splitlines()[0] + "\n"
        good = "2026-12-16,원티드,w111,가나다,개발자,접수,2026-12-18,,\n"
        cases = [
            (good.replace("2026-12-16", "2026.12.16"), r"접수기록\.csv:2 ‘지원일’ 열 값 ‘2026\.12\.16’ — YYYY-MM-DD"),
            (good.replace("2026-12-16", ""), "‘지원일’ 열 값 ‘’ — YYYY-MM-DD.*비워 둘 수 없습니다.*지원회사_본인확인.csv"),
            (good.replace("2026-12-18", "12월 18일"), "‘확인일’ 열 값 ‘12월 18일’"),
            (good.replace("2026-12-18", "2026-12-01"), "‘지원일’이 ‘확인일’보다 늦습니다"),
            (good.replace("w111", "111"), "‘공고ID’·‘동일공고ID’ 열 값 ‘111’ — 원티드 w.*지원회사_본인확인.csv"),
            (good.replace("18,,", '18,"s111, j222",'), "열 값 ‘s111,’.*쉼표 없이 공백"),
            (good.replace("원티드", "회사 홈페이지"), "‘경로’ 열 값 ‘회사 홈페이지’ — 원티드, 그룹바이, 잡코리아, 사람인, 이메일"),
            (good.replace("원티드", "사람인"), "‘경로’ 열 값 ‘사람인’.*첫 글자"),
            (good.replace("접수", "서류 합격"), "‘상태’ 열 값 ‘서류 합격’ — 접수, 열람, 불합격, 서류합격, 면접, 최종합격, 발송, 철회"),
            (good.replace("접수", "발송"), "‘상태’가 발송이면 ‘경로’는 이메일"),
            (good.replace("18,,", "18,,공식 채용 페이지"), "‘공식공고’ 열에는 http"),
            (good.replace(",가나다,", ",,"), "‘회사’와 ‘직무’ 열"),
            (good + good, r"접수기록\.csv:3 ‘공고ID’·‘동일공고ID’ 열 값 w111 — 이 행이나 앞 행에 이미"),
            ("2026-12-16,원티드,w111,가나다,개발자,접수\n", "열 수가 첫 줄과 다릅니다"),
            (good.replace("개발자", "개발자, 기획"), "열 수가 첫 줄과 다릅니다.*큰따옴표"),
        ]
        for row, message in cases:
            with self.subTest(row=row):
                self.path.write_text(header + row)
                with self.assertRaisesRegex(ValueError, message):
                    filt.load_exclusions(self.results)
        # 영문 플랫폼 이름, 공백으로 나눈 동일공고ID, 큰따옴표로 감싼 쉼표는 받는다.
        self.path.write_text(header + '2026-12-16,wanted,w111,가나다,"개발자, 기획",접수,2026-12-18,s111 j222,\n')
        self.assertEqual(filt.load_exclusions(self.results).match({"id": "j222"})["id"], "w111")

    def test_declared_company_mistakes_name_the_column(self):
        declared = self.path.with_name(filt.DECLARED)
        for text, message in (
            ("회사,확인일\n보기회사,2026-12-23\n", r"지원회사_본인확인\.csv의 첫 줄이 비었거나 다릅니다\. 회사,확인일,근거"),
            ("회사,확인일,근거\n보기회사,2026.12.23,본인 답변\n", r"지원회사_본인확인\.csv:2 ‘확인일’ 열 값 ‘2026\.12\.23’ — YYYY-MM-DD"),
            ("회사,확인일,근거\n보기회사,,본인 답변\n", "‘확인일’ 열 값 ‘’"),
            ("회사,확인일,근거\n보기회사,2026-12-23,지인 소개, 메일 지원\n", "열 수가 첫 줄과 다릅니다"),
        ):
            with self.subTest(text=text):
                declared.write_text(text)
                with self.assertRaisesRegex(ValueError, message):
                    filt.load_exclusions(self.results)

    def test_ambiguous_ids_and_unverified_drafts_are_rejected(self):
        header = self.path.read_text().splitlines()[0] + "\n"
        for bad in (self.row + self.row.replace("w111", "w221"),
                    self.row.replace("불합격", "작성 중"), self.row.replace("w111", "j111")):
            with self.subTest(bad=bad):
                self.path.write_text(header + bad)
                with self.assertRaises(ValueError):
                    filt.load_exclusions(self.results)


class RuleTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.results = Path(temp.name)
        self.day = "2026-12-16"
        self.a = {"id": "w111", "company": "가나다", "area": "서울 강남구",
                  "role": "AI 네이티브 개발자", "alt": ["g123"]}
        self.b = {"id": "j222", "company": "가나다", "area": "서울 강남구",
                  "role": "기획자", "other": [["사람인", "https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx=101"]]}
        self.c = {"id": "s333", "sentAt": "2026.12.17 16:24 KST"}
        self.write_board(self.day, [self.a, self.b, self.c])

    def write_board(self, day, records):
        folder = self.results / day
        folder.mkdir()
        data = json.dumps({"items": records}, ensure_ascii=False)
        (folder / "검토표.html").write_text(f"<script>const data={data},all=data.items;</script>")

    def sync(self, flags):
        with patch.object(filt, "browser_flags", return_value=flags):
            return filt.load_exclusions(self.results, sync=True)

    def test_exclude_merchandisers_across_input_formats(self):
        f = filt.load_exclusions(self.results)
        for key, title in [
            ("직무", "글로벌 온라인MD"), ("role", "브랜드 매니저 · 제품 상품 기획 BM MD"),
            ("공고 제목", "온라인 ｍｄ 인턴"), ("직무·검색 제목", "글로벌 Merchandiser"),
            ("직무명", "패션 머천다이저"), ("title", "오픈마켓 AMD(인턴)"),
        ]:
            with self.subTest(title=title):
                self.assertEqual(f.match({key: title})["reason"], "MD 직무 제외")
        for title in ["MD 업무 자동화 엔지니어", "MDM 개발", "커머스 AI Product Engineer",
                      "MD용 셀러 도구 개발", "FDE", "AI Builder", "상품 검색 Product Engineer"]:
            self.assertIsNone(f.match({"role": title, "company": "MD", "본문": "MD와 협업"}))
        self.assertEqual(f.match({**self.c, "role": "MD"})["reason"], "발송 확인")

    def test_role_rules_come_from_the_profile_in_order_with_optional_exceptions(self):
        import re
        rules = [("야간 근무 제외", re.compile("야간|night", re.I), re.compile("관리자", re.I)),
                 ("인턴 제외", re.compile("인턴", re.I), None)]
        with patch.object(filt, "ROLE_RULES", rules):
            f = filt.load_exclusions(self.results)
            self.assertEqual(f.match({"role": "Night 운영 인턴"})["reason"], "야간 근무 제외")
            self.assertEqual(f.match({"직무": "야간 관리자 인턴"})["reason"], "인턴 제외")
            self.assertIsNone(f.match({"title": "야간 관리자"}))
            self.assertIsNone(f.match({"role": "MD", "company": "야간"}))
            self.assertEqual(filt.excluded_role({"공고 제목": "주간 인턴"}), "인턴 제외")
        with patch.object(filt, "ROLE_RULES", []):
            self.assertIsNone(filt.load_exclusions(self.results).match({"role": "MD"}))

    def test_unselected_platforms_drop_new_candidates_but_still_match_history(self):
        self.assertEqual(filt.ACTIVE, {"w", "g", "j", "s"})
        f = self.sync({self.day: {"w111": {"applied": True}}})
        rows = [{"id": "g900"}, {"id": "s901", "company": "다른곳"}, {"id": "j902", "alt": ["g903"]}, {"role": "PM"}]
        with patch.object(filt, "ACTIVE", {"s", "j"}):
            kept, dropped = f.filter(rows)
            self.assertEqual(kept, rows[1:])
            self.assertEqual(dropped[0]["match"]["reason"], filt.UNUSED_PLATFORM)
            # 뺀 플랫폼의 번호도 이미 지원한 공고를 찾는 데는 계속 쓴다.
            self.assertEqual(f.match({"id": "g123"})["reason"], "지원 완료 표시")
            self.assertIsNone(f.match({"id": "g900"}))

    @patch.object(문서작성, "ask")
    def test_md_stops_before_writing(self, ask):
        job = {"자료": {"id": "w12345", "직무": "오픈마켓 MD"}, "문서": ["이력서"], "자기소개서": "미기재"}
        result = 문서작성.run(job, auto=True)
        self.assertEqual(result["근거"]["reason"], "MD 직무 제외")
        ask.assert_not_called()

    def test_cross_platform_ids_and_manual_status(self):
        f = self.sync({self.day: {"w111": {"applied": True}, "j222": {"deleted": True}}})
        rows = [
            {"id": "wanted-111"},
            {"공고": "https://groupby.kr/positions/123?via=home"},
            {"url": "https://www.jobkorea.co.kr/Recruit/GI_Read/222?utm_source=abc#title"},
            {"url": "https://m.saramin.co.kr/job-search/view?foo=1&rec_idx=101"},
            {"플랫폼": "사람인", "공고 ID": "333"},
            {"id": "g111"}, {"id": "w333"}, {"id": "j999", "alt": ["w111"]},
        ]
        kept, dropped = f.filter(rows)
        self.assertEqual(kept, rows[5:7])
        self.assertEqual([x["match"]["reason"] for x in dropped],
                         ["지원 완료 표시"]*2 + ["삭제 표시"]*2 + ["발송 확인", "지원 완료 표시"])

    def test_new_dates_and_undo_across_runs(self):
        self.write_board("2026-12-17", [{"id": "s555"}])
        self.sync({self.day: {"j222": {"deleted": True}}, "2026-12-17": {"s555": {"applied": True}}})
        f = filt.load_exclusions(self.results)
        self.assertEqual(set(f.by_id), {"s101", "j222", "s333", "s555"})
        f = self.sync({self.day: {"j222": {"deleted": False}}, "2026-12-17": {"s555": {"applied": False}}})
        self.assertEqual(set(f.by_id), {"s333"})

    def test_check_delete_independent_and_verified_mail(self):
        self.sync({self.day: {"w111": {"applied": True, "deleted": True}}})
        f = self.sync({self.day: {"w111": {"deleted": False}}})
        self.assertEqual(f.match(self.a)["reason"], "지원 완료 표시")
        f = self.sync({self.day: {"w111": {"applied": False, "deleted": True}}})
        self.assertEqual(f.match(self.a)["reason"], "삭제 표시")
        f = self.sync({self.day: {"w111": {"deleted": False}, "s333": {"applied": False}}})
        self.assertIsNone(f.match(self.a))
        self.assertEqual(f.match(self.c)["reason"], "발송 확인")

    def test_identity_not_company_or_bare_number(self):
        f = self.sync({self.day: {"w111": {"applied": True}}})
        self.assertIsNone(f.match(self.b))
        self.assertIsNone(f.match({"id": "111"}))
        self.assertIsNone(f.match({"url": "https://fake-wanted.co.kr/wd/111"}))
        self.assertIsNone(f.match({**self.a, "id": "w999", "alt": []}))
        self.assertIsNone(f.match({**self.a, "id": "j555", "alt": [], "area": "서울 서초구"}))
        self.assertTrue(f.match({"id": "j555", "co": "가나다", "area": "서울특별시 강남구", "title": "AI네이티브 개발자"}))

    def test_applied_mark_covers_the_company_but_pass_does_not(self):
        other = {"id": "s777", "회사": "주식회사 가나다", "직무": "디자이너"}
        f = self.sync({self.day: {"j222": {"deleted": True}}})
        self.assertEqual(f.filter([other])[0], [other])
        f = self.sync({self.day: {"w111": {"applied": True}}})
        self.assertEqual(f.filter([other])[0], [])
        # 같은 검토표에 있던 이 회사의 다른 글은 남는다.
        self.assertIsNone(f.match({**self.a, "id": "w112", "alt": [], "role": "운영 매니저"}))
        f = self.sync({self.day: {"w111": {"applied": False}}})
        self.assertEqual(f.filter([other])[0], [other])

    def test_applied_on_a_later_board_counts_after_an_earlier_pass(self):
        self.write_board("2026-12-17", [self.a])
        f = self.sync({self.day: {"w111": {"deleted": True}}, "2026-12-17": {"w111": {"applied": True}}})
        self.assertEqual(f.filter([{"id": "s777", "company": "가나다", "role": "PM"}])[0], [])

    def test_dont_erase_on_missing_storage_or_failed_sync(self):
        self.sync({self.day: {"w111": {"deleted": True}}})
        self.assertTrue(self.sync({self.day: {}}).match({"id": "g123"}))
        with self.assertRaises(ValueError):
            self.sync({self.day: {"w111": {"t": "개인 메모"}}})
        with patch.object(filt, "browser_flags", side_effect=OSError("no browser")):
            with self.assertRaises(OSError):
                filt.load_exclusions(self.results, sync=True)
        self.assertNotIn("메모", (self.results/filt.CACHE).read_text())
        self.assertTrue(filt.load_exclusions(self.results).match(self.a))
        (self.results / self.day / "검토표.html").unlink()
        self.assertTrue(filt.load_exclusions(self.results).match({"id": "g123"}))

    def test_missing_browser_tool_is_explained_and_points_to_cached(self):
        with patch.object(filt.subprocess, "run", side_effect=FileNotFoundError(2, "No such file", "ego-browser")):
            with self.assertRaisesRegex(ValueError, r"브라우저 도구\(ego-browser\) 명령을 찾지 못했습니다.*--cached"):
                filt.load_exclusions(self.results, sync=True)
        # 검토표가 하나도 없으면 브라우저 도구를 부르지 않는다.
        (self.results / self.day / "검토표.html").unlink()
        with patch.object(filt.subprocess, "run", side_effect=AssertionError("부르면 안 된다")):
            filt.load_exclusions(self.results, sync=True)

    def test_candidates_that_cannot_be_matched_are_reported(self):
        notes = filt.candidate_notes([
            {"id": "w111", "url": "https://www.wanted.co.kr/wd/111", "company": "가나다", "alt": ["s222"]},
            {"id": "910001", "company": "번호만", "alt": []},
            {"id": "w333", "company": "문자열", "alt": "s444"},
            {"company": "주소만", "url": "https://careers.example.com/jobs/7"},
        ])
        self.assertEqual(len(notes), 4)
        self.assertRegex(notes[0], r"후보 2번째\(번호만\): id ‘910001’ — 공고 번호 형식이 아닙니다.*w123456")
        self.assertRegex(notes[1], r"후보 2번째\(번호만\): 알아볼 수 있는 공고 번호나 원문 주소가 없어")
        self.assertRegex(notes[2], r"후보 3번째\(문자열\): alt는 .*배열")
        self.assertRegex(notes[3], r"후보 4번째\(주소만\): 알아볼 수 있는 공고 번호")

    @patch.object(문서작성, "ask")
    def test_skip_before_external_writing(self, ask):
        f = self.sync({self.day: {"w111": {"deleted": True}}})
        job = {"자료": {"공고": "https://www.wanted.co.kr/wd/111?ref=tool"}, "문서": ["이력서"], "자기소개서": "미기재"}
        with patch.object(filt, "load_exclusions", return_value=f):
            self.assertEqual(문서작성.run(job, auto=True)["상태"], "제외")
            self.assertEqual(문서작성.run(job, check=True)["문서"], ["이력서"])
            job["자료"]["공고"] = "https://www.wanted.co.kr/wd/555"
            self.assertEqual(문서작성.run(job, auto=True, check=True)["상태"], "조사자료 보완 필요")
        ask.assert_not_called()
