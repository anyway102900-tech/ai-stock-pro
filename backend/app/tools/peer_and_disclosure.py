"""
peer_and_disclosure.py
──────────────────────
Step 2, Step 3 & 추가 모듈 1 데이터 수집 엔진:
  1. 최근 5거래일 외국인·기관 누적 순매수 수급 (KRX/네이버 일별 투자자 동향)
  2. 최근 핵심 전자공시 및 코리아 밸류업·거버넌스·오버행(자사주/배당/CB·BW/유상증자/수주) 점검 (KOSCOM/DART 1차 공시 피드)
  3. 국내 상장 직접 경쟁사(피어 1~2개사) 최신 분기 실적·매출비중·수주공시·환율/원가 특성 정밀 비교 및 업종 평균 멀티플 산출
"""

import re
import math
import requests
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, Any, List, Optional
from ..services.cache_service import cache_service
from .market_data import fetch_market_data
from .dart_disclosure import fetch_financial_facts


# 업종 분류가 광범위한 종목의 실제 핵심 사업부문 직접 경쟁사(1~2개사) 정밀 매핑
DIRECT_PEER_OVERRIDES: Dict[str, List[Dict[str, str]]] = {
    "094820": [{"code": "051600", "name": "한전KPS"}, {"code": "036190", "name": "금화피에스시"}],         # 일진파워 -> 발전경상정비 피어
    "051600": [{"code": "036190", "name": "금화피에스시"}, {"code": "094820", "name": "일진파워"}],       # 한전KPS
    "036190": [{"code": "051600", "name": "한전KPS"}, {"code": "094820", "name": "일진파워"}],           # 금화피에스시
    "000240": [{"code": "004490", "name": "세방전지"}, {"code": "161390", "name": "한국타이어앤테크놀로지"}], # 한국앤컴퍼니 -> 납축전지 경쟁사 & 핵심 사업자회사
    "097230": [{"code": "042660", "name": "한화오션"}, {"code": "010140", "name": "삼성중공업"}],         # HJ중공업 -> 특수선·상선 조선 피어
    "007660": [{"code": "353200", "name": "대덕전자"}, {"code": "222800", "name": "심텍"}],              # 이수페타시스 -> MLB/고다층 인쇄회로기판 피어
    "012450": [{"code": "064350", "name": "현대로템"}, {"code": "079550", "name": "LIG넥스원"}],         # 한화에어로스페이스 -> K-방산 체계종합 피어
    "022100": [{"code": "307950", "name": "현대오토에버"}, {"code": "018260", "name": "삼성에스디에스"}],  # 포스코DX -> 스마트팩토리·그룹 IT서비스 피어
    "006260": [{"code": "001440", "name": "대한전선"}, {"code": "298040", "name": "효성중공업"}],         # LS -> 전선·전력인프라 피어
    "034020": [{"code": "052690", "name": "한전기술"}, {"code": "298040", "name": "효성중공업"}],         # 두산에너빌리티 -> 원전·대형 발전기자재 피어
    "214150": [{"code": "214450", "name": "파마리서치"}, {"code": "336570", "name": "원텍"}],             # 클래시스 -> 미용의료기기 피어
    "005930": [{"code": "000660", "name": "SK하이닉스"}, {"code": "042700", "name": "한미반도체"}],       # 삼성전자 -> 반도체 피어
    "000660": [{"code": "005930", "name": "삼성전자"}, {"code": "042700", "name": "한미반도체"}],         # SK하이닉스
    "032580": [{"code": "080220", "name": "제주반도체"}, {"code": "102120", "name": "어보브반도체"}],     # 피델릭스 -> 모바일·IoT 저전력 메모리/팹리스 직접 경쟁 피어
    "080220": [{"code": "032580", "name": "피델릭스"}, {"code": "102120", "name": "어보브반도체"}],       # 제주반도체
    "267260": [{"code": "298040", "name": "효성중공업"}, {"code": "010120", "name": "LS ELECTRIC"}],     # HD현대일렉트릭 -> 초고압 변압기 피어
}


