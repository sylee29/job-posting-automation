"""외부 접속과 파일 변경 없이 현재 저장소만 읽어 지원 준비 상태를 확인한다."""

from collections import Counter
import csv
import json
from pathlib import Path
import shutil
import sys
from urllib.parse import unquote

import 공고필터 as filt
import 검토표반영 as board
import 문서작성 as writer
import 조사자료 as packets
import 지원이력 as ledger
import 직무별실행 as jobs
import 프로필

ROOT = Path(__file__).resolve().parents[1]


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


# 검토 표시(자동화/결과/검토표시.json)는 표시한 공고가 생겨야 만들어지므로 없으면 빈 것으로 본다.
FILES = (
    "AGENTS.md", "HANDOFF.md", "README.md", "자동화/채용봇.md", "자동화/지원준비/사용자선호.md",
    "자동화/지원준비/맞춤작성기준.md", "자동화/지원준비/마스터_자기소개서.md",
    "자동화/지원준비/경험문장.md", "자동화/지원준비/글기준.md",
    ".agents/skills/career-resume-ko/SKILL.md", ".agents/skills/career-resume-ko/references/기여기록.md",
    "지원/접수기록.csv",
)
# 없으면 글을 쓰거나 PDF를 만들 수 없는 명령. 브라우저 도구는 없어도 --cached로 실행할 수 있어 따로 알린다.
TOOLS = (("claude", "글 쓰는 모델 호출"), ("uv", "PDF 만들기"), ("pdftotext", "PDF 본문 검사"), ("pdftoppm", "PDF 미리보기"))


def missing():
    """빠진 파일과 명령을 한 번에 모은다. 하나 고칠 때마다 다시 실행하지 않아도 되게 한다."""
    found = []
    for name in FILES:
        example = (ROOT / name).with_name(Path(name).stem + ".예시" + Path(name).suffix)
        hint = f" · 같은 폴더의 {example.name} 파일을 복사해 채우세요." if example.is_file() else ""
        if not (ROOT / name).is_file():
            found.append("필수 자료 누락 " + name + hint)
    resume = 프로필.current()["기본 이력서"]
    if not resume.is_file():
        found.append(f"필수 자료 누락 {resume} · 프로필의 ‘기본 이력서’에 적은 경로에 이력서 PDF를 두세요.")
    if not ledger.REPORT.is_file():
        found.append("지원 이력표 없음 · python3 -B 자동화/지원이력.py --save로 만드세요.")
    for exe, use in TOOLS:
        if not shutil.which(exe):
            found.append(f"도구 누락 {exe} · {use}에 씁니다. 설치한 뒤 다시 실행하세요.")
    return found


