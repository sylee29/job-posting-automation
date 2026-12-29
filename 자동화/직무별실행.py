"""검토표에서 현재 공고를 골라 조사자료를 검사하고 직무별로 독립 실행한다."""

from pathlib import Path
import argparse
import json
import os
import re
import subprocess
import sys

import 공고필터
import 검토표반영 as board
import 문서작성 as writer
import 조사자료 as source


def prepare(row, run):
    packet = run / "직무자료" / row["id"]
    job = source.read(packet)
    post = job["자료"]
    differ = [f"검토표의 {k}와 입력.json의 {j}"
              for k, j in (("company", "회사"), ("role", "직무"), ("id", "id"), ("url", "url")) if row.get(k) != post.get(j)]
    if not differ and 공고필터.identifiers(row) != 공고필터.identifiers(post):
        differ = ["검토표와 입력.json의 alt(같은 채용의 다른 공고 ID)"]
    if differ:
        raise ValueError("기존 검토표와 다른 회사, 직무 또는 경로 — " + ", ".join(differ) + "가 글자까지 같아야 합니다.")
    if post.get("모집상태") in ("마감", "접수마감", "확인 불가"):
        raise ValueError(f"마감 또는 모집 상태 미확인 — 입력.json의 모집상태가 ‘{post['모집상태']}’입니다. "
                         "원문에서 아직 모집 중인지 확인하고, 모집 중이면 값을 고치세요.")
    proof = writer.run(job, auto=True, check=True)
    if proof.get("상태") not in (None, "기본 이력서 유지"):
        raise ValueError(proof.get("확인 필요") or proof["상태"])
    if not proof.get("조사자료") or "이력서" in proof["문서"]:
        raise ValueError("직무 자료 또는 자동 작성 문서를 확인하세요.")
    return packet, proof


def execute(run, name="자기소개서", *, check_only=True, only=()):
    if not re.fullmatch(r"[\w-]+", name):
        raise ValueError("실행 이름에는 문자, 숫자, 밑줄, 하이픈만 허용됩니다.")
    data = board.read_board(board.existing(run).read_text(encoding="utf8"))
    keys = [r["id"] for r in data["items"]]
    if len(set(keys)) != len(keys) or set(only) - set(keys):
        raise ValueError("중복되거나 검토표에 없는 공고 ID — --id에는 검토표 items에 있는 공고 ID(예: w910001)를 줍니다.")
    base = run / "집필" / name
    for row in data["items"]:
        key = row["id"]
        if only and key not in only:
            continue
        if not re.fullmatch(r"[sgjw]\d+", key):
            raise ValueError("공고 ID 확인")
        state = 공고필터.load_exclusions().match(row)
        summary = {"id": key, "회사": row["company"], "직무": row["role"]}
        if state:
            yield {**summary, "상태": "제외", "사유": state["reason"]}
            continue
        try:
            packet, proof = prepare(row, run)
            summary.update(
                {"자료": proof["조사자료"], "문서": proof["문서"], "원문버전": proof["공고버전"]}
            )
            if check_only:
                yield {**summary, "상태": "입력 대조 완료", "작성계획": proof["문서"] or ["기본 이력서 유지"]}
                continue
            if not proof["문서"]:
                yield {**summary, "상태": "기본 이력서 유지"}
                continue
            dest = base / key
            result = dest / "결과.json"
            final = run / "최종본" / key
            if final.exists():
                import 최종검수
                old = json.loads((final / "결과.json").read_text(encoding="utf-8"))
                최종검수.validate(source.read(packet), old, final=True)
                yield {**summary, "상태": "기존 원고 유지", "검토": old["상태"]}
                continue
            base.mkdir(parents=True, exist_ok=True)
            # 각 단계의 제한과 하위 프로세스 정리는 문서작성·작성실행에서 담당한다.
            cmd = [
                sys.executable,
                "-B",
                str(Path(writer.__file__)),
                "--auto",
                "--packet",
                str(packet),
                "--output",
                str(dest),
            ]
            with (base / ("." + key + ".오류.log")).open("a", encoding="utf8") as errors:
                if not result.is_file():
                    if subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=errors).returncode:
                        raise ValueError("문서 작성 또는 독립 검토 중단. 진행 기록 참조")
                    if not result.is_file():
                        yield {**summary, "상태": "제외 또는 미작성"}
                        continue
                review = [sys.executable, "-B", str(Path(__file__).with_name("최종검수.py")),
                          str(packet), str(dest)]
                if subprocess.run(review, stdout=subprocess.DEVNULL, stderr=errors).returncode:
                    raise ValueError("최종 검수 또는 출력 보류. 집필 폴더의 진행·오류 기록 참조")
            yield {**summary, "상태": "사용자 검토 대기"}
        except (ValueError, OSError, KeyError, TypeError) as exc:
            yield {**summary, "상태": "보류", "사유": str(exc)[:400]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path, help="날짜 폴더 경로. 예: 자동화/결과/2027-01-05")
    parser.add_argument("--version", default="자기소개서")
    parser.add_argument("--id", dest="ids", action="append")
    parser.add_argument(
        "--write", action="store_true", help="기본은 로컬 입력 검사. 이 옵션을 붙일 때만 글 쓰는 모델을 호출"
    )
    parser.add_argument("--space", help=f"브라우저 도구({공고필터.BROWSER})에서 쓰고 있는 작업 공간 이름")
    parser.add_argument("--cached", action="store_true",
                        help="브라우저 도구를 부르지 않고 마지막으로 읽어 둔 검토 표시 사용")
    args = parser.parse_args()
    os.umask(0o077)
    failure = False
    try:
        board.existing(args.run)
        if not args.cached:
            공고필터.load_exclusions(sync=True, space=args.space)
        for result in execute(args.run, args.version, check_only=not args.write, only=args.ids or ()):
            print(json.dumps(result, ensure_ascii=False), flush=True)
            failure |= result["상태"] == "보류"
        if args.write:
            import 공고검토
            공고검토.refresh(args.run)
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(f"직무별 실행 확인 필요 — {exc}")
    sys.exit(1 if failure else 0)
