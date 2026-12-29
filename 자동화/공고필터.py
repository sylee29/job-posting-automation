"""지원 이력과 제외 직무를 대조해 자동화 후보를 거른다."""

import argparse
import csv
from datetime import date as calendar_date
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unicodedata
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import 프로필


RESULTS = Path(__file__).resolve().parent / "결과"
RECEIPTS = RESULTS.parent.parent / "지원" / "접수기록.csv"
DECLARED = "지원회사_본인확인.csv"
CACHE = "검토표시.json"
ROLE_FIELDS = ("role", "직무", "직무명", "title", "공고 제목", "직무·검색 제목")
# 프로필의 제외 규칙. (사유, 제목에 있으면 빼는 패턴, 있으면 남기는 예외 패턴)
ROLE_RULES = 프로필.current()["제외 규칙"]
ROLE_REASONS = tuple(rule[0] for rule in ROLE_RULES)
UNUSED_PLATFORM = "쓰지 않는 플랫폼"


def excluded_role(row):
    """그 직무가 쓰는 제품을 만드는 다른 직무까지 빼지 않도록 직무명만 본다. 걸린 규칙의 사유를 돌려준다."""
    role = next((str(row[k]) for k in ROLE_FIELDS if row.get(k)), "")
    title = unicodedata.normalize("NFKC", role).strip()
    for reason, pattern, exception in ROLE_RULES:
        if pattern.search(title) and not (exception and exception.search(title)):
            return reason
    return None


PLATFORMS = {"원티드": "w", "그룹바이": "g", "잡코리아": "j", "사람인": "s",
             "wanted": "w", "groupby": "g", "jobkorea": "j", "saramin": "s"}
ROUTES = {"wanted.co.kr": ("w", r"/wd/(\d+)"), "groupby.kr": ("g", r"/positions/(\d+)"),
          "jobkorea.co.kr": ("j", r"/recruit/gi_read/(\d+)")}
# 네 곳의 공고 번호는 늘 알아보고, 새 후보는 프로필에서 고른 플랫폼에서만 받는다.
ACTIVE = {PLATFORMS[name] for name in 프로필.current()["플랫폼"]}


def job_id(value, platform=""):
    """플랫폼이 다른 같은 숫자를 구분하고 추적 쿼리를 무시한다."""
    text = str(value or "").strip().lower()
    match = re.fullmatch(r"([a-z가-힣]+)[\s_:-]*(\d+)", text)
    if match:
        platform, text = match.groups()
    if text.isascii() and text.isdigit():
        name = str(platform).strip().lower()
        prefix = PLATFORMS.get(name, name)
        return prefix + text if prefix in PLATFORMS.values() else None
    if not text.startswith(("https://", "http://")):
        return None
    url = urlsplit(text)
    host = url.hostname or ""
    if host == "saramin.co.kr" or host.endswith(".saramin.co.kr"):
        number = parse_qs(url.query).get("rec_idx", [""])[0]
        return "s" + number if re.fullmatch("[0-9]+", number) else None
    for domain, (prefix, route) in ROUTES.items():
        if host == domain or host.endswith("." + domain):
            match = re.fullmatch(route + "/?", url.path)
            return prefix + match[1] if match else None
    return None


def references(row):
    for field in ("id", "공고 ID", "공고ID", "url", "원문", "공고", "공고 URL", "지원 URL", "공식공고"):
        if row.get(field):
            yield row[field]
    for field in ("alt", "other", "다른 경로"):
        links = row.get(field) or []
        for ref in links if isinstance(links, list) else [links]:
            if isinstance(ref, (list, tuple)):
                ref = ref[-1] if ref else ""
            if ref:
                yield ref


def identifiers(row):
    platform = row.get("platform") or row.get("플랫폼")
    return {code for ref in references(row) if (code := job_id(ref, platform))}


def official_key(value):
    url = urlsplit(str(value))
    path = url.path.rstrip("/")
    if url.scheme not in ("http", "https") or not url.hostname or not path:
        return None
    if url.hostname.endswith(".greetinghr.com"):
        path = path.removesuffix("/apply")
    return url.hostname, path


RECEIPT_FIELDS = ["지원일", "경로", "공고ID", "회사", "직무", "상태", "확인일", "동일공고ID", "공식공고"]
RECEIPT_STATES = ("접수", "열람", "불합격", "서류합격", "면접", "최종합격", "발송", "철회")
DECLARED_FIELDS = ["회사", "확인일", "근거"]


