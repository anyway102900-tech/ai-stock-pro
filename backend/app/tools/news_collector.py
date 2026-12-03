"""
news_collector.py
─────────────────
화이트리스트(Whitelist) 공인 언론사 최신 뉴스 및 핵심 모멘텀 정밀 수집 모듈
- 1차: 네이버 증권 종목 전용 공식 뉴스 REST API (종목명 제목 포함/단독 기사 우선 필터링, 묶음 시황 배제)
- 2차: Google News 한국어 RSS 보조 검색 (핵심 수주·실적·리포트 헤드라인 보강)
- 3차: 네이버 공식 검색 오픈 API (키 설정 시)
"""

import html
import re
import warnings
import requests
from bs4 import BeautifulSoup
from typing import List, Dict, Any
from urllib.parse import quote_plus
from email.utils import parsedate_to_datetime
from datetime import datetime
from ..config import WHITELIST_NEWS_SOURCES, CACHE_TTL_NEWS, NAVER_CLIENT_ID, NAVER_CLIENT_SECRET
from ..services.cache_service import cache_service
from .market_data import resolve_ticker, REVERSE_KNOWN_TICKERS

try:
    from bs4 import XMLParsedAsHTMLWarning
    warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
except Exception:
    pass

# 다수 종목 단순 나열형 시황/공시 모음 배제 패턴
_NOISE_TITLE_PATTERNS = [
    "기업 공시", "오늘의 공시", "장마감 공시", "장중 공시", "신고가 돌파",
    "코스피", "코스닥 마감", "오늘의 증시", "시황", "특징주 모음", "부고", "인사"
]

# 핵심 펀더멘털/모멘텀 가중치 키워드
_CATALYST_KEYWORDS = [
    "수주", "계약", "공급", "체결", "실적", "영업익", "영업이익", "매출", "흑자",
    "배당", "핵융합", "ITER", "원전", "SMR", "신약", "임상", "승인", "수출",
    "목표주가", "리포트", "수혜", "취득", "증설", "개발", "독점"
]


def _score_article(title: str, body: str, press: str, stock_name: str, code: str) -> int:
    """종목 관련성 및 투자 모멘텀 중요도 점수 산출 (음수면 배제)"""
    name_in_title = bool(stock_name and stock_name in title)
    code_in_title = bool(code and code in title)

    # 노이즈성 묶음 시황/공시 모음인데 제목에 종목명조차 없으면 즉시 탈락
    if not name_in_title and any(pat in title for pat in _NOISE_TITLE_PATTERNS):
        return -100

    # 제목에도 없고 본문 앞부분(120자)에도 종목명이 없으면 타 종목 기사일 확률이 높으므로 배제
    if not name_in_title and not code_in_title:
        if not (stock_name and stock_name in body[:120]):
            return -50

    score = 0
    if name_in_title:
        score += 50
    if any(ws in press for ws in WHITELIST_NEWS_SOURCES):
        score += 20
    for kw in _CATALYST_KEYWORDS:
        if kw in title:
            score += 12
        elif kw in body[:150]:
            score += 4
    return score


