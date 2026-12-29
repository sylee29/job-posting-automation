"""프로필의 검색어와, 게시 기간 밖에서 다시 확인할 공고를 출력한다."""
import argparse
import csv
from pathlib import Path
import re
import sys
import unicodedata

import 프로필
from 공고필터 import ACTIVE, company_names, excluded_role, job_id, load_exclusions

PROFILE = 프로필.current()
QUERIES = PROFILE["검색어"]
NEVER = re.compile(r"(?!)")
# 분야 낱말이 있는 기획 직무, 분야나 제품 낱말이 있는 구현 직무, 그리고 항상 패턴에 걸린 직무를 다시 본다.
TECH, PLAN, BUILD, PRODUCT, ALWAYS = (
    PROFILE["재검토 패턴"][name] or NEVER for name in ("분야", "기획", "구현", "제품", "항상"))


def needs_review(role, context=""):
    title = unicodedata.normalize("NFKC", role)
    if excluded_role({"role": title}):
        return False
    tech = TECH.search(title + " " + context)
    return bool((tech and PLAN.search(title))
                or (BUILD.search(title) and (tech or PRODUCT.search(title)))
                or ALWAYS.search(title))


# 검색목록.csv에서 읽는 열. 원문과 회사는 꼭 있어야 하고 제목과 지역은 두 이름 가운데 하나를 쓴다.
LOG_REQUIRED = ("원문", "회사")
LOG_TITLES = ("공고 제목", "직무·검색 제목")


def log_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fields = reader.fieldnames or []
        lacking = [k for k in LOG_REQUIRED if k not in fields]
        if not set(LOG_TITLES) & set(fields):
            lacking.append(LOG_TITLES[0])
        if lacking:
            raise ValueError(f"{path.parent.name}/{path.name} 첫 줄에 필요한 열이 없습니다 — " + ", ".join(lacking)
                             + ". 읽는 열은 원문(공고 주소), 회사, 공고 제목, 그리고 있으면 공고 ID와 지역입니다. "
                             "열 이름은 docs/예시/검색목록.csv의 첫 줄과 같게 씁니다.")
        return list(reader)


def shortlist(paths, exclusions):
    """제목이 모호한 같은 회사의 다른 제품 직무도 모아 비교한다."""
    candidates = {}
    companies = set()
    for path in paths:
        for row in log_rows(path):
            key = job_id(row["원문"]) or row.get("공고 ID")
            if not re.fullmatch(r"[wjgs]\d+", key or "") or key in candidates or key[0] not in ACTIVE:
                continue
            role = row.get("공고 제목") or row.get("직무·검색 제목", "")
            if not (PLAN.search(role) or BUILD.search(role) or needs_review(role)):
                continue
            candidate = dict(id=key, company=row["회사"], role=role,
                             area=row.get("지역", row.get("표시 지역", "")), url=row["원문"])
            if excluded_role(candidate) or exclusions.applied_company(candidate) or exclusions.match(candidate):
                continue
            direct = needs_review(role, row["회사"])
            if direct:
                companies.update(company_names(candidate))
            candidates[key] = (candidate, direct)
    for candidate, direct in candidates.values():
        if direct or companies.intersection(company_names(candidate)):
            yield candidate


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--queries", action="store_true", help="프로필의 검색어")
    parser.add_argument("--platforms", action="store_true", help="프로필에서 고른 플랫폼")
    parser.add_argument("--results", type=Path, default=Path(__file__).resolve().parent / "결과")
    args = parser.parse_args()
    if args.queries:
        print(*QUERIES, sep="\n")
    elif args.platforms:
        print(*PROFILE["플랫폼"], sep="\n")
    else:
        paths = sorted(args.results.glob("????-??-??/검색목록.csv"), reverse=True)
        header = ("id", "company", "role", "area", "url")
        out = csv.DictWriter(sys.stdout, fieldnames=header)
        out.writeheader()
        try:
            out.writerows(shortlist(paths, load_exclusions(args.results)))
        except (ValueError, KeyError, TypeError, OSError) as exc:
            sys.exit("직무 재검토 확인 필요 — " + str(exc))
