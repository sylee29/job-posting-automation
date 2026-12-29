"""기존 검토표에 조사 원문과 검토 완료본을 연결한다. 외부 호출이나 계정 동작은 하지 않는다."""

import argparse
import csv
import json
from pathlib import Path
import re
from urllib.parse import quote

import 검토표반영 as board
import 문서작성
import 조사자료
from 공고필터 import ROLE_REASONS, load_exclusions
from 이력서검토 import fingerprint


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def md_section(text, name):
    pieces = re.split(r"(?m)^## (.+)\n", text)
    return dict(zip(pieces[1::2], pieces[2::2])).get(name, "").strip()


def status(folder, key):
    hold = ""
    log = folder / f".{key}.진행.jsonl"
    if not log.is_file():
        return "작성 대기", hold
    lines = log.read_text(encoding="utf-8").splitlines()
    if not lines:
        return "작성 대기", hold
    try:
        last = json.loads(lines[-1])
    except json.JSONDecodeError:
        return "진행 확인", hold
    if last["event"] in ("보류", "단계 시간 초과", "중단"):
        for raw in reversed(lines[:-1]):
            if '"event": "응답"' not in raw:
                continue
            response = json.loads(raw)
            if response.get("limit") == "rejected":
                return "작업 보류", "Claude 사용 한도 · " + response["stage"] + " 단계"
            break
        return "작업 보류", last.get("cause", last["event"])
    if (folder / key / "결과.json").exists():
        doc = read(folder / key / "결과.json")
        if doc.get("최종검수모델"):
            if (folder / key / "최종검수.json").exists():
                return read(folder / key / "최종검수.json")["상태"], hold
            if last.get("stage") == "최종검수":
                return "최종 검수 중", hold
            return 문서작성.PENDING_FINAL, hold
        return ("수정 후 재검토" if doc["상태"] == "수정 후 재검토" else "최종 대조 중"), hold
    error = folder / f".{key}.오류.log"
    if (error.is_file() and error.stat().st_mtime_ns >= log.stat().st_mtime_ns
            and error.read_text(encoding="utf8").rstrip().endswith("KeyboardInterrupt")):
        return "작업 보류", "사용자 중단"
    if (folder / f".{key}.검토대기.json").is_file():
        return "독립 검토 중", hold
    return "작성 중", hold


def base_of(run, row):
    """검토표가 보여 주는 판의 폴더. 연결한 수정본이 없으면 날짜 폴더다."""
    version = row.get("reviewVersion")
    if not version:
        return run
    if not re.fullmatch(r"[\w-]+", version):
        raise ValueError("검토본 이름 오류")
    return run / "수정본" / version


def new_version(run, base, key):
    """검토표에 연결하기 전인 더 새로운 판의 이름과 진행 상태를 찾는다."""
    done = base / "최종본" / key / "최종대조.json"
    since = done.stat().st_mtime_ns if done.is_file() else 0
    logs = [p for folder in ("집필", "수정본/*/집필") for p in run.glob(f"{folder}/*/.{key}.진행.jsonl")
            if not p.is_relative_to(base / "집필") and p.stat().st_mtime_ns > since]
    if not logs:
        return None
    log = max(logs, key=lambda p: p.stat().st_mtime_ns)
    return log.relative_to(run).parts[1], *status(log.parent, key)


def add_sources(row, run, job):
    key = row["id"]
    source = job["자료"]
    proof = 조사자료.verify(source)
    differ = [name for name, mine, theirs in (
        ("id", key, source["id"]), ("company와 회사", row["company"], source["회사"]),
        ("role과 직무", row["role"], source["직무"]), ("url", row["url"], source["url"]),
        ("alt", set(row.get("alt", [])), set(source.get("alt", [])))) if mine != theirs]
    if differ:
        raise ValueError(f"{key} 조사한 직무와 기존 검토표가 다릅니다. 검토표와 입력.json에서 " + ", ".join(differ)
                         + " 값이 글자까지 같아야 합니다.")
    current = max(
        (run / "집필").glob(f"*/.{key}.진행.jsonl"), key=lambda x: x.stat().st_mtime_ns, default=None
    )
    state, hold = status(current.parent if current else run / "집필" / "초안", key)
    if not current and not row.get("ready"):
        row["docs"] = 문서작성.documents(job, auto=True)
        if not row["docs"]:
            state = "기본 이력서 유지"
    if current and current.parent.name != "초안" and state == "독립 검토 중":
        state = "교정본 검토 중"
    if not row.get("ready"):
        description = (state + " · " + hold) if hold else state
        if row.get("savedDraft"):
            description = row["savedDraft"] + " · 기존 자동 작성은 " + description
        row.update(work=state, hold=hold, stateText=description)
    row.update(
        passed=False,
        research={
            "공고 전문": source["공고 원문"],
            "회사 조사": source["회사조사"],
            "직무 분석": source["직무분석"],
        },
        required=source["제출안내"],
        applicationTitle=source["지원제목"],
        caution=md_section(source["직무분석"], "공백과 확인할 점"),
        what=md_section(source["직무분석"], "담당 업무와 팀의 과제"),
        detail=quote(f"직무자료/{key}/직무분석.md"),
        researchHash=proof,
        contract=source["고용형태"],
    )
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", source["마감"]):
        row["deadline"] = source["마감"]


