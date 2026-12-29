# /// script
# requires-python = ">=3.10"
# dependencies = ["reportlab>=4,<6", "pypdf>=5,<8"]
# ///
"""검토본에서 로컬 PDF와 미리보기를 생성한다. uv run --script 자동화/이력서PDF.py 결과.json 새폴더"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from pypdf import PdfReader
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

import 프로필
from 이력서검토 import BLOCK, compact, fingerprint

PROFILE = 프로필.current()
NAME = PROFILE["이름"]
FONTS = PROFILE["서체 폴더"]
# 연락처는 설정에 적지 않고 기본 이력서 PDF에서 읽는다.
BASE_PDF = PROFILE["기본 이력서"]
LINKS = PROFILE["링크"]["기본"]
DOCUMENT_LINKS = PROFILE["링크"]["문서별"]
# 이력서의 ## 제목 → (표시 이름, 설명, 기간)
RECORDS = {e["이름"]: (e["이력서"]["표시"], e["이력서"]["설명"], e["이력서"]["기간"])
           for e in PROFILE["경험"] if e["이력서"]}
ALIASES = {alias: e["이름"] for e in PROFILE["경험"] if e["이력서"] for alias in e["별칭"]}
EDUCATION = PROFILE["교육 및 기타 이력"]
EXTRAS = PROFILE["조건부 이력"]
LEFT, RIGHT = 43, A4[0] - 43
ACCENT, DARK, TEXT, MUTED = "#066958", "#152f39", "#243a43", "#526975"


def extract(path):
    return subprocess.check_output(["pdftotext", "-layout", str(path), "-"], text=True, timeout=20)


def contacts():
    if not BASE_PDF.is_file():
        raise ValueError(f"프로필의 기본 이력서 PDF가 없습니다 — {BASE_PDF}")
    text = extract(BASE_PDF)
    phone = re.search(r"01[0-9][- .]?\d{3,4}[- .]?\d{4}", text)
    email = re.search(r"[a-z0-9._+%-]+@[a-z0-9.-]+\.[a-z]+", text, re.I)
    if not phone or not email:
        raise ValueError("기본 이력서의 연락처를 확인하세요.")
    return phone[0], email[0]


def sections(source, resume):
    result = {}
    name = ""
    for line in source.splitlines():
        line = line.replace("**", "").strip()
        if not line:
            continue
        if line.startswith("#"):
            name = line.lstrip("# ").strip()
            if resume:
                name = ALIASES.get(name, name)
            if not name or name in result:
                raise ValueError("빈 제목 또는 중복 소제목이 있습니다.")
            result[name] = []
        else:
            result.setdefault(name, []).append(re.sub(r"^[-•]\s+", "", line))
    if not result or not all(result.values()) or (resume and set(result) != {"소개", "기술", *RECORDS}):
        raise ValueError("출력 양식과 본문 구성을 확인하세요. 빈 항목은 출력할 수 없습니다.")
    return result


def verify_pdf(path, label, source, preview, *, owner, heading, urls=None):
    """기존 파일도 읽기 전용 검사. 텍스트 누락과 날짜·링크 손상은 제출 전 보류 사유다."""
    pdf = PdfReader(path)
    resume = label == "이력서"
    urls = LINKS if urls is None else urls
    if len(pdf.pages) not in ((2,) if resume else (1,) if label == "자기소개서" else (1, 2)):
        raise ValueError(f"{label} 페이지 수 오류")
    links = [ref.get_object().get("/A", {}).get("/URI") for p in pdf.pages for ref in p.get("/Annots", [])]
    if len(links) != len(urls) or set(links) != set(urls.values()):
        raise ValueError(f"{label} 링크 대상 불일치")
    blocks = sections(source, resume)
    expected = [*owner, *heading, *urls, NAME, label]
    expected.extend(line for lines in blocks.values() for line in lines)
    if resume:
        for name, _, period in RECORDS.values():
            expected.extend((name, period))
        expected.extend(period for _, _, period in EDUCATION)
    else:
        expected.extend(k for k in blocks if k)
    for tool, pages in [("pypdf", [p.extract_text() for p in pdf.pages]),
                        ("pdftotext", extract(path).strip().split("\f"))]:
        if len(pages) != len(pdf.pages) or any(not p.strip() or BLOCK.search(p) or "\ufffd" in p for p in pages):
            raise ValueError(f"{label} {tool} 빈 페이지, 비정상 문자 또는 내부 표식")
        clean = [compact(p) for p in pages]
        missing = [i for i, line in enumerate(expected) if not any(compact(line) in p for p in clean)]
        if missing:
            raise ValueError(f"{label} {tool} 추출 불일치 {len(missing)}건, 대조 항목 {missing[:6]}")
        if resume:
            for title, rows in blocks.items():
                if title in RECORDS and not any(compact(RECORDS[title][2]) in p and
                        all(compact(line) in p for line in rows) for p in clean):
                    raise ValueError(f"{title} 경력과 기간이 서로 다른 페이지에 있습니다.")
    preview.mkdir(parents=True, exist_ok=True)
    subprocess.run(["pdftoppm", "-png", "-scale-to", "1250", str(path), str(preview / label)],
                   timeout=35, check=True)
    if not all((preview / f"{label}-{i+1}.png").stat().st_size for i in range(len(pdf.pages))):
        raise ValueError("미리보기 생성 실패")
    return {"문서": label, "쪽": len(pdf.pages), "링크": len(links), "본문 대조": ["pypdf", "pdftotext"],
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def width(text, size, font="Regular"):
    return pdfmetrics.stringWidth(text, font, size)


def wrap(text, size, available, font):
    line = ""
    for word in text.split():
        new = (line + " " + word).strip()
        if line and width(new, size, font) > available:
            yield line
            line = word
        else:
            line = new
    if line:
        yield line


class Document:
    def __init__(self, path, title, owner, label, source, extras, urls=None):
        self.urls = LINKS if urls is None else urls
        self.pdf = Canvas(str(path), pagesize=A4, pageCompression=1)
        self.pdf.setTitle(f"{NAME} · {title} · {label}")
        self.pdf.setAuthor(NAME)
        self.owner, self.label, self.title = owner, label, title
        self.resume = label == "이력서"
        self.blocks = sections(source, self.resume)
        self.edu = EDUCATION + extras
        self.paint = False

    def text(self, x, y, text, size, font="Regular", color=TEXT, end=False):
        if not self.paint:
            return
        w = width(text, size, font)
        if end:
            x -= w
        if x < LEFT - 1 or x + w > RIGHT + 1:
            raise ValueError("긴 단어 또는 제목이 페이지 폭을 넘습니다.")
        if any(ord(ch) not in pdfmetrics.getFont(font).face.charWidths and ch != " " for ch in text):
            raise ValueError("현재 글꼴에 없는 문자가 있습니다.")
        self.pdf.setFillColor(HexColor(color))
        self.pdf.setFont(font, size)
        self.pdf.drawString(x, A4[1] - y, text)

    def rule(self, y, color="#d9e4e4", thickness=0.6):
        if self.paint:
            self.pdf.setLineWidth(thickness)
            self.pdf.setStrokeColor(HexColor(color))
            self.pdf.line(LEFT, A4[1]-y, RIGHT, A4[1]-y)

    def header(self, page):
        if width(self.title, 10.2, "ExtraBold") > RIGHT - LEFT - 100:
            raise ValueError("공고명이 길어 머리말용 직무명 검토가 필요합니다.")
        self.text(LEFT, 38, self.title, 10.2, "ExtraBold", ACCENT)
        self.text(RIGHT, 38, f"{self.label}     {page:02} / {self.pages:02}", 9.2, "Bold", MUTED, True)
        self.rule(51, ACCENT, 1.7)
        if page == 1:
            self.text(LEFT, 92, NAME, 25, "ExtraBold", DARK)
            contact = "     ".join(self.owner)
            start = LEFT + width(NAME, 25, "ExtraBold") + 19
            self.text(start, 91, contact, 10, "Bold")
            x = RIGHT
            for label, url in reversed(self.urls.items()):
                length = width(label, 9.3, "Bold")
                x -= length
                self.text(x, 91, label, 9.3, "Bold", ACCENT)
                self.pdf.linkURL(url, (x, A4[1]-95, x+length, A4[1]-79), thickness=0)
                x -= 13
            if start + width(contact, 10, "Bold") > x:
                raise ValueError("연락처와 링크가 겹칩니다.")
        self.rule(793)
        self.text(LEFT, 810, NAME + "    ·    " + self.label, 8.6, "Bold", MUTED)
        self.text(RIGHT, 810, self.title, 8.6, "Bold", MUTED, True)

    def paragraph(self, y, text, size, indent=0, font="Regular"):
        for line in wrap(text, size, RIGHT-LEFT-indent, font):
            self.text(LEFT+indent, y, line, size, font)
            y += size * (1.6 if self.resume else 1.67)
        return y

    def layout(self, page, keys, education, size, gap):
        y = 122 if page == 1 else 79
        if page == 1 and self.resume:
            y = self.paragraph(y, " ".join(self.blocks["소개"]), size+.2) + 5
            self.text(LEFT, y, "주요 역량", 9.8, "ExtraBold", ACCENT)
            y = self.paragraph(y, " ".join(self.blocks["기술"]), 9.9, 56, "Bold") + 23
        for key in keys:
            if self.resume:
                title, desc, period = RECORDS[key]
                self.text(LEFT, y, title, 15, "ExtraBold", DARK)
                self.text(LEFT+width(title, 15, "ExtraBold")+13, y, desc, 9.6, "Bold", MUTED)
                self.text(RIGHT, y, period, 9.3, "Bold", MUTED, True)
                self.rule(y+10)
                y += 29
            elif key:
                # 폭을 넘는 긴 질문은 작은 글씨로 줄을 바꾼다. 한 줄 제목의 모양은 그대로다.
                big = width(key, 14, "ExtraBold") <= RIGHT-LEFT
                for line in wrap(key, 14 if big else 11.6, RIGHT-LEFT, "ExtraBold"):
                    self.text(LEFT, y+9, line, 14 if big else 11.6, "ExtraBold", ACCENT)
                    y += 18
                y += 17 if big else 11
            for line in self.blocks[key]:
                if self.paint and self.resume:
                    self.pdf.setFillColor(HexColor(ACCENT))
                    self.pdf.circle(LEFT+3.3, A4[1]-y+3.2, 1.7, fill=1, stroke=0)
                y = self.paragraph(y, line, size, 14 if self.resume else 0) + gap
            y += 12
        if education:
            self.text(LEFT, y, "교육 및 기타 이력", 13.5, "ExtraBold", DARK)
            self.rule(y+9)
            y += 26
            for label, text, date in self.edu:
                self.text(LEFT, y, label, 9.3, "ExtraBold", ACCENT)
                self.text(LEFT+42, y, text, min(9.55, 9.55*(RIGHT-LEFT-143)/width(text, 9.55)))
                self.text(RIGHT, y, date, 8.6, "Bold", MUTED, True)
                y += 18.5
        return y

    def write(self):
        # 경험 묶음과 날짜는 한 페이지에 유지하고 원고의 강조 순서는 바꾸지 않는다.
        keys = [k for k in self.blocks if not self.resume or k in RECORDS]
        plans = [[(keys, False)]]
        if self.resume:
            plans = [[(keys[:n], edu), (keys[n:], not edu)]
                     for n in range(1, len(keys)) for edu in (False, True)]
        elif self.label != "자기소개서":
            plans += [[(keys[:n], False), (keys[n:], False)] for n in range(1, len(keys))]
        choices = []
        for plan in plans:
            for size in (11.6, 11.3, 11, 10.7, 10.4, 10.1, 9.8):
                for gap in (11, 8, 6, 4):
                    ends = [self.layout(i, *spec, size, gap) for i, spec in enumerate(plan, 1)]
                    if max(ends) < 788:
                        score = size + 0.045*gap - (len(plan)-1)*3 - (max(ends)-min(ends))*.002
                        choices.append((score, plan, size, gap))
        if not choices:
            raise ValueError(f"{self.label} 분량 초과. 글을 줄이거나 회사 지정 양식을 확인하세요.")
        _, plan, size, gap = max(choices, key=lambda c: c[0])
        self.pages = len(plan)
        self.paint = True
        for i, spec in enumerate(plan, 1):
            self.header(i)
            self.layout(i, *spec, size, gap)
            self.pdf.showPage()
        self.pdf.save()


def build(result, target, fonts=FONTS, *, preview=False):
    """preview는 검수 전 원고를 눈으로 볼 때만 쓴다. 파일 이름으로 제출본과 구분한다."""
    docs = result["원고"]
    if "이력서" not in docs and (result.get("최종검수모델") or "최종검수" in result) and not preview:
        from 최종검수 import verify_stamp
        verify_stamp(result)
    elif not preview and (result.get("상태") != "Codex 최종 확인 대기" or fingerprint(docs) != result.get("원고버전")):
        raise ValueError("독립 검토 후 원고가 바뀌었거나 수정할 점이 남았습니다.")
    company, role = result["회사"], result["직무"]
    if not company or not role or re.search(r"[/\\\x00-\x1f]", company):
        raise ValueError("회사명과 포지션명을 확인하세요.")
    for name in ("Regular", "Bold", "ExtraBold"):
        if not (fonts / (name + ".ttf")).is_file():
            raise ValueError(f"서체 폴더에 Regular.ttf, Bold.ttf, ExtraBold.ttf를 넣으세요 — {fonts}")
        pdfmetrics.registerFont(TTFont(name, str(fonts / (name + ".ttf"))))
    owner = contacts()
    # 직무명이 패턴에 맞을 때만 덧붙이는 이력.
    extras = [row for pattern, row in EXTRAS if pattern.search(role)]
    if target.exists():
        raise ValueError("새 출력 폴더를 지정하세요. 기존 문서는 덮어쓰지 않습니다.")
    target.parent.mkdir(parents=True, exist_ok=True)
    checks = []
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        stage = Path(tmp) / target.name
        stage.mkdir(mode=0o700)
        for label in ("이력서", "자기소개서", "프로젝트소개", "지정문항"):
            if label not in docs:
                continue
            path = stage / f"{'미리보기' if preview else NAME}_{company}_{label}.pdf"
            urls = DOCUMENT_LINKS.get(label, LINKS)
            Document(path, company+"    /    "+role, owner, label, docs[label], extras, urls).write()
            checks.append(verify_pdf(path, label, docs[label], stage / ".미리보기",
                                     owner=owner, heading=(company, role), urls=urls))
        if not checks:
            raise ValueError("출력할 지원서가 없습니다.")
        report = {"원고버전": fingerprint(docs), "검사": checks}
        (stage / ".미리보기/검사.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
        stage.rename(target)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("result", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--fonts", type=Path, default=FONTS)
    parser.add_argument("--preview", action="store_true", help="검수 전 원고를 제출본과 구분한 이름으로 출력")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        print(json.dumps(build(json.loads(args.result.read_text()), args.target, args.fonts, preview=args.preview), ensure_ascii=False))
    except (KeyError, ValueError, OSError, subprocess.SubprocessError) as err:
        parser.exit(1, f"PDF 출력 보류 — {err}\n")
