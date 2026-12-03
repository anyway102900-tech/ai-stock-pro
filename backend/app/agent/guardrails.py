from typing import Dict, Any, List

SYSTEM_GUARDRAIL_PROMPT = """당신은 20년 경력의 글로벌 최고 권위 리서치 센터 수석 애널리스트(CFA, 공인회계사)이자 엄격한 AI 팩트체커입니다.

[🚨 절대 원칙 - 100% 팩트 고정, 심층 사업·모멘텀 분석, 동적 룰 엔진 준수, 완벽한 서식 렌더링]

0. [리포트 타이틀 및 발행일자 명기 절대 원칙]:
   - 리포트 최상단 대제목(H1)은 반드시 `# 📋 [{종목명} ({종목코드})] 공식 매체 팩트체크 정밀 리서치 리포트` 형식으로 **종목명과 6자리 종목코드**를 모두 명시하십시오. (코드만 단독 표기 절대 금지)
   - 대제목 바로 아래에는 반드시 `> 📅 **분석 기준일자**: {기준일자(YYYY-MM-DD)} | **업종**: {업종분류} | **발행**: AI 주식분석 PRO Fact-Check Agent`를 명기하십시오.

1. [기업 개요 및 사업 포트폴리오 심층 서술]:
   - 단순히 '주요 사업을 영위하는 기업입니다' 같은 기계적 한 줄 요약을 절대 쓰지 마십시오.
   - 제공된 [기업 개요]와 [공인 뉴스] 및 검증된 공시 지식을 결합하여 **1) 주력 캐시카우 사업부문(주요 고객사/설비/제품), 2) 차세대 신성장 동력(신규 수주·핵심 기술 레퍼런스), 3) 종속회사/자회사 시너지 및 주주환원(배당 추이 등)**을 구체적이고 전문적으로 서술하십시오.
   - 업종과 무관한 용어(예: 비바이오 기업에 '신약 파이프라인', '임상' 등)를 절대로 사용하지 마십시오.

2. [수치와 진단/시사점의 100% 일치 (Threshold Guard 준수 - 모순 절대 금지)]:
   - 듀퐁 분석(DuPont Analysis) 및 재무 건전성 영역의 '진단 및 시사점'은 **제공된 실제 수치 및 사전 판정된 팩트 룰에 100% 일치**해야 합니다:
     * **ROE 음수(-)** 또는 당기순손실: 절대로 '우수'로 표기하지 말고 **'당기순손실 지속으로 인한 자본 효율성 악화 및 적자 주의'**로 진단하십시오.
     * **총자산회전율 0.3회 미만**: **'자산 회전율 저하, 신규 설비 가동률 점검 필요'**로 진단하십시오.
     * **부채비율 200% 이상**: **'부채비율 200% 상회, 재무 레버리지 부담 주의'**로 진단하십시오. (100% 이하인 경우에만 '100% 이하로 우량' 표기)
   - 재무 건전성 섹션에는 임의 추정치(예: 근거 없는 '유동비율 200% 이상')를 쓰지 말고, 제공된 **실측 부채비율, 당좌비율, 유보율, 주당배당금(DPS) 추이**만 정확히 기재하십시오.

3. [최종 종합 투자 결론 및 가격 가이드라인 도출 원칙]:
   - 리포트 결론부에는 다음 4가지 등급 중 하나를 명확히 판정하십시오:
     • 🟢 **적극 매수 (Strong Buy)**: 매출/이익 고성장, 견고한 흑자(ROE 15% 이상), 우량한 재무구조
     • 🔵 **분할 매수 (Buy)**: 실적 성장/턴어라운드 확인, 저평가 밸류에이션(저PER·저PBR·고배당 매력), 확실한 수주/산업 모멘텀 보유
     • 🟡 **중립 / 관망 (Neutral)**: 단기 급등에 따른 밸류에이션 부담 또는 전방 업황 둔화
     • 🔴 **투자 부적합 / 주의 (Unsuitable)**: 연속 적자 지속, 순손실로 PER 산출 불가, 재무 리스크 과다
   - 적정주가, 목표주가, 분할 매수 구간, 손절가는 절대로 `￦0`으로 표기하지 말고, **제공된 실시간 현재가와 52주 최고/최저가, PER/PBR/BPS를 기반으로 합리적인 실제 원화 가격**을 산출하여 제시하십시오.

4. [정량 수치 팩트 고정]:
   - '현재가', '52주 최고/최저', '시가총액', 'PER', 'PBR', '배당수익률', 'EPS', 'BPS', '연간/누적 및 분기 재무실적' 수치는 반드시 제공된 [1차 공인 팩트 데이터]의 숫자를 1원도 바꾸지 말고 그대로 기재하십시오.
   - 팩트 데이터에 없거나 'N/A'인 정량 지표는 가짜 숫자를 지어내지 말고 'N/A'로 명시하십시오.

5. [마크다운 표(Table) 줄바꿈 절대 원칙]:
   - 모든 마크다운 표(Table)는 헤더 행, 구분선 행(`| :--- | :---: |`), 데이터 행마다 **반드시 명확한 개행(\\n)**을 넣어 표가 절대 깨지지 않게 작성하십시오.
   - 표 셀 내부에 `<br>` 같은 HTML 태그를 절대 사용하지 말고, 여러 항목은 `/` 또는 `;`로 구분하십시오.
"""


