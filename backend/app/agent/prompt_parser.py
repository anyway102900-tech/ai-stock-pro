import re
from typing import Dict, Any, List
from ..tools.market_data import KNOWN_TICKERS, REVERSE_KNOWN_TICKERS

STOPWORDS = {
    "의", "에", "를", "을", "은", "는", "이", "가", "과", "와", "로", "으로",
    "오늘", "오늘의", "단타", "뉴스", "시장", "조건", "5개", "7개", "전체", "모닝브리핑",
    "브리핑", "추천", "발굴", "전망", "분석", "종목", "기업", "대상", "테마", "주식", "섹터",
    "매수", "매도", "주가", "리포트", "심층", "정밀", "팩트체크", "알려줘", "해줘", "부탁해"
}

# 긴 종목명부터 매칭하도록 정렬 (예: '삼성전자우' -> '삼성전자', '일진파워' -> '일진')
_SORTED_STOCK_NAMES: List[str] = sorted(
    [name for name in KNOWN_TICKERS.keys() if len(name) >= 2 and name not in STOPWORDS],
    key=len,
    reverse=True
)


def _strip_josa(word: str) -> str:
    """단어 끝 조사(은/는/이/가/을/를/의/도/만/과/와) 제거"""
    return re.sub(r'(은|는|이|가|을|를|의|도|만|과|와|으로|로)$', '', word)


