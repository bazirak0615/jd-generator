import os
import re
from pathlib import Path

from google import genai
from google.genai import types
from dotenv import load_dotenv

load_dotenv()

PROMPT_PATH = Path(__file__).resolve().parent.parent / "prompts" / "jd_wanted.txt"

# 무료 티어 전용 모델만 허용. 다른 모델로 변경 시 결제 발생 가능 — 잠금 유지 권장.
ALLOWED_FREE_MODELS = {"gemini-flash-latest", "gemini-flash-lite-latest"}
MODEL_NAME = "gemini-flash-latest"

if MODEL_NAME not in ALLOWED_FREE_MODELS:
    raise RuntimeError(f"비용 발생 위험: {MODEL_NAME}은 무료 모델 화이트리스트에 없음.")


# ── 톤 정의 ──────────────────────────────────────────────────
TONE_OPTIONS = {
    "auto": "🤖 자동 추정",
    "casual": "친근/캐주얼 (스타트업·테크)",
    "standard": "표준 (일반 IT·서비스)",
    "formal": "정중 (대기업·제조)",
    "very_formal": "매우 정중 (금융·법률)",
    "public": "공공 표준 (공기업·정부)",
}

TONE_GUIDELINES = {
    "casual": (
        "친근하고 솔직한 어투. '~해요' 기본 종결. 이모지나 구어체 활용 가능. "
        "스타트업·테크 회사 특유의 자율적이고 빠른 분위기를 표현하라."
    ),
    "standard": (
        "프로페셔널하지만 친근함을 유지. '~합니다' 기본 종결. 과한 격식은 피하되 비속어·구어체는 자제. "
        "일반 IT·서비스 회사의 표준 채용공고 톤."
    ),
    "formal": (
        "정중하고 공식적. '~합니다' 일관 종결. 비즈니스 용어 선호. "
        "대기업·제조업의 안정성과 신뢰감을 강조하는 톤."
    ),
    "very_formal": (
        "매우 정중하고 신뢰감을 최우선. 보수적·전문적 표현. '~합니다/~하시기 바랍니다' 혼용 가능. "
        "금융·증권·보험·법률 업계의 격식 있는 채용공고 톤. 캐주얼한 표현·이모지 금지."
    ),
    "public": (
        "공공기관 표준 양식. 객관적·중립적 어투. '~합니다' 일관. "
        "공기업·정부기관의 형식적이고 명확한 표현."
    ),
}


def _build_tone_directive(tone: str) -> str:
    if tone == "auto":
        return (
            "회사의 산업·규모·문화를 검색 정보로부터 추정하여 톤을 결정하라:\n"
            "- casual: 스타트업·테크·크리에이티브\n"
            "- standard: 일반 IT·서비스\n"
            "- formal: 대기업·제조·전통산업\n"
            "- very_formal: 금융·증권·보험·법률\n"
            "- public: 공공기관·공기업\n\n"
            "JD 본문 시작 직전 첫 줄에 다음 형식을 정확히 출력하라(이 줄은 JD에 포함되지 않음):\n"
            "<!-- TONE: <tone_id> | 근거: <50자 이내 한국어 사유> -->\n\n"
            "그 다음 빈 줄 1줄, 그리고 JD 본문(`# 회사명 — 포지션`) 시작.\n\n"
            f"각 톤별 어투 가이드:\n" +
            "\n".join(f"- {tid}: {guide}" for tid, guide in TONE_GUIDELINES.items())
        )
    label = TONE_OPTIONS.get(tone, "표준")
    guideline = TONE_GUIDELINES.get(tone, TONE_GUIDELINES["standard"])
    return f"다음 톤으로 작성하라: **{label}**\n{guideline}"


# ── 톤 메타 파싱 ─────────────────────────────────────────────
TONE_META_RE = re.compile(r"<!--\s*TONE:\s*(\w+)\s*\|\s*근거:\s*([^>]*?)\s*-->")


def _parse_tone_meta(text: str) -> tuple[str, str | None, str | None]:
    """응답에서 <!-- TONE: ... --> 메타 파싱하고 본문 분리."""
    m = TONE_META_RE.search(text)
    if not m:
        return text, None, None
    tone_id = m.group(1).strip()
    reason = m.group(2).strip()
    cleaned = TONE_META_RE.sub("", text, count=1).lstrip("\n")
    return cleaned, tone_id, reason


def _load_prompt() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8")


POSTING_DETAIL_LABELS = {
    "location": "근무지",
    "employment_type": "근무 형태",
    "work_hours": "근무 시간",
    "compensation": "처우/연봉",
    "benefits": "복지",
    "process": "전형 절차",
    "other": "기타",
}


def _format_posting_details(details: dict | None) -> str:
    if not details:
        return "(운영자 직접 입력 없음 — 검색 정보 또는 [확인 필요]로 처리)"
    filled = {k: v.strip() for k, v in details.items() if v and v.strip()}
    if not filled:
        return "(운영자 직접 입력 없음 — 검색 정보 또는 [확인 필요]로 처리)"
    lines = []
    for key, label in POSTING_DETAIL_LABELS.items():
        if key in filled:
            lines.append(f"- {label}: {filled[key]}")
    return "\n".join(lines)


def generate_jd(
    company: str,
    position: str,
    snippets: str,
    years: str = "무관",
    tone: str = "auto",
    posting_details: dict | None = None,
) -> dict:
    """JD 생성. dict 반환: {jd, tone_id, tone_reason, tone_requested}."""
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY 환경변수가 없습니다. .env 확인 필요.")

    from core.usage import check_and_increment
    ok, current, limit = check_and_increment()
    if not ok:
        raise RuntimeError(
            f"오늘 호출 한도({limit}건) 초과. 비용 발생 방지를 위해 차단됨. "
            f"내일 다시 시도하거나 core/usage.py의 DAILY_LIMIT을 조정하세요."
        )

    template = _load_prompt()
    prompt = template.format(
        company=company,
        position=position,
        snippets=snippets,
        years=years,
        tone_directive=_build_tone_directive(tone),
        posting_details=_format_posting_details(posting_details),
    )

    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=MODEL_NAME,
        contents=prompt,
        config=types.GenerateContentConfig(
            temperature=0.7,
            max_output_tokens=4096,
        ),
    )
    raw = (response.text or "").strip()
    cleaned, parsed_tone_id, reason = _parse_tone_meta(raw)

    final_tone_id = parsed_tone_id if (tone == "auto" and parsed_tone_id) else tone

    return {
        "jd": cleaned,
        "tone_id": final_tone_id,
        "tone_reason": reason,
        "tone_requested": tone,
    }
