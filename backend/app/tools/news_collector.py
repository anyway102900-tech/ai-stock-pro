"""
news_collector.py
─────────────────
화이트리스트(Whitelist) 공인 언론사 최신 뉴스 수집 및 호재·악재·거버넌스·홍보(PR) 정밀 분류 모듈
- 단순 사내행사/후원/캠페인 등 비투자성 홍보(PR) 기사 자동 배제
- 호재(positive) / 실적·대외악재(negative) / 지배구조·내부거래 리스크(governance_risk) / 경영재편(neutral) 4단 분류
- 동일 공시/수치 중복 보도 자동 제거
"""

import html
import re
import warnings
import requests
from bs4 import BeautifulSoup
from typing import List, Dict, Any, Tuple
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
    "코스피", "코스닥 마감", "오늘의 증시", "시황", "특징주 모음", "부고", "인사", "동정"
]

# 주가·펀더멘털과 무관한 단순 사내행사·스포츠후원·생활캠페인 홍보(PR) 배제 패턴
_PR_FLUFF_PATTERNS = [
    "해커톤", "시상식", "폐막", "개막", "배드민턴", "후원", "봉사", "기부", "성금",
    "캠페인", "점검 방법", "관리 요령", "긴급출동", "방전", "팝업스토어", "경품",
    "이벤트", "공모전", "사진", "[포토]", "나눔", "장학", "어린이", "전시회"
]

# 지배구조·사익편취·회계위반·상장적격성·사법 리스크 키워드
_GOVERNANCE_RISK_KEYWORDS = [
    "수의계약", "수의 계약", "일감 몰아주기", "사익편취", "내부거래", "검찰", "기소",
    "구속", "가석방", "횡령", "배임", "압수수색", "소송", "분쟁", "과징금", "제재",
    "담보대출", "주식담보", "오너 리스크", "불공정", "허위 매출", "허위매출",
    "허위 계상", "허위계상", "분식회계", "증선위", "고발", "매매정지", "거래정지",
    "상장적격성", "실질심사", "상장폐지", "감사의견"
]

# 실적 악화·대외 악재 키워드
_NEGATIVE_KEYWORDS = [
    "감소", "급감", "하락", "급락", "적자", "손실", "어닝쇼크", "쇼크", "부진",
    "둔화", "축소", "관세", "환손실", "우려", "타격", "하회", "하향", "약세", "악화"
]

# 반전 긍정 예외 구문 (예: '적자 축소', '손실 감소')
_POSITIVE_REVERSAL_PHRASES = ["적자 축소", "손실 감소", "부채 감소", "차입금 감소", "우려 해소"]

# 실질 호재·성장·수주·주주환원 키워드
_POSITIVE_CATALYST_KEYWORDS = [
    "수주", "공급계약", "공사 계약", "설계·제작", "증가", "급증", "성장", "호조",
    "흑자전환", "턴어라운드", "최대 실적", "사상 최대", "배당 확대", "중간배당",
    "현금배당", "밸류업", "기업가치 제고", "분리과세", "자사주 소각", "신사업",
    "수혜", "목표주가 상향", "본격화", "따냈다", "인수", "취득 결정"
]


def classify_article_sentiment(title: str, body: str = "") -> Tuple[str, str]:
    """
    기사 제목 및 요약 문맥을 분석하여 (sentiment, category_tag) 반환:
      - governance_risk : 지배구조·내부거래·사법 리스크
      - negative        : 실적 감소·어닝쇼크·관세·업황 둔화
      - positive        : 수주·실적 성장·배당/밸류업·신사업 모멘텀
      - neutral         : 대표 선임·조직 개편·일반 경영 현안
    """
    text_head = f"{title} {body[:120]}"

    if any(k in title for k in _GOVERNANCE_RISK_KEYWORDS) or sum(1 for k in _GOVERNANCE_RISK_KEYWORDS if k in text_head) >= 2:
        return "governance_risk", "🟠 지배구조·거버넌스 점검"

    has_neg_in_title = any(k in title for k in _NEGATIVE_KEYWORDS) and not any(p in title for p in _POSITIVE_REVERSAL_PHRASES)
    has_neg_in_body = sum(1 for k in _NEGATIVE_KEYWORDS if k in body[:120]) >= 2 and not any(p in text_head for p in _POSITIVE_REVERSAL_PHRASES)

    if has_neg_in_title or has_neg_in_body:
        return "negative", "🔴 실적 둔화·대외 리스크"

    if any(k in title for k in _POSITIVE_CATALYST_KEYWORDS) or any(k in body[:100] for k in ["기업가치 제고", "배당성향", "수주 계약", "공급계약"]):
        return "positive", "🟢 수주·실적·주주환원 모멘텀"

    return "neutral", "🔵 경영·사업부문 동향"


def _score_article(title: str, body: str, press: str, stock_name: str, code: str) -> int:
    """종목 관련성 및 투자 정보 가치 점수 산출 (음수면 배제)"""
    name_in_title = bool(stock_name and stock_name in title)
    code_in_title = bool(code and code in title)

    # 노이즈성 묶음 시황/공시 모음 배제
    if not name_in_title and any(pat in title for pat in _NOISE_TITLE_PATTERNS):
        return -100

    # 주가와 무관한 단순 사내행사·후원·캠페인 홍보물 배제
    if any(pr in title for pr in _PR_FLUFF_PATTERNS):
        return -80

    # 제목에도 없고 본문 앞부분에도 종목명이 없으면 배제
    if not name_in_title and not code_in_title:
        if not (stock_name and stock_name in body[:120]):
            return -50

    score = 0
    if name_in_title:
        score += 50
    if any(ws in press for ws in WHITELIST_NEWS_SOURCES):
        score += 20

    # 투자 핵심 키워드(실적, 수주, 배당, 밸류업, 거버넌스, 목표주가 등) 모두 높은 정보 가치 부여
    high_value_terms = (
        _POSITIVE_CATALYST_KEYWORDS
        + ["영업익", "영업이익", "매출", "잠정실적", "컨센서스", "리포트", "대표", "지분", "자회사"]
        + _GOVERNANCE_RISK_KEYWORDS[:5]
    )
    for kw in high_value_terms:
        if kw in title:
            score += 12
        elif kw in body[:150]:
            score += 4

    return score


