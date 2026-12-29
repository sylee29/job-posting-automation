import 시험환경  # 가장 먼저: 가상 프로필과 임시 자료를 준비한다.

import copy
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import 검토표반영 as board
import 문서작성 as writer
import 이력서검토 as skill


class ResumeSkillTest(unittest.TestCase):
    def setUp(self):
        self.bank = skill.evidence(writer.sources(["이력서"])["경험"])
        self.post = {"id": "g900001", "회사": "예시", "직무": "모바일 앱 개발자",
                     "원문 요건": "걷기 기록 화면과 경로 요약 안내. 필수 요건은 이메일 로그인 연동."}
        url = "https://groupby.kr/positions/900001"
        self.post.update({"url":url, "공고 원문":url+"\n"+self.post.pop("원문 요건"),
                          "직무분석":"g900001 걷기 기록의 성공 조건을 먼저 설명한다.",
                          "회사조사":("# 예시 · 2026-12-18\n## 제품과 고객\n기록 앱 사용자\n"
                                  "## 사업 구조\n구독\n## 기술과 운영\n실패 시 복구\n"
                                  "## 확인한 변화\n이메일 로그인 추가\n## 해석과 한계\n매출 미확인\n"
                                  "## 출처\n[공식 페이지](https://example.org/app)"),
                          "근무지":"서울", "마감":"상시", "제출안내":"이력서", "고용형태":"정규직"})
        self.job = {"문서": ["이력서"], "자료": self.post, "자기소개서": "미기재"}
        self.docs = {"이력서": "## 산책로\n- " + self.bank["P02"] + "\n- " + self.bank["P03"]}
        self.review = {
            "강조": [{"구분": "업무", "요건": "기록 화면과 경로 요약 안내", "근거": "P02",
                     "인용": "지나온 길과 걸린 시간을 한 화면에 보여 주도록", "이유": "기록 직후의 요약이 필요하다."},
                    {"구분": "필수", "요건": "이메일 로그인 연동", "근거": "P03",
                     "인용": "앱으로 바로 돌아오도록 연결을 고쳤습니다", "이유": "로그인 전환 처리를 맡는다."}],
            "축소": {"근거": "K01", "이유": "주요 업무에 거래처 관리가 없다."},
            "공백": "Android 출시 미확인",
            "대조": {"회사": "걷기 기록", "지원자": "앱 로그인 전환", "문서": "iOS 출시"},
            "면접": [{"질문": text, "근거": code} for code, text in
                   [("P02", "기록 결과에 어떤 요약을 넣었나요?"), ("P03", "로그인이 끊긴 원인은 뭔가요?"),
                    ("P03", "어느 버전에 배포했나요?"), ("P02", "두 이동 경로는 어떻게 구별했나요?"),
                    ("P01", "통신이 끊기면 어떻게 처리했나요?")]]}
        self.verified = {"이력서": "점검", "맞춤검토": self.review, "수정필요": False}

    def generate(self):
        with patch.object(writer, "ask", side_effect=[self.docs, copy.deepcopy(self.verified)]) as ask:
            result = writer.run(self.job, skill=True)
            self.assertEqual([a.args[0] for a in ask.call_args_list], ["작성", "검토"])
            # 작성 규칙·경험 문장·윤문 규칙은 두 단계에 모두, 검토 규칙은 검토 단계에만 보낸다.
            for a in ask.call_args_list:
                self.assertIn(json.dumps(skill.rules("작성"), ensure_ascii=False), a.args[1])
                self.assertIn("P02", a.args[1])
                self.assertIn("서법 보존", a.args[1])
                self.assertIn("가나상사 경험을 억지로 연결하지 않는다. 새싹과정은 교육만 쓴다.", a.args[1])
                self.assertIn("소개, 기술, 산책로, 모임장부, 가나상사 5개만 ## 으로", a.args[1])
            self.assertNotIn(skill.rules("검토"), ask.call_args_list[0].args[1])
            self.assertIn(skill.rules("검토"), ask.call_args.args[1])
        return result

    def test_preflight_and_boundaries(self):
        with patch.object(writer, "ask") as ask:
            info = writer.run(self.job, check=True, skill=True)
            self.assertEqual(info["스킬"], "career-resume-ko")
            self.assertEqual(info["공고키"], ["g900001"])
            with patch.object(writer, "RULES", Path("/nonexistent/korean-rules")):
                self.assertIn("작성 보류", writer.run(self.job, check=True, skill=True)["상태"])
                with self.assertRaises(ValueError):
                    writer.run(self.job, skill=True)
            self.post.pop("공고 원문")
            with self.assertRaisesRegex(ValueError, "공고 본문"):
                writer.run(self.job, skill=True)
            ask.assert_not_called()

    def test_review_is_not_submitted(self):
        result = self.generate()
        self.assertEqual(result["원고"], self.docs)
        self.assertEqual(result["독립검토"], {"이력서": "점검"})
        self.assertEqual(result["맞춤검토"]["경험"]["P02"], self.bank["P02"])
        self.assertEqual(result["상태"], "Codex 최종 확인 대기")
        self.verified["수정필요"] = True
        self.assertEqual(self.generate()["상태"], "수정 후 재검토")

    def test_local_output_only_for_eligible_versions(self):
        with tempfile.TemporaryDirectory() as d, patch.object(writer.subprocess, "run") as pdf:
            base = Path(d) / "검토본"
            writer.save_local({"상태": "제외"}, base)
            self.assertFalse(base.exists())
            self.verified["수정필요"] = True
            writer.save_local(self.generate(), base)
            self.assertEqual((base / "이력서.md").read_text().strip(), self.docs["이력서"])
            self.assertIn("맞춤검토", json.loads((base / "결과.json").read_text()))
            pdf.assert_not_called()
            self.verified["수정필요"] = False
            result = self.generate()
            with self.assertRaises(FileExistsError):
                writer.save_local(result, base)
            writer.save_local(result, base.parent / "신규")
            self.assertEqual(pdf.call_count, 1)
            self.assertIn("이력서PDF.py", pdf.call_args.args[0][3])

    def test_motivation_is_separate_and_rules_stay_local(self):
        short = dict(self.job, 합류이유="선택")
        self.assertEqual(writer.documents(short), ["이력서", "합류이유"])
        self.assertEqual(writer.documents(dict(short, 자기소개서="명시")), ["이력서", "자기소개서", "합류이유"])
        # 기여 기록의 번호 붙은 문장은 근거로 쓰고, 번호 없는 메모와 쓰지 않는 경험은 보내지 않는다.
        self.assertIn("팀원", self.bank["T21"])
        self.assertIn("직접 재현", self.bank["P21"])
        self.assertEqual(set(self.bank), {"P01", "P02", "P03", "P21", "T01", "T21", "K01", "E01"})
        for private in ("#108", "#12", "X01", "실험노트"):
            self.assertNotIn(private, str(writer.sources(["이력서"])["경험"]))

    def test_resume_after_timeout_only_for_unchanged_job_and_draft(self):
        with tempfile.TemporaryDirectory() as d:
            cache = Path(d) / ".검토대기.json"
            with patch.object(writer, "ask", side_effect=[self.docs, subprocess.TimeoutExpired("claude", 1)]):
                with self.assertRaises(subprocess.TimeoutExpired):
                    writer.run(self.job, skill=True, checkpoint=cache)
            self.assertTrue(cache.exists())
            with patch.object(writer, "ask", return_value=copy.deepcopy(self.verified)) as ask:
                other = dict(self.job, 자료=dict(self.post, 직무="PM"))
                with self.assertRaisesRegex(ValueError, "입력 자료"):
                    writer.run(other, skill=True, checkpoint=cache)
                ask.assert_not_called()
                result = writer.run(self.job, skill=True, checkpoint=cache)
                self.assertEqual(result["이어받은 단계"], "독립검토")
                self.assertEqual([c.args[0] for c in ask.call_args_list], ["검토"])
                modified = json.loads(cache.read_text())
                modified["원고"]["이력서"] = "다른 원고"
                cache.write_text(json.dumps(modified))
                with self.assertRaisesRegex(ValueError, "임시 원고"):
                    writer.run(self.job, skill=True, checkpoint=cache)

    def test_rejects_false_quotes_wrong_projects_unknown_ids_and_duplicates(self):
        for key, bad in [("인용", "일반 이용자를 확보하고 성장률을 높였습니다."),
                         ("요건", "다른 회사의 요건"), ("근거", "T01"), ("근거", "P81")]:
            with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                review = copy.deepcopy(self.review)
                review["강조"][0][key] = bad
                skill.validate_review(review, self.post, self.docs["이력서"], self.bank)
        for count in [4, 5, 6]:
            with self.subTest(count=count), self.assertRaises(ValueError):
                review = dict(self.review, 면접=[self.review["면접"][0]] * count)
                skill.validate_review(review, self.post, self.docs["이력서"], self.bank)

    def test_no_internal_material(self):
        # 프로필의 금지어, 쓰지 않는 경험까지 포함한 경험 번호, 미완성 표식을 막는다.
        for text in ("실험노트", "Lab-Note", "lab_note", "P03 로그인", "x01", "[회사명]",
                     "모의 투자 프로젝트", "https://code.example.com/private/pull/88", "TODO"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                skill.validate_draft({"이력서": text}, writer.REPORTS)
        for text in ("https://code.example.com/hong", "Z03 구역", "P3 등급", "실험 결과를 노트에 적었습니다"):
            skill.validate_draft({"이력서": text}, writer.REPORTS)
        skill.validate_draft({"합류이유": "가" * 400}, writer.REPORTS)
        with self.assertRaises(ValueError):
            skill.validate_draft({"합류 이유": "가" * 401}, writer.REPORTS)

    def test_board_same_revision_and_pdf_only(self):
        result = self.generate()
        row = {"id": self.post["id"], "company": "예시", "role": self.post["직무"], "ready": True,
               "body": self.docs, "files": {"이력서": "cv.pdf"}, "alt": ["w123"]}
        old = copy.deepcopy(row)
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            (folder / "cv.pdf").write_bytes(b"version1")
            checks = {"원고버전": result["원고버전"], "검사": [
                {"문서": "이력서", "sha256": hashlib.sha256(b"version1").hexdigest()}]}
            board.attach(row, result, checks=checks, board_dir=folder)
            self.assertEqual({k: row[k] for k in old}, old)
            (folder / "cv.pdf").write_bytes(b"version2")
            with self.assertRaisesRegex(ValueError, "검사한 파일"):
                board.attach(row, result, checks=checks, board_dir=folder)
        for changes in ({"id": "g21"}, {"sentAt": "접수"}, {"role": "PM"}, {"body": {"이력서": "변경"}}):
            with self.subTest(change=changes), self.assertRaises(ValueError):
                board.attach({**row, **changes}, result)
        result["원고"] = {"이력서": "검토 후 변경"}
        with self.assertRaises(ValueError):
            board.attach(row, result)

    def test_wrong_project_is_judged_by_profile_names_and_aliases(self):
        for heading, ok in (("산책로", True), ("가나상사 영업관리", False), ("가나상사", False), ("소개", True)):
            with self.subTest(heading=heading):
                resume = self.docs["이력서"].replace("## 산책로", "## " + heading)
                if ok:
                    skill.validate_review(copy.deepcopy(self.review), self.post, resume, self.bank)
                else:
                    with self.assertRaisesRegex(ValueError, "프로젝트가 다릅니다"):
                        skill.validate_review(copy.deepcopy(self.review), self.post, resume, self.bank)

    def test_board_roundtrip_html_and_concurrent_edit(self):
        data = {"items": [{"id": "s1", "company": "</script><bad>", "alt": ["g23"]}]}
        html = board.render(data)
        self.assertNotIn("</script><bad>", html)
        self.assertIn("맞춤 근거", html)
        self.assertIn('const names={...{"P": "산책로", "T": "모임장부", "K": "가나상사", '
                      '"E": "새싹과정", "X": "실험노트"},...r.evidenceNames};', html)
        self.assertNotIn("__EXPERIENCES__", html)
        self.assertEqual(data, board.read_board(html))
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "검토표.html"
            path.write_text("다른 변경")
            with self.assertRaises(ValueError):
                board.publish(path, data, html)
            self.assertEqual(path.read_text(), "다른 변경")


if __name__ == "__main__":
    unittest.main()
