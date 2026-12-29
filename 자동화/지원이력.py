"""접수 증거와 검토표의 선택을 한 문서로 읽는다. --save만 요약 파일을 바꾼다."""

import argparse
import collections
import os
from pathlib import Path
import tempfile

import 공고필터 as jobs
import 프로필

REPORT = jobs.RECEIPTS.with_name("지원이력.md")
LINK = {
    "w": "https://www.wanted.co.kr/wd/",
    "s": "https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx=",
    "g": "https://groupby.kr/positions/",
    "j": "https://www.jobkorea.co.kr/Recruit/GI_Read/",
}


def posting(code):
    return f"[{code}]({LINK[code[0]]}{code[1:]})"


def cell(text):
    return " ".join(text.split()).replace("|", "&#124;")


def render():
    receipts = jobs.receipt_rows()
    declared = jobs.declared_rows(jobs.RECEIPTS.with_name(jobs.DECLARED))
    history = jobs.boards(jobs.RESULTS)
    flags = jobs.read_cache(jobs.RESULTS)
    rules = jobs.Exclusions(history, flags, receipts)
    evidence = {r["공고ID"]: r for r in receipts}
    decisions, conflicts, removed = [], [], []
    for date, rows in history.items():
        for key, row in rows.items():
            match = rules.match(row)
            if not match:
                continue
            marked = flags.get(date + "/" + key, {})
            if match["id"] in evidence:
                if marked.get("deleted"):
                    conflicts.append((date, row, match))
                continue
            target = removed if match["reason"] in jobs.ROLE_REASONS else decisions
            target.append((date, row, match))
    received = collections.Counter(r["상태"] for r in receipts)
    today = max((r["확인일"] for r in receipts), default="없음")
    platforms = collections.Counter(r["경로"] for r in receipts)
    out = [
        "# 지원 이력",
        "",
        f"마지막 접수 내역 확인일 {today} · [접수 원장](접수기록.csv) · [다음 작업](../HANDOFF.md)",
        "",
        ("원장에 기록한 " + str(len(receipts)) + "건은 " +
         " · ".join(f"{k} {n}건" for k, n in platforms.items()) + "입니다. " if receipts
         else "원장에 기록한 접수가 아직 없습니다. ")
        + ("이메일은 보낸편지함에서 발송만 확인했습니다. " if any(r["경로"] == "이메일" for r in receipts) else "")
        + "아래 체크와 패스, 본인 확인 회사는 접수 건수에 더하지 않습니다.",
        "",
        " · ".join(f"{k} {n}건" for k, n in received.items()),
        "",
        "## 지원일별 기록",
        "",
        "상태는 각 행의 확인일 기준입니다. ‘접수’는 지원 완료 또는 미열람을 포함합니다. "
        "‘열람’은 전형 합격을 뜻하지 않습니다. 다른 공고 번호는 같은 직무의 별도 경로입니다.",
        "",
        "| 지원일 | 회사 | 직무 | 경로 | 상태 | 확인일 | 공고와 중복 경로 |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in sorted(receipts, key=lambda entry: entry["지원일"], reverse=True):
        links = [posting(k) for k in [r["공고ID"], *r["동일공고ID"].split()]]
        if r["공식공고"]:
            links.append(f'[회사]({r["공식공고"]})')
        values = [cell(r[k]) for k in ("지원일", "회사", "직무", "경로", "상태", "확인일")]
        out.append("| " + " | ".join([*values, " · ".join(links)]) + " |")

    def choices(label, items):
        out.extend(["", f"## {label} {len(items)}건", ""])
        for date, row, reason in items:
            link = f"../자동화/결과/{date}/검토표.html#{row['id']}"
            codes = ", ".join(sorted(jobs.identifiers(row)))
            out.append(f"- [{date} 검토표]({link}) · {cell(row['company'])} · "
                       f"{cell(row['role'])} · {reason['reason']} ({codes})")
        if not items:
            out.append("현재 해당 기록이 없습니다.")

    choices("사용자가 표시한 지원 중 접수 미확인", [i for i in decisions if i[2]["reason"] == "지원 완료 표시"])
    choices("사용자 패스", [i for i in decisions if i[2]["reason"] == "삭제 표시"])
    out.extend(["", f"## 접수 기록 없이 본인이 지원했다고 확인한 회사 {len(declared)}건", ""])
    out.extend(f"- {cell(r['회사'])} · {r['확인일']} 확인 · {cell(r['근거'])}" for r in declared)
    if not declared:
        out.append("현재 해당 기록이 없습니다.")
    choices("직무 제외 규칙으로 뺀 공고", removed)
    choices("과거 패스와 접수 내역이 겹쳐 접수로 집계한 공고", conflicts)
    out.extend(["", "## 확인 범위와 갱신 방법", "",
        *("- " + note for note in 프로필.current()["지원이력 메모"]),
        "- 재지원은 기본 보류입니다. 불합격했거나 다른 사이트에 같은 채용이 올라와도 자동으로 재지원하지 않습니다. "
        "본인이 재지원을 지시하면 새 공고 여부, 회사 방침과 이전 접수 결과를 대조합니다. 예전에 지원한 회사는 다른 직무까지 새 후보에서 뺍니다.",
        "- 지원일과 검토표 날짜가 다를 수 있습니다. 접수 기록을 수정할 때는 원장의 공고 ID와 확인일, 상태를 "
        "함께 확인합니다. 체크나 삭제는 원장을 덮어쓰지 않습니다.",
        "- 이 문서는 [지원이력.py](../자동화/지원이력.py)가 만듭니다. 원장과 검토 표시가 바뀌면 "
        "저장소 루트에서 `python3 -B 자동화/지원이력.py --save`로 갱신합니다.",
    ])
    return "\n".join(out) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    opts = parser.add_mutually_exclusive_group()
    opts.add_argument("--save", action="store_true")
    opts.add_argument("--check", action="store_true")
    args = parser.parse_args()
    content = render()
    if args.check:
        if not REPORT.exists() or REPORT.read_text() != content:
            raise SystemExit("지원이력.md가 원장 또는 검토표와 다릅니다. 원본 확인 후 --save로 갱신하세요.")
        print("지원 이력 대조 통과")
    elif args.save:
        if not REPORT.exists() or REPORT.read_text() != content:
            with tempfile.NamedTemporaryFile(dir=REPORT.parent, mode="w", encoding="utf-8", delete=False) as f:
                f.write(content)
            try:
                os.replace(f.name, REPORT)
            finally:
                Path(f.name).unlink(missing_ok=True)
        print(REPORT.name)
    else:
        print(content, end="")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError) as exc:
        raise SystemExit(f"지원 이력 확인 필요 — {exc}")
