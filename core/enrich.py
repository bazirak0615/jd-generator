import ipaddress
import re
import socket
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

EXCLUDE_DOMAIN_PATTERNS = (
    "news.", "blog.", "cafe.", "post.", "shopping.", "kin.",
    "wikipedia.org", "namu.wiki", "tistory.com",
    "youtube.com", "instagram.com", "facebook.com", "linkedin.com",
    "saramin.co.kr", "jobkorea.co.kr", "wanted.co.kr", "rocketpunch.com",
)

# SSRF 방어 — 외부에서 받은 URL을 fetch하기 전 사설/예약 IP 차단 필수
ALLOWED_SCHEMES = {"http", "https"}


def _domain(url: str) -> str:
    return urlparse(url).netloc.lower()


def _is_safe_url(url: str) -> bool:
    """URL이 외부 공개 IP로 해석되는지 검증. 사설/루프백/예약 IP는 차단 (SSRF 방어)."""
    parsed = urlparse(url)
    if parsed.scheme not in ALLOWED_SCHEMES:
        return False
    host = parsed.hostname
    if not host:
        return False
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return False
    for info in infos:
        ip_str = info[4][0]
        try:
            ip = ipaddress.ip_address(ip_str)
        except ValueError:
            return False
        if (
            ip.is_private or ip.is_loopback or ip.is_link_local
            or ip.is_multicast or ip.is_reserved or ip.is_unspecified
        ):
            return False
    return True


def _normalize(s: str) -> str:
    return re.sub(r"[^a-z0-9가-힣]", "", s.lower())


def find_likely_homepage(web_results: list[dict], company: str) -> str | None:
    """네이버 검색 웹 결과에서 회사 공식 홈페이지로 보이는 URL을 점수화로 선택."""
    norm_company = _normalize(company)
    candidates = []

    for item in web_results:
        url = (item.get("link") or "").strip()
        if not url or not url.startswith("http"):
            continue
        domain = _domain(url)
        if any(p in domain for p in EXCLUDE_DOMAIN_PATTERNS):
            continue

        score = 0.0
        # 회사명이 도메인에 포함되면 강한 가산점
        norm_domain = re.sub(r"[^a-z0-9가-힣]", "", domain)
        if norm_company and norm_company in norm_domain:
            score += 10
        # 한국 회사 도메인 가중
        if domain.endswith(".co.kr") or domain.endswith(".kr"):
            score += 3
        elif domain.endswith(".com"):
            score += 2
        # 짧은 URL = 루트일 확률 높음
        score -= len(url) * 0.01
        # 첫 결과 우대 (네이버 정렬 신호)
        score += max(0, 5 - len(candidates))

        candidates.append((score, url))

    if not candidates:
        return None
    candidates.sort(reverse=True)
    return candidates[0][1]


def fetch_homepage_text(url: str, timeout: int = 8, max_lines: int = 40) -> str:
    """홈페이지 본문 텍스트 추출. SSRF 방어 + 실패 시 빈 문자열."""
    if not _is_safe_url(url):
        return ""
    try:
        res = requests.get(
            url,
            timeout=timeout,
            headers={"User-Agent": "Mozilla/5.0 (compatible; JDGenBot/1.0)"},
            allow_redirects=False,
        )
        res.raise_for_status()
        soup = BeautifulSoup(res.content, "html.parser")
        for tag in soup(["script", "style", "noscript", "nav", "footer", "header", "iframe", "svg"]):
            tag.decompose()
        text = soup.get_text(separator="\n", strip=True)
        lines = [ln for ln in text.split("\n") if 5 < len(ln) < 300]
        # 중복 제거 + 상위 max_lines줄
        seen = set()
        result = []
        for ln in lines:
            if ln not in seen:
                seen.add(ln)
                result.append(ln)
                if len(result) >= max_lines:
                    break
        return "\n".join(result)
    except Exception:
        return ""


def enrich(company: str, web_results: list[dict]) -> dict:
    """회사 정보 보강 — 홈페이지 자동 탐지 + 본문 추출."""
    homepage_url = find_likely_homepage(web_results, company)
    homepage_text = fetch_homepage_text(homepage_url) if homepage_url else ""
    return {
        "homepage_url": homepage_url,
        "homepage_text": homepage_text,
    }
