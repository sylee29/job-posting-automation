"""검토된 원고, 로컬 입력본과 제출 파일을 분리한다. 플랫폼에는 접근하지 않는다."""

import argparse
import json
from pathlib import Path
import re
import shutil
import tempfile
import subprocess

import 공고필터
import 문서작성
import 이력서검토 as check
import 조사자료
import 최종검수
import 프로필

PROFILE = 프로필.current()
FORM = PROFILE["사람인 입력본"]
# 이력서의 ## 제목과 사람인 입력란에 적을 한 줄. 경험별 문구는 프로필에서 읽는다.
SITE_FIELDS = {
    **{e["이름"]: e["이력서"]["사람인"] for e in PROFILE["경험"] if e["이력서"]},
    "소개": "MY Career",
    "기술": "보유 역량",
}


def native_text(post, docs):
    if "이력서" not in docs:
        return "\n\n".join(k + "\n" + v.strip() for k, v in docs.items()) + "\n"
    parts = re.split(r"(?m)^## (.+?)\s*\n", docs["이력서"])
    items = list(zip(parts[1::2], parts[2::2]))
    if {k for k, _ in items} != set(SITE_FIELDS) or len(items) != len(SITE_FIELDS) or parts[0].strip():
        raise ValueError("사람인 입력란과 이력서의 제목을 대조하세요.")
    sections = ["이력서 제목\n" + post["지원제목"] + " | " + PROFILE["이름"]]
    for k, value in items:
        sections.append(SITE_FIELDS[k] + "\n" + value.strip().replace("**", ""))
    sections += [title + "\n" + body for title, body, _ in FORM["이력 항목"]]
    if post.get("희망연봉"):
        sections.append("희망연봉\n" + post["희망연봉"])
    for label in ("자기소개서", "지정문항", "프로젝트소개"):
        if label in docs:
            sections.append(label + "\n" + docs[label].strip())
    # 링크 항목은 공고 분류(cat)가 제외 분류에 들면 싣지 않는다.
    sections += [title + "\n" + body for title, body, skip in FORM["링크 항목"] if post.get("cat") not in skip]
    return "\n\n".join(sections) + "\n"


def validate(job, result):
    if "이력서" not in result["원고"]:
        최종검수.validate(job, result, final=True)
        return result["원고"]
    post = job["자료"]
    key = post["id"]
    if 공고필터.load_exclusions().match(post):
        raise ValueError(key + " 지원 완료 또는 패스")
    if result.get("상태") != "Codex 최종 확인 대기" or result["공고버전"] != check.fingerprint(post):
        raise ValueError(f"{key} 조사자료와 원고의 버전 또는 검토 상태 불일치")
    docs = result["원고"]
    if result["원고버전"] != check.fingerprint(docs) or set(docs) != set(문서작성.documents(job)):
        raise ValueError("독립검토 이후 원고가 변경되었습니다.")
    source = 조사자료.verify(post)
    if (
        result["조사자료"] != source
        or any(result["전달기록"][k]["자료"] != source for k in ["작성", "검토"])
        or result["전달기록"]["작성"]["입력sha256"] == result["전달기록"]["검토"]["입력sha256"]
    ):
        raise ValueError("작성과 독립 검토 전달 기록을 확인하세요.")
    if result["모델"] != 문서작성.MODEL or result["effort"] != 문서작성.EFFORT:
        raise ValueError("작성 모델 확인이 필요합니다.")
    check.validate_draft(docs, 문서작성.REPORTS, job.get("합류이유 최대", 400))
    if "자기소개서" in docs:
        count = 문서작성.cover_length(docs["자기소개서"])
        low, high = 문서작성.cover_limits(job)
        if count < low or (high and count > high):
            raise ValueError("자기소개서 분량 확인 필요")
    evidence = check.evidence(문서작성.sources(["이력서"])["경험"])
    proof = {k: v for k, v in result["맞춤검토"].items() if k != "경험"}
    check.validate_review(proof, post, docs["이력서"], evidence)
    return docs


