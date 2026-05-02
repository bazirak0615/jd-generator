import json
from datetime import datetime
from pathlib import Path

USAGE_FILE = Path(__file__).resolve().parent.parent / ".usage.json"
DAILY_LIMIT = 100


def _today_key() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _load() -> dict:
    if not USAGE_FILE.exists():
        return {}
    try:
        return json.loads(USAGE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save(data: dict) -> None:
    USAGE_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def today_count() -> int:
    return _load().get(_today_key(), 0)


def remaining() -> int:
    return max(0, DAILY_LIMIT - today_count())


def check_and_increment() -> tuple[bool, int, int]:
    """호출 1건을 카운트하기 전에 한도 체크. 한도 초과면 (False, ...) 반환."""
    data = _load()
    key = _today_key()
    current = data.get(key, 0)
    if current >= DAILY_LIMIT:
        return False, current, DAILY_LIMIT
    data[key] = current + 1
    _save(data)
    return True, current + 1, DAILY_LIMIT