def day(value):
    """YYYY-MM-DD로 적은 날짜만 받는다. 형식이 다르면 None."""
    try:
        return calendar_date.fromisoformat(value) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value or "") else None
    except ValueError:
        return None


def receipt_problem(row, seen):
    """접수 기록 한 행에서 고칠 열과 이유를 한 문장으로 돌려준다. 문제가 없으면 None."""
    if None in row or None in row.values():
        return ("열 수가 첫 줄과 다릅니다. 열은 " + ",".join(RECEIPT_FIELDS) + " 아홉 개입니다. "
                "빈 칸도 쉼표는 남기고, 값에 쉼표가 있으면 큰따옴표로 감싸세요.")
    code = row["공고ID"]
    ids = [code, *row["동일공고ID"].split()]
    sent = row["경로"] == "이메일"
    if not row["회사"] or not row["직무"]:
        return "‘회사’와 ‘직무’ 열을 채우세요."
    if wrong := [k for k in ids if not k or job_id(k) != k]:
        return (f"‘공고ID’·‘동일공고ID’ 열 값 ‘{wrong[0]}’ — 원티드 w, 그룹바이 g, 잡코리아 j, 사람인 s 뒤에 공고 번호를 "
                "붙여 적습니다(예: w123456). 동일공고ID가 여럿이면 쉼표 없이 공백으로 나눕니다. 공고 번호가 없는 지원은 "
                f"이 파일이 아니라 {DECLARED}에 회사 이름으로 적습니다.")
    if len(set(ids)) != len(ids) or seen.intersection(ids):
        repeated = sorted(seen.intersection(ids)) or sorted(k for k in set(ids) if ids.count(k) > 1)
        return f"‘공고ID’·‘동일공고ID’ 열 값 {repeated[0]} — 이 행이나 앞 행에 이미 있습니다. 같은 접수는 한 행에만 적으세요."
    if not sent and PLATFORMS.get(row["경로"]) != code[0]:
        return (f"‘경로’ 열 값 ‘{row['경로']}’ — 원티드, 그룹바이, 잡코리아, 사람인, 이메일 가운데 하나여야 하고, "
                "이메일이 아니면 공고ID의 첫 글자(w, g, j, s)와 같은 플랫폼이어야 합니다.")
    if row["상태"] not in RECEIPT_STATES:
        return f"‘상태’ 열 값 ‘{row['상태']}’ — " + ", ".join(RECEIPT_STATES) + " 가운데 하나를 띄어쓰기 없이 적습니다."
    if row["상태"] == "발송" and not sent:
        return "‘상태’가 발송이면 ‘경로’는 이메일이어야 합니다. 플랫폼 접수는 접수로 적으세요."
    if row["공식공고"] and not official_key(row["공식공고"]):
        return "‘공식공고’ 열에는 http나 https로 시작하는 회사 공식 공고 주소를 적거나 비워 두세요."
    applied, checked = day(row["지원일"]), day(row["확인일"])
    if not applied or not checked:
        name = "지원일" if not applied else "확인일"
        return (f"‘{name}’ 열 값 ‘{row[name]}’ — YYYY-MM-DD 형식(예: 2027-01-05)으로 적습니다. 비워 둘 수 없습니다. "
                f"지원일을 모르면 추정해 채우지 말고 그 지원을 {DECLARED}에 적으세요.")
    if applied > checked:
        return "‘지원일’이 ‘확인일’보다 늦습니다. 확인일은 접수 상태를 마지막으로 확인한 날입니다."
    return None


def receipt_rows(path=None):
    path = path or RECEIPTS
    if not path.is_file():
        raise ValueError(f"{path.name} 파일이 없습니다. 같은 폴더의 접수기록.예시.csv를 복사해 만드세요.")
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        fields, rows = reader.fieldnames, list(reader)
    if fields != RECEIPT_FIELDS:
        raise ValueError("접수 기록의 첫 줄이 비었거나 다릅니다. " + ",".join(RECEIPT_FIELDS))
    seen = set()
    for line, row in enumerate(rows, 2):
        if problem := receipt_problem(row, seen):
            raise ValueError(f"{path.name}:{line} {problem}")
        seen.update([row["공고ID"], *row["동일공고ID"].split()])
    return rows


def signature(row):
    def normalized(*keys):
        value = next((row[k] for k in keys if row.get(k)), "")
        return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(value)).casefold())
    company = normalized("company", "co", "회사")
    role = normalized(*ROLE_FIELDS)
    area = normalized("area", "근무지", "표시 지역").replace("서울특별시", "서울")
    if not company or not role or not area or area in ("서울", "경기", "전국", "미확인"):
        return None
    return company, role, area