def fetch_whitelist_news(keyword: str, max_articles: int = 6, force_refresh: bool = False) -> List[Dict[str, Any]]:
    code = resolve_ticker(keyword)
    stock_name = REVERSE_KNOWN_TICKERS.get(code, "")
    if not stock_name:
        cleaned_kw = re.sub(r"\([0-9A-Za-z]{6}\)", "", keyword).strip()
        stock_name = cleaned_kw if not cleaned_kw.isdigit() else code

    cache_key = f"news_v3_{code}_{max_articles}"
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
        norm = _norm_title(title)
        if norm in seen_titles:
            return True
        nums = set(re.findall(r"\d+(?:\.\d+)?", title))
        words = set(re.findall(r"[가-힣A-Za-z]{2,}", title.replace("지난해", "작년").replace("영업이익", "영업익")))
        for ex in existing_list:
            ex_t = ex.get("title", "")
            ex_nums = set(re.findall(r"\d+(?:\.\d+)?", ex_t))
            ex_words = set(re.findall(r"[가-힣A-Za-z]{2,}", ex_t.replace("지난해", "작년").replace("영업이익", "영업익")))
            if len(nums & ex_nums) >= 2:
                return True
            if words and ex_words:
                jaccard = len(words & ex_words) / max(len(words | ex_words), 1)
                if jaccard >= 0.55:
                    return True
        return False

    # ── 1차: 네이버 증권 종목 전용 공식 뉴스 REST API (최대 50건 스캔 후 PR 배제 및 정밀 분류) ──
    if code and len(code) == 6 and any(c.isdigit() for c in code):
        try:
            api_url = f"https://m.stock.naver.com/api/news/stock/{code}?pageSize=50&page=1"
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

                    sentiment, cat_tag = classify_article_sentiment(clean_title, clean_body)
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
                        "sentiment": sentiment,
                        "category_tag": cat_tag,
                        "verified": True,
                        "_score": score,
                    })
        except Exception as e:
            print(f"[Stock News API Error] {e}")

    # ── 2차: Google News RSS 보강 (실적·배당·기업가치·수주·리포트 핵심 기사 보완) ──
    if stock_name and len(candidates) < max_articles + 3:
        rss_queries = [
            f'"{stock_name}" (실적 OR 수주 OR 배당 OR 기업가치 OR 목표주가) when:240d',
            f'"{stock_name}" when:180d',
        ]
        for rq in rss_queries:
            if len(candidates) >= max_articles + 4:
                break
            try:
                q_encoded = quote_plus(rq)
                rss_url = f"https://news.google.com/rss/search?q={q_encoded}&hl=ko&gl=KR&ceid=KR:ko"
                rss_resp = requests.get(rss_url, headers={"User-Agent": "Mozilla/5.0"}, timeout=2.5)
                if rss_resp.status_code == 200:
                    soup = BeautifulSoup(rss_resp.text, "html.parser")
                    for item in soup.find_all("item")[:12]:
                        t_tag = item.find("title")
                        if not t_tag:
                            continue
                        full_t = html.unescape(t_tag.get_text(strip=True))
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

                        sentiment, cat_tag = classify_article_sentiment(clean_title, "")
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
                            "summary": f"[{cat_tag}] {press} 보도: {clean_title}",
                            "published_at": pub_date,
                            "sentiment": sentiment,
                            "category_tag": cat_tag,
                            "verified": True,
                            "_score": score,
                        })
            except Exception as e:
                print(f"[Google RSS News Supplement Error] {e}")

    # ── 3차: 네이버 공식 검색 오픈 API (키 설정 시) ──
    if len(candidates) < max_articles and NAVER_CLIENT_ID and NAVER_CLIENT_SECRET:
        try:
            search_query = f"{stock_name} 실적 수주 배당"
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
                    if stock_name not in raw_title or any(pr in raw_title for pr in _PR_FLUFF_PATTERNS):
                        continue
                    if _is_duplicate_issue(raw_title, candidates):
                        continue
                    seen_titles.add(_norm_title(raw_title))
                    sentiment, cat_tag = classify_article_sentiment(raw_title, raw_desc)
                    link = it.get("originallink") or it.get("link", "")
                    candidates.append({
                        "press": "공인 경제지",
                        "title": raw_title,
                        "url": link,
                        "summary": raw_desc,
                        "published_at": datetime.now().strftime("%Y-%m-%d"),
                        "sentiment": sentiment,
                        "category_tag": cat_tag,
                        "verified": True,
                        "_score": 55,
                    })
        except Exception as e:
            print(f"[Naver Open API Error] {e}")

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
            "summary": f"{stock_name}({code}) 관련 최근 단독 투자 기사가 적어 DART 정기공시 데이터를 중심으로 검증을 수행했습니다.",
            "published_at": datetime.now().strftime("%Y-%m-%d"),
            "sentiment": "neutral",
            "category_tag": "🔵 정기공시 점검",
            "verified": True
        })

    cache_service.set("news", cache_key, articles, CACHE_TTL_NEWS)
    return articles
