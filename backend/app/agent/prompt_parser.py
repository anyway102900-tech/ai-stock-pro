import re
from typing import Dict, Any, List
from ..tools.market_data import KNOWN_TICKERS, REVERSE_KNOWN_TICKERS

STOPWORDS = {
    "의", "에", "를", "을", "은", "는", "이", "가", "과", "와", "로", "으로",
    "오늘", "오늘의", "단타", "뉴스", "시장", "조건", "5개", "7개", "전체", "모닝브리핑",
    "브리핑", "추천", "발굴", "전망", "분석", "종목", "기업", "대상", "테마", "주식", "섹터",
    "매수", "매도", "주가", "리포트", "심층", "정밀", "팩트체크", "알려줘", "해줘", "부탁해",
    "비교", "비교해줘", "빠르게", "요약", "적정주가", "밸류에이션", "할인율", "가정"
}

_SORTED_STOCK_NAMES: List[str] = sorted(
    [name for name in KNOWN_TICKERS.keys() if len(name) >= 2 and name not in STOPWORDS],
    key=len,
    reverse=True
)


def _strip_josa(word: str) -> str:
    return re.sub(r'(은|는|이|가|을|를|의|도|만|과|와|으로|로)$', '', word)


def extract_multiple_symbols(prompt_text: str) -> List[str]:
    """프롬프트에서 1개 또는 2개 이상의 복수 종목(비교 모드용)을 등장 순서대로 정확히 추출"""
    cleaned = prompt_text.strip()
    found: List[str] = []
    occupied_spans: List[tuple] = []

    def _overlaps(s: int, e: int) -> bool:
        return any(not (e <= os_ or s >= oe_) for os_, oe_ in occupied_spans)

    # 1. '종목명 (094820)' 패턴 모두 추출
    for m in re.finditer(r'([가-힣A-Za-z0-9&\.\-_]+)\s*\(([0-9A-Za-z]{6})\)', cleaned):
        code = m.group(2).upper()
        if any(c.isdigit() for c in code):
            sym = REVERSE_KNOWN_TICKERS.get(code, m.group(1).strip() or code)
            if sym not in found:
                found.append(sym)
            occupied_spans.append((m.start(), m.end()))

    # 2. 단독 6자리 종목코드 모두 추출
    for m in re.finditer(r'(?<![0-9A-Za-z])([0-9A-Za-z]{6})(?![0-9A-Za-z])', cleaned):
        if _overlaps(m.start(), m.end()):
            continue
        code = m.group(1).upper()
        if any(c.isdigit() for c in code) and not code.isalpha():
            if code in REVERSE_KNOWN_TICKERS or code.isdigit():
                sym = REVERSE_KNOWN_TICKERS.get(code, code)
                if sym not in found:
                    found.append(sym)
                occupied_spans.append((m.start(), m.end()))

    # 3. 긴 프롬프트(RICE 템플릿)가 아닌 일반 입력에서 쉼표/VS/슬래시/공백 기반 KRX 전 종목 매칭
    is_rice = any(k in cleaned for k in ["R (Role)", "I (Instruction)", "E (Example)"])
    if not is_rice and len(cleaned) <= 120:
        upper_text = cleaned.upper()
        tokens = [_strip_josa(re.sub(r'[^가-힣A-Za-z0-9]', '', tok)) for tok in re.split(r'[\s,;/|+]+|(?i:\bvs\.?\b)', cleaned) if tok.strip()]
        token_upper_set = {t.upper() for t in tokens if t}
        matches_with_pos = []
        for stock_name in _SORTED_STOCK_NAMES:
            su = stock_name.upper()
            idx = upper_text.find(su)
            if idx == -1:
                continue
            if _overlaps(idx, idx + len(su)):
                continue
            if len(stock_name) == 2 and su not in token_upper_set:
                continue
            occupied_spans.append((idx, idx + len(su)))
            matches_with_pos.append((idx, stock_name))

        matches_with_pos.sort(key=lambda x: x[0])
        for _, sname in matches_with_pos:
            if sname not in found:
                found.append(sname)

    return found[:5]


