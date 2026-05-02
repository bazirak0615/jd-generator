import os
import re
import requests
from dotenv import load_dotenv

load_dotenv()

NAVER_ENDPOINT = "https://openapi.naver.com/v1/search/webkr.json"
NEWS_ENDPOINT = "https://openapi.naver.com/v1/search/news.json"


def _strip_tags(text: str) -> str:
    return re.sub(r"<[^>]+>", "", text or "").strip()


def _call(url: str, query: str, display: int = 5) -> list[dict]:
    client_id = os.getenv("NAVER_CLIENT_ID")
    client_secret = os.getenv("NAVER_CLIENT_SECRET")
    if not client_id or not client_secret:
        raise RuntimeError("NAVER_CLIENT_ID / NAVER_CLIENT_SECRET 환경변수가 없습니다. .env 확인 필요.")

    headers = {
        "X-Naver-Client-Id": client_id,
        "X-Naver-Client-Secret": client_secret,
    }
    params = {"query": query, "display": display, "sort": "sim"}
    res = requests.get(url, headers=headers, params=params, timeout=10)
    res.raise_for_status()
    return res.json().get("items", [])


def search_company(company: str) -> dict:
    """회사명으로 네이버 웹문서·뉴스 검색해서 스니펫 묶음 반환."""
    from core.enrich import enrich

    web_items = _call(NAVER_ENDPOINT, company, display=5)
    news_items = _call(NEWS_ENDPOINT, company, display=3)

    web = [
        {"title": _strip_tags(it["title"]), "snippet": _strip_tags(it["description"]), "link": it.get("link", "")}
        for it in web_items
    ]
    news = [
        {"title": _strip_tags(it["title"]), "snippet": _strip_tags(it["description"]), "link": it.get("link", "")}
        for it in news_items
    ]
    enrichment = enrich(company, web)
    return {"web": web, "news": news, **enrichment}


def format_snippets(search_result: dict) -> str:
    """LLM 프롬프트에 주입할 텍스트 형태로 변환."""
    lines = []

    if search_result.get("homepage_text"):
        lines.append("## 회사 공식 홈페이지 본문")
        lines.append(f"(URL: {search_result.get('homepage_url', '')})")
        lines.append(search_result["homepage_text"])
        lines.append("")

    if search_result.get("web"):
        lines.append("## 웹 문서")
        for i, item in enumerate(search_result["web"], 1):
            lines.append(f"{i}. {item['title']}\n   {item['snippet']}")

    if search_result.get("news"):
        lines.append("\n## 뉴스")
        for i, item in enumerate(search_result["news"], 1):
            lines.append(f"{i}. {item['title']}\n   {item['snippet']}")

    if not lines:
        return "(검색 결과가 부족합니다. 일반론으로 작성하지 말고 [확인 필요]로 표시할 것.)"
    return "\n".join(lines)
