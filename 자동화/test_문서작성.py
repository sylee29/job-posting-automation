import 시험환경  # 가장 먼저: 가상 프로필과 임시 자료를 준비한다.

import json
import unittest
from unittest.mock import patch

import 문서작성 as writer


class DocumentTest(unittest.TestCase):
    def test_multiple_text_blocks_and_incomplete_output(self):
        events = [
            {"type": "assistant", "message": {"content": [{"type": "text", "text": '{"문서":"앞'}]}},
            {"type": "assistant", "message": {"content": [{"type": "text", "text": '뒤"}'}]}},
            {"type": "result", "modelUsage": {writer.MODEL: {}}, "stop_reason": "end_turn", "result": '뒤"}'},
        ]
        def stream(rows):
            return "\n".join(json.dumps(row) for row in rows)
        self.assertEqual(writer.parse_result(stream(events), "작성"), {"문서": "앞뒤"})
        with self.assertRaises(ValueError):
            writer.parse_result(stream(events[1:]), "작성")
        with self.assertRaises(RuntimeError):
            writer.parse_result(stream(events[:-1]), "작성")

    def test_experience_bank_must_cover_every_used_experience(self):
        bank = 시험환경.BASE / "경험문장.md"
        self.addCleanup(bank.write_text, 시험환경.BANK, encoding="utf-8")
        writer.sources(["자기소개서"])
        cases = [
            # 제목에 코드가 없으면 그 경험이 통째로 빠진다.
            (시험환경.BANK.replace("## T 모임장부", "## 모임장부"), "‘## T 모임장부’ 꼴로 시작하는 섹션이 없습니다"),
            # 꼬리표가 없는 줄은 근거 번호로 읽히지 않는다.
            (시험환경.BANK.replace("P02 [화면] ", "P02 "), "P02 줄이 ‘P01 \\[꼬리표\\] 문장’ 꼴이 아니어서"),
            (시험환경.BANK.replace("K01 [거래처] ", "- "), "‘## K 가나상사’ 섹션에 ‘K01 \\[꼬리표\\] 문장’ 꼴의 줄이 없습니다"),
        ]
        for text, message in cases:
            with self.subTest(message=message):
                bank.write_text(text, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "경험문장.md를 프로필의 경험과 맞추세요 — .*" + message):
                    writer.sources(["자기소개서"])
        # 쓰지 않는 경험(X)은 섹션이 없어도 된다. 문장 내용은 오류 문구에 나오지 않는다.
        bank.write_text(시험환경.BANK.replace("## X 실험노트", "## 실험노트").replace("P02 [화면] ", "P02 "), encoding="utf-8")
        with self.assertRaises(ValueError) as caught:
            writer.sources(["자기소개서"])
        self.assertNotIn("실험노트", str(caught.exception))
        self.assertNotIn("지나온 길", str(caught.exception))

    def test_cover_letter(self):
        for notice in ("필수", "선택", "명시"):
            with self.subTest(notice=notice):
                job = {"문서": ["이력서"], "자기소개서": notice, "자료": "자소서 접수"}
                self.assertEqual(writer.documents(job), ["이력서", "자기소개서"])
                job["문서"].append("자기소개서")
                self.assertEqual(writer.documents(job), ["이력서", "자기소개서"])

    def test_no_extra_cover_for_questions(self):
        for notice in ("미접수", "미기재", "미확인"):
            job = {"문서": ["지정문항", "합류이유"], "자기소개서": notice, "자료": "질문"}
            self.assertEqual(writer.documents(job), ["지정문항", "합류이유"])
            job["문서"].append("자기소개서")
            with self.assertRaises(ValueError):
                writer.documents(job)

    def test_current_sources(self):
        refs = writer.sources(["자기소개서"])
        self.assertIn("산책로", refs["마스터 자기소개서"])
        self.assertNotIn("편집 메모", refs["마스터 자기소개서"])
        self.assertIn("서법 보존", refs["한국어 윤문 규칙"])
        # 프로필에서 사용을 끈 경험의 묶음은 보내지 않고, 교육처럼 이력서 제목이 없는 경험은 보낸다.
        self.assertNotIn("실험노트", str(refs["경험"]))
        self.assertIn("E01 [교육]", str(refs["경험"]))
        self.assertIn("기타 이력", str(refs["경험"]))

    def test_missing_personal_files_point_to_the_examples(self):
        from pathlib import Path
        with patch.object(writer, "BASE", Path("/nonexistent/prep")):
            with self.assertRaisesRegex(ValueError, "마스터_자기소개서.예시.md를 복사"):
                writer.sources(["자기소개서"])
        with patch.object(writer.tailor, "CONTRIBUTIONS", Path("/nonexistent/기여기록.md")):
            with self.assertRaisesRegex(ValueError, "기여기록.예시.md를 복사"):
                writer.sources(["자기소개서"])

    def test_only_the_style_guide_leaves_the_private_notes(self):
        refs = writer.sources(["자기소개서"])
        self.assertIn("느낀 불편", refs["지원자가 정한 글 기준"])
        for heading in ("인터뷰에서 확인한 맥락", "모델과 승인"):
            self.assertIn(heading, (writer.BASE / "사용자선호.md").read_text(encoding="utf-8"))
            self.assertNotIn(heading, str(refs))

    def test_report_does_not_include_private_material(self):
        self.assertEqual(list(writer.sources(["회사조사", "리포트"])), ["한국어 윤문 규칙"])
        job = {"문서": ["회사조사"], "자료": "회사 정보", "자기소개서": "선택"}
        self.assertEqual(writer.run(job, check=True)["문서"], ["회사조사"])

    @patch.object(writer, "ask")
    def test_check_is_offline_and_contact_is_blocked(self, ask):
        job = {"문서": ["이력서"], "자료": "공고", "자기소개서": "선택"}
        self.assertEqual(writer.run(job, check=True)["문서"], ["이력서", "자기소개서"])
        job["자료"] = "applicant@example.test"
        with self.assertRaises(ValueError):
            writer.run(job)
        ask.assert_not_called()

    @patch.object(writer, "ask")
    def test_independent_review_before_final_check(self, ask):
        job = {"자료": "회사와 직무", "자기소개서": "선택"}
        draft = {"자기소개서": "테스트원고" * 200}
        ask.side_effect = [draft, {"자기소개서": "의견"}]
        result = writer.run(job)
        self.assertEqual(result["상태"], "Codex 최종 확인 대기")
        self.assertEqual([args[0] for args, _ in ask.call_args_list], ["작성", "검토"])
        for args, _ in ask.call_args_list:
            self.assertIn("마스터 자기소개서", args[1])
            self.assertIn("한국어 윤문 규칙", args[1])
        self.assertIn("테스트원고", ask.call_args.args[1])
        ask.side_effect = [draft, {}]
        with self.assertRaises(ValueError):
            writer.run(job)

    def test_cover_count_uses_body_with_spaces(self):
        text = "# 제목\r\n\n  ## 소제목 \n**한글** 세 글자\n\n다음 줄  "
        self.assertEqual(writer.cover_length(text), len("한글 세 글자다음 줄"))
        self.assertEqual(writer.cover_length("가"), 1)

    @patch.object(writer, "ask")
    def test_inclusive_cover_range(self, ask):
        for size in (1000, 1400):
            ask.reset_mock()
            ask.side_effect = [{"자기소개서": "## 제목\n" + "가" * size}, {"자기소개서": "검토"}]
            result = writer.run({"자료": "공고", "자기소개서": "필수"})
            self.assertEqual(result["자기소개서 본문 글자 수"], size)
            self.assertEqual(ask.call_count, 2)
            for args, _ in ask.call_args_list:
                self.assertIn("1,000~1,400자", args[1])

    @patch.object(writer, "ask")
    def test_only_short_or_long_cover_is_rewritten_then_reviewed(self, ask):
        for size in (999, 1401):
            ask.reset_mock()
            job = {"문서": ["이력서"], "자료": "공고", "자기소개서": "명시"}
            ask.side_effect = [
                {"이력서": "원래 이력서", "자기소개서": "## 소제목\n" + "가" * size},
                {"자기소개서": "나" * 1100},
                {"이력서": "검토", "자기소개서": "검토"},
            ]
            result = writer.run(job)
            self.assertEqual(result["원고"]["이력서"], "원래 이력서")
            self.assertEqual(result["자기소개서 본문 글자 수"], 1100)
            self.assertEqual([args[0] for args, _ in ask.call_args_list], ["작성", "자기소개서 분량 수정", "검토"])
            self.assertIn("나" * 1100, ask.call_args.args[1])
            self.assertNotIn("가" * size, ask.call_args.args[1])

    @patch.object(writer, "ask")
    def test_length_failure_stops_before_review(self, ask):
        ask.side_effect = [{"자기소개서": "짧음"}, {"자기소개서": "가" * 1401}]
        with self.assertRaisesRegex(ValueError, "1,401자"):
            writer.run({"자료": "공고", "자기소개서": "필수"})
        self.assertEqual(ask.call_count, 2)

    @patch.object(writer, "ask")
    def test_posting_limits_and_separate_questions(self, ask):
        job = {"자료": "자소서 800자 이하", "자기소개서": "필수", "자기소개서 글자수": {"최대": 800}}
        ask.side_effect = [{"자기소개서": "가" * 797}, {"자기소개서": "검토"}]
        self.assertEqual(writer.run(job)["자기소개서 본문 글자 수"], 797)
        self.assertEqual(writer.cover_limits({"자기소개서 글자수": {"최대": 1200}}), (1000, 1200))
        self.assertEqual(writer.cover_limits({"자기소개서 글자수": {"최소": 1500}}), (1500, None))
        for invalid in ({"최소": 10, "최대": 8}, {"최대": 0}, {"최대": True}, {"상한": 800}, 800):
            with self.assertRaises(ValueError):
                writer.run({**job, "자기소개서 글자수": invalid}, check=True)
        short = {"문서": ["합류이유"], "자료": "400자 이내", "자기소개서": "미기재"}
        ask.side_effect = [{"합류이유": "지원 이유"}, {"합류이유": "검토"}]
        self.assertNotIn("자기소개서 분량", writer.run(short))

    @patch.object(writer.subprocess, "Popen")
    def test_model_pin_and_no_fallback(self, popen):
        proc = popen.return_value.__enter__.return_value
        proc.returncode = 0
        # 단계마다 프로필에 적은 모델과 effort만 쓴다. 분량 수정은 작성 단계의 설정을 따른다.
        for stage, model, effort in (
            ("작성", "claude-opus-5-6", "max"),
            ("자기소개서 분량 수정", "claude-opus-5-6", "max"),
            ("검토", "claude-sonnet-5-6", "high"),
            (writer.FINAL_STAGE, "claude-fable-5-2", "medium"),
        ):
            self.assertEqual((writer.model_for(stage), writer.effort_for(stage)), (model, effort))
            for used in (model, "wrong-model"):
                response = {"modelUsage": {used: {}}, "stop_reason": "end_turn", "result": '{"doc":"ok"}'}
                proc.communicate.return_value = (json.dumps(response), "")
                if used == "wrong-model":
                    with self.assertRaises(RuntimeError):
                        writer.ask(stage, "test")
                else:
                    receipt = {}
                    with patch.object(writer.runner, "log") as log:
                        self.assertEqual(writer.ask(stage, "test", receipt=receipt), {"doc": "ok"})
                    self.assertEqual(receipt, {"모델": model, "effort": effort})
                    self.assertEqual(log.call_args.kwargs["effort"], effort)
                cmd = popen.call_args.args[0]
                self.assertEqual(cmd[cmd.index("--model") + 1], model)
                self.assertEqual(cmd[cmd.index("--effort") + 1], effort)
                self.assertNotIn("--fallback-model", cmd)
                self.assertEqual(cmd[cmd.index("--tools") + 1], "")