COMPANY_FIELDS = ("company", "co", "회사", "회사명")
LEGAL_FORM = re.compile(r"주식회사|유한책임회사|유한회사|\((?:주|유)\)")
NOT_A_NAME = {"korea", "코리아", "한국", "global", "글로벌", "group", "그룹", "본사"}


def company_names(row):
    """'GANADA(가나다)'처럼 함께 적은 이름을 나누고 법인 표기, 띄어쓰기, 문장 부호를 뺀다."""
    text = next((str(row[k]) for k in COMPANY_FIELDS if row.get(k)), "")
    text = LEGAL_FORM.sub(" ", unicodedata.normalize("NFKC", text))
    names = set()
    for part in re.split(r"[()\[\]/|]", text):
        name = re.sub(r"[\W_]", "", part.casefold())
        name = re.sub(r"(?<=[a-z0-9]{2})(?:co)?(?:inc|corp|ltd|llc)$", "", name)
        if len(name) > 1 and name not in NOT_A_NAME:
            names.add(name)
    return names


def declared_rows(path):
    """접수 기록은 없지만 본인이 지원했다고 말한 회사. 접수 건수에는 더하지 않는다."""
    if not path.is_file():
        return []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        fields, rows = reader.fieldnames, list(reader)
    if fields != DECLARED_FIELDS:
        raise ValueError(f"{path.name}의 첫 줄이 비었거나 다릅니다. " + ",".join(DECLARED_FIELDS))
    for line, row in enumerate(rows, 2):
        if None in row or None in row.values():
            raise ValueError(f"{path.name}:{line} 열 수가 첫 줄과 다릅니다. 근거에 쉼표가 있으면 큰따옴표로 감싸세요.")
        if not company_names(row) or not row["근거"]:
            raise ValueError(f"{path.name}:{line} 회사와 근거를 확인하세요. 두 열 모두 비워 둘 수 없습니다.")
        if not day(row["확인일"]):
            raise ValueError(f"{path.name}:{line} ‘확인일’ 열 값 ‘{row['확인일']}’ — YYYY-MM-DD 형식(예: 2027-01-05)으로 "
                             "적습니다. 지원한 날이 아니라 본인에게 확인한 날입니다.")
    return rows


def boards(results):
    history = {}
    for page in sorted(results.glob("????-??-??/검토표.html")):
        date = page.parent.name
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            continue
        content = page.read_text(encoding="utf-8")
        start = content.index("const data=") + len("const data=")
        data, _ = json.JSONDecoder().raw_decode(content, start)
        fields = ("id", "url", "company", "role", "area", "alt", "other", "sentAt")
        history[date] = {row["id"]: {k: row[k] for k in fields if k in row}
                         for row in data["items"]}
    return history


BROWSER = "ego-browser"
NO_BROWSER = (f"브라우저 도구({BROWSER}) 명령을 찾지 못했습니다. 검토표에서 누른 지원 완료·삭제 표시는 이 도구로만 읽어 옵니다. "
              "도구 없이 실행하려면 같은 명령에 --cached를 붙이세요. 그때는 마지막으로 읽어 둔 표시와 접수 기록만 씁니다.")


def browser_flags(results, history, space=None):
    if not history:
        return {}
    # The bridge returns booleans only. No review text, contact information or notes.
    name = space or "채용 검토 표시 " + uuid4().hex[:10]
    cfg = {"name": name, "own": not space, "root": str(results.resolve()),
           "boards": {date: list(rows) for date, rows in history.items()}}
    script = Path(__file__).with_name("검토표시.js").read_text(encoding="utf-8")
    def execute(code, timeout):
        try:
            return subprocess.run([BROWSER, "nodejs"], input=code, text=True, timeout=timeout,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=True).stdout
        except FileNotFoundError:
            raise ValueError(NO_BROWSER) from None
    output = execute("const cfg = " + json.dumps(cfg) + ";\n" + script, 55)
    flags = next((s[7:] for s in output.splitlines() if s.startswith("CHOICE ")), None)
    if not space:
        execute(f"const t=await useTaskSpace({json.dumps(name)});await t.finish({{keep:[]}});", 15)
    if flags is None:
        raise ValueError(f"브라우저 도구({BROWSER})에서 검토표의 표시를 읽지 못했습니다. 다시 실행해도 같으면 "
                         "--cached를 붙여 마지막으로 읽어 둔 표시로 실행하세요.")
    return json.loads(flags)


