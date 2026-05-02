import json
import os
import re
from pathlib import Path

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "banned_keywords.json"


# ── 필수 항목 누락 체크 (룰 베이스) ───────────────────────────
# 채용공고 권고 필수 항목 — 한국 채용절차법 + 관행
REQUIRED_SECTIONS = {
    "근무지": [r"근무지", r"근무\s*장소", r"사무실", r"본사", r"지점\s*위치", r"위치\s*[::]"],
    "근무 형태": [r"근무\s*형태", r"고용\s*형태", r"정규직", r"계약직", r"인턴", r"파견직", r"근무\s*제도"],
    "임금/보수": [r"임금", r"연봉", r"보수", r"급여", r"월급", r"성과급"],
    "전형 절차": [r"전형\s*절차", r"채용\s*절차", r"지원\s*절차", r"면접", r"인터뷰", r"서류\s*전형"],
}


def _load_rules() -> dict:
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def detect_banned(text: str) -> list[dict]:
    """차별 키워드 룰 검출 (V1 기능)."""
    rules = _load_rules()
    findings = []
    for category, info in rules.items():
        for pattern in info["키워드"]:
            for match in re.finditer(pattern, text, flags=re.IGNORECASE):
                findings.append({
                    "category": category,
                    "law": info["법령"],
                    "severity": info["심각도"],
                    "matched": match.group(0),
                    "position": match.start(),
                })
    return findings


def detect_missing_sections(text: str) -> list[dict]:
    """필수/권고 항목 누락 검출 (룰 베이스, LLM 호출 없음)."""
    missing = []
    for section, patterns in REQUIRED_SECTIONS.items():
        if not any(re.search(p, text, flags=re.IGNORECASE) for p in patterns):
            missing.append({
                "section": section,
                "severity": "info",
                "reason": f"권고 항목 '{section}'이 본문에 명시되지 않았습니다.",
            })
    return missing


# ── LLM 의미 검수 (옵션, LLM 1회 추가 호출) ────────────────────
LLM_REVIEW_PROMPT = """다음은 한국 채용공고(JD) 본문이다. 차별·배제·법적 위반 가능성을 점검하라.

# 점검 대상
1. 미묘한 연령 차별 ("활기찬 분위기 좋아하는 분", "MZ감성", "젊은 팀" 등)
2. 미묘한 성별 차별 ("여성 친화적 분위기", "남성 중심 팀" 등)
3. 외모/신체 차별의 우회 표현
4. 출신·학벌·종교 등 우회적 차별 신호
5. 기타 채용절차법·고용평등법·연령차별금지법 위반 가능성

# 응답 형식 (반드시 JSON만 출력)
[
  {{"category": "카테고리명", "severity": "warning|info", "snippet": "매칭된 짧은 문구", "reason": "왜 문제인지 30자 이내"}}
]

문제 없으면 빈 배열 [] 반환.

# JD 본문
{jd}
"""


def llm_review(jd_text: str) -> list[dict]:
    """LLM으로 의미 단위 검수. 일 한도 소비 1건. 실패 시 빈 리스트 반환."""
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        return []

    from core.usage import check_and_increment
    ok, _, _ = check_and_increment()
    if not ok:
        return [{
            "category": "검수 스킵",
            "severity": "info",
            "snippet": "",
            "reason": "일일 한도 초과로 LLM 검수 생략됨",
        }]

    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=api_key)
        response = client.models.generate_content(
            model="gemini-flash-lite-latest",
            contents=LLM_REVIEW_PROMPT.format(jd=jd_text),
            config=types.GenerateContentConfig(
                temperature=0.2,
                max_output_tokens=1024,
                response_mime_type="application/json",
            ),
        )
        raw = (response.text or "[]").strip()
        data = json.loads(raw)
        if not isinstance(data, list):
            return []
        return data
    except Exception as e:
        return [{
            "category": "검수 오류",
            "severity": "info",
            "snippet": "",
            "reason": f"LLM 검수 중 오류: {str(e)[:80]}",
        }]
