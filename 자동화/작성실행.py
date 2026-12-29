"""도구가 없는 별도 Claude 프로세스의 진행 상태만 기록한다."""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import signal
import subprocess
import time

STEP_LIMIT = 3600


def log(event, **fields):
    path = os.environ.get("CAREER_RUN_LOG")
    if path:
        row = dict(at=datetime.now(timezone.utc).isoformat(), event=event, **fields)
        with Path(path).open("a", encoding="utf-8") as out:
            out.write(json.dumps(row, ensure_ascii=False) + "\n")


def status(stream):
    summary = {}
    parts = 0
    for line in (stream or b"").splitlines():
        try:
            obj = json.loads(line)
        except (json.JSONDecodeError, UnicodeError):
            continue
        if not isinstance(obj, dict):
            continue
        if obj.get("model"):
            summary["model"] = obj["model"]
        if obj.get("type") == "rate_limit_event":
            summary["limit"] = obj.get("rate_limit_info", {}).get("status")
        if obj.get("type") == "stream_event":
            evt = obj.get("event", {})
            if evt.get("type") == "content_block_delta":
                delta = evt.get("delta", {})
                field = "텍스트수신" if delta.get("type") == "text_delta" else "기타델타수"
                summary[field] = summary.get(field, 0) + (
                    len(delta.get("text", "")) if field == "텍스트수신" else 1
                )
        if obj.get("type") == "assistant":
            parts += sum(
                len(block.get("text", ""))
                for block in obj.get("message", {}).get("content", [])
                if isinstance(block, dict)
            )
        if obj.get("type") == "result":
            summary.update({k: obj.get(k) for k in ("stop_reason", "is_error", "duration_ms")})
            summary["models"] = list(obj.get("modelUsage", {}))
        if obj.get("subtype") in ("api_retry", "error_during_execution"):
            summary["api"] = obj.get("error_status") or obj["subtype"]
    return dict(summary, chars=parts)


def stop(proc):
    if proc.poll() is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        proc.wait(7)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()


def exchange(proc, prompt, stage, limit=STEP_LIMIT):
    start = time.monotonic()
    log("시작", stage=stage, limit_seconds=limit)
    data = prompt
    try:
        while True:
            left = limit - (time.monotonic() - start)
            try:
                out, err = proc.communicate(data, timeout=max(0.05, min(45, left)))
                break
            except subprocess.TimeoutExpired as exc:
                data = None
                elapsed = int(time.monotonic() - start)
                progress = status(exc.output)
                if elapsed >= limit:
                    log("단계 시간 초과", stage=stage, seconds=elapsed, **progress)
                    raise TimeoutError(
                        f"{stage} 단계 {elapsed}초 초과. 출력 문자 {progress['chars']}개."
                    ) from exc
                log("진행", stage=stage, seconds=elapsed, **progress)
    except BaseException:
        stop(proc)
        raise
    meta = status(out)
    log("응답", stage=stage, seconds=round(time.monotonic() - start), code=proc.returncode, **meta)
    if proc.returncode:
        body = (out or "") + "\n" + (err or "")
        cause = next(
            (
                label
                for word, label in [
                    ("rate_limit", "사용량 상태 확인"),
                    ("usage limit", "사용량 한도"),
                    ("not logged in", "인증 필요"),
                    ("invalid model", "모델 오류"),
                    ("overloaded", "서비스 혼잡"),
                    ("timed out", "연결 시간 초과"),
                ]
                if word in body.lower()
            ),
            "응답 메타데이터 확인",
        )
        raise RuntimeError(f"Claude {stage} 실패 ({proc.returncode}). {cause}.")
    return out
