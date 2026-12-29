import 시험환경  # 가장 먼저: 가상 프로필과 임시 자료를 준비한다.

import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import 공고필터 as filt
import 검토표반영 as board
import 복구점검
import 지원이력
import 프로필


class RecoveryCheckTest(unittest.TestCase):
    """실파일이 없는 임시 저장소에서 새 사용자가 처음 보게 되는 안내를 확인한다."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for name in (*복구점검.FILES, "자동화/최종검수.py"):
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text("자리표시\n", encoding="utf-8")
        self.results = self.root / "자동화" / "결과"
        self.results.mkdir()
        self.receipts = self.root / "지원" / "접수기록.csv"
        self.receipts.write_text(시험환경.RECEIPT_HEADER, encoding="utf-8")
        self.resume = self.root / "기본이력서.pdf"
        self.resume.write_text("자리표시\n", encoding="utf-8")
        self.tools = {"claude", "uv", "pdftotext", "pdftoppm", "ego-browser"}
        for patcher in (
            patch.object(복구점검, "ROOT", self.root),
            patch.object(filt, "RESULTS", self.results),
            patch.object(filt, "RECEIPTS", self.receipts),
            patch.object(지원이력, "REPORT", self.receipts.with_name("지원이력.md")),
            patch.dict(프로필.current(), {"기본 이력서": self.resume}),
            patch.object(복구점검.shutil, "which", lambda exe: "/bin/" + exe if exe in self.tools else None),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        지원이력.REPORT.write_text(지원이력.render(), encoding="utf-8")

    def run_check(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            복구점검.inspect()
        return out.getvalue()

    def test_new_repository_passes_before_the_first_run(self):
        self.assertFalse((self.results / filt.CACHE).exists())
        out = self.run_check()
        self.assertIn("첫 실행 전 · 직무자료가 있는 검토표가 아직 없습니다.", out)
        self.assertTrue(out.endswith("입력 검사 통과 · 외부 모델 호출, 로그인, 업로드, 제출, 예약 변경 없음\n"))
        self.assertNotIn("주의", out)

    def test_missing_browser_tool_is_a_warning_that_points_to_cached(self):
        self.tools.discard("ego-browser")
        out = self.run_check()
        self.assertRegex(out, r"주의 · 브라우저 도구\(ego-browser\) 명령이 없습니다.*--cached")
        self.assertIn("입력 검사 통과", out)

    def test_everything_missing_is_listed_at_once(self):
        (self.root / "HANDOFF.예시.md").write_text("예시\n", encoding="utf-8")
        (self.root / "HANDOFF.md").unlink()
        (self.root / "자동화/지원준비/글기준.md").unlink()
        self.resume.unlink()
        지원이력.REPORT.unlink()
        self.tools -= {"claude", "pdftoppm"}
        with self.assertRaises(ValueError) as caught:
            self.run_check()
        message = str(caught.exception)
        self.assertTrue(message.startswith("빠진 것 6가지\n"))
        self.assertIn("- 지원 이력표 없음 · python3 -B 자동화/지원이력.py --save로 만드세요.", message)
        self.assertIn("- 필수 자료 누락 HANDOFF.md · 같은 폴더의 HANDOFF.예시.md 파일을 복사해 채우세요.", message)
        self.assertIn("- 필수 자료 누락 자동화/지원준비/글기준.md", message)
        self.assertIn("기본이력서.pdf · 프로필의 ‘기본 이력서’에 적은 경로", message)
        self.assertIn("- 도구 누락 claude · 글 쓰는 모델 호출에 씁니다.", message)
        self.assertIn("- 도구 누락 pdftoppm · PDF 미리보기에 씁니다.", message)

    def test_board_item_without_research_files_is_named(self):
        run = self.results / "2026-12-29"
        (run / "직무자료" / "w910001").mkdir(parents=True)
        rows = [{"id": "w910001", "company": "가상레터", "role": "웹 개발", "detail": "x"},
                {"id": "w910007", "company": "가상오디오", "role": "서비스 기획", "detail": "x"}]
        (run / "검토표.html").write_text(board.render({"items": rows}), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, r"2026-12-29/후보목록\.csv가 없습니다\. python3 -B 자동화/공고검토\.py 자동화/결과/2026-12-29"):
            self.run_check()
        (run / "후보목록.csv").write_text("ID\nw910001\n", encoding="utf-8-sig")
        with self.assertRaisesRegex(ValueError, "items에 있지만 직무자료 폴더가 없는 공고 — w910007.*rows"):
            self.run_check()
        (run / "직무자료" / "w910007").mkdir()
        with self.assertRaisesRegex(ValueError, "후보목록에만 있는 공고 없음, 검토표에만 있는 공고 w910007.*공고검토.py"):
            self.run_check()


if __name__ == "__main__":
    unittest.main()