def finish(packet, folder, note=None, *, destination=None):
    job = 조사자료.read(packet)
    post = job["자료"]
    path = folder / "최종검수.json"
    automatic = path.is_file()
    if not automatic:
        path = folder / "결과.json"
    result = json.loads(path.read_text(encoding="utf8"))
    key = post["id"]
    if automatic:
        최종검수.verify_stamp(result)
        note = result["최종검수"]["의견"]
    if not note or not note.strip():
        raise ValueError("에이전트의 공고별 최종 대조 기록이 필요합니다.")
    docs = validate(job, result)
    owner = result["상태"] == 문서작성.OWNER_APPROVED
    dest = destination or packet.parent.parent / "최종본" / key
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        raise FileExistsError(dest)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        temp = Path(tmp) / key
        temp.mkdir(mode=0o700)

        def save(name, text):
            (temp / name).write_text(text.strip() + "\n", encoding="utf-8")

        shutil.copyfile(path, temp / "결과.json")
        for label, text in docs.items():
            if not re.fullmatch(r"[가-힣A-Za-z0-9 _-]+", label):
                raise ValueError("문서 이름에 경로 문자를 쓸 수 없습니다.")
            save(label + ".md", text)
            if label == "자기소개서":
                save(label + ".txt", re.sub(r"(?m)^#+\s*", "", text))
        if result["제출형식"] == "사람인":
            text = native_text(post, docs)
            if check.BLOCK.search(text) or check.CONTACT.search(text):
                raise ValueError("입력본의 개인정보·제외 항목 확인 필요")
            save("사람인_입력본.txt", text)
        elif set(docs) & {"이력서", "자기소개서", "지정문항", "프로젝트소개"}:
            pdf = folder / "PDF"
            if pdf.is_dir() and not automatic:
                shutil.copytree(pdf, temp / "PDF")
            else:
                subprocess.run(
                    [
                        "uv",
                        "run",
                        "--script",
                        str(Path(__file__).with_name("이력서PDF.py")),
                        str(temp / "결과.json"),
                        str(temp / "PDF"),
                    ],
                    check=True,
                    timeout=180,
                    stdout=subprocess.DEVNULL,
                )
            checks = json.loads((temp / "PDF/.미리보기/검사.json").read_text())
            if checks["원고버전"] != result["원고버전"]:
                raise ValueError("PDF가 다른 버전입니다.")
        proof = {
            "공고ID": key,
            "자체검토": note,
            "원고버전": result["원고버전"],
            "조사자료": result["조사자료"],
            "상태": "사용자 검토 대기",
            "업로드": False,
            "제출": False,
        }
        save("최종대조.json", json.dumps(proof, ensure_ascii=False, indent=2))
        details = [
            f"# {post['지원제목']}",
            f"[원문]({post['url']}) · 사용자 검토 대기",
            "## 접수와 증빙",
            post["제출안내"],
            "## 본인 확정" if owner else f"## {문서작성.final_reviewer(result)} 최종 검수" if automatic else "## Codex 최종 대조",
            note,
            "## 확인할 사항",
            result["맞춤검토"]["공백"],
            "## 확정 전 AI 검토" if owner else "## 독립 검토 · " + 문서작성.reviewer(result),
        ]
        details += [f"### {k}\n{v}" for k, v in result["독립검토"].items()]
        if questions := result["맞춤검토"].get("면접"):
            details += ["## 면접 준비"] + [
                f"{i}. {q['질문']}" for i, q in enumerate(questions, 1)
            ]
        save("검토.md", "\n\n".join(details))
        temp.rename(dest)
    return dest


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("packet", type=Path)
    cli.add_argument("folder", type=Path)
    cli.add_argument("--note", help="이전 수동 이력서의 검토 기록")
    args = cli.parse_args()
    print(finish(args.packet, args.folder, args.note))