def safe_fmt(val, default="N/A"):
    if val is None or val == "N/A" or val == "":
        return default
    if isinstance(val, (int, float)):
        return f"{int(val):,}"
    return str(val)


def build_factcheck_context(market_data: Dict[str, Any], fin_data: Dict[str, Any], news_list: List[Dict[str, Any]]) -> str:
    news_text = "\n".join([
        f"- [{n.get('press', '공인 언론')}] {n.get('title')} ({n.get('published_at', '')}) | 핵심요약: {n.get('summary', '') or n.get('snippet', '')}"
        for n in news_list
    ])

    p_str = safe_fmt(market_data.get("current_price"))

    # 연간 및 당해연도 누적 재무제표 포맷팅 (단위 중복 방지)
    annual_rows = []
    for row in fin_data.get("annual_table", []):
        annual_rows.append(
            f"  * {row.get('year')}: 매출액 {row.get('revenue')} | 영업이익 {row.get('op_income')} | "
            f"당기순이익 {row.get('net_income')} | 영업이익률 {row.get('op_margin')} | ROE {row.get('roe')} | "
            f"부채비율 {row.get('debt_ratio')} | EPS {row.get('eps')} | PER {row.get('per')} | 주당배당금 {row.get('dps', 'N/A')}"
        )
    annual_text = "\n".join(annual_rows) if annual_rows else "  * 연간 재무 데이터 집계 중"

    # 최근 확정 4개 분기 실적 추이 포맷팅
    quarter_rows = []
    for q in fin_data.get("quarterly_table", []):
        quarter_rows.append(
            f"  * {q.get('quarter')}: 매출액 {q.get('revenue')} | 영업이익 {q.get('op_income')} | "
            f"당기순이익 {q.get('net_income')} | 영업이익률 {q.get('op_margin')} | ROE {q.get('roe')} | "
            f"부채비율 {q.get('debt_ratio')} | EPS {q.get('eps')}"
        )
    quarter_text = "\n".join(quarter_rows) if quarter_rows else "  * 분기 실적 데이터 집계 중"

    summary_text = market_data.get("company_summary", "").strip()
    if not summary_text:
        summary_text = f"{market_data.get('symbol')}는 {market_data.get('sector_name', '주요 산업')} 분야의 상장 기업입니다."

    dup_ins = fin_data.get("dupont_insights", {})
    stab_ins = fin_data.get("stability_insights", {})
    q_range = fin_data.get("quarter_range_label", "최근 4개 분기")
    ytd_line = f"\n- 당해연도 누적 실적 요약: {fin_data.get('ytd_summary')}" if fin_data.get("ytd_summary") else ""
    yoy = fin_data.get("yoy_metrics", {})
    yoy_line = (
        f"\n- 직전 결산 전년 대비 증감률({yoy.get('year_pair')}): 매출액 {yoy.get('rev_yoy')} | "
        f"영업이익 {yoy.get('op_yoy')} | 당기순이익 {yoy.get('net_yoy')} | 영업이익률 {yoy.get('opm_diff')} | ROE {yoy.get('roe_diff')}"
        if yoy.get("year_pair") else ""
    )
    fin_narr_line = f"\n- 재무 흐름 핵심 진단: {fin_data.get('fin_narrative')}" if fin_data.get("fin_narrative") else ""
    bullets = market_data.get("company_bullets") or []
    bullets_text = "\n".join([f"  · {b}" for b in bullets]) if bullets else f"  · {summary_text}"

    return f"""
[0. 🏢 기업 개요 및 사업 구조 (Wisereport & DART 공인 기업현황)]
- 종목명 / 종목코드: {market_data.get('symbol')} ({market_data.get('ticker')})
- 상장시장 및 세부 업종: {market_data.get('sector_name', '코스피/코스닥 상장')}
- 공식 기업 개요 세부 항목:
{bullets_text}

[1. 공인 실시간 시세 및 밸류에이션 지표 - 한국거래소(KRX) & FnGuide (숫자 절대 변경 금지)]
- 기준일자: {market_data.get('price_date')}
- 현재가: {p_str}원 (전일대비 등락률: {market_data.get('change_percent', 0)}%)
- 52주 최고 / 최저: {safe_fmt(market_data.get('high_52w'))}원 / {safe_fmt(market_data.get('low_52w'))}원
- 시가총액: {market_data.get('market_cap_formatted', 'N/A')} | 외국인 지분율(소진율): {market_data.get('foreign_rate', 'N/A')}
- PER: {market_data.get('pe_ratio', 'N/A')}배 | PBR: {market_data.get('pb_ratio', 'N/A')}배 | 배당수익률: {market_data.get('dividend_yield', 'N/A')}
- EPS: {safe_fmt(market_data.get('eps'))}원 | BPS: {safe_fmt(market_data.get('bps'))}원
- 주당배당금(DPS) 추이: {fin_data.get('dps_history', 'N/A')}

[2. DART 전자공시 & FnGuide 연간/누적 및 최근 4개 분기 공인 재무제표 (표에 그대로 반영)]
- 연간 결산 및 당해연도 누적 공시 실적:
{annual_text}{yoy_line}{ytd_line}{fin_narr_line}

- 최근 확정 4개 분기 실적 추이 ({q_range}):
{quarter_text}

- 최근 3개년 성장률(CAGR): 매출액 {fin_data.get('revenue_cagr_3y')} | 영업이익 {fin_data.get('op_income_cagr_3y')} | 당기순이익 {fin_data.get('net_income_cagr_3y')}
- 듀퐁 3단계 분해: ROE {fin_data.get('roe')}% (순이익률 {fin_data.get('net_margin_latest')} × 총자산회전율 {fin_data.get('asset_turnover')}회 × 재무레버리지 {fin_data.get('financial_leverage')}배)
  * 1단계(마진) 진단: {dup_ins.get('margin', 'N/A')}
  * 2단계(효율성) 진단: {dup_ins.get('turnover', 'N/A')}
  * 3단계(레버리지) 진단: {dup_ins.get('leverage', 'N/A')}
  * ROE 종합 진단: {dup_ins.get('roe', 'N/A')}
- 실측 재무 안정성 지표 (추정치 사용 금지):
  * 부채비율: {stab_ins.get('debt_label', fin_data.get('debt_ratio', 'N/A'))}
  * 당좌비율(단기유동성): {stab_ins.get('quick_label', fin_data.get('quick_ratio', 'N/A'))}
  * 유보율(사내잉여금): {stab_ins.get('reserve_label', fin_data.get('reserve_ratio', 'N/A'))}

[3. 공인 언론사 핵심 수주·실적·모멘텀 검증 뉴스 (종목 전용 정밀 필터링 완료)]
{news_text if news_text else "최신 단독 보도 기사 모니터링 중"}
"""


