import 시험환경  # 가장 먼저: 가상 프로필과 임시 자료를 준비한다.

import csv
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import 직무재검토
from 직무재검토 import QUERIES, needs_review, shortlist


class ReviewTest(unittest.TestCase):
    def test_both_product_and_implementation(self):
        self.assertEqual(QUERIES, tuple(시험환경.PROFILE["검색어"]))
        for name in QUERIES:
            with self.subTest(name=name):
                self.assertTrue(needs_review(name))
        for name in ["바이브코딩 PO", "AI 상품 기획", "MD 업무 자동화 개발자",
                     "AI / Web 서비스 개발자", "보안 제품 기획", "AI 플랫폼 기획자"]:
            self.assertTrue(needs_review(name))
        for name in ["AI 패션 상품기획 MD", "브랜드 상품기획 AMD", "온라인 상품 소싱"]:
            self.assertFalse(needs_review(name))

    def test_history_checks_other_roles_without_reviving_passes(self):
        rules = Mock()
        rules.applied_company.side_effect = lambda x: x["company"] == "기지원"
        rules.match.side_effect = lambda x: x["id"] == "j4444"
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "검색목록.csv"
            with p.open("w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f)
                w.writerow(["회사", "직무·검색 제목", "표시 지역", "원문"])
                for k, c, role in [(1111,"보기회사","상품 기획"), (2222,"㈜보기회사","FDE"),
                                   (3333,"기지원","AI 개발자"), (4444,"기타","AI PM"),
                                   (5555,"다른회사","상품 기획"), (6666,"보기회사","상품 기획 MD")]:
                    w.writerow([c,role,"서울",f"https://www.jobkorea.co.kr/Recruit/GI_Read/{k}"])
                w.writerow(["보기회사", "AI Agent 개발", "서울", "https://groupby.kr/positions/7777"])
            self.assertEqual([r["id"] for r in shortlist([p,p],rules)],["j1111","j2222","g7777"])
            # 프로필에서 뺀 플랫폼의 검색 기록은 다시 올리지 않는다.
            with patch.object(직무재검토, "ACTIVE", {"j"}):
                self.assertEqual([r["id"] for r in shortlist([p],rules)],["j1111","j2222"])

    def test_empty_patterns_match_nothing_and_always_pattern_stands_alone(self):
        never = 직무재검토.NEVER
        with patch.multiple(직무재검토, TECH=never, PLAN=never, BUILD=never, PRODUCT=never, ALWAYS=never):
            self.assertFalse(needs_review("AI 서비스 기획"))
        import re
        with patch.multiple(직무재검토, TECH=never, PLAN=never, BUILD=never, PRODUCT=never,
                            ALWAYS=re.compile("회계|경리", re.I)):
            self.assertTrue(needs_review("재무 회계 담당"))
            self.assertFalse(needs_review("AI 서비스 기획"))