def read_cache(results):
    file = results / CACHE
    return json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}


def synchronize(results, history, flags):
    """빈 저장소나 다른 프로필은 해제 의사가 아니다. 명시적으로 바뀐 항목만 병합한다."""
    previous = read_cache(results)
    records = previous.copy()
    for date, changes in flags.items():
        for code, patch in changes.items():
            if code not in history[date]:
                raise ValueError("검토표에 없는 공고 ID입니다.")
            if not patch or any(k not in ("applied", "deleted") or type(v) is not bool
                                for k, v in patch.items()):
                raise ValueError("지원 또는 삭제 표시가 올바르지 않습니다.")
            key = date + "/" + code
            records[key] = {**records.get(key, {}), **patch}
    for date, rows in history.items():
        for code, row in rows.items():
            key = date + "/" + code
            values = records.get(key, {})
            if row.get("sentAt"):
                values = {**values, "confirmed": True}
            if any(values.get(k) for k in ("confirmed", "applied", "deleted")):
                records[key] = {**values, "ids": sorted(identifiers(row))}
            else:
                records.pop(key, None)
    if records != previous:
        results.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=results, delete=False) as tmp:
            json.dump(records, tmp, ensure_ascii=False, indent=2, sort_keys=True)
            tmp.write("\n")
        try:
            os.replace(tmp.name, results / CACHE)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
    return records


class Exclusions:
    def __init__(self, history, flags, receipts=(), declared=()):
        self.by_id = {}
        self.by_company = {}
        self.by_official = {}
        self.by_signature = {}
        self.records = []
        for row in receipts:
            ids = [row["공고ID"], *row["동일공고ID"].split()]
            reason = "발송 확인" if row["상태"] == "발송" else "기지원 · " + row["상태"]
            record = {"date": row["지원일"], "id": ids[0], "ids": sorted(ids), "reason": reason}
            self.records.append(record)
            for code in ids:
                self.by_id[code] = record
            if row["공식공고"]:
                self.by_official[official_key(row["공식공고"])] = record
            self.add_company(row, record)
        received = {id(record) for record in self.records}
        for row in declared:
            self.add_company(row, {"date": row["확인일"], "id": None, "ids": [], "reason": "본인 확인"})
        sources = {date + "/" + code: row for date, rows in history.items() for code, row in rows.items()}
        for key in sorted(sources.keys() | flags.keys()):
            row = sources.get(key, {})
            state = flags.get(key, {})
            date, code = key.split("/", 1)
            ids = identifiers(row) | set(state.get("ids", [code]))
            # 실제 접수 기록은 브라우저 표시를 지워도 남으며, 표의 다른 경로도 함께 제외한다.
            known = next((self.by_id[k] for k in sorted(ids) if k in self.by_id), None)
            if known and id(known) in received:
                self.add_company(row, known)
            elif row.get("sentAt") or state.get("confirmed") or state.get("applied"):
                self.add_company(row, {"date": date, "id": code, "ids": sorted(ids), "reason": "지원 완료 표시"})
            if known:
                known["ids"] = sorted(set(known["ids"]) | ids)
                for ref in ids:
                    self.by_id.setdefault(ref, known)
                if sig := signature(row):
                    self.by_signature.setdefault(sig, []).append(known)
                continue
            if row.get("sentAt") or state.get("confirmed"):
                reason = "발송 확인"
            elif state.get("applied"):
                reason = "지원 완료 표시"
            elif state.get("deleted"):
                reason = "삭제 표시"
            else:
                continue
            record = {"date": date, "id": code, "ids": sorted(ids), "reason": reason}
            self.records.append(record)
            for ref in ids:
                self.by_id[ref] = record
            sig = signature(row)
            if sig:
                self.by_signature.setdefault(sig, []).append(record)

    def add_company(self, row, record):
        for name in company_names(row):
            self.by_company.setdefault(name, record)

    def applied_company(self, row):
        """지원한 회사의 다른 직무. 새 후보를 고를 때만 쓰고 이미 만든 검토표와 원고는 빼지 않는다."""
        for name in sorted(company_names(row)):
            if record := self.by_company.get(name):
                return {**record, "reason": "예전에 지원한 회사 · " + record["reason"]}
        return None

    def match(self, row):
        ids = identifiers(row)
        for ref in references(row):
            if key := official_key(ref):
                if key in self.by_official:
                    return self.by_official[key]
        for code in sorted(ids):
            if code in self.by_id:
                return self.by_id[code]
        for entry in self.by_signature.get(signature(row), []):
            if ids and entry["ids"] and {s[0] for s in ids}.isdisjoint(s[0] for s in entry["ids"]):
                return entry
        if reason := excluded_role(row):
            return {"id": row.get("id"), "ids": sorted(ids), "reason": reason}
        return None

    def unused_platform(self, row):
        """프로필에서 뺀 플랫폼의 공고. 새 후보를 고를 때만 쓰고 지원 기록 대조에는 쓰지 않는다."""
        ids = identifiers(row)
        if ids and ACTIVE.isdisjoint(code[0] for code in ids):
            return {"id": row.get("id"), "ids": sorted(ids), "reason": UNUSED_PLATFORM}
        return None

    def filter(self, rows):
        keep, skip = [], []
        for row in rows:
            match = self.match(row) or self.applied_company(row) or self.unused_platform(row)
            if match:
                skip.append({"id": row.get("id"), "match": match})
            else:
                keep.append(row)
        return keep, skip