def parse_rice_prompt(prompt_text: str) -> Dict[str, Any]:
    """
    명세서 Step 1:
      - 종목 수 분기 (1개 단일 종목 vs 2개 이상 복수 종목 비교 COMPARE)
      - 3대 분석 모드 분기: DEFAULT(종합 리포트) / SWOT_QUICK(SWOT 빠른 요약) / DCF_VALUATION(DCF·밸류 정밀)
      - 투자 맥락(기간·관점) 및 기존 RICE 메뉴 하위 호환 파싱
    """
    cleaned_prompt = prompt_text.strip()
    is_rice_format = any(k in cleaned_prompt for k in ["R (Role)", "I (Instruction)", "E (Example)", "출력 형식"])

    # 1. 3대 분석 모드 감지
    report_mode = "DEFAULT"  # DEFAULT | SWOT_QUICK | DCF_VALUATION
    if any(k in cleaned_prompt for k in ["SWOT만", "빠르게", "빠른 요약", "요약만", "강점/리스크만", "[모드:SWOT]"]):
        report_mode = "SWOT_QUICK"
    elif any(k in cleaned_prompt for k in ["DCF 정밀", "적정주가만", "가정 확인", "할인율 조정", "밸류에이션만", "밸류 정밀", "[모드:DCF]"]):
        report_mode = "DCF_VALUATION"

    # 모드 태그 제거 후 종목 추출
    clean_for_sym = re.sub(r'\[모드:[A-Z_]+\]', '', cleaned_prompt).strip()

    # 투자 맥락 추출 (기본: 6개월~1년, 중위험·중수익)
    horizon = "6개월~1년 (기본)"
    for h_pat in ["3개월", "단기", "6개월", "1년", "2년", "3년", "장기"]:
        if h_pat in clean_for_sym:
            horizon = f"{h_pat} 투자 관점"
            break

    menu_type = "GENERAL"
    style = "GROWTH"
    top_n = 5

    if "7개" in clean_for_sym or "TOP 7" in clean_for_sym or "TOP7" in clean_for_sym:
        top_n = 7
    elif "5개" in clean_for_sym or "TOP 5" in clean_for_sym or "TOP5" in clean_for_sym:
        top_n = 5

    if any(k in clean_for_sym for k in ["가치주 발굴", "가치주", "저PBR", "배당", "배당수익률", "상대가치 저평가"]):
        style = "VALUE"

    if any(k in clean_for_sym for k in ["종목발굴", "TOP 5", "TOP 7", "성장주 발굴", "가치주 발굴", "스크리닝"]):
        menu_type = "DISCOVERY"
    elif is_rice_format and any(k in clean_for_sym for k in ["듀퐁", "DuPont", "재무 분석", "재무 종합분석"]):
        menu_type = "FINANCIAL"
    elif any(k in clean_for_sym for k in ["모닝브리핑", "단타 모닝브리핑", "새벽 공시"]):
        menu_type = "MORNING"
    elif any(k in clean_for_sym for k in ["포트폴리오 구성", "1000만원", "자산배분", "리밸런싱"]):
        menu_type = "PORTFOLIO"
    elif any(k in clean_for_sym for k in ["ETF", "총보수", "TER", "추종 지수", "추적오차"]):
        menu_type = "ETF"

    # 섹터 감지
    sector = "AI"
    if any(k in clean_for_sym for k in ["에너지", "원자력", "원전", "핵융합", "태양광", "풍력", "수소", "전력망", "전력", "발전", "신재생"]):
        sector = "ENERGY"
    elif any(k in clean_for_sym for k in ["2차전지", "배터리", "양극재", "음극재", "리튬"]):
        sector = "BATTERY"
    elif any(k in clean_for_sym for k in ["바이오", "제약", "헬스케어", "신약", "의료기기"]):
        sector = "BIO"
    elif any(k in clean_for_sym for k in ["방산", "조선", "방위산업", "우주항공", "항공우주"]):
        sector = "DEFENSE"
    elif any(k in clean_for_sym for k in ["자동차", "모빌리티", "자율주행", "완성차"]):
        sector = "AUTO"
    elif any(k in clean_for_sym for k in ["플랫폼", "인터넷", "게임", "엔터", "콘텐츠"]):
        sector = "PLATFORM"

    # 복수 종목 및 단일 종목 추출
    symbols = extract_multiple_symbols(clean_for_sym)
    symbol = symbols[0] if symbols else None

    if len(symbols) >= 2 and menu_type == "GENERAL":
        menu_type = "COMPARE"

    if not symbol:
        etf_match = re.search(
            r'(?:KODEX|TIGER|ACE|SOL|PLUS|ARIRANG|KBSTAR|RISE|HANARO|TIMEFOLIO|KOSEF)\s*[가-힣A-Za-z0-9\-_+&]+',
            clean_for_sym
        )
        if etf_match:
            symbol = etf_match.group(0).strip()
            symbols = [symbol]
            menu_type = "ETF"

    if not symbol:
        symbol_match = re.search(r'(?:분석\s*대상|종목명|대상\s*종목|기업명|구성\s*종목)[:\s]*([가-힣A-Za-z0-9\s,&\.\-_]+)', clean_for_sym)
        if symbol_match:
            cand_line = symbol_match.group(1).split('\n')[0].strip()
            cands = [c.strip() for c in cand_line.split(',') if c.strip() and c.strip() not in STOPWORDS]
            if cands:
                symbols = cands[:5]
                symbol = symbols[0]
                if len(symbols) >= 2:
                    menu_type = "COMPARE"

    if not symbol and menu_type not in ("DISCOVERY", "MORNING"):
        for raw_tok in clean_for_sym.split():
            tok_clean = _strip_josa(re.sub(r'[^가-힣A-Za-z0-9&\.\-]', '', raw_tok))
            if len(tok_clean) >= 2 and tok_clean not in STOPWORDS:
                symbol = tok_clean
                symbols = [symbol]
                break

    if not symbol:
        if sector == "ENERGY":
            symbol = "두산에너빌리티"
        elif sector == "BATTERY":
            symbol = "LG에너지솔루션"
        elif sector == "BIO":
            symbol = "삼성바이오로직스"
        elif sector == "DEFENSE":
            symbol = "한화에어로스페이스"
        elif menu_type == "MORNING":
            symbol = "HD현대일렉트릭"
        elif menu_type == "DISCOVERY":
            symbol = "SK텔레콤" if style == "VALUE" else "리노공업"
        else:
            symbol = clean_for_sym[:20] if clean_for_sym else "삼성전자"
        symbols = [symbol]

    budget = 10_000_000
    budget_match = re.search(r'(?:총 투자금|투자금)[:\s]*([0-9]+)만원', clean_for_sym)
    if budget_match:
        budget = int(budget_match.group(1)) * 10_000

    return {
        "menu_type": menu_type,
        "report_mode": report_mode,
        "horizon": horizon,
        "sector": sector,
        "style": style,
        "top_n": top_n,
        "symbol": symbol,
        "symbols": symbols,
        "budget": budget,
        "raw_prompt": prompt_text
    }
