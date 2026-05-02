import json
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path

HISTORY_FILE = Path(__file__).resolve().parent.parent / ".history.json"

# PRD §8 결합 지표 임계값
TARGET_ELAPSED_SEC = 300       # 5분 이하
TARGET_MOD_RATIO_PCT = 30      # 수정량 30% 이하


def _load() -> list[dict]:
    if not HISTORY_FILE.exists():
        return []
    try:
        return json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
    except Exception:
        return []


def _save(entries: list[dict]) -> None:
    HISTORY_FILE.write_text(
        json.dumps(entries, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _diff_ratio(a: str, b: str) -> float:
    """0.0 ~ 100.0 — 두 텍스트 간 변경 비율(%)."""
    if not a or not b:
        return 0.0
    similarity = SequenceMatcher(None, a, b).ratio()
    return round((1 - similarity) * 100, 1)


def add(
    company: str,
    position: str,
    years: str,
    jd: str,
    elapsed: float,
    moderation_count: int,
    tone_requested: str = "auto",
    tone_id: str | None = None,
    tone_reason: str | None = None,
    posting_details: dict | None = None,
) -> str:
    entries = _load()
    now = datetime.now()
    entry_id = now.strftime("%Y%m%d-%H%M%S-") + f"{now.microsecond // 1000:03d}"
    entries.insert(0, {
        "id": entry_id,
        "created_at": now.isoformat(timespec="seconds"),
        "company": company,
        "position": position,
        "years": years,
        "tone_requested": tone_requested,
        "tone_id": tone_id,
        "tone_reason": tone_reason,
        "posting_details": posting_details or {},
        "elapsed": round(elapsed, 1),
        "moderation_count": moderation_count,
        "original_jd": jd,
        "jd": jd,
        "mod_ratio": 0.0,
    })
    _save(entries)
    return entry_id


def update_jd(entry_id: str, jd: str) -> bool:
    entries = _load()
    for e in entries:
        if e["id"] == entry_id:
            original = e.get("original_jd", e.get("jd", ""))
            e["jd"] = jd
            e["edited_at"] = datetime.now().isoformat(timespec="seconds")
            e["mod_ratio"] = _diff_ratio(original, jd)
            _save(entries)
            return True
    return False


def list_all(query: str = "") -> list[dict]:
    entries = _load()
    if not query:
        return entries
    q = query.lower().strip()
    return [e for e in entries if q in e["company"].lower() or q in e["position"].lower()]


def get(entry_id: str) -> dict | None:
    for e in _load():
        if e["id"] == entry_id:
            return e
    return None


def delete(entry_id: str) -> bool:
    entries = _load()
    new_entries = [e for e in entries if e["id"] != entry_id]
    if len(new_entries) == len(entries):
        return False
    _save(new_entries)
    return True


def clear_all() -> int:
    count = len(_load())
    _save([])
    return count


def total_count() -> int:
    return len(_load())


def metrics() -> dict:
    """PRD §8 북극성 메트릭 집계."""
    entries = _load()
    if not entries:
        return {
            "count": 0,
            "avg_elapsed": 0.0,
            "avg_mod_ratio": 0.0,
            "combined_success_rate": 0.0,
            "edited_count": 0,
        }

    elapsed_list = [e["elapsed"] for e in entries]
    edited = [e for e in entries if e.get("mod_ratio", 0) > 0 or "edited_at" in e]
    mod_list = [e["mod_ratio"] for e in edited] if edited else []

    success_count = sum(
        1 for e in entries
        if e["elapsed"] <= TARGET_ELAPSED_SEC
        and e.get("mod_ratio", 0) <= TARGET_MOD_RATIO_PCT
    )

    return {
        "count": len(entries),
        "edited_count": len(edited),
        "avg_elapsed": round(sum(elapsed_list) / len(elapsed_list), 1),
        "avg_mod_ratio": round(sum(mod_list) / len(mod_list), 1) if mod_list else 0.0,
        "combined_success_rate": round(success_count / len(entries) * 100, 1),
    }