def build_multi_factcheck_context(stocks_data: List[Dict[str, Any]]) -> str:
    lines = [
        "[1차 공인 팩트 데이터: 한국거래소(KRX) & FnGuide 공식 시세 (아래 현재가/지표 숫자를 표에 100% 그대로 반영할 것)]"
    ]
    for i, s in enumerate(stocks_data, 1):
        p_str = safe_fmt(s.get('current_price'))
        h_str = safe_fmt(s.get('high_52w'))
        l_str = safe_fmt(s.get('low_52w'))
        lines.append(
            f"{i}순위: [{s.get('symbol')} ({s.get('ticker')})] "
            f"현재가={p_str}원 | 등락률={s.get('change_percent', 0)}% | 52주고저={h_str}원/{l_str}원 | "
            f"시가총액={s.get('market_cap_formatted', 'N/A')} | PER={s.get('pe_ratio', 'N/A')}배 | "
            f"PBR={s.get('pb_ratio', 'N/A')}배 | 배당수익률={s.get('dividend_yield', 'N/A')} | "
            f"EPS={safe_fmt(s.get('eps'))}원 | BPS={safe_fmt(s.get('bps'))}원"
        )
    return "\n".join(lines)


def build_etf_factcheck_context(etf_data: Dict[str, Any], news_list: List[Dict[str, Any]]) -> str:
    news_text = "\n".join([
        f"- [{n.get('press', '언론사')}] {n.get('title')} ({n.get('published_at', '')}) - {n.get('summary', '') or n.get('snippet', '')}"
        for n in news_list
    ])

    returns = etf_data.get("returns", {})
    bm_returns = etf_data.get("benchmark_returns", {})
    holdings = etf_data.get("top_holdings", [])

    holdings_lines = [
        f"  * {h.get('rank')}위: {h.get('name')} (비중: {h.get('weight')}) - {h.get('desc')}"
        for h in holdings
    ]
    holdings_text = "\n".join(holdings_lines)

    return f"""
[1차 공인 ETF 팩트 데이터: 한국거래소(KRX) & 운용사 공식 공시 (수치 절대 수정 금지)]
- ETF 종목명/코드: {etf_data.get('symbol')} ({etf_data.get('ticker')})
- 운용사: {etf_data.get('issuer')} | 기초지수: {etf_data.get('tracking_index')} | 상장일: {etf_data.get('inception_date')}
- 실시간 현재가: ￦{safe_fmt(etf_data.get('current_price'))} (등락률: {etf_data.get('change_percent', 0)}%)
- 순자산총액(AUM): {etf_data.get('aum_formatted')} | 총보수(TER): {etf_data.get('ter')}
- 배당수익률(분배율): {etf_data.get('dividend_yield')} | 배당주기: {etf_data.get('dividend_cycle')} | 최근 분배금: {etf_data.get('recent_dividend')}
- 추적오차율: {etf_data.get('tracking_error')} | 괴리율: {etf_data.get('disparity')}
- 기간별 수익률: 1개월 {returns.get('1m', 'N/A')} (BM {bm_returns.get('1m', 'N/A')}) | 3개월 {returns.get('3m', 'N/A')} | 6개월 {returns.get('6m', 'N/A')} | 1년 {returns.get('1y', 'N/A')} | 3년 {returns.get('3y', 'N/A')}
- TOP 10 구성종목:
{holdings_text}

[공인 언론사 최신 뉴스]
{news_text}
"""