def add_final(row, run, folder):
    doc = read(folder / "결과.json")
    key = row["id"]
    owner = doc.get("상태") == 문서작성.OWNER_APPROVED
    records = doc.get("전달기록", {})
    if not owner and (
        doc.get("조사자료") != row["researchHash"]
        or records.get("작성", {}).get("자료") != 문서작성.written_from(doc)
        or records.get("검토", {}).get("자료") != row["researchHash"]
    ):
        raise ValueError(f"{key} 원문 버전과 전달 기록이 일치하지 않습니다.")
    final = read(folder / "최종대조.json")
    if (
        final.get("원고버전") != fingerprint(doc["원고"])
        or final.get("공고ID") != key
        or not final.get("자체검토")
    ):
        raise ValueError(f"{key} 최종 검수 확인 필요")
    automatic = "이력서" not in doc["원고"]
    if automatic:
        import 최종검수
        최종검수.validate(조사자료.read(run / "직무자료" / key), doc, final=True)
        if final["자체검토"] != doc["최종검수"]["의견"]:
            raise ValueError(f"{key} 최종 검수 의견 불일치")

    def path(f):
        if not f.is_file():
            raise ValueError(f"{key} 파일 누락 {f.name}")
        return quote(str(f.relative_to(run)))

    native = doc.get("제출형식") == "사람인"
    pdf = folder / "PDF"
    has_pdf = bool(set(doc["원고"]) & {"이력서", "자기소개서", "지정문항", "프로젝트소개"})
    checks = None if native or not has_pdf else read(pdf / ".미리보기" / "검사.json")
    files = (
        {}
        if checks is None
        else {x["문서"]: path(next(pdf.glob("*_" + x["문서"] + ".pdf"))) for x in checks["검사"]}
    )
    work = 문서작성.OWNER_APPROVED if owner else "사용자 검토 대기"
    row.update(
        ready=True,
        work=work,
        hold="",
        stateText=work + " · " + ("사람인 입력본" if native else "PDF" if checks else "입력 문안"),
        body=doc["원고"],
        docs=list(doc["원고"]),
        review=doc["독립검토"],
        files=files,
        final=final["자체검토"],
        credits=(f"본인 확정 {doc['최종검수']['확정일']} · 아래 AI 검토는 확정 전 원고의 기록" if owner else
                 f"Claude {문서작성.model_label(doc['모델'])} {doc['effort']} 작성 · {문서작성.reviewer(doc)} 독립 검토 · "
                 + (문서작성.final_reviewer(doc) + " 최종 검수" if automatic else "Codex 최종 대조")),
        coverLength=doc.get("자기소개서 본문 글자 수", 0),
        extraFiles={},
        md=path(folder / "검토.md"),
    )
    if automatic:
        row["stateText"] += " · 기본 이력서 유지"
        if doc.get("검토용 자기소개서"):
            row["stateText"] += " · 자기소개서는 검토용"
        if "자기소개서" in doc["원고"]:
            row["extraFiles"]["자기소개서 TXT"] = path(folder / "자기소개서.txt")
        row["extraFiles"]["검토 기록"] = row["md"]
    if doc.get("공고버전") != fingerprint(조사자료.read(run / "직무자료" / key)["자료"]):
        if not owner:
            raise ValueError(key + " 제출 지시가 바뀐 공고입니다.")
        row["stateText"] += " · 확정 뒤 공고 자료가 바뀜"
    if native:
        from 지원서정리 import native_text

        if (
            native_text(조사자료.read(run / "직무자료" / key)["자료"], doc["원고"])
            != (folder / "사람인_입력본.txt").read_text()
        ):
            raise ValueError(key + " 사람인 입력본 버전 확인 필요")
        row["nativeText"] = (folder / "사람인_입력본.txt").read_text(encoding="utf-8")
        row["extraFiles"]["사람인 입력본"] = path(folder / "사람인_입력본.txt")
    for label in doc["원고"]:
        if label in ("이력서", "자기소개서") or label in files:
            continue
        p = folder / (label + ".pdf")
        if p.is_file():
            row["extraFiles"][label + " PDF"] = path(p)
        else:
            row["extraFiles"][label + " 원고"] = path(folder / (label + ".md"))
    board.attach(
        row, doc, checks=checks, board_dir=run, source="공고 전문과 경험 기록 대조", notes=final["자체검토"]
    )


