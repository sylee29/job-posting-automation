import 시험환경  # 가장 먼저: 가상 프로필과 임시 자료를 준비한다.

import copy
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import 문서작성 as writer
import 이력서검토 as check
import 조사자료
import 최종검수 as final
import 공고검토
import 본인확정
import 지원서정리
import 검토표반영
import 직무별실행


class LetterAutomationTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.id = "s900003"
        self.packet = self.root / "직무자료" / self.id
        self.packet.mkdir(parents=True)
        url = "https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx=900003"
        post = dict(
            id=self.id,
            url=url,
            회사="검증용기업",
            직무="프로덕트 엔지니어",
            근무지="서울",
            마감="상시",
            제출안내="이력서 및 자기소개서",
            제출형식="사람인",
            지원제목="테스트",
            고용형태="정규직",
        )
        self.target = self.root / "집필" / "자기소개서" / self.id
        spec = dict(자료=post, 문서=["이력서"], 자기소개서="선택")
        (self.packet / "입력.json").write_text(json.dumps(spec, ensure_ascii=False))
        (self.packet / "공고전문.md").write_text(
            url + "\n완료 기준 정의와 경로 요약 확인"
        )
        (self.packet / "직무분석.md").write_text(self.id + " 요약 화면" + 시험환경.ANALYSIS)
        company = "# 검증용기업 2026-12-21\n" + "".join(
            f"## {s}\n점검 자료\n" for s in 조사자료.SECTIONS
        )
        (self.packet / "회사조사.md").write_text(
            company + "[공식](https://example.org)\n"
        )
        self.job = 조사자료.read(self.packet)
        self.body = (
            "기록 화면에 지나온 길과 걸린 시간을 함께 보여 주었습니다. "
            + "기능을 살폈습니다. " * 94
        )
        self.answer = {"자기소개서": self.body}
        self.review = {
            "자기소개서": "역할 확인",
            "수정필요": False,
            "맞춤검토": {
                "강조": [
                    dict(
                        구분="업무",
                        요건="경로 요약 확인",
                        근거="P02",
                        인용="지나온 길과 걸린 시간을 함께 보여 주었습니다",
                        이유="같은 동작",
                    )
                ],
                "공백": "운영 수치 미확인",
            },
        }
        self.verdict = dict(
            통과=True, 의견="직접 기여와 실제 검증 범위가 맞습니다.", 교정=[]
        )

    def generate(self):
        with patch.object(
            writer, "ask", side_effect=[self.answer, copy.deepcopy(self.review)]
        ) as ask:
            result = writer.run(self.job, auto=True)
        self.assertEqual(result["상태"], writer.PENDING_FINAL)
        draft_prompt, review_prompt = [call.args[1] for call in ask.call_args_list]
        self.assertIn("한국어 윤문 규칙", draft_prompt)
        self.assertIn('"지원자가 정한 글 기준"', draft_prompt)
        # 독립 검토에는 간결한 문안 검토 규칙만 보낸다. 이력서용 검토 규칙과 윤문 규칙은 보내지 않는다.
        self.assertTrue(review_prompt.startswith(check.rules("문안검토") + "\n"))
        self.assertNotIn(check.rules("검토"), review_prompt)
        self.assertNotIn('"한국어 윤문 규칙"', review_prompt)
        self.assertNotIn('"자기소개서 분량"', review_prompt)
        self.assertNotIn("대체 문장 또는 검토 결과", review_prompt)
        self.assertIn(self.body, review_prompt)
        self.assertEqual(result["전달기록"]["작성"], {**result["전달기록"]["작성"], "모델": "claude-opus-5-6", "effort": "max"})
        self.assertEqual(result["전달기록"]["검토"], {**result["전달기록"]["검토"], "모델": "claude-sonnet-5-6", "effort": "high"})
        self.assertEqual((result["모델"], result["effort"], result["최종검수모델"]), ("claude-opus-5-6", "max", "claude-fable-5-2"))
        self.assertEqual(set(result["맞춤검토"]), {"강조", "공백", "경험"})
        for call in ask.call_args_list:
            self.assertIn("마스터 자기소개서", call.args[1])
            self.assertNotIn("편집 메모", call.args[1])
        self.assertEqual(result["문서"], ["자기소개서"])
        writer.save_local(result, self.target)
        return result

    final_model = writer.FINAL_MODEL

    def final_answer(self, stage, prompt, *, receipt):
        self.assertEqual(stage, writer.FINAL_STAGE)
        self.assertIn(self.review["자기소개서"], prompt)
        self.assertIn(self.body, prompt)
        self.assertIn("마스터 자기소개서", prompt)
        self.assertIn('"지원자가 정한 글 기준"', prompt)
        for k in 조사자료.FILES:
            self.assertIn(json.dumps(self.job["자료"][k], ensure_ascii=False), prompt)
        receipt.update(모델=self.final_model, effort=writer.FINAL_EFFORT)
        return self.verdict

    def test_base_resume_is_never_generated_in_auto(self):
        job = dict(self.job, 자기소개서="미기재")
        with patch.object(writer, "ask") as ask:
            out = writer.run(job, auto=True)
            self.assertEqual(out["문서"], [])
            self.assertEqual(out["상태"], "기본 이력서 유지")
            ask.assert_not_called()
        self.assertEqual(
            writer.documents(dict(job, 합류이유="필수"), auto=True), ["합류이유"]
        )
        self.assertEqual(
            writer.documents(dict(job, **{"검토용 자기소개서": True}), auto=True),
            ["자기소개서"],
        )
        self.assertEqual(
            writer.documents(
                dict(job, 자기소개서="미접수", **{"검토용 자기소개서": True}), auto=True
            ),
            [],
        )
        self.assertEqual(writer.documents(job), ["이력서"])
        row = dict(
            id=self.id,
            url=job["자료"]["url"],
            company="검증용기업",
            role="프로덕트 엔지니어",
        )
        (self.root / "검토표.html").write_text(검토표반영.render(dict(items=[row])))
        (self.packet / "입력.json").write_text(json.dumps(job))
        with patch.object(직무별실행.subprocess, "run") as cmd:
            self.assertEqual(
                next(직무별실행.execute(self.root, check_only=False))["상태"],
                "기본 이력서 유지",
            )
            cmd.assert_not_called()

    def test_compact_review_resumes_without_rewriting_or_requesting_interview(self):
        cp = self.root / "대기.json"
        job = dict(self.job, 문서=["이력서", "지정문항"], 합류이유="필수")
        draft = dict(self.answer, 지정문항="실제 사전인터뷰에 대한 답변입니다.", 합류이유="기여할 수 있는 일입니다.")
        review = dict(self.review, 지정문항="이상 없음", 합류이유="이상 없음")
        with patch.object(writer, "ask", side_effect=[draft, TimeoutError()]):
            with self.assertRaises(TimeoutError):
                writer.run(job, auto=True, checkpoint=cp)
        saved = cp.read_bytes()
        with patch.object(writer, "ask", return_value=review) as ask:
            plan = writer.run(job, auto=True, check=True, checkpoint=cp)
            self.assertEqual(plan["독립검토설정"], {"모델": "claude-sonnet-5-6", "effort": "high"})
            ask.assert_not_called()
            result = writer.run(job, auto=True, checkpoint=cp)
            ask.assert_called_once()
            self.assertEqual(ask.call_args.args[0], "검토")
        self.assertEqual(cp.read_bytes(), saved)
        self.assertEqual(result["원고"], draft)
        self.assertNotIn("면접", result["맞춤검토"])
        self.assertEqual(result["전달기록"]["검토"]["effort"], "high")
        self.assertEqual(result["전달기록"]["작성"]["effort"], "max")

    def test_final_review_uses_only_the_pinned_model(self):
        with patch.object(writer.subprocess, "Popen") as popen:
            proc = popen.return_value.__enter__.return_value
            proc.returncode = 0
            for model in (writer.FINAL_MODEL, writer.MODEL, writer.REVIEW_MODEL, "other"):
                event = dict(
                    type="result",
                    result='{"검수":true}',
                    modelUsage={model: {}},
                    stop_reason="end_turn",
                )
                proc.communicate.return_value = (json.dumps(event), "")
                receipt = {}
                if model == writer.FINAL_MODEL:
                    writer.ask(writer.FINAL_STAGE, "표본", receipt=receipt)
                    self.assertEqual(receipt, dict(모델="claude-fable-5-2", effort="medium"))
                else:
                    with self.assertRaises(RuntimeError):
                        writer.ask(writer.FINAL_STAGE, "표본")
                args = popen.call_args.args[0]
                self.assertEqual(args[args.index("--model") + 1], writer.FINAL_MODEL)
                self.assertEqual(args[args.index("--effort") + 1], "medium")
                self.assertNotIn("--fallback-model", args)

    def test_reviewed_text_and_no_unreviewed_resume(self):
        original = self.generate()
        self.verdict["교정"] = [
            dict(문서="자기소개서", 기존="기록 화면에", 교정="산책 직후에")
        ]
        with patch.object(writer, "ask", side_effect=self.final_answer) as ask:
            doc = final.run(self.packet, self.target)
            self.assertEqual(final.run(self.packet, self.target), doc)
            ask.assert_called_once()
        self.assertEqual(doc["최종검수"]["검수대상"], original["원고버전"])
        self.assertNotEqual(doc["원고버전"], original["원고버전"])
        out = 지원서정리.finish(self.packet, self.target)
        report = (out / "검토.md").read_text()
        self.assertNotIn("## 면접 준비", report)
        self.assertIn("## Fable 5.2 medium 최종 검수", report)
        self.assertIn("## 독립 검토 · Sonnet 5.6 high", report)
        self.assertFalse((out / "이력서.md").exists())
        self.assertIn("산책 직후에", (out / "사람인_입력본.txt").read_text())
        self.assertFalse(json.loads((out / "최종대조.json").read_text())["제출"])
        self.assertEqual(json.loads((self.target / "결과.json").read_text()), original)
        for k, v in [
            ("모델", "other"),
            ("모델", writer.MODEL),
            ("effort", "max"),
            ("통과", False),
            ("원고버전", "다름"),
        ]:
            changed = copy.deepcopy(doc)
            changed["최종검수"][k] = v
            with self.assertRaises(ValueError):
                final.validate(self.job, changed, final=True)

    def test_wrong_effort_or_evidence_stops_before_final_review(self):
        doc = self.generate()
        for path, value in (
            (("전달기록", "검토", "effort"), "max"),
            (("전달기록", "작성", "effort"), "high"),
            (("전달기록", "검토", "모델"), writer.MODEL),
            (("맞춤검토", "강조", 0, "근거"), "P999"),
            (("맞춤검토", "강조", 0, "인용"), "본문에서 찾을 수 없는 검증 실패 예시"),
            (("맞춤검토", "공백"), ""),
        ):
            changed = copy.deepcopy(doc)
            field = changed
            for part in path[:-1]:
                field = field[part]
            field[path[-1]] = value
            with self.subTest(path=path), patch.object(writer, "ask") as ask:
                with self.assertRaises(ValueError):
                    final.review(self.job, changed)
                ask.assert_not_called()

    def test_edit_note_is_scoped_to_this_review(self):
        original = self.generate()
        request = "시험 프로필의 전후 수치와 확인 조건을 남겨 주세요."
        job = dict(self.job, 교정요청=request)
        with patch.object(writer, "ask", side_effect=self.final_answer) as ask:
            doc = final.review(job, original)
            self.assertIn(request, ask.call_args.args[1])
        self.assertNotIn(request, doc["원고"]["자기소개서"])
        with self.assertRaisesRegex(ValueError, "교정 요청"):
            final.validate(self.job, doc, final=True)
        with patch.object(writer, "ask") as ask:
            with self.assertRaises(ValueError):
                final.review(dict(self.job, 교정요청="a@example.org"), original)
            ask.assert_not_called()

    def test_failure_holds_and_reuses_draft(self):
        self.generate()
        with patch.object(writer, "ask", side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                final.run(self.packet, self.target)
        self.assertTrue((self.target / "결과.json").is_file())
        self.assertFalse((self.target / "최종검수.json").exists())
        with self.assertRaises(ValueError):
            지원서정리.finish(self.packet, self.target, "수동 의견")
        self.verdict["통과"] = False
        with patch.object(writer, "ask", side_effect=self.final_answer) as ask:
            with self.assertRaisesRegex(ValueError, "수정 요청"):
                final.run(self.packet, self.target)
            ask.assert_called_once()
        with self.assertRaises(ValueError):
            지원서정리.finish(self.packet, self.target, "임의 승인")
        self.assertFalse((self.root / "최종본").exists())

    def test_stale_master_and_new_pass_block_final(self):
        doc = self.generate()
        with patch.object(writer, "ask") as ask:
            with patch("공고필터.load_exclusions") as filt:
                filt.return_value.match.return_value = {"reason": "지원 완료 표시"}
                with self.assertRaises(ValueError):
                    final.review(self.job, doc)
            doc["마스터버전"] = "변경됨"
            with self.assertRaises(ValueError):
                final.review(self.job, doc)
            ask.assert_not_called()

    def approve(self):
        self.generate()
        with patch.object(writer, "ask", side_effect=self.final_answer):
            result = final.run(self.packet, self.target)
        지원서정리.finish(self.packet, self.target)
        return result

    def board(self, **extra):
        row = dict(
            id=self.id, url=self.job["자료"]["url"], company="검증용기업", role="프로덕트 엔지니어",
            platform="사람인", area="서울", day="", deadline="상시", kind="우선 검토", other=[],
        )
        path = self.root / "검토표.html"
        path.write_text(검토표반영.render(dict(items=[{**row, **extra}])))
        return path

    def refresh(self):
        공고검토.refresh(self.root)
        return 검토표반영.read_board((self.root / "검토표.html").read_text())["items"][0]

    def test_wording_edit_survives_new_material_and_is_never_padded(self):
        original = self.generate()
        (self.packet / "직무분석.md").write_text(self.id + " 저장 화면. 마감일이 바뀌었다." + 시험환경.ANALYSIS)
        self.job = 조사자료.read(self.packet)
        cut = [dict(문서="자기소개서", 기존="보여 주었습니다. " + "기능을 살폈습니다. " * 20, 교정="보여 주었습니다. ")]
        with patch.object(writer, "ask", return_value=copy.deepcopy(self.review)) as ask:
            result = writer.run(self.job, auto=True, revision=(original, cut))
            self.assertEqual([c.args[0] for c in ask.call_args_list], ["검토"])
        self.assertLess(result["자기소개서 본문 글자 수"], 1000)
        self.assertEqual(result["편집기록"]["작성자료"], original["조사자료"])
        self.assertNotEqual(result["조사자료"], original["조사자료"])
        self.body = result["원고"]["자기소개서"]
        with patch.object(writer, "ask", side_effect=self.final_answer) as ask:
            approved = final.review(self.job, result)
            self.assertIn("늘리거나 줄이지 않는다", ask.call_args.args[1])
        self.assertEqual(approved["상태"], writer.FINAL_APPROVED)
        with patch.object(writer, "ask") as ask:
            limited = dict(self.job, **{"자기소개서 글자수": {"최대": 800}})
            with self.assertRaisesRegex(ValueError, "회사가 정한 분량"):
                writer.run(limited, auto=True, revision=(original, cut))
            other = dict(original, 공고키=["w1"])
            with self.assertRaisesRegex(ValueError, "편집 전 원고와 공고"):
                writer.run(self.job, auto=True, revision=(other, cut))
            ask.assert_not_called()

    def test_text_from_a_model_outside_the_profile_is_not_approved(self):
        result = self.approve()
        final.validate(self.job, result, final=True)
        self.assertEqual(writer.reviewer(result), "Sonnet 5.6 high")
        self.assertEqual(writer.final_reviewer(result), "Fable 5.2 medium")
        for stages, error in ((("작성",), "작성 모델"), (("검토",), "독립 검토 모델")):
            changed = copy.deepcopy(result)
            for stage in stages:
                changed["전달기록"][stage]["모델"] = "claude-opus-5-5"
            if stages == ("작성",):
                changed["모델"] = "claude-opus-5-5"
            with self.subTest(stages=stages), self.assertRaisesRegex(ValueError, error):
                final.validate(self.job, changed, final=True)
        for state in ("Fable 최종 검수 통과", writer.PENDING_FINAL):
            with self.assertRaises(ValueError):
                final.validate(self.job, dict(result, 상태=state), final=True)
        # 단계별 모델 기록이 없는 원고는 검수 대상으로 받지 않는다.
        unstamped = copy.deepcopy(json.loads((self.target / "결과.json").read_text()))
        unstamped["전달기록"]["검토"].pop("모델")
        with patch.object(writer, "ask") as ask:
            with self.assertRaisesRegex(ValueError, "독립 검토 모델"):
                final.review(self.job, unstamped)
            ask.assert_not_called()

    def test_owner_text_replaces_the_final_word_for_word(self):
        self.approve()
        self.board()
        self.assertEqual(self.refresh()["work"], "사용자 검토 대기")
        text = "길을 잃지 않도록\n\n기록 화면을 제가 다시 고쳤습니다.\n\n짧아도 그대로 냅니다."
        mine = self.root / "내 글.txt"
        mine.write_text(text)
        with patch.object(writer, "ask") as ask:
            packet, path, result = 본인확정.prepare(self.root, self.id, 본인확정.load([str(mine)]))
            본인확정.register(packet, path, result)
            row = self.refresh()
            ask.assert_not_called()
        self.assertEqual((path / "자기소개서.txt").read_text(), text + "\n")
        self.assertEqual(row["body"]["자기소개서"], "## " + text)
        self.assertEqual((row["work"], row["tailoring"]["강조"]), ("본인 확정", []))
        self.assertTrue(row["credits"].startswith("본인 확정"))
        self.assertIn("## 본인 확정", (path / "검토.md").read_text())
        old = next((path.parent / ".이전").iterdir())
        self.assertEqual((old / "자기소개서.md").read_text().strip(), self.body.strip())
        # 확정한 뒤 공고 자료가 바뀌어도 본인 글은 남고 알림만 붙는다.
        spec = json.loads((self.packet / "입력.json").read_text())
        spec["자료"]["마감"] = "2026-12-25"
        (self.packet / "입력.json").write_text(json.dumps(spec, ensure_ascii=False))
        self.assertIn("확정 뒤 공고 자료가 바뀜", self.refresh()["stateText"])
        changed = json.loads((path / "결과.json").read_text())
        changed["원고"]["자기소개서"] += "."
        with self.assertRaisesRegex(ValueError, "본인 확정 기록"):
            final.verify_stamp(changed)

    def test_owner_text_still_respects_hard_limits(self):
        self.board()
        docs = {"자기소개서": "## 제목\n\n" + "가" * 900}
        for bad in ("a@example.org", "Lab-Note 이야기"):
            with self.assertRaises(ValueError):
                본인확정.prepare(self.root, self.id, {"자기소개서": bad})
        with patch("공고필터.load_exclusions") as filt:
            filt.return_value.match.return_value = {"reason": "삭제 표시"}
            with self.assertRaisesRegex(ValueError, "제외 공고"):
                본인확정.prepare(self.root, self.id, docs)
        spec = json.loads((self.packet / "입력.json").read_text())
        (self.packet / "입력.json").write_text(json.dumps({**spec, "자기소개서 글자수": {"최대": 800}}))
        with self.assertRaisesRegex(ValueError, "회사가 정한 분량"):
            본인확정.prepare(self.root, self.id, docs)
        self.assertFalse((self.root / "최종본").exists())

    def test_board_shows_a_new_version_before_it_is_linked(self):
        self.approve()
        self.board()
        log = self.root / "수정본" / "새글" / "집필" / "자기소개서" / f".{self.id}.진행.jsonl"
        log.parent.mkdir(parents=True)
        log.write_text(json.dumps(dict(event="시작", stage="작성")) + "\n")
        done = (self.root / "최종본" / self.id / "최종대조.json").stat().st_mtime
        os.utime(log, (done + 60, done + 60))
        row = self.refresh()
        self.assertEqual((row["progress"], row["ready"]), ("작성 중", True))
        self.assertIn("새 판 ‘새글’ 작성 중", row["stateText"])
        os.utime(log, (done - 60, done - 60))
        row = self.refresh()
        self.assertNotIn("progress", row)
        self.assertNotIn("새 판", row["stateText"])
