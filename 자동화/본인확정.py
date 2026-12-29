"""본인이 고쳐 확정한 글을 글자 그대로 최종본으로 등록한다. AI를 부르거나 업로드·제출하지 않는다."""

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import 검토표반영 as board
import 공고검토
import 문서작성 as writer
import 이력서검토 as check
import 조사자료 as source
import 지원서정리
import 최종검수
from 공고필터 import identifiers

NOTE = "본인이 직접 검수해 확정한 글이다. 문장을 바꾸지 않고 그대로 등록했다."


def load(items):
    """문서이름=파일 또는 파일만 받는다. 자기소개서의 짧은 첫 줄은 제목으로 표시하고 글자는 그대로 둔다."""
    docs = {}
    for item in items:
        name, sep, path = item.partition("=")
        if not sep:
            name, path = "자기소개서", item
        text = Path(path).read_text(encoding="utf-8-sig").strip()
        if name in docs or not text:
            raise ValueError("문서 이름이 겹치거나 내용이 비어 있습니다.")
        first, _, rest = text.partition("\n")
        if (name == "자기소개서" and not first.startswith("#") and rest.startswith("\n")
                and len(first.strip()) <= 40 and not first.strip().endswith(".")):
            text = "## " + text
        docs[name] = text
    return docs


def record(job, docs, prior, note=NOTE):
    """이전 AI 판의 검토는 참고로 남기고, 확정한 글에 없는 문장을 인용한 근거는 뺀다."""
    post = job["자료"]
    docs = {**prior.get("원고", {}), **docs}
    version, body = check.fingerprint(docs), check.compact("\n".join(docs.values()))
    old = prior.get("맞춤검토", {})
    focus = [e for e in old.get("강조", []) if check.compact(e["인용"]) in body]
    result = {
        "상태": writer.OWNER_APPROVED,
        "회사": post["회사"],
        "직무": post["직무"],
        "공고키": sorted(identifiers(post)),
        "공고버전": check.fingerprint(post),
        "조사자료": source.verify(post),
        "제출형식": post.get("제출형식", "PDF"),
        "검토용 자기소개서": job.get("검토용 자기소개서") is True,
        "문서": list(docs),
        "원고": docs,
        "원고버전": version,
        "독립검토": prior.get("독립검토") or {name: "AI 검토 없이 확정했다." for name in docs},
        "맞춤검토": {"강조": focus, "공백": old.get("공백") or "없음",
                 "경험": {e["근거"]: old["경험"][e["근거"]] for e in focus}},
        "최종검수": {"통과": True, "확정자": "본인", "확정일": datetime.now().strftime("%Y-%m-%d"),
                 "의견": note, "원고버전": version, "공고버전": check.fingerprint(post),
                 "이전원고버전": prior.get("원고버전")},
    }
    if "자기소개서" in docs:
        result["자기소개서 본문 글자 수"] = writer.cover_length(docs["자기소개서"])
    return result


def prepare(run, key, docs, note=NOTE):
    rows = {r["id"]: r for r in board.read_board((run / "검토표.html").read_text(encoding="utf-8"))["items"]}
    if key not in rows:
        raise ValueError("검토표에 없는 공고 ID입니다.")
    base = 공고검토.base_of(run, rows[key])
    packet, final = base / "직무자료" / key, base / "최종본" / key
    job = source.read(packet)
    prior = 공고검토.read(final / "결과.json") if (final / "결과.json").is_file() else {}
    result = record(job, docs, prior, note)
    최종검수.validate(job, result, final=True)
    return packet, final, result


def preview(result):
    """제출본과 섞이지 않게 임시 폴더에만 만든다."""
    folder = Path(tempfile.mkdtemp(prefix="지원서미리보기-"))
    (folder / "원고.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    subprocess.run(["uv", "run", "--script", str(Path(__file__).with_name("이력서PDF.py")),
                    str(folder / "원고.json"), str(folder / "PDF"), "--preview"],
                   check=True, timeout=180, stdout=subprocess.DEVNULL)
    return sorted((folder / "PDF").glob("*.pdf"))


def register(packet, final, result):
    """새 최종본이 완성된 뒤에만 자리를 바꾼다. 이전 최종본은 .이전 폴더로 옮겨 둔다."""
    stamp = datetime.now().strftime("%m%d-%H%M%S")
    key = final.name
    folder = final.parent.parent / "집필" / f"본인확정-{stamp}" / key
    folder.mkdir(parents=True, mode=0o700)
    (folder / "최종검수.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    made = 지원서정리.finish(packet, folder, destination=final.with_name(f".{key}-{stamp}"))
    if final.exists():
        old = final.parent / ".이전" / f"{key}-{stamp}"
        old.parent.mkdir(exist_ok=True)
        final.rename(old)
    return made.rename(final)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("run", type=Path, help="날짜 폴더")
    cli.add_argument("id", help="공고 번호")
    cli.add_argument("files", nargs="+", help="자기소개서 파일. 다른 문서는 문서이름=파일")
    cli.add_argument("--preview", action="store_true", help="등록하지 않고 PDF만 만들어 보기")
    cli.add_argument("--note", default=NOTE, help="확정 기록에 남길 설명")
    args = cli.parse_args()
    os.umask(0o077)
    try:
        packet, final, result = prepare(args.run, args.id, load(args.files), args.note)
        for name, text in result["원고"].items():
            print(name, "·", text.splitlines()[0][:50], "·", f"본문 {writer.cover_length(text):,}자")
        if args.preview:
            print(*preview(result), sep="\n")
        else:
            print("등록", register(packet, final, result))
            공고검토.refresh(args.run)
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(f"본인 확정 보류 — {exc}")