def refresh(run):
    p = board.existing(run)
    previous = p.read_text(encoding="utf-8")
    data = board.read_board(previous)
    data["research"] = True
    exclusions = load_exclusions()
    selected = []
    for row in data["items"]:
        k = row["id"]
        skip = exclusions.match(row)
        if skip:
            row["passed"] = skip["reason"] in ("삭제 표시", *ROLE_REASONS)
            row["appliedMark"] = not row["passed"]
            if skip["reason"] in ROLE_REASONS:
                row.update(work="패스", stateText=skip["reason"], hold="")
            elif row["appliedMark"]:
                detail = skip["reason"]
                if detail == "지원 완료 표시":
                    detail += " · 접수 여부 별도 확인"
                else:
                    detail += " · " + skip["date"]
                row.update(work=skip["reason"], stateText=detail, hold="")
            elif row["passed"] and not row.get("ready"):
                row.update(work="패스", stateText="사용자 패스 · 작성 제외", hold="")
                row.pop("research", None)
            continue
        if row.get("passed"):
            row["passed"] = False
        if row.get("appliedMark"):
            row["appliedMark"] = False
        row.pop("progress", None)
        version = row.get("reviewVersion")
        base = base_of(run, row)
        if version and not (base / "최종본" / k / "최종대조.json").is_file():
            raise ValueError(k + " 검토본이 없습니다.")
        packet = base / "직무자료" / k
        if not packet.is_dir():
            continue
        job = 조사자료.read(packet)
        add_sources(row, base, job)
        done = base / "최종본" / k
        if (done / "최종대조.json").exists():
            add_final(row, base, done)
            if version:
                prefix = quote(str(base.relative_to(run)) + "/")
                for field in ("files", "extraFiles"):
                    row[field] = {name: prefix + path for name, path in row[field].items()}
                for field in ("detail", "md"):
                    row[field] = prefix + row[field]
                row["stateText"] = version + " 수정본 · " + row["stateText"]
        if newer := new_version(run, base, k):
            name, row["progress"], hold = newer
            row["stateText"] += f" · 새 판 ‘{name}’ {row['progress']}" + (f"({hold})" if hold else "")
        selected.append(row)
    primary = {r["url"]: r for r in selected}
    for entry in data.get("rows", []):
        if entry[-1] in primary:
            entry[5] = primary[entry[-1]]["stateText"]
        if exclusions.match({"url": entry[-1]}):
            entry[5] = exclusions.match({"url": entry[-1]})["reason"]
    data["notes"] = [
        [
            "조사·서류 진행",
            f"현재 검토 {len(selected)}건, 원고 검토 완료 {sum(r['ready'] for r in selected)}건입니다. 제출은 별도 승인 단계입니다.",
        ]
    ] + [z for z in data.get("notes", []) if z[0] != "조사·서류 진행"]
    board.publish(p, data, previous)
    with (run / "후보목록.csv").open("w", newline="", encoding="utf-8-sig") as out:
        keys = (
            "id",
            "platform",
            "company",
            "role",
            "area",
            "contract",
            "day",
            "deadline",
            "kind",
            "stateText",
            "required",
            "caution",
            "url",
        )
        w = csv.writer(out)
        w.writerow(
            [
                "ID",
                "플랫폼",
                "회사",
                "직무",
                "근무지",
                "고용 형태",
                "게시",
                "마감",
                "우선순위",
                "진행",
                "제출",
                "체크할 조건",
                "원문",
                "같은 직무",
            ]
        )
        for r in selected:
            w.writerow([r[k] for k in keys] + [" | ".join(z[1] for z in r["other"])])
    return selected


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="날짜 폴더 경로. 예: 자동화/결과/2027-01-05")
    cli = parser.parse_args()
    try:
        todo = refresh(cli.folder)
    except KeyError as exc:
        raise SystemExit(f"검토표 갱신 보류 — 검토표의 공고 자료에 {exc} 항목이 없습니다. 공고마다 꼭 있어야 하는 항목은 "
                         + ", ".join((*board.ITEM_TEXTS, *board.ITEM_LISTS, "ready")) + "입니다. docs/예시/검토표_자료.json을 보세요.")
    except (ValueError, TypeError, OSError) as exc:
        raise SystemExit(f"검토표 갱신 보류 — {exc}")
    bare = [r["id"] for r in board.read_board((cli.folder / "검토표.html").read_text(encoding="utf-8"))["items"]
            if r["id"] not in {t["id"] for t in todo} and not r.get("passed") and not r.get("appliedMark")]
    if bare:
        print("주의 · 직무자료 폴더가 없어 검토 대상에 넣지 못한 공고 — " + ", ".join(bare)
              + ". 조사 파일 네 개를 만들거나 items에서 빼고 rows에만 두세요.")
    print(f"검토 대상 {len(todo)}건, 원고 검토 완료 {sum(r['ready'] for r in todo)}건")