def inspect():
    if not shutil.which(filt.BROWSER):
        print(f"주의 · 브라우저 도구({filt.BROWSER}) 명령이 없습니다. 검토표에서 누른 지원 완료·삭제 표시를 읽어 오지 못하므로 "
              "공고필터.py와 직무별실행.py에는 --cached를 붙여 실행하고, 지원한 곳은 접수 기록이나 본인 확인 목록에 직접 적으세요.")
    found = missing()
    require(not found, f"빠진 것 {len(found)}가지\n" + "\n".join("- " + item for item in found))
    # Claude Code용 스킬 연결은 만들어 둔 경우에만 같은 스킬을 가리키는지 본다.
    link = ROOT / ".claude/skills/career-resume-ko"
    require(not link.exists() or link.resolve() == writer.tailor.SKILL, "두 작성 스킬의 연결 경로를 확인하세요.")
    writer.sources(["이력서", "자기소개서"])
    print("모델", " · ".join(f"{s} {writer.model_for(s)} {writer.effort_for(s)}" for s in 프로필.STAGES))
    require((ROOT / "자동화/최종검수.py").is_file(), "최종 검수 실행기 누락")
    require(ledger.REPORT.is_file() and ledger.REPORT.read_text(encoding="utf-8") == ledger.render(),
            "지원 이력 요약이 없거나 원장과 다릅니다. python3 -B 자동화/지원이력.py --save로 갱신하세요.")
    rules = filt.load_exclusions()
    receipts = filt.receipt_rows()
    for r in receipts:
        keys = [r["공고ID"], *r["동일공고ID"].split()]
        for k in keys:
            match = rules.match({"id": k})
            require(match and match["id"] == r["공고ID"], "중복 경로 확인 필요 " + k)
    print("접수 기록", len(receipts), dict(Counter(r["상태"] for r in receipts)))
    print("자동 제외", len(rules.records), "건 /", len(rules.by_id), "개 플랫폼 ID")
    runs = sorted(p.parent for p in filt.RESULTS.glob("????-??-??/검토표.html") if (p.parent / "직무자료").is_dir())
    if not runs:
        print("첫 실행 전 · 직무자료가 있는 검토표가 아직 없습니다. 일일 실행을 한 번 마치면 그날의 검토표와 후보를 여기서 대조합니다.")
        print("입력 검사 통과 · 외부 모델 호출, 로그인, 업로드, 제출, 예약 변경 없음")
        return
    run = runs[-1]
    refresh = f"python3 -B 자동화/공고검토.py 자동화/결과/{run.name}"
    data = board.read_board((run / "검토표.html").read_text(encoding="utf-8"))
    kept, skipped = rules.filter(data["items"])
    require((run / "후보목록.csv").is_file(), f"{run.name}/후보목록.csv가 없습니다. {refresh} 로 만드세요.")
    with (run / "후보목록.csv").open(encoding="utf-8-sig", newline="") as f:
        listed = [r["ID"] for r in csv.DictReader(f)]
    current = [r["id"] for r in kept]
    if listed != current:
        bare = [k for k in current if k not in listed and not (run / "직무자료" / k).is_dir()]
        require(not bare, f"후보목록.csv와 현재 표시가 다릅니다. {run.name} 검토표의 items에 있지만 직무자료 폴더가 없는 공고 — "
                + ", ".join(bare) + ". 조사 파일 네 개를 만들고 " + refresh + " 를 실행하거나, 조사하지 않는 공고는 "
                "items에서 빼고 rows(전체 검색 기록)와 리포트에만 두세요.")
        only = lambda a, b: ", ".join(k for k in a if k not in b) or "없음"
        require(False, f"후보목록.csv와 현재 표시가 다릅니다. 후보목록에만 있는 공고 {only(listed, current)}, "
                f"검토표에만 있는 공고 {only(current, listed)}. 검토표를 만든 뒤 표시나 접수 기록이 바뀌었으면 {refresh} 로 갱신하세요.")
    print(run.name, "검토표", len(data["items"]), "건 중 제외", len(skipped), "건, 남은 후보", len(kept), "건")
    for row in kept:
        for link in [row["detail"], *row.get("files", {}).values(), *row.get("extraFiles", {}).values()]:
            if link.startswith(("https://", "http://")):
                continue
            path = (run / unquote(link.split("#")[0])).resolve()
            require(path.is_relative_to(ROOT) and path.is_file(), "로컬 링크 오류 " + row["id"])
    rows = list(jobs.execute(run, check_only=True))
    for row in rows:
        require(row["상태"] in ("제외", "입력 대조 완료"), row["id"] + " " + row.get("사유", "입력 확인 필요"))
    checkpoints, archived = [], []
    for dated in runs:
        for tmp in sorted((dated / "집필").glob("*/.*.검토대기.json")):
            key = tmp.name.split(".")[1]
            job = packets.read(dated / "직무자료" / key)
            if rules.match(job["자료"]):
                continue
            stored = json.loads(tmp.read_text(encoding="utf-8"))
            legacy = "이력서" in stored["원고"]
            result = writer.run(job, check=True, auto=True, checkpoint=tmp, legacy_check=legacy)
            require(result.get("이어받은 단계") == "독립검토", key + " 재개 단계 확인 필요")
            (archived if legacy else checkpoints).append(key)
    print("이력서 초안 보존", len(archived), "건 · 자동 재개 안 함")
    print("문안 검토부터 재개 가능", len(checkpoints), "건", ", ".join(checkpoints))
    print("입력 검사 통과 · 외부 모델 호출, 로그인, 업로드, 제출, 예약 변경 없음")


if __name__ == "__main__":
    try:
        inspect()
    except (OSError, KeyError, ValueError, TypeError) as exc:
        sys.exit("복구 점검 필요 — " + str(exc))