def _parse_int(val: Any) -> int:
    if val is None:
        return 0
    try:
        cleaned = re.sub(r"[^\d+-]", "", str(val))
        return int(cleaned) if cleaned and cleaned not in ("+", "-") else 0
    except Exception:
        return 0


def _parse_float(val: Any) -> Optional[float]:
    if val is None or val in ("N/A", "비공시", "조회 실패", "-", ""):
        return None
    try:
        cleaned = re.sub(r"[^\d.-]", "", str(val))
        return float(cleaned) if cleaned and cleaned != "-" else None
    except Exception:
        return None


def _derive_macro_cost_strategy(sector: str, product_mix: str, is_holding: bool) -> str:
    """업종 및 매출 구성을 기반으로 환율·매크로 변수 영향 및 공급망·원가 핵심 포인트 도출"""
    txt = f"{sector} {product_mix}"
    if is_holding:
        return "자회사 배당·지분법 및 원재료(납·고무 등)·수출 환율 연동"
    if any(k in txt for k in ["조선", "선박", "중공업", "방산", "항공"]):
        return "달러 수주 환율·환헤지(파생손익) 및 후판·인건비 원가 관리"
    if any(k in txt for k in ["반도체", "기판", "전자", "MLB", "디스플레이"]):
        return "달러 결제 비중 높아 고환율 우호적 · 동박/원판 수율 관리"
    if any(k in txt for k in ["전선", "전력", "변압기", "케이블"]):
        return "구리(LME 동 가격) 원가 판가 연동(에스컬레이션) 및 북미 환율"
    if any(k in txt for k in ["발전", "정비", "플랜트", "원자력", "유틸리티"]):
        return "내수 관급·한전 발주 기반 환율 영향 제한적 · 기술인력 노무비 중심"
    if any(k in txt for k in ["의료", "미용", "바이오", "화장품"]):
        return "해외 수출 비중 확대에 따른 달러·신흥국 환율 및 소모품 마진 레버리지"
    if any(k in txt for k in ["IT", "소프트웨어", "자동화", "플랫폼"]):
        return "그룹사·전방 CAPEX 투자 사이클 연동 및 개발 외주·인건비 효율화"
    return "전방 수요·원재료 판가 전가력 및 금리·환율 변동성 관리"


def fetch_investor_5d_trend(code: str, force_refresh: bool = False) -> Dict[str, Any]:
    """최근 5거래일 외국인·기관 누적 순매수(주) 및 수급 방향 집계"""
    cache_key = f"inv5d_{code}"
    if not force_refresh:
        cached = cache_service.get("market", cache_key)
        if cached:
            return cached

    headers = {"User-Agent": "Mozilla/5.0", "Referer": "https://m.stock.naver.com/"}
    foreign_5d = 0
    inst_5d = 0
    indiv_5d = 0
    days_count = 0
    latest_date = ""

    try:
        url = f"https://m.stock.naver.com/api/stock/{code}/trend?pageSize=5&page=1"
        resp = requests.get(url, headers=headers, timeout=2.0)
        if resp.status_code == 200:
            rows = resp.json()
            if isinstance(rows, list):
                for r in rows[:5]:
                    foreign_5d += _parse_int(r.get("foreignerPureBuyQuant"))
                    inst_5d += _parse_int(r.get("organPureBuyQuant"))
                    indiv_5d += _parse_int(r.get("individualPureBuyQuant"))
                    days_count += 1
                    if not latest_date and r.get("bizdate"):
                        bd = str(r["bizdate"])
                        latest_date = f"{bd[:4]}-{bd[4:6]}-{bd[6:8]}" if len(bd) == 8 else bd
    except Exception as e:
        print(f"[Investor 5D Trend Error] {code}: {e}")

    if days_count == 0:
        return {
            "foreign_5d_str": "조회 실패",
            "inst_5d_str": "조회 실패",
            "summary_1line": "최근 5거래일 수급 조회 실패",
            "foreign_5d": 0,
            "inst_5d": 0,
        }

    if foreign_5d > 0 and inst_5d > 0:
        verdict = "외국인·기관 동반 순매수 우위"
    elif foreign_5d > 0 and inst_5d <= 0:
        verdict = "외국인 순매수 유입 (기관 차익실현)"
    elif foreign_5d <= 0 and inst_5d > 0:
        verdict = "기관 순매수 방어 (외국인 매도)"
    else:
        verdict = "외국인·기관 단기 동반 순매도 (수급 관망)"

    res = {
        "foreign_5d": foreign_5d,
        "inst_5d": inst_5d,
        "indiv_5d": indiv_5d,
        "foreign_5d_str": f"{foreign_5d:+,}주",
        "inst_5d_str": f"{inst_5d:+,}주",
        "summary_1line": f"외국인 {foreign_5d:+,}주 / 기관 {inst_5d:+,}주 ({verdict})",
        "verdict": verdict,
        "latest_date": latest_date,
    }
    cache_service.set("market", cache_key, res, 900)
    return res