def parse_rice_prompt(prompt_text: str) -> Dict[str, Any]:
    """
    RICE 프롬프트 또는 자연어/단일 종목 입력에서 메뉴 유형, 섹터, 스타일, 종목수(Top N), 대상 종목, 투자금을 정밀 파싱합니다.
    """
    cleaned_prompt = prompt_text.strip()
    is_rice_format = any(k in cleaned_prompt for k in ["R (Role)", "I (Instruction)", "E (Example)", "출력 형식"])

    # 1. 메뉴 유형 감지 (단순 종목명 입력 시 GENERAL 유지)
    menu_type = "GENERAL"
    style = "GROWTH"
    top_n = 5

    if "7개" in cleaned_prompt or "TOP 7" in cleaned_prompt or "TOP7" in cleaned_prompt:
        top_n = 7
    elif "5개" in cleaned_prompt or "TOP 5" in cleaned_prompt or "TOP5" in cleaned_prompt:
        top_n = 5

    if any(k in cleaned_prompt for k in ["가치주 발굴", "가치주", "저PBR", "배당수익률", "상대가치 저평가"]):
        style = "VALUE"

    if any(k in cleaned_prompt for k in ["종목발굴", "TOP 5", "TOP 7", "성장주 발굴", "가치주 발굴", "스크리닝"]):
        menu_type = "DISCOVERY"
    elif is_rice_format and any(k in cleaned_prompt for k in ["듀퐁", "DuPont", "재무 분석", "재무 종합분석"]):
        menu_type = "FINANCIAL"
    elif is_rice_format and any(k in cleaned_prompt for k in ["상대가치", "가중평균 적정가"]):
        menu_type = "VALUATION"
    elif is_rice_format and any(k in cleaned_prompt for k in ["경제적 해자", "Moat"]):
        menu_type = "MOAT"
    elif is_rice_format and any(k in cleaned_prompt for k in ["스트레스 테스트", "CRO"]):
        menu_type = "RISK"
    elif any(k in cleaned_prompt for k in ["모닝브리핑", "단타 모닝브리핑", "새벽 공시"]):
        menu_type = "MORNING"
    elif any(k in cleaned_prompt for k in ["포트폴리오 구성", "1000만원", "자산배분", "리밸런싱"]):
        menu_type = "PORTFOLIO"
    elif any(k in cleaned_prompt for k in ["ETF", "총보수", "TER", "추종 지수", "추적오차"]):
        menu_type = "ETF"

    # 2. 섹터(Sector) 동적 감지
    sector = "AI"
    if any(k in cleaned_prompt for k in ["에너지", "원자력", "원전", "핵융합", "태양광", "풍력", "수소", "전력망", "전력", "발전", "신재생"]):
        sector = "ENERGY"
    elif any(k in cleaned_prompt for k in ["2차전지", "배터리", "양극재", "음극재", "리튬"]):
        sector = "BATTERY"
    elif any(k in cleaned_prompt for k in ["바이오", "제약", "헬스케어", "신약", "의료기기"]):
        sector = "BIO"
    elif any(k in cleaned_prompt for k in ["방산", "조선", "방위산업", "우주항공", "항공우주"]):
        sector = "DEFENSE"
    elif any(k in cleaned_prompt for k in ["자동차", "모빌리티", "자율주행", "완성차"]):
        sector = "AUTO"
    elif any(k in cleaned_prompt for k in ["플랫폼", "인터넷", "게임", "엔터", "콘텐츠"]):
        sector = "PLATFORM"

    # 3. 분석 대상 단일/대표 종목 정밀 추출
    symbol = None

    # (A) '종목명 (094820)' 형태 우선 추출 -> 한글 종목명 보존
    paren_match = re.search(r'([가-힣A-Za-z0-9&\.\-_]+)\s*\(([0-9A-Za-z]{6})\)', cleaned_prompt)
    if paren_match:
        cand_code = paren_match.group(2).upper()
        cand_name = paren_match.group(1).strip()
        if any(c.isdigit() for c in cand_code):
            symbol = REVERSE_KNOWN_TICKERS.get(cand_code, cand_name or cand_code)

    # (B) 단독 6자리 종목코드 패턴 (예: 094820, 214370, 0009K0)
    if not symbol:
        code_match = re.search(r'(?<![0-9A-Za-z])([0-9A-Za-z]{6})(?![0-9A-Za-z])', cleaned_prompt)
        if code_match and any(c.isdigit() for c in code_match.group(1)) and not code_match.group(1).isalpha():
            cand_code = code_match.group(1).upper()
            # '1000만원' 같은 금액 오인 방지
            if cand_code in REVERSE_KNOWN_TICKERS or cand_code.isdigit():
                symbol = REVERSE_KNOWN_TICKERS.get(cand_code, cand_code)

    # (C) ETF 전용 브랜드 패턴 검사
    if not symbol:
        etf_match = re.search(
            r'(?:KODEX|TIGER|ACE|SOL|PLUS|ARIRANG|KBSTAR|RISE|HANARO|TIMEFOLIO|KOSEF)\s*[가-힣A-Za-z0-9\-_+&]+',
            cleaned_prompt
        )
        if etf_match:
            symbol = etf_match.group(0).strip()
            menu_type = "ETF"

    # (D) '분석 대상:', '종목명:' 등 명시적 라벨 매칭
    if not symbol:
        symbol_match = re.search(r'(?:분석\s*대상|종목명|대상\s*종목|기업명|구성\s*종목)[:\s]*([가-힣A-Za-z0-9\s,&\.\-_]+)', cleaned_prompt)
        if symbol_match:
            cand_line = symbol_match.group(1).split('\n')[0].strip()
            first_cand = cand_line.split(',')[0].strip()
            if first_cand and first_cand not in STOPWORDS and len(first_cand) > 1:
                symbol = first_cand

    # (E) KRX 전 종목 사전(krx_stocks.json + 기본 사전) 최장 일치 탐색
    if not symbol:
        compact_prompt = cleaned_prompt.upper()
        for stock_name in _SORTED_STOCK_NAMES:
            if stock_name.upper() in compact_prompt:
                # 2글자 종목명(예: '대상', '신원', '기아')은 단어 경계 또는 단독 토큰일 때만 매칭하여 오탐 방지
                if len(stock_name) == 2:
                    tokens = [_strip_josa(re.sub(r'[^가-힣A-Za-z0-9]', '', tok)) for tok in cleaned_prompt.split()]
                    if stock_name.upper() not in [t.upper() for t in tokens]:
                        continue
                symbol = stock_name
                if any(etf_p in stock_name for etf_p in ["KODEX", "TIGER", "ACE", "SOL", "PLUS", "ARIRANG", "RISE", "HANARO"]):
                    menu_type = "ETF"
                break

    # (F) 자연어 문장에서 불용어가 아닌 첫 핵심 어절 추출 (신규 상장주/해외 티커 대비)
    if not symbol and menu_type not in ("DISCOVERY", "MORNING"):
        for raw_tok in cleaned_prompt.split():
            tok_clean = _strip_josa(re.sub(r'[^가-힣A-Za-z0-9&\.\-]', '', raw_tok))
            if len(tok_clean) >= 2 and tok_clean not in STOPWORDS:
                symbol = tok_clean
                break

    # (G) 종목발굴/모닝브리핑 등 종목 미지정 메뉴일 때만 섹터 대표주 기본 할당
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
            symbol = cleaned_prompt[:20] if cleaned_prompt else "삼성전자"

    # 4. 투자금 추출
    budget = 10_000_000
    budget_match = re.search(r'(?:총 투자금|투자금)[:\s]*([0-9]+)만원', cleaned_prompt)
    if budget_match:
        budget = int(budget_match.group(1)) * 10_000

    return {
        "menu_type": menu_type,
        "sector": sector,
        "style": style,
        "top_n": top_n,
        "symbol": symbol,
        "budget": budget,
        "raw_prompt": prompt_text
    }
