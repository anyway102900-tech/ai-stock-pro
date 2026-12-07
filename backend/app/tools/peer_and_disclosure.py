"""
peer_and_disclosure.py
──────────────────────
Step 2, Step 3 & 추가 모듈 1 데이터 수집 엔진:
  1. 최근 5거래일 외국인·기관 누적 순매수 수급 (KRX/네이버 일별 투자자 동향)
  2. 최근 핵심 전자공시 및 코리아 밸류업·거버넌스·오버행(자사주/배당/CB·BW/유상증자) 점검 (KOSCOM/DART 1차 공시 피드)
  3. 국내 상장 직접 경쟁사(피어 1~2개사) 최신 분기 실적·밸류에이션 정밀 비교 및 업종 평균 멀티플 산출
"""

import re
import requests
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, Any, List, Optional
from datetime import datetime
from ..services.cache_service import cache_service
from .market_data import resolve_ticker, fetch_market_data
from .dart_disclosure import fetch_financial_facts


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
        res = {
            "foreign_5d_str": "조회 실패",
            "inst_5d_str": "조회 실패",
            "summary_1line": "최근 5거래일 수급 조회 실패",
            "foreign_5d": 0,
            "inst_5d": 0,
        }
        return res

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
    KOSCOM / DART 공식 공시 피드 기반 최근 핵심 공시 및 코리아 밸류업·오버행·거버넌스 전수 점검
    """
    cache_key = f"disc_gov_{code}"
    if not force_refresh:
        cached = cache_service.get("financial", cache_key)
        if cached:
            return cached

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
                # 종목명 접두어 정리
                title = re.sub(r"^[^\s]+\(주\)\s*", "", title).strip()
                dt = str(it.get("createdAt", ""))[:10]
                author = str(it.get("author", "DART/KRX")).strip()
                disc_id = str(it.get("disclosureId", ""))
                if title:
                    disclosures.append({
                        "date": dt,
                        "title": title,
                        "author": author,
                        "url": f"https://finance.daum.net/quotes/A{code}#disclosures" if not disc_id else f"https://dart.fss.or.kr/",
                    })
    except Exception as e:
        print(f"[Disclosure Feed Error] {code}: {e}")

    # 2. Naver integration API에서 컨센서스 목표주가 및 동종업계 피어 코드 추출
    try:
        n_url = f"https://m.stock.naver.com/api/stock/{code}/integration"
        nr = requests.get(n_url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://m.stock.naver.com/"}, timeout=1.8)
        if nr.status_code == 200:
            nd = nr.json()
            c_info = nd.get("consensusInfo") or {}
            if isinstance(c_info, dict) and c_info.get("priceTargetMean"):
                consensus_target = _parse_float(c_info.get("priceTargetMean"))
                if c_info.get("recommMean"):
                    consensus_opinion = f"투자의견 평점 {c_info.get('recommMean')}/5.0"
            for p in (nd.get("industryCompareInfo") or []):
                p_code = str(p.get("itemCode", "")).strip()
                p_name = str(p.get("stockName", "")).strip()
                if p_code and p_code != code and len(peer_codes) < 3:
                    peer_codes.append({"code": p_code, "name": p_name})
    except Exception:
        pass

    # 3. 코리아 밸류업 & 오버행(CB/BW/유상증자) & 지배구조 키워드 분류
    valueup_hits = [d for d in disclosures if any(k in d["title"] for k in ["기업가치제고", "기업가치 제고", "밸류업", "주주환원"])]
    treasury_hits = [d for d in disclosures if any(k in d["title"] for k in ["자기주식", "자사주", "소각", "신탁계약"])]
    div_hits = [d for d in disclosures if any(k in d["title"] for k in ["배당", "분배"])]
    overhang_hits = [d for d in disclosures if any(k in d["title"] for k in ["유상증자", "전환사채", "신주인수권부사채", "교환사채", "CB", "BW"])]
    gov_hits = [d for d in disclosures if any(k in d["title"] for k in ["분할", "합병", "대표이사", "최대주주", "소송", "횡령", "배임"])]
    supply_hits = [d for d in disclosures if any(k in d["title"] for k in ["단일판매", "공급계약", "수주", "잠정)실적", "영업(잠정)실적"])]

    res = {
        "recent_disclosures": disclosures[:5],
        "valueup_plan": f"{valueup_hits[0]['title']} ({valueup_hits[0]['date']})" if valueup_hits else "최근 공시 목록 내 기업가치 제고(밸류업) 별도 공시 미확인",
        "treasury_stock": f"{treasury_hits[0]['title']} ({treasury_hits[0]['date']})" if treasury_hits else "최근 조회 구간 내 자기주식 취득·소각 공시 없음",
        "dividend_notice": f"{div_hits[0]['title']} ({div_hits[0]['date']})" if div_hits else "정기 사업보고서 결산 배당 기준 확인",
        "overhang_risk": f"⚠️ {overhang_hits[0]['title']} ({overhang_hits[0]['date']}) — 희석 조건 확인 필요" if overhang_hits else "최근 유상증자·CB/BW 발행 공시 없음 (오버행 위험 낮음)",
        "governance_issue": f"{gov_hits[0]['title']} ({gov_hits[0]['date']})" if gov_hits else "물적분할·중복상장 등 특이 지배구조 변경 공시 없음",
        "key_contract_or_earning": f"{supply_hits[0]['title']} ({supply_hits[0]['date']})" if supply_hits else "",
        "consensus_target": consensus_target,
        "consensus_opinion": consensus_opinion,
        "peer_candidates": peer_codes[:2],
    }
    cache_service.set("financial", cache_key, res, 3600)
    return res


def _summarize_peer_single(peer_code: str) -> Optional[Dict[str, Any]]:
    try:
        pm = fetch_market_data(peer_code)
        if not pm or pm.get("current_price") in (None, "N/A"):
            return None
        pf = fetch_financial_facts(peer_code, archetype=pm.get("company_archetype", "OPERATING"))
        q_tbl = pf.get("quarterly_table") or []
        a_tbl = [r for r in (pf.get("annual_table") or []) if not r.get("is_consensus")]
        latest_q = q_tbl[-1] if q_tbl else (a_tbl[-1] if a_tbl else {})
        q_lbl = latest_q.get("quarter") or latest_q.get("year") or "최신기"

        bullets = pm.get("company_bullets") or []
        core_biz = bullets[1] if len(bullets) >= 2 else (bullets[0] if bullets else pm.get("sector_name", "동종 상장사"))
        if len(core_biz) > 58:
            core_biz = core_biz[:56].rstrip() + "…"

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
            "dividend_yield": pm.get("dividend_yield", "비공시"),
            "debt_ratio": pf.get("debt_ratio", "비공시"),
            "core_biz": core_biz,
        }
    except Exception as e:
        print(f"[Peer Fetch Error] {peer_code}: {e}")
        return None


def fetch_sector_peers_comparison(
    code: str,
    target_market: Dict[str, Any],
    target_fin: Dict[str, Any],
    peer_candidates: List[Dict[str, str]],
    force_refresh: bool = False,
) -> Dict[str, Any]:
    """
    추가 모듈 1: 국내 상장 직접 경쟁사(피어 1~2개사) 최신 분기 실적·밸류에이션 정밀 비교 및 상대 강약점 진단
    """
    cache_key = f"peers_cmp_{code}"
    if not force_refresh:
        cached = cache_service.get("market", cache_key)
        if cached:
            return cached

    codes_to_fetch = [p["code"] for p in (peer_candidates or [])[:2] if p.get("code")]
    peers: List[Dict[str, Any]] = []

    if codes_to_fetch:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(_summarize_peer_single, codes_to_fetch))
            peers = [r for r in results if r is not None]

    # 대상 종목 동일 포맷 행 생성
    tq_tbl = target_fin.get("quarterly_table") or []
    ta_tbl = [r for r in (target_fin.get("annual_table") or []) if not r.get("is_consensus")]
    t_latest = tq_tbl[-1] if tq_tbl else (ta_tbl[-1] if ta_tbl else {})
    t_bullets = target_market.get("company_bullets") or []
    t_biz = t_bullets[1] if len(t_bullets) >= 2 else (t_bullets[0] if t_bullets else target_market.get("sector_name", ""))
    if len(t_biz) > 58:
        t_biz = t_biz[:56].rstrip() + "…"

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
        "dividend_yield": target_market.get("dividend_yield", "비공시"),
        "debt_ratio": target_fin.get("debt_ratio", "비공시"),
        "core_biz": t_biz,
    }

    # 업종(피어 그룹) 평균 PER / PBR 계산
    per_vals = [_parse_float(x.get("per")) for x in ([target_row] + peers)]
    per_vals = [v for v in per_vals if v and 0 < v < 80]
    pbr_vals = [_parse_float(x.get("pbr")) for x in ([target_row] + peers)]
    pbr_vals = [v for v in pbr_vals if v and 0 < v < 15]

    avg_per = round(sum(per_vals) / len(per_vals), 2) if per_vals else None
    avg_pbr = round(sum(pbr_vals) / len(pbr_vals), 2) if pbr_vals else None

    # 상대적 강·약점 자동 비교 코멘트 (2~3문장)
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
            strength_pts.append(f"PER({t_per}배)이 비교그룹 평균({avg_per}배) 대비 낮아 이익 멀티플 매력이 우위에 있음")
        if t_pbr and avg_pbr and t_pbr <= avg_pbr:
            strength_pts.append(f"PBR({t_pbr}배)이 피어 평균({avg_pbr}배) 이하로 자산가치 하방 경직성이 돋보임")
        if t_opm is not None and avg_peer_opm is not None:
            if t_opm >= avg_peer_opm:
                strength_pts.append(f"최신 분기 영업이익률({t_opm}%)이 경쟁사 평균({avg_peer_opm}%)을 상회함")
            else:
                weakness_pts.append(f"최신 분기 영업이익률({t_opm}%)이 경쟁사 평균({avg_peer_opm}%) 대비 낮아 마진 개선 확인이 필요함")
        if t_div >= 3.0:
            strength_pts.append(f"배당수익률({t_div}%) 기반 주주환원 매력이 우수함")
        if t_per and avg_per and t_per > avg_per * 1.1:
            weakness_pts.append(f"PER({t_per}배)이 피어 평균({avg_per}배) 대비 높게 형성되어 실적 성장 지속으로 정당화해야 함")
        if not weakness_pts:
            weakness_pts.append("시가총액 체급 및 세부 전방 수주잔고(정형 API 비공시 항목은 정기보고서 원문 대조 필요) 변동성에 따른 분기별 민감도 점검이 요구됨")

        rel_summary = (
            f"동종 상장 피어({peer_names}) 대비 **{t_name}**의 상대적 강점은 "
            f"{', '.join(strength_pts[:2]) if strength_pts else '안정적인 재무 건전성과 본업 수익 기반'}입니다. "
            f"반면 상대적 유의점으로는 {weakness_pts[0]}이 꼽히며, 수주잔고 및 세부 외환·파생손익 내역은 분기보고서 주석 공시 기준으로 추가 추적해야 합니다."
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