def fetch_disclosures_and_governance(code: str, force_refresh: bool = False) -> Dict[str, Any]:
    """
    KOSCOM / DART 공식 공시 피드 기반 최근 핵심 공시 및 코리아 밸류업·오버행·거버넌스·수주 공시 전수 점검
    """
    cache_key = f"disc_gov_v2_{code}"
    if not force_refresh:
        cached = cache_service.get("financial", cache_key)
        if cached:
            return cached

    if not (len(code) == 6 and code.isalnum() and any(c.isdigit() for c in code)):
        return {
            "recent_disclosures": [],
            "valueup_plan": "비공시",
            "treasury_stock": "비공시",
            "dividend_notice": "비공시",
            "overhang_risk": "비공시",
            "governance_issue": "비공시",
            "order_disclosure": "비공시",
            "key_contract_or_earning": "",
            "consensus_target": None,
            "consensus_opinion": "비공시",
            "peer_candidates": [],
        }

    disclosures: List[Dict[str, str]] = []
    consensus_target: Optional[float] = None
    consensus_opinion: str = "비공시"
    peer_codes: List[Dict[str, str]] = []

    # 1. Daum Finance KOSCOM/DART 실시간 전자공시 원문 목록 (최근 25건)
    try:
        d_url = f"https://finance.daum.net/api/disclosures?symbolCode=A{code}&page=1&perPage=25"
        d_headers = {"User-Agent": "Mozilla/5.0", "Referer": f"https://finance.daum.net/quotes/A{code}"}
        r = requests.get(d_url, headers=d_headers, timeout=2.2)
        if r.status_code == 200:
            items = r.json().get("data", [])
            for it in items:
                title = str(it.get("title", "")).strip()
                title = re.sub(r"^[^\s]+\(주\)\s*", "", title).strip()
                dt = str(it.get("createdAt", ""))[:10]
                author = str(it.get("author", "DART/KRX")).strip()
                disc_id = str(it.get("disclosureId", ""))
                if title:
                    disclosures.append({
                        "date": dt,
                        "title": title,
                        "author": author,
                        "url": f"https://finance.daum.net/quotes/A{code}#disclosures" if not disc_id else "https://dart.fss.or.kr/",
                    })
    except Exception as e:
        print(f"[Disclosure Feed Error] {code}: {e}")

    # 2. Naver integration API에서 컨센서스 목표주가, 업종코드(industryCode) 및 동종업계 후보군 추출
    industry_code = ""
    try:
        n_url = f"https://m.stock.naver.com/api/stock/{code}/integration"
        nr = requests.get(n_url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://m.stock.naver.com/"}, timeout=1.8)
        if nr.status_code == 200:
            nd = nr.json()
            industry_code = str(nd.get("industryCode") or "").strip()
            c_info = nd.get("consensusInfo") or {}
            if isinstance(c_info, dict) and c_info.get("priceTargetMean"):
                consensus_target = _parse_float(c_info.get("priceTargetMean"))
                if c_info.get("recommMean"):
                    consensus_opinion = f"투자의견 평점 {c_info.get('recommMean')}/5.0"
            for p in (nd.get("industryCompareInfo") or []):
                p_code = str(p.get("itemCode", "")).strip()
                p_name = str(p.get("stockName", "")).strip()
                # industryCompareInfo의 marketValue는 백만원 단위 -> 억원 환산
                mv_mil = _parse_float(p.get("marketValue"))
                mcap_uk = round(mv_mil / 100.0, 1) if mv_mil else None
                if p_code and p_code != code and not p_name.endswith("우") and not p_name.endswith("우B"):
                    peer_codes.append({"code": p_code, "name": p_name, "mcap_uk": mcap_uk})
    except Exception:
        pass

    # 수동 매핑이 없을 경우 업종 내 40개 상장사 풀을 추가 조회하여 초대형주 쏠림 없이 체급 매칭 준비
    if code not in DIRECT_PEER_OVERRIDES and industry_code:
        try:
            ind_url = f"https://m.stock.naver.com/api/stocks/industry/{industry_code}?page=1&pageSize=40"
            ir = requests.get(ind_url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://m.stock.naver.com/"}, timeout=1.8)
            if ir.status_code == 200:
                seen_c = {x["code"] for x in peer_codes}
                for st in (ir.json().get("stocks") or []):
                    sc = str(st.get("itemCode", "")).strip()
                    sn = str(st.get("stockName", "")).strip()
                    if not sc or sc == code or sc in seen_c or sn.endswith("우") or sn.endswith("우B"):
                        continue
                    if st.get("tradableStatusCode") and st.get("tradableStatusCode") != "ok":
                        continue
                    raw_won = _parse_float(st.get("marketValueRaw"))
                    mcap_uk = round(raw_won / 1e8, 1) if raw_won else _parse_float(st.get("marketValue"))
                    peer_codes.append({"code": sc, "name": sn, "mcap_uk": mcap_uk})
                    seen_c.add(sc)
        except Exception:
            pass

    # 직접 경쟁사 정밀 매핑이 존재하면 최우선 적용, 없으면 전체 후보군 전달(fetch_sector_peers_comparison에서 시총 체급 정렬)
    if code in DIRECT_PEER_OVERRIDES:
        selected_peers = DIRECT_PEER_OVERRIDES[code][:2]
    else:
        selected_peers = peer_codes[:35]

    # 3. 코리아 밸류업 & 오버행(CB/BW/유상증자) & 지배구조 & 수주계약 키워드 분류
    valueup_hits = [d for d in disclosures if any(k in d["title"] for k in ["기업가치제고", "기업가치 제고", "밸류업", "주주환원"])]
    treasury_hits = [d for d in disclosures if any(k in d["title"] for k in ["자기주식", "자사주", "소각", "신탁계약"])]
    div_hits = [d for d in disclosures if any(k in d["title"] for k in ["배당", "분배"])]
    overhang_hits = [d for d in disclosures if any(k in d["title"] for k in ["유상증자", "전환사채", "신주인수권부사채", "교환사채", "CB", "BW"])]
    gov_hits = [d for d in disclosures if any(k in d["title"] for k in ["분할", "합병", "대표이사", "최대주주", "소송", "횡령", "배임", "매매정지", "거래정지", "실질심사", "상장적격성", "과징금", "증선위", "검찰"])]
    order_hits = [d for d in disclosures if any(k in d["title"] for k in ["단일판매", "공급계약", "공사수주", "수주"])]
    supply_hits = [d for d in disclosures if any(k in d["title"] for k in ["단일판매", "공급계약", "수주", "잠정)실적", "영업(잠정)실적"])]

    res = {
        "recent_disclosures": disclosures[:5],
        "valueup_plan": f"{valueup_hits[0]['title']} ({valueup_hits[0]['date']})" if valueup_hits else "최근 공시 목록 내 기업가치 제고(밸류업) 별도 공시 미확인",
        "treasury_stock": f"{treasury_hits[0]['title']} ({treasury_hits[0]['date']})" if treasury_hits else "최근 조회 구간 내 자기주식 취득·소각 공시 없음",
        "dividend_notice": f"{div_hits[0]['title']} ({div_hits[0]['date']})" if div_hits else "정기 사업보고서 결산 배당 기준 확인",
        "overhang_risk": f"⚠️ {overhang_hits[0]['title']} ({overhang_hits[0]['date']}) — 희석 조건 확인 필요" if overhang_hits else "최근 유상증자·CB/BW 발행 공시 없음 (오버행 위험 낮음)",
        "governance_issue": f"{gov_hits[0]['title']} ({gov_hits[0]['date']})" if gov_hits else "물적분할·중복상장 등 특이 지배구조 변경 공시 없음",
        "order_disclosure": f"{order_hits[0]['title']} ({order_hits[0]['date']})" if order_hits else "정형 시세 피드 비공시 (분기보고서 수주상황 참조)",
        "key_contract_or_earning": f"{supply_hits[0]['title']} ({supply_hits[0]['date']})" if supply_hits else "",
        "consensus_target": consensus_target,
        "consensus_opinion": consensus_opinion,
        "peer_candidates": selected_peers,
    }
    cache_service.set("financial", cache_key, res, 3600)
    return res


def _summarize_peer_single(peer_code: str) -> Optional[Dict[str, Any]]:
    try:
        pm = fetch_market_data(peer_code)
        if not pm or pm.get("current_price") in (None, "N/A"):
            return None
        is_hold = pm.get("company_archetype") == "HOLDING"
        pf = fetch_financial_facts(peer_code, archetype=pm.get("company_archetype", "OPERATING"))
        p_disc = fetch_disclosures_and_governance(peer_code)
        q_tbl = pf.get("quarterly_table") or []
        a_tbl = [r for r in (pf.get("annual_table") or []) if not r.get("is_consensus")]
        latest_q = q_tbl[-1] if q_tbl else (a_tbl[-1] if a_tbl else {})
        q_lbl = latest_q.get("quarter") or latest_q.get("year") or "최신기"

        prod_mix = pf.get("product_mix", "비공시")
        if prod_mix == "비공시":
            bullets = pm.get("company_bullets") or []
            prod_mix = (bullets[1] if len(bullets) >= 2 else (bullets[0] if bullets else pm.get("sector_name", "동종 상장사")))[:48]

        macro_note = _derive_macro_cost_strategy(pm.get("sector_name", ""), prod_mix, is_hold)

        return {
            "symbol": pm.get("symbol", peer_code),
            "ticker": pm.get("ticker", peer_code),
            "price": f"￦{int(pm['current_price']):,}" if isinstance(pm.get("current_price"), (int, float)) else str(pm.get("current_price")),
            "market_cap": pm.get("market_cap_formatted", "비공시"),
            "period": q_lbl,
            "rev": latest_q.get("revenue", "비공시"),
            "op": latest_q.get("op_income", "비공시"),
            "opm": latest_q.get("op_margin", "비공시"),
            "net": latest_q.get("net_income", "비공시"),
            "per": pm.get("pe_ratio", "비공시"),
            "pbr": pm.get("pb_ratio", "비공시"),
            "roe": pf.get("roe", "비공시"),
            "dividend_yield": pm.get("dividend_yield") if pm.get("dividend_yield") not in ("N/A", "N/A%", None, "") else "비공시",
            "debt_ratio": pf.get("debt_ratio", "비공시"),
            "product_mix": prod_mix,
            "order_note": p_disc.get("order_disclosure", "비공시"),
            "macro_strategy": macro_note,
        }
    except Exception as e:
        print(f"[Peer Fetch Error] {peer_code}: {e}")
        return None


def fetch_sector_peers_comparison(
    code: str,
    target_market: Dict[str, Any],
    target_fin: Dict[str, Any],
    peer_candidates: List[Dict[str, str]],
    target_disc: Optional[Dict[str, Any]] = None,
    force_refresh: bool = False,
) -> Dict[str, Any]:
    """
    추가 모듈 1: 국내 상장 직접 경쟁사(피어 1~2개사) 최신 분기 실적·매출비중·수주·환율/원가 전략 비교 및 상대 강약점 요약
    """
    cache_key = f"peers_cmp_v3_{code}"
    if not force_refresh:
        cached = cache_service.get("market", cache_key)
        if cached:
            return cached

    target_mcap_uk = _parse_float(target_market.get("market_cap")) or 0.0
    if code in DIRECT_PEER_OVERRIDES:
        cands = DIRECT_PEER_OVERRIDES[code]
    else:
        raw_cands = [p for p in (peer_candidates or []) if p.get("code") and p.get("code") != code]
        if target_mcap_uk > 0 and raw_cands:
            # 시가총액 로그 비율 거리(|ln(피어시총 / 대상시총)|) 기준 정렬하여 초대형주 착시 배제 및 동일 체급 최우선 매칭
            def _mcap_dist(item: Dict[str, Any]) -> float:
                pm = _parse_float(item.get("mcap_uk"))
                if not pm or pm <= 0:
                    return 9.9
                return abs(math.log(pm / target_mcap_uk))

            raw_cands = sorted(raw_cands, key=_mcap_dist)
        cands = raw_cands

    codes_to_fetch = [p["code"] for p in cands[:2] if p.get("code") and p.get("code") != code]
    peers: List[Dict[str, Any]] = []

    if codes_to_fetch:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(_summarize_peer_single, codes_to_fetch))
            peers = [r for r in results if r is not None]

    tq_tbl = target_fin.get("quarterly_table") or []
    ta_tbl = [r for r in (target_fin.get("annual_table") or []) if not r.get("is_consensus")]
    t_latest = tq_tbl[-1] if tq_tbl else (ta_tbl[-1] if ta_tbl else {})

    t_mix = target_fin.get("product_mix", "비공시")
    if t_mix == "비공시":
        t_bullets = target_market.get("company_bullets") or []
        t_mix = (t_bullets[1] if len(t_bullets) >= 2 else (t_bullets[0] if t_bullets else target_market.get("sector_name", "")))[:48]

    t_is_hold = target_market.get("company_archetype") == "HOLDING"
    t_macro = _derive_macro_cost_strategy(target_market.get("sector_name", ""), t_mix, t_is_hold)
    t_order = (target_disc or {}).get("order_disclosure", "정형 시세 피드 비공시 (분기보고서 수주상황 참조)")

    target_row = {
        "symbol": f"★ {target_market.get('symbol', code)} (대상)",
        "ticker": code,
        "price": f"￦{int(target_market['current_price']):,}" if isinstance(target_market.get("current_price"), (int, float)) else str(target_market.get("current_price")),
        "market_cap": target_market.get("market_cap_formatted", "비공시"),
        "period": t_latest.get("quarter") or t_latest.get("year") or "최신기",
        "rev": t_latest.get("revenue", "비공시"),
        "op": t_latest.get("op_income", "비공시"),
        "opm": t_latest.get("op_margin", "비공시"),
        "net": t_latest.get("net_income", "비공시"),
        "per": target_market.get("pe_ratio", "비공시"),
        "pbr": target_market.get("pb_ratio", "비공시"),
        "roe": target_fin.get("roe", "비공시"),
        "dividend_yield": target_market.get("dividend_yield") if target_market.get("dividend_yield") not in ("N/A", "N/A%", None, "") else "비공시",
        "debt_ratio": target_fin.get("debt_ratio", "비공시"),
        "product_mix": t_mix,
        "order_note": t_order,
        "macro_strategy": t_macro,
    }

    per_vals = [_parse_float(x.get("per")) for x in ([target_row] + peers)]
    per_vals = [v for v in per_vals if v and 0 < v < 80]
    pbr_vals = [_parse_float(x.get("pbr")) for x in ([target_row] + peers)]
    pbr_vals = [v for v in pbr_vals if v and 0 < v < 15]

    avg_per = round(sum(per_vals) / len(per_vals), 2) if per_vals else None
    avg_pbr = round(sum(pbr_vals) / len(pbr_vals), 2) if pbr_vals else None

    t_name = target_market.get("symbol", code)
    t_per = _parse_float(target_market.get("pe_ratio"))
    t_pbr = _parse_float(target_market.get("pb_ratio"))
    t_opm = _parse_float(t_latest.get("op_margin"))
    t_div = _parse_float(target_market.get("dividend_yield")) or 0.0

    if peers:
        peer_names = ", ".join([f"{p['symbol']}({p['ticker']})" for p in peers])
        p_opms = [_parse_float(p.get("opm")) for p in peers if _parse_float(p.get("opm")) is not None]
        avg_peer_opm = round(sum(p_opms) / len(p_opms), 2) if p_opms else None

        strength_pts = []
        weakness_pts = []
        if t_per and avg_per and t_per < avg_per:
            strength_pts.append(f"PER({t_per}배)이 비교 피어 평균({avg_per}배) 대비 낮아 이익 멀티플 저평가 매력이 우위에 있음")
        if t_pbr and avg_pbr and t_pbr <= avg_pbr:
            strength_pts.append(f"PBR({t_pbr}배)이 피어 평균({avg_pbr}배) 이하로 자산가치 하방 경직성이 우수함")
        if t_opm is not None and avg_peer_opm is not None:
            if t_opm >= avg_peer_opm:
                strength_pts.append(f"최신 분기 영업이익률({t_opm}%)이 직접 경쟁사 평균({avg_peer_opm}%)을 상회함")
            else:
                weakness_pts.append(f"최신 분기 영업이익률({t_opm}%)이 직접 경쟁사 평균({avg_peer_opm}%) 대비 낮아 원가율·가동률 개선 확인이 필요함")
        if t_div >= 3.0:
            strength_pts.append(f"배당수익률({t_div}%) 기반 주주환원 매력이 경쟁사 대비 돋보임")
        if t_per and avg_per and t_per > avg_per * 1.1:
            weakness_pts.append(f"PER({t_per}배)이 비교그룹 평균({avg_per}배) 대비 프리미엄 구간이므로 수주 및 이익 성장 지속으로 정당화해야 함")
        if not weakness_pts:
            weakness_pts.append("경쟁사 대비 시가총액 외형 체급 및 주력 매출처 편중도에 따른 분기 수주·환율 민감도 점검이 요구됨")

        rel_summary = (
            f"직접 경쟁 피어({peer_names}) 대비 **{t_name}**의 상대적 강점은 "
            f"{', '.join(strength_pts[:2]) if strength_pts else '안정적인 재무 건전성과 주력 사업부문 점유율'}입니다. "
            f"반면 상대적 약점·유의점으로는 {weakness_pts[0]}이 확인되며, 분기별 수주잔고 추이와 외환·파생손익 등 영업외 변동 요인은 DART 정기보고서 주석을 통해 병행 추적해야 합니다."
        )
    else:
        rel_summary = f"{t_name}의 직접 비교 가능한 국내 상장 동종 피어 데이터가 제한적이어서 과거 역사적 멀티플 밴드를 중심으로 상대 가치를 평가했습니다."

    out = {
        "target": target_row,
        "peers": peers,
        "avg_per": avg_per,
        "avg_pbr": avg_pbr,
        "relative_summary": rel_summary,
    }
    cache_service.set("market", cache_key, out, 1800)
    return out