def load_exclusions(results=None, *, sync=False, space=None):
    results = results or RESULTS
    history = boards(results)
    path = results.parent.parent / "지원" / "접수기록.csv"
    receipts = receipt_rows(path) if results == RESULTS or path.is_file() else []
    flags = (synchronize(results, history, browser_flags(results, history, space))
             if sync else read_cache(results))
    return Exclusions(history, flags, receipts, declared_rows(path.with_name(DECLARED)))


def candidate_notes(rows):
    """막지는 않지만 지원 이력과 대조되지 않거나 검토표에서 어긋날 후보를 알린다."""
    notes = []
    for number, row in enumerate(rows, 1):
        name = f"후보 {number}번째({row.get('company') or row.get('회사') or row.get('id') or '이름 없음'})"
        code = row.get("id")
        if code is not None and job_id(code) != code:
            notes.append(f"{name}: id ‘{code}’ — 공고 번호 형식이 아닙니다. 원티드 w, 그룹바이 g, 잡코리아 j, 사람인 s 뒤에 "
                         "번호를 붙여 적으세요(예: w123456). 이대로는 검토표와 조사 파일에서 받지 않습니다.")
        if not identifiers(row):
            notes.append(f"{name}: 알아볼 수 있는 공고 번호나 원문 주소가 없어 접수 기록·검토 표시와 번호로 대조하지 못했습니다. "
                         "id와 url을 확인하세요.")
        if "alt" in row and (not isinstance(row["alt"], list) or any(job_id(k) != k for k in row["alt"])):
            notes.append(f"{name}: alt는 같은 채용의 다른 공고 ID를 담은 배열이어야 합니다(예: [\"s123456\"]). "
                         "없으면 []로 둡니다. 문자열로 두면 검토표에서 어긋납니다.")
    return notes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", nargs="?", help="후보 JSON 파일. 표준 입력은 -")
    parser.add_argument("--space", help=f"브라우저 도구({BROWSER})에서 에이전트가 쓰고 있는 작업 공간 이름")
    parser.add_argument("--cached", action="store_true",
                        help="브라우저 도구를 부르지 않고 마지막으로 읽어 둔 표시와 접수 기록만 사용")
    args = parser.parse_args()
    exclusions = load_exclusions(sync=not args.cached, space=args.space)
    if not args.input:
        result = {"excluded": exclusions.records, "ids": sorted(exclusions.by_id),
                  "companies": sorted(exclusions.by_company)}
    else:
        try:
            raw = json.load(sys.stdin) if args.input == "-" else json.loads(Path(args.input).read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"후보 JSON {exc.lineno}번째 줄의 형식을 확인하세요.") from None
        if isinstance(raw, dict):
            raw = raw["items"] if "items" in raw else list(raw.values())
        if not isinstance(raw, list) or not all(isinstance(r, dict) for r in raw):
            raise ValueError("후보는 공고 객체 목록이어야 합니다. [{\"id\": \"w123456\", \"url\": …, \"company\": …, "
                             "\"role\": …, \"area\": …, \"alt\": []}] 꼴로 주세요.")
        for note in candidate_notes(raw):
            print("공고 필터 주의 — " + note, file=sys.stderr)
        kept, skipped = exclusions.filter(raw)
        result = {"items": kept, "excluded": skipped}
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as exc:
        sys.exit("공고 필터 확인 필요 — " + str(exc))
