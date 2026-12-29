import 시험환경  # 가장 먼저: 가상 프로필과 임시 자료를 준비한다.

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import 검토표반영 as board
import 프로필

CODE = Path(__file__).resolve().parent
EXAMPLES = CODE.parent / "docs" / "예시"


class CommandGuideTest(unittest.TestCase):
    """경로나 자료가 틀렸을 때 트레이스백 대신 무엇을 고칠지 한국어로 알리는지 본다."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.day = self.root / "자동화" / "결과" / "2026-12-29"
        self.day.mkdir(parents=True)

    def command(self, *args):
        done = subprocess.run([sys.executable, "-B", *map(str, args)], cwd=CODE, text=True, capture_output=True,
                              env={**os.environ, 프로필.ENV: str(시험환경.HOME / "프로필.json")}, timeout=60)
        self.assertNotIn("Traceback", done.stderr)
        return done

    def test_commands_explain_a_missing_board_instead_of_a_traceback(self):
        for script, label in (("직무별실행.py", "직무별 실행 확인 필요 — "), ("공고검토.py", "검토표 갱신 보류 — ")):
            for folder in (self.day, Path("2026-12-29")):
                with self.subTest(script=script, folder=folder):
                    done = self.command(script, folder)
                    self.assertEqual(done.returncode, 1)
                    self.assertIn(label, done.stderr)
                    self.assertIn("검토표.html 파일이 없습니다. 날짜만 적지 말고 날짜 폴더 경로", done.stderr)
                    self.assertIn("검토표반영.py", done.stderr)

    def test_search_log_with_other_columns_is_explained(self):
        log = self.day / "검색목록.csv"
        log.write_text("플랫폼,회사명,제목,URL\n원티드,가상레터,콘텐츠 마케터,https://www.wanted.co.kr/wd/910001\n",
                       encoding="utf-8-sig")
        done = self.command("직무재검토.py", "--results", self.day.parent)
        self.assertEqual(done.returncode, 1)
        self.assertIn("직무 재검토 확인 필요 — 2026-12-29/검색목록.csv 첫 줄에 필요한 열이 없습니다 — 원문, 회사, 공고 제목", done.stderr)
        self.assertIn("docs/예시/검색목록.csv", done.stderr)
        # 예시 파일의 열 이름이면 읽는다.
        log.write_text((EXAMPLES / "검색목록.csv").read_text(encoding="utf-8-sig"), encoding="utf-8-sig")
        done = self.command("직무재검토.py", "--results", self.day.parent)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertTrue(done.stdout.startswith("id,company,role,area,url"))

    def test_example_bundle_goes_from_filter_to_review_board(self):
        """docs/예시의 파일만으로 거르기 → 조사 파일 검사 → 검토표 만들기 → 검토표 갱신이 이어지는지 본다."""
        import shutil
        from unittest.mock import patch

        import 공고검토
        import 공고필터 as filt
        import 조사자료 as research
        import 직무별실행

        ledger = self.root / "지원" / "접수기록.csv"
        ledger.parent.mkdir()
        ledger.write_text(시험환경.RECEIPT_HEADER, encoding="utf-8")
        candidates = json.loads((EXAMPLES / "후보.json").read_text(encoding="utf-8"))
        self.assertEqual(filt.candidate_notes(candidates), [])
        shutil.copytree(EXAMPLES / "직무자료", self.day / "직무자료")
        packet = self.day / "직무자료" / "w910001"
        job = research.read(packet)
        research.verify(job["자료"])
        # 검토표가 출처 목록으로 읽는 줄은 ‘번호. [제목](주소)’로 끝나야 한다.
        sources = job["자료"]["회사조사"].split("\n## 출처\n")[1].strip().splitlines()
        self.assertEqual(len(sources), 3)
        for line in sources:
            self.assertRegex(line, r"^\d+\. \[.+?\]\(https?://[^\s]+\)$")
        data = json.loads((EXAMPLES / "검토표_자료.json").read_text(encoding="utf-8"))
        board.layout(data)
        with patch.object(filt, "RESULTS", self.day.parent), patch.object(filt, "RECEIPTS", ledger):
            kept, skipped = filt.load_exclusions().filter(candidates)
            self.assertEqual([r["id"] for r in kept], ["w910001", "s910003", "j910004"])
            self.assertEqual(skipped[0]["match"]["reason"], "MD 직무 제외")
            (self.day / "검토표.html").write_text(board.render(data), encoding="utf-8")
            selected = 공고검토.refresh(self.day)
            self.assertEqual([r["id"] for r in selected], ["w910001"])
            row = selected[0]
            self.assertIn("구매자용 배송 조회 화면", row["what"])
            self.assertIn("인터뷰 대상", row["caution"])
            self.assertEqual((row["applicationTitle"], row["deadline"], row["docs"]),
                             ("가상물류랩 제품 디자이너", "2027-01-20", ["자기소개서"]))
            listed = (self.day / "후보목록.csv").read_text(encoding="utf-8-sig").splitlines()
            self.assertTrue(listed[1].startswith("w910001,원티드,가상물류랩,제품 디자이너,"))
            checked = list(직무별실행.execute(self.day, check_only=True))
            self.assertEqual([(r["id"], r["상태"], r["작성계획"]) for r in checked],
                             [("w910001", "입력 대조 완료", ["자기소개서"])])
            # 조사 파일과 검토표가 어긋나면 어느 항목인지 알린다.
            spec = json.loads((packet / "입력.json").read_text(encoding="utf-8"))
            for change, message in (
                ({"직무": "프로덕트 디자이너"}, "검토표의 role와 입력.json의 직무가 글자까지 같아야"),
                ({"alt": []}, "검토표와 입력.json의 alt\\(같은 채용의 다른 공고 ID\\)가 글자까지"),
                ({"모집상태": "마감"}, "입력.json의 모집상태가 ‘마감’입니다"),
            ):
                with self.subTest(change=change):
                    (packet / "입력.json").write_text(
                        json.dumps({**spec, "자료": {**spec["자료"], **change}}, ensure_ascii=False), encoding="utf-8")
                    held = list(직무별실행.execute(self.day, check_only=True))[0]
                    self.assertEqual(held["상태"], "보류")
                    self.assertRegex(held["사유"], message)
            with self.assertRaisesRegex(ValueError, "w910001 조사한 직무와 기존 검토표가 다릅니다. 검토표와 입력.json에서 alt 값이"):
                (packet / "입력.json").write_text(
                    json.dumps({**spec, "자료": {**spec["자료"], "alt": []}}, ensure_ascii=False), encoding="utf-8")
                공고검토.refresh(self.day)

    def test_board_data_mistakes_name_the_item(self):
        good = json.loads((EXAMPLES / "검토표_자료.json").read_text(encoding="utf-8"))
        board.layout(good)

        def changed(**fields):
            return {**good, "items": [{**good["items"][0], **fields}, *good["items"][1:]]}

        def without(*keys):
            return {**good, "items": [{k: v for k, v in good["items"][0].items() if k not in keys}]}

        cases = [
            ({"공고": good["items"]}, "items\\(검토할 공고 목록\\)가 배열"),
            ({**good, "rows": [["원티드", "가상레터"]]}, "rows는 \\[플랫폼, 회사, 공고 제목, 게시일, 지역, 판단, 원문 주소\\] 일곱 칸"),
            ({k: v for k, v in good.items() if k != "notes"}, "notes는 \\[제목, 내용\\]"),
            ({**good, "stats": {"uploaded": 0}}, "stats.platform에는 같은 글자마다"),
            (without("ready", "other"), "items 1번째\\(w910001\\)에 필수 항목이 없습니다 — other, ready"),
            (changed(alt="s910006"), "items 1번째\\(w910001\\)의 alt 항목은 배열"),
            (changed(deadline=None), "deadline 항목은 문자열"),
            (changed(id="910001"), "id는 w, g, j, s 뒤에 공고 번호"),
            (changed(deadline="1월 20일"), "deadline은 YYYY-MM-DD나 \"상시\""),
            (changed(day="최초 발견"), "day\\(게시일\\)는 YYYY-MM-DD나"),
            (changed(other=["https://example.com"]), "other는 \\[표시 이름, 주소\\]"),
            (changed(ready=True), "ready는 처음에는 false"),
        ]
        for data, message in cases:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, "검토표 자료 확인 — .*" + message):
                board.layout(data)

    def test_new_board_data_problems_are_reported_before_anything_is_written(self):
        page = self.day / "새폴더" / "검토표.html"
        done = self.command("검토표반영.py", page, "--data", self.root / "없음.json")
        self.assertIn("검토표 반영 보류 — ", done.stderr)
        self.assertIn("없음.json 파일이 없습니다", done.stderr)
        bad = self.root / "자료.json"
        bad.write_text('{\n "items": [\n}', encoding="utf-8")
        self.assertIn("자료.json 3번째 줄의 JSON 형식", self.command("검토표반영.py", page, "--data", bad).stderr)
        bad.write_text(json.dumps({"items": []}), encoding="utf-8")
        self.assertIn("검토표 자료 확인 — rows는", self.command("검토표반영.py", page, "--data", bad).stderr)
        self.assertFalse(page.exists())


if __name__ == "__main__":
    unittest.main()