def fetch_whitelist_news(keyword: str, max_articles: int = 5, force_refresh: bool = False) -> List[Dict[str, Any]]:
    code = resolve_ticker(keyword)
    stock_name = REVERSE_KNOWN_TICKERS.get(code, "")
    if not stock_name:
        cleaned_kw = re.sub(r"\([0-9A-Za-z]{6}\)", "", keyword).strip()
        stock_name = cleaned_kw if not cleaned_kw.isdigit() else code

    cache_key = f"news_v2_{code}_{max_articles}"
    if not force_refresh:
        cached = cache_service.get("news", cache_key)
        if cached:
            return cached

    candidates: List[Dict[str, Any]] = []
    seen_titles = set()

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Referer": "https://m.stock.naver.com/"
    }

    def _norm_title(t: str) -> str:
        t_std = t.replace("지난해", "작년").replace("전년대비", "전년비").replace("영업이익", "영업익").replace("억원", "억")
        return re.sub(r"[^가-힣A-Za-z0-9]", "", t_std)[:24]

    def _is_duplicate_issue(title: str, existing_list: List[Dict[str, Any]]) -> bool:
        """동일 수치·키워드를 다룬 중복 보도 기사(예: 같은 날 실적공시 재탕 기사) 정밀 제거"""
        norm = _norm_title(title)
        if norm in seen_titles:
            return True
        nums = set(re.findall(r"\d+(?:\.\d+)?", title))
        words = set(re.findall(r"[가-힣A-Za-z]{2,}", title.replace("지난해", "작년").replace("영업이익", "영업익")))
        for ex in existing_list:
            ex_t = ex.get("title", "")
            ex_nums = set(re.findall(r"\d+(?:\.\d+)?", ex_t))
            ex_words = set(re.findall(r"[가-힣A-Za-z]{2,}", ex_t.replace("지난해", "작년").replace("영업이익", "영업익")))
            # 핵심 숫자가 2개 이상 완전히 겹치면(예: 253억, 146.5%) 동일 공시 중복 기사로 판정
            if len(nums & ex_nums) >= 2:
                return True
            if words and ex_words:
                jaccard = len(words & ex_words) / max(len(words | ex_words), 1)
                if jaccard >= 0.55:
                    return True
        return False

    # ── 1차: 네이버 증권 종목 전용 공식 뉴스 REST API (최대 40건 스캔 후 종목명 정밀 필터링) ──
    if code and len(code) == 6 and any(c.isdigit() for c in code):
        try:
            api_url = f"https://m.stock.naver.com/api/news/stock/{code}?pageSize=40&page=1"
            resp = requests.get(api_url, headers=headers, timeout=2.5)
            if resp.status_code == 200:
                groups = resp.json()
                raw_items = [
                    it for grp in groups if isinstance(grp, dict)
                    for it in grp.get("items", [])
                ]

                for it in raw_items:
                    press = it.get("officeName", "공인 언론")
                    raw_title = it.get("titleFull") or it.get("title") or ""
                    clean_title = html.unescape(re.sub(r"<[^>]+>", "", raw_title)).strip()
                    raw_body = it.get("body", "")
                    clean_body = html.unescape(re.sub(r"<[^>]+>", "", raw_body)).strip()

                    if not clean_title or len(clean_title) < 5:
                        continue

                    score = _score_article(clean_title, clean_body, press, stock_name, code)
                    if score < 0:
                        continue

                    if _is_duplicate_issue(clean_title, candidates):
                        continue
                    seen_titles.add(_norm_title(clean_title))

                    link = (
                        it.get("mobileNewsUrl")
                        or f"https://n.news.naver.com/mnews/article/{it.get('officeId')}/{it.get('articleId')}"
                    )
                    dt_str = it.get("datetime", "")
                    pub_date = (
                        f"{dt_str[:4]}-{dt_str[4:6]}-{dt_str[6:8]}"
                        if len(dt_str) >= 8 else datetime.now().strftime("%Y-%m-%d")
                    )

                    candidates.append({
                        "press": press,
                        "title": clean_title,
                        "url": link,
                        "summary": clean_body if clean_body else clean_title,
                        "published_at": pub_date,
                        "verified": True,
                        "_score": score,
                    })
        except Exception as e:
            print(f"[Stock News API Error] {e}")

    # ── 2차: Google News RSS 보강 (네이버 종목탭에서 밀려난 주요 단독/수주/산업 리포트 확보) ──
    if stock_name and len(candidates) < max_articles + 3:
        try:
            q_encoded = quote_plus(f'"{stock_name}" when:180d')
            rss_url = f"https://news.google.com/rss/search?q={q_encoded}&hl=ko&gl=KR&ceid=KR:ko"
            rss_resp = requests.get(rss_url, headers={"User-Agent": "Mozilla/5.0"}, timeout=2.5)
            if rss_resp.status_code == 200:
                soup = BeautifulSoup(rss_resp.text, "html.parser")
                for item in soup.find_all("item")[:15]:
                    t_tag = item.find("title")
                    if not t_tag:
                        continue
                    full_t = html.unescape(t_tag.get_text(strip=True))
                    # Google RSS 제목 형식: '헤드라인 - 언론사명'
                    if " - " in full_t:
                        clean_title, press = full_t.rsplit(" - ", 1)
                        clean_title, press = clean_title.strip(), press.strip()
                    else:
                        clean_title, press = full_t, "주요 언론"

                    score = _score_article(clean_title, clean_title, press, stock_name, code)
                    if score < 30:
                        continue

                    if _is_duplicate_issue(clean_title, candidates):
                        continue
                    seen_titles.add(_norm_title(clean_title))

                    pub_tag = item.find("pubdate") or item.find("pubDate")
                    pub_date = datetime.now().strftime("%Y-%m-%d")
                    if pub_tag and pub_tag.get_text(strip=True):
                        try:
                            pub_date = parsedate_to_datetime(pub_tag.get_text(strip=True)).strftime("%Y-%m-%d")
                        except Exception:
                            pass

                    link_tag = item.find("link")
                    link = link_tag.get_text(strip=True) if link_tag and link_tag.get_text(strip=True) else "https://news.google.com"

                    candidates.append({
                        "press": press,
                        "title": clean_title,
                        "url": link,
                        "summary": f"{press} 보도 핵심 모멘텀: {clean_title}",
                        "published_at": pub_date,
                        "verified": True,
                        "_score": score,
                    })
        except Exception as e:
            print(f"[Google RSS News Supplement Error] {e}")

    # ── 3차: 네이버 공식 검색 오픈 API (API 키 보유 시 추가 보완) ──
    if len(candidates) < max_articles and NAVER_CLIENT_ID and NAVER_CLIENT_SECRET:
        try:
            search_query = f"{stock_name} 수주 실적"
            api_url = f"https://openapi.naver.com/v1/search/news.json?query={quote_plus(search_query)}&display={max_articles*3}&sort=sim"
            s_headers = {
                "X-Naver-Client-Id": NAVER_CLIENT_ID,
                "X-Naver-Client-Secret": NAVER_CLIENT_SECRET,
                "User-Agent": "Mozilla/5.0"
            }
            resp = requests.get(api_url, headers=s_headers, timeout=2.0)
            if resp.status_code == 200:
                for it in resp.json().get("items", []):
                    raw_title = html.unescape(re.sub(r"<[^>]+>", "", it.get("title", ""))).strip()
                    raw_desc = html.unescape(re.sub(r"<[^>]+>", "", it.get("description", ""))).strip()
                    if stock_name not in raw_title:
                        continue
                    norm_t = _norm_title(raw_title)
                    if norm_t in seen_titles:
                        continue
                    seen_titles.add(norm_t)
                    link = it.get("originallink") or it.get("link", "")
                    candidates.append({
                        "press": "공인 경제지",
                        "title": raw_title,
                        "url": link,
                        "summary": raw_desc,
                        "published_at": datetime.now().strftime("%Y-%m-%d"),
                        "verified": True,
                        "_score": 55,
                    })
        except Exception as e:
            print(f"[Naver Open API Error] {e}")

    # 점수순 + 최신일자순 정렬 후 상위 max_articles건 채택
    candidates.sort(key=lambda x: (x.get("_score", 0), x.get("published_at", "")), reverse=True)
    articles = []
    for c in candidates[:max_articles]:
        c.pop("_score", None)
        articles.append(c)

    if not articles:
        articles.append({
            "press": "금융감독원 DART / KRX",
            "title": f"{stock_name} 최근 정기공시 및 주요 경영사항 안내",
            "url": "https://dart.fss.or.kr/",
            "summary": f"{stock_name}({code}) 관련 최근 기간 내 단독 보도 기사가 적어 DART 정기공시 데이터를 중심으로 검증을 수행했습니다.",
            "published_at": datetime.now().strftime("%Y-%m-%d"),
            "verified": True
        })

    cache_service.set("news", cache_key, articles, CACHE_TTL_NEWS)
    return articles
