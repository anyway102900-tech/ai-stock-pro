"""
valuation_engine.py
───────────────────
기관급 정합성 검증 · 5대 한국 기업 유형 분류 · 다중 모델 밸류에이션(PER / PBR·PSR / 5년 FCF DCF 및 RIM·DDM Fallback) ·
정석 안전마진(MoS) 3단계 판정 · 3x3 민감도 매트릭스 · Bull/Base/Bear 손익비(R:R) ·
사용자 가정값 오버라이드 재계산 · 초보자 눈높이 '🔰 쉽게 풀면' 및 출처 각주([1]~[N] + 구글 드라이브 반영) 관리 모듈
"""

import re
from typing import Dict, Any, List, Optional, Tuple


class FootnoteManager:
    """표 깨짐 방지를 위한 번호 각주([1], [2]) 및 1차/2차 출처 등급·구글 드라이브 참조 일괄 관리"""

    def __init__(self):
        self.items: List[Dict[str, Any]] = []
        self._index_by_key: Dict[str, int] = {}

    def add(self, title: str, url: str, tier: str = "1차 출처", timestamp: str = "") -> str:
        key = f"{title}|{url}"
        if key in self._index_by_key:
            return f"[{self._index_by_key[key]}]"
        idx = len(self.items) + 1
        self._index_by_key[key] = idx
        if "구글 드라이브" in tier:
            tier_label = "[사전조회·구글 드라이브 모니터링]"
        elif "1차" in tier:
            tier_label = "[1차 출처]"
        else:
            tier_label = "[2차·언론/시세 보도 기준]"
        self.items.append({
            "idx": idx,
            "title": title,
            "url": url,
            "tier": tier_label,
            "timestamp": timestamp,
        })
        return f"[{idx}]"

    def render_markdown(self, gdrive_footer_line: str = "") -> str:
        if not self.items and not gdrive_footer_line:
            return ""
        lines = ["## 📎 데이터 출처"]
        for it in self.items:
            ts_part = f" (기준: {it['timestamp']})" if it.get("timestamp") else ""
            url_part = f" - {it['url']}" if it.get("url") else ""
            lines.append(f"- **[{it['idx']}]** {it['tier']} {it['title']}{ts_part}{url_part}")
        if gdrive_footer_line:
            lines.append(f"- **[구글 드라이브 모니터링 반영 내역]** {gdrive_footer_line}")
        return "\n".join(lines)


def _to_float(val: Any, default: Optional[float] = None) -> Optional[float]:
    if val is None or val in ("N/A", "조회 실패", "비공시", "-", ""):
        return default
    try:
        cleaned = re.sub(r"[^\d.-]", "", str(val))
        if not cleaned or cleaned == "-":
            return default
        return float(cleaned)
    except Exception:
        return default


def classify_5_korean_archetypes(market_data: Dict[str, Any], fin_data: Dict[str, Any]) -> Dict[str, Any]:
    """
    명세서 Step 1 기준 5대 한국 기업 유형 자동 분류 및 맞춤 가중치·안전마진 배정:
      1. CYCLICAL           : 경기민감·사이클형 (반도체, 조선, 철강, 화학, 해운, 정유)
      2. HIGH_GROWTH        : 고성장·기술형 (AI, 로봇, 방산, 의료기기, K-뷰티, 고성장 기술주)
      3. FIN_HOLDING_DIV    : 금융·지주·고배당형 (은행, 보험, 증권, 지주회사, 통신, 고배당주)
      4. STABLE_VALUE       : 안정·내수·가치형 (음식료, 유통, 유틸리티, 발전정비, 필수소비재)
      5. DEFICIT_TURNAROUND : 적자·바이오·턴어라운드형 (적자 바이오, 순손실/적자 전환 기업)
    """
    name = str(market_data.get("symbol", "")).strip()
    sector = str(market_data.get("sector_name", "")).strip()
    summary = str(market_data.get("company_summary", "")).strip()
    base_arch = str(market_data.get("company_archetype", "OPERATING"))
    text_all = f"{name} {sector} {summary}"

    roe = _to_float(fin_data.get("roe"), 0.0) or 0.0
    eps = _to_float(market_data.get("eps"), 0.0) or 0.0
    net_m = _to_float(fin_data.get("net_margin_latest"), 0.0) or 0.0
    rev_cagr = _to_float(fin_data.get("revenue_cagr_3y"), 0.0) or 0.0
    op_cagr = _to_float(fin_data.get("op_income_cagr_3y"), 0.0) or 0.0
    div_yield = _to_float(market_data.get("dividend_yield"), 0.0) or 0.0
    pbr = _to_float(market_data.get("pb_ratio"), 1.0) or 1.0

    # 1. 적자·바이오·턴어라운드형 최우선 감지 (현재 TTM 기준 실제 순손실·음수 ROE 구간일 때만 적용)
    if roe < 0 or eps <= 0:
        return {
            "code": "DEFICIT_TURNAROUND",
            "label": "적자·바이오·턴어라운드형",
            "weights": {"per": 0.0, "pbr": 0.50, "dcf": 0.50},
            "mos_rate": 0.45,
            "ke": 13.5,
            "g": 2.0,
            "is_holding": False,
            "key_metrics_desc": "PSR(주가매출비율), PBR(주가순자산비율), 매출성장률, 영업활동현금흐름·당좌비율(현금 런웨이), 부채비율",
            "adjustment_note": "당기순손실 구간으로 PER 산출을 제외하고 PSR·PBR 복합가치(50%)와 정상화 RIM(잔여이익모델, 50%)을 배분 (기본 안전마진 45% 적용)",
            "cycle_trap_warning": "적자 기업은 흑자 전환 지연 시 유상증자·전환사채(CB)/신주인수권부사채(BW) 발행에 따른 주주가치 희석 위험과 현금 소진율(Runway)을 최우선 점검해야 합니다.",
        }

    # 2. 금융·지주·고배당형
    if base_arch in ("HOLDING", "FINANCIAL") or any(k in sector for k in ["통신", "은행", "보험", "증권", "기타금융", "지주"]) or (div_yield >= 4.8 and pbr <= 0.75):
        is_hold = (base_arch == "HOLDING")
        mos = 0.20 if div_yield >= 4.5 else 0.25
        return {
            "code": "FIN_HOLDING_DIV",
            "label": "금융·지주·고배당형" + (" (사업형 지주사)" if is_hold else ""),
            "weights": {"per": 0.30, "pbr": 0.40, "dcf": 0.30},
            "mos_rate": mos,
            "ke": 9.5 if is_hold else 10.0,
            "g": 2.5,
            "is_holding": is_hold,
            "key_metrics_desc": "PBR(주가순자산비율), ROE(자기자본이익률), 배당수익률, TSR(총주주수익률: 배당+자사주 소각), 부채/건전성",
            "adjustment_note": (
                f"지주회사 지분법 구조 및 한국 시장 순자산가치(NAV) 할인(35%)을 PBR·RIM 모델에 반영하고 고배당 하방 경직성을 감안해 안전마진 {int(mos*100)}% 적용"
                if is_hold else f"ROE-PBR 정합성 및 고배당 현금흐름 안정성을 반영해 안전마진 {int(mos*100)}% 적용"
            ),
            "cycle_trap_warning": "지주·금융주는 단순 저PBR 숫자보다 자회사 배당 유입, 자사주 소각 및 배당성향 유지 여부가 실제 주가 재평가의 핵심입니다.",
        }

    # 3. 경기민감·사이클형 (고객사 언급 오분류 방지를 위해 종목명·공식 업종명 기준으로 판별)
    name_and_sector = f"{name} {sector}"
    cyclical_kw = ["반도체", "조선", "철강", "화학", "석유화학", "정유", "해운", "항공", "디스플레이", "비철금속", "시멘트", "제지", "중공업"]
    if any(k in name_and_sector for k in cyclical_kw) and not any(k in name_and_sector for k in ["의료기기", "미용", "바이오", "소프트웨어"]):
        return {
            "code": "CYCLICAL",
            "label": "경기민감·사이클형",
            "weights": {"per": 0.25, "pbr": 0.45, "dcf": 0.30},
            "mos_rate": 0.30,
            "ke": 10.5,
            "g": 2.0,
            "is_holding": False,
            "key_metrics_desc": "선행·TTM(최근 4분기 합산) PER, 역사적 PBR 밴드, ROE(자기자본이익률), 부채비율, 매출·영업이익 증감률",
            "adjustment_note": "업황 사이클에 따른 이익 급등락 왜곡을 줄이기 위해 PBR 가중치를 45%로 높이고 기본 안전마진 30% 적용",
            "cycle_trap_warning": "경기민감주는 업황 고점(초호황기)에 이익이 일시 급증하며 후행 PER이 극단적으로 낮아 보이는 '저PER 함정(Peak-out)'을 반드시 역사적 PBR 밴드와 함께 경계해야 합니다.",
        }

    # 4. 고성장·기술형
    growth_kw = ["로봇", "방산", "방위", "우주", "미용의료", "의료기기", "인공지능", "AI", "클라우드", "화장품", "뷰티", "2차전지", "양극재", "신약", "바이오", "핵융합", "SMR", "기판", "페타시스"]
    if (rev_cagr >= 18.0 and roe >= 14.0) or (op_cagr >= 25.0 and roe >= 13.0) or any(k in text_all for k in growth_kw):
        is_garpy = (pbr <= 1.2 and div_yield >= 3.0)
        mos = 0.25 if is_garpy else 0.35
        return {
            "code": "HIGH_GROWTH",
            "label": "고성장·기술형" + (" (실적·배당 겸비)" if is_garpy else ""),
            "weights": {"per": 0.40, "pbr": 0.10, "dcf": 0.50},
            "mos_rate": mos,
            "ke": 10.0 if is_garpy else 11.0,
            "g": 2.5,
            "is_holding": False,
            "key_metrics_desc": "선행·TTM PER(주가수익비율), PEG(주가이익성장비율), ROE(자기자본이익률), 매출성장률, 영업이익률(OPM)",
            "adjustment_note": (
                f"고성장 기술 모멘텀에 PBR {pbr}배·배당수익률 {div_yield}%의 가치 하방 경직성이 확인되어 기본 안전마진(35%)을 {int(mos*100)}%로 조정 적용"
                if is_garpy else "이익·현금흐름 성장 속도가 핵심 동력이므로 PER(40%)·DCF(50%) 비중을 90%로 배정하고 변동성 대비 안전마진 35% 적용"
            ),
            "cycle_trap_warning": "고성장주는 수주 지연이나 분기 성장률 둔화 시 멀티플(PER·PEG) 축소가 빠르게 나타날 수 있으므로 분기별 영업이익률과 수주 공시 확인이 필수입니다.",
        }

    # 5. 안정·내수·가치형 (기본)
    return {
        "code": "STABLE_VALUE",
        "label": "안정·내수·가치형",
        "weights": {"per": 0.35, "pbr": 0.35, "dcf": 0.30},
        "mos_rate": 0.25,
        "ke": 9.0,
        "g": 2.0,
        "is_holding": False,
        "key_metrics_desc": "TTM(최근 4분기 합산) PER, PBR(주가순자산비율), ROE(자기자본이익률), 영업이익률(OPM), 배당수익률",
        "adjustment_note": "이익 변동성이 낮고 현금흐름이 안정적인 사업 구조를 반영해 PER(35%)·PBR(35%)·DCF(30%) 균형 가중치 및 안전마진 25% 적용",
        "cycle_trap_warning": "안정 가치주는 원재료비·인건비 상승 시 판가 전가력(영업이익률 유지 여부)이 훼손되지 않는지 점검해야 합니다.",
    }


def validate_anchors(
    market_data: Dict[str, Any],
    fin_data: Dict[str, Any],
    consensus_target: Optional[float] = None
) -> Dict[str, Any]:
    """Core Rule 2: 앵커 정합성 검증 (52주 고저, 시가총액-발행주식수, 현재가, PER, 컨센서스 2배 초과 점검)"""
    cur_p = _to_float(market_data.get("current_price"), 0.0) or 0.0
    h52 = _to_float(market_data.get("high_52w"), 0.0) or 0.0
    l52 = _to_float(market_data.get("low_52w"), 0.0) or 0.0
    per = _to_float(market_data.get("pe_ratio"))
    mcap_uk = _to_float(market_data.get("market_cap"))
    shares_out = fin_data.get("shares_outstanding")

    warnings: List[str] = []
    pos_from_high = "조회 실패"
    rebound_from_low = "조회 실패"
    mdd_52w_pct = "조회 실패"

    if cur_p > 0 and h52 > 0 and l52 > 0:
        if h52 < l52 or cur_p > h52 * 1.02 or cur_p < l52 * 0.98:
            warnings.append("52주 최고/최저가와 현재가 범위 불일치 (⚠️ 데이터 확인 필요)")
        else:
            pos_from_high = f"{((cur_p - h52) / h52 * 100.0):+.1f}%"
            rebound_from_low = f"{((cur_p - l52) / l52 * 100.0):+.1f}%"
            mdd_52w_pct = f"-{((h52 - l52) / h52 * 100.0):.1f}%"

    if cur_p > 0 and mcap_uk and mcap_uk > 0 and shares_out and shares_out > 0:
        calc_mcap_uk = (cur_p * float(shares_out)) / 1e8
        if abs(calc_mcap_uk - mcap_uk) / mcap_uk > 0.25:
            warnings.append("공시 보통주 발행주식수×현재가와 시가총액 간 25% 초과 괴리 감지 (우선주·신주 상장 여부 ⚠️ 데이터 확인 필요)")

    per_flag = ""
    if per is None or per <= 0:
        per_flag = "적자 또는 비공시(산출 불가)"
    elif per > 150:
        per_flag = "⚠️ 데이터 확인 필요 (일시적 저이익 고PER 왜곡)"
        warnings.append(f"PER {per}배 극단치 감지 — 적정가 산정 시 보수적 상한 적용")

    cons_valid = False
    cons_label = "비공시"
    if consensus_target and consensus_target > 0 and cur_p > 0:
        if consensus_target > cur_p * 2.0:
            cons_label = f"￦{int(consensus_target):,} (⚠️ 데이터 확인 필요 — 현재가의 2배 초과로 적정가 산정 근거 제외)"
            warnings.append("증권사 컨센서스 목표주가가 현재가의 2배를 초과하여 적정가 및 시나리오 산정 근거에서 제외함")
        else:
            cons_valid = True
            cons_label = f"￦{int(consensus_target):,} (현재가 대비 {((consensus_target - cur_p)/cur_p*100.0):+.1f}%)"

    return {
        "pos_from_52w_high": pos_from_high,
        "rebound_from_52w_low": rebound_from_low,
        "mdd_52w_pct": mdd_52w_pct,
        "per_flag": per_flag,
        "consensus_valid": cons_valid,
        "consensus_label": cons_label,
        "warnings": warnings,
    }


def _calc_rim_price(bps: float, roe_pct: float, ke_pct: float, g_pct: float, holding_disc: float = 0.0) -> float:
    """
    영구 잔여이익모델(RIM: Residual Income Model) 적정주가 계산:
      V0 = BPS + [ (ROE - Ke) * BPS * 지속계수 ] / (Ke - g)
      - FCF 음수/비공시 또는 금융·지주 업종의 공식 DCF 대체(Fallback) 모델
    """
    if bps <= 0:
        return 0.0
    roe = roe_pct / 100.0
    ke = max(ke_pct / 100.0, 0.06)
    denom = max(ke - (g_pct / 100.0) * 0.6, 0.045)
    raw_val = bps + ((roe - ke) * bps * 0.80) / denom
    raw_val = max(raw_val, bps * 0.38)
    if holding_disc > 0:
        raw_val *= (1.0 - holding_disc)
    return raw_val


def _calc_5y_dcf_per_share(
    base_fcf_uk: float,
    shares_outstanding: int,
    g_5y_pct: float,
    wacc_pct: float,
    g_term_pct: float,
    excess_debt_uk: float = 0.0,
) -> float:
    """
    실측 주주귀속 잉여현금흐름(FCF = 세후·이자후 영업활동현금흐름 - CAPEX) 기반 5년 DCF 주당 적정가 산출:
      - 1~5년차 예상 FCF 현재가치 합산 + 5년차 말 영구가치(Terminal Value) 현재가치 - 과다차입 보정액
      - 발행주식수(보통주)로 나누어 주당 내재가치 도출
    """
    if base_fcf_uk <= 0 or shares_outstanding <= 0:
        return 0.0
    g5 = g_5y_pct / 100.0
    r = max(wacc_pct / 100.0, 0.06)
    gt = min(g_term_pct / 100.0, r - 0.035)

    pv_5y_uk = 0.0
    fcf_t = base_fcf_uk
    for t in range(1, 6):
        fcf_t = base_fcf_uk * ((1.0 + g5) ** t)
        pv_5y_uk += fcf_t / ((1.0 + r) ** t)

    tv_5_uk = (fcf_t * (1.0 + gt)) / max(r - gt, 0.04)
    pv_tv_uk = tv_5_uk / ((1.0 + r) ** 5)

    equity_val_uk = max(pv_5y_uk + pv_tv_uk - excess_debt_uk, base_fcf_uk * 3.0)
    per_share = (equity_val_uk * 1e8) / float(shares_outstanding)
    return per_share


def compute_multi_model_valuation(
    market_data: Dict[str, Any],
    fin_data: Dict[str, Any],
    peer_stats: Optional[Dict[str, Any]] = None,
    custom_params: Optional[Dict[str, float]] = None,
    severe_governance_flag: bool = False,
    severe_governance_reason: str = "",
) -> Dict[str, Any]:
    """
    Step 4 & Step 5 핵심 엔진:
      1. 가정 요약표 (가정: OO (근거: △△)) 및 사용자 지정 가정(성장률/할인율/영구성장률/안전마진) 즉시 반영
      2. PER / PBR(적자 시 PSR·PBR) / 5년 FCF DCF(불가 시 RIM·DDM Fallback) 3개 모델 개별 적정가 및 비례 재분배
      3. 가중평균 적정가 & 안전마진 적용가 = 적정가 x (1 - 안전마진율) 3단계 판정
      4. 3x3 민감도 매트릭스 (할인율 WACC/Ke x 영구성장률 g)
      5. Bull / Base / Bear 3-시나리오 손익비(R:R) 및 가격·펀더멘털 이중 손절선
    """
    custom = custom_params or {}
    arch = classify_5_korean_archetypes(market_data, fin_data)
    cur_p = _to_float(market_data.get("current_price"), 0.0) or 0.0
    h52 = _to_float(market_data.get("high_52w"), 0.0) or 0.0
    l52 = _to_float(market_data.get("low_52w"), 0.0) or 0.0
    mcap_uk = _to_float(market_data.get("market_cap"), 0.0) or 0.0
    eps = _to_float(market_data.get("eps"), 0.0) or 0.0
    bps = _to_float(market_data.get("bps"), 0.0) or 0.0
    dps = _to_float(market_data.get("dividend_dps"), 0.0) or 0.0
    cur_per = _to_float(market_data.get("pe_ratio"))
    cur_pbr = _to_float(market_data.get("pb_ratio"))
    roe = _to_float(fin_data.get("roe"), 0.0) or 0.0
    op_cagr = _to_float(fin_data.get("op_income_cagr_3y"), 0.0) or 0.0
    rev_cagr = _to_float(fin_data.get("revenue_cagr_3y"), 0.0) or 0.0
    debt_ratio = _to_float(fin_data.get("debt_ratio"), 0.0) or 0.0

    fcf_latest = fin_data.get("fcf_latest")
    fcf_hist = [v for v in (fin_data.get("fcf_history") or []) if isinstance(v, (int, float))]
    ocf_latest = fin_data.get("ocf_latest")
    capex_latest = fin_data.get("capex_latest")
    interest_debt = fin_data.get("interest_debt") or 0.0
    total_equity = fin_data.get("total_equity") or 0.0
    shares_out = fin_data.get("shares_outstanding") or 0
    latest_rev_uk = fin_data.get("latest_annual_revenue_uk") or 0.0

    lq_yoy = fin_data.get("latest_q_yoy", {})
    is_q_shock = bool(lq_yoy.get("is_earnings_shock"))

    peer_per = _to_float((peer_stats or {}).get("avg_per"))
    peer_pbr = _to_float((peer_stats or {}).get("avg_pbr"))

    # 과거 3년 평균 PER 계산
    hist_pers = [
        _to_float(r.get("per")) for r in fin_data.get("annual_table", [])
        if not r.get("is_consensus") and not r.get("is_ytd") and _to_float(r.get("per")) and 0 < (_to_float(r.get("per")) or 0) < 100
    ]
    avg_3y_per = round(sum(hist_pers) / len(hist_pers), 2) if hist_pers else None

    # 기본 가정값 및 사용자 오버라이드 적용 (+ 중대 회계·사법·매매정지 리스크 감지 시 안전마진 +10%p 자동 가산)
    default_ke = arch["ke"] + (0.5 if debt_ratio > 130.0 else 0.0) + (1.0 if severe_governance_flag else 0.0)
    ke_base = round(float(custom["discount_pct"]), 2) if "discount_pct" in custom else default_ke
    g_base = round(float(custom["terminal_g_pct"]), 2) if "terminal_g_pct" in custom else arch["g"]
    base_mos_with_gov = min(arch["mos_rate"] + (0.10 if severe_governance_flag else 0.0), 0.50)
    mos_rate = round(float(custom["mos_pct"]) / 100.0, 4) if "mos_pct" in custom else base_mos_with_gov
    mos_rate = min(max(mos_rate, 0.05), 0.60)

    raw_g5 = (rev_cagr * 0.6 + op_cagr * 0.4) if (rev_cagr > 0 and op_cagr > 0) else max(rev_cagr, 4.5)
    if is_q_shock:
        raw_g5 *= 0.75
    default_g5 = round(min(max(raw_g5, 3.0), 14.0), 1)
    g5_base = round(float(custom["growth_pct"]), 1) if "growth_pct" in custom else default_g5

    holding_disc = 0.35 if arch["is_holding"] else 0.0
    has_custom = bool(custom)

    # PEG(주가이익성장비율) 계산 (고성장·흑자 기업 참고용)
    peg_val: Optional[float] = None
    if cur_per and cur_per > 0 and g5_base > 0:
        peg_val = round(cur_per / max(op_cagr if op_cagr > 3.0 else g5_base, 3.0), 2)

    # PSR(주가매출비율) 계산
    cur_psr: Optional[float] = None
    if mcap_uk > 0 and latest_rev_uk > 0:
        cur_psr = round(mcap_uk / latest_rev_uk, 2)

    # 영구 지속가능 ROE 상한 (초호황·일회성 이익 급증에 따른 영구 RIM/PBR 과대추정 방지 — Gotcha '사이클 함정' 준수)
    sust_roe_cap = 18.0 if arch["code"] == "CYCLICAL" else 22.0
    sust_roe = min(roe, sust_roe_cap) if roe > 0 else roe
    is_supercycle_spike = (arch["code"] == "CYCLICAL" and roe > 30.0 and (cur_per is not None and 0 < cur_per < 5.5))

    # ── 1) PER 모델 산출 ──
    per_price: Optional[float] = None
    target_per_used = 0.0
    per_basis = ""
    if arch["code"] != "DEFICIT_TURNAROUND" and eps > 0:
        if arch["is_holding"]:
            target_per_used = 6.8 if is_q_shock else 7.5
            adj_eps = eps * (0.92 if is_q_shock else 1.0)
            per_price = adj_eps * target_per_used
            per_basis = f"가정: 목표 PER {target_per_used:.1f}배 (근거: 국내 지주사 평균 멀티플 및 {'최근 분기 감익 8% 할인' if is_q_shock else 'TTM EPS 적용'})"
        elif is_supercycle_spike:
            target_per_used = round(min(max((cur_per or 3.5) * 1.15, 4.0), 5.5), 1)
            per_price = eps * target_per_used
            per_basis = f"가정: 피크아웃 보정 목표 PER {target_per_used:.1f}배 (근거: 단기 이익 급증 구간[현재 PER {cur_per}배·ROE {roe}%] 저PER 착시 방지 상한 적용)"
        else:
            ref_candidates = [v for v in [avg_3y_per, peer_per, max(min(sust_roe * 0.9, 16.0), 8.5)] if v and 4.0 <= v <= 25.0]
            base_t_per = sum(ref_candidates) / len(ref_candidates) if ref_candidates else 11.0
            if is_q_shock:
                base_t_per *= 0.88
            if arch["code"] == "CYCLICAL":
                base_t_per = min(base_t_per, 11.0)
            target_per_used = round(max(min(base_t_per, 18.0), 6.0), 1)
            per_price = eps * target_per_used
            ref_note = f"3년 평균 PER {avg_3y_per}배" if avg_3y_per else f"ROE {sust_roe}% 비례 적정치"
            if peer_per:
                ref_note += f"·피어 평균 {peer_per}배"
            if peg_val and arch["code"] == "HIGH_GROWTH":
                ref_note += f"·PEG {peg_val}배"
            per_basis = f"가정: 목표 PER {target_per_used:.1f}배 (근거: {ref_note}{' + 최근 분기 감익 보정' if is_q_shock else ''})"

    # ── 2) PBR 모델 (적자·턴어라운드형일 때는 PSR·PBR 복합 모델) ──
    pbr_price: Optional[float] = None
    pbr_model_name = "PBR 모델 (ROE-요구수익률)"
    target_pbr_used = 0.0
    pbr_basis = ""
    if bps > 0:
        if arch["code"] == "DEFICIT_TURNAROUND":
            target_pbr_used = round(min(max((cur_pbr or 1.0) * 0.85, 0.55), 1.20), 2)
            raw_pbr_p = bps * target_pbr_used
            if cur_psr and cur_psr > 0 and cur_p > 0:
                target_psr = round(min(max(cur_psr * 0.85, 0.65), 1.60), 2)
                psr_p = cur_p * (target_psr / cur_psr)
                pbr_price = raw_pbr_p * 0.5 + psr_p * 0.5
                pbr_model_name = "PSR·PBR 복합 모델 (적자형)"
                pbr_basis = f"가정: 목표 PSR {target_psr:.2f}배·목표 PBR {target_pbr_used:.2f}배 50:50 결합 (근거: 적자 기업 매출가치[현재 PSR {cur_psr}배] 및 순자산 보수 할인)"
            else:
                pbr_price = raw_pbr_p
                pbr_basis = f"가정: 보수적 목표 PBR {target_pbr_used:.2f}배 (근거: 적자 구간 순자산 보수 할인 적용)"
        elif roe > 0:
            theo_pbr = sust_roe / ke_base
            roe_cap_note = f"(단기 고ROE {roe}% → 지속가능 상한 {sust_roe}% 보정)" if roe > sust_roe else ""
            if arch["is_holding"]:
                target_pbr_used = round(min(max(theo_pbr * (1.0 - 0.25), 0.48), 0.75), 2)
                pbr_basis = f"가정: 목표 PBR {target_pbr_used:.2f}배 (근거: 이론 PBR[ROE {sust_roe}%÷요구수익률 {ke_base}%={theo_pbr:.2f}배]에 지주사 할인 반영)"
            else:
                target_pbr_used = round(min(max(theo_pbr, 0.70), 2.60), 2)
                pbr_basis = f"가정: 목표 PBR {target_pbr_used:.2f}배 (근거: 정상화 ROE {sust_roe}%{roe_cap_note} ÷ 요구수익률 {ke_base}% 정합 공식)"
            pbr_price = bps * target_pbr_used

    # ── 3) 5년 FCF 기반 정통 DCF 모델 + 공식 Fallback(RIM / RIM·DDM) ──
    dcf_price: Optional[float] = None
    dcf_model_name = "DCF 모델 (5년 FCF 할인)"
    dcf_basis = ""
    used_true_dcf = False
    base_fcf_uk = 0.0
    excess_debt_uk = 0.0

    avg_hist_fcf = (sum(fcf_hist) / len(fcf_hist)) if fcf_hist else (fcf_latest or 0.0)
    pos_fcfs = [v for v in fcf_hist if v > 0]
    can_run_dcf = (
        arch["code"] not in ("FIN_HOLDING_DIV", "DEFICIT_TURNAROUND")
        and isinstance(fcf_latest, (int, float))
        and fcf_latest > 0
        and (ocf_latest is None or ocf_latest > 0)
        and shares_out > 0
    )

    if can_run_dcf:
        used_true_dcf = True
        # 과거 운전자본 변동(음수 연도 존재 시 보수적 60% 정규화) 및 단일 연도 급증 왜곡 방지
        if avg_hist_fcf > 0:
            base_fcf_uk = round(min(float(fcf_latest), avg_hist_fcf * 1.25) * 0.55 + avg_hist_fcf * 0.45, 1)
        else:
            avg_pos = sum(pos_fcfs) / len(pos_fcfs) if pos_fcfs else float(fcf_latest)
            base_fcf_uk = round(min(float(fcf_latest), avg_pos) * 0.60, 1)

        if total_equity > 0 and interest_debt > total_equity * 0.65:
            excess_debt_uk = round((interest_debt - total_equity * 0.65) * 0.5, 1)

        raw_dcf_p = _calc_5y_dcf_per_share(base_fcf_uk, shares_out, g5_base, ke_base, g_base, excess_debt_uk)
        # 자본수익성(RIM) 대비 극단적 일회성 FCF 괴리 상한 보정
        if bps > 0:
            ref_rim = _calc_rim_price(bps, sust_roe, ke_base, g_base, holding_disc=0.0)
            if ref_rim > 0 and raw_dcf_p > ref_rim * 1.75:
                raw_dcf_p = raw_dcf_p * 0.55 + ref_rim * 0.45
        dcf_price = raw_dcf_p
        dcf_basis = (
            f"실측 FCF(잉여현금흐름) 정규화 기준 {base_fcf_uk:.1f}억원(최신 {fcf_latest:.1f}억) · 보통주 {shares_out:,}주 기반 | "
            f"가정: 5년 성장률 {g5_base:.1f}%, WACC(가중평균자본비용) {ke_base:.1f}%, 영구성장률 {g_base:.1f}% "
            f"(근거: DART/FnGuide 현금흐름표 실측치 및 Damodaran 할인율)"
        )
    elif bps > 0:
        norm_roe = 4.5 if arch["code"] == "DEFICIT_TURNAROUND" else sust_roe
        raw_rim = _calc_rim_price(bps, norm_roe, ke_base, g_base, holding_disc=holding_disc)
        if dps > 0 and arch["code"] == "FIN_HOLDING_DIV":
            dcf_model_name = "RIM·DDM 결합 (DCF 대체)"
            ddm_val = (dps * (1.0 + g_base / 100.0)) / max((ke_base - g_base) / 100.0, 0.045)
            dcf_price = raw_rim * 0.70 + ddm_val * 0.30
            dcf_basis = (
                f"금융·지주 업종 특성으로 RIM(잔여이익모델)·배당할인(DDM) 공식 Fallback 적용 | "
                f"가정: 요구수익률 {ke_base:.1f}%, 영구성장률 {g_base:.1f}%, 지주할인 {int(holding_disc*100)}% (근거: 자본·배당 기반 평가)"
            )
        else:
            dcf_model_name = "RIM 잔여이익모델 (DCF 대체)"
            dcf_price = raw_rim
            fb_reason = (
                f"최신 FCF 음수({fcf_latest:.1f}억)" if isinstance(fcf_latest, (int, float)) and fcf_latest <= 0
                else ("3개년 평균 FCF 음수" if (fcf_hist and avg_hist_fcf <= 0) else "실시간 FCF·순부채 원문 비공시 또는 적자 구간")
            )
            roe_cap_str = f"정상화 ROE {norm_roe:.1f}%(실측 {roe:.1f}% 상한 보정)" if roe > norm_roe else f"ROE {norm_roe:.1f}%"
            dcf_basis = (
                f"{fb_reason}로 억지 추정을 배제하고 RIM(잔여이익모델) Fallback 발동 | "
                f"가정: 요구수익률 {ke_base:.1f}%, 영구성장률 {g_base:.1f}% (근거: BPS ￦{int(bps):,}·{roe_cap_str} 기반)"
            )

    # ── 가중치 비례 재분배 (산출 불가 모델 발생 시 합계 100% 보장) ──
    raw_weights = dict(arch["weights"])
    avail_models = {
        "per": per_price,
        "pbr": pbr_price,
        "dcf": dcf_price,
    }
    active_w_sum = sum(w for k, w in raw_weights.items() if avail_models.get(k) and (avail_models[k] or 0) > 0 and w > 0)
    final_weights = {}
    redistribution_note = ""
    if active_w_sum > 0:
        for k, w in raw_weights.items():
            if avail_models.get(k) and (avail_models[k] or 0) > 0 and w > 0:
                final_weights[k] = round(w / active_w_sum, 4)
            else:
                final_weights[k] = 0.0
        if abs(active_w_sum - 1.0) > 0.01:
            redistribution_note = "산출 불가 모델을 제외하고 검증된 모델 비중 합이 100%가 되도록 비례 재분배함"
    else:
        final_weights = {"per": 0.0, "pbr": 1.0, "dcf": 0.0}

    weighted_fair = 0.0
    for k, val in avail_models.items():
        if val and val > 0 and final_weights.get(k, 0) > 0:
            weighted_fair += val * final_weights[k]

    if weighted_fair <= 0 and cur_p > 0:
        weighted_fair = cur_p

    weighted_fair_int = int(round(weighted_fair, -1))
    # 정석 안전마진 공식: 안전마진 적용가 = 가중평균 적정가 x (1 - 안전마진율)
    mos_buy_price = int(round(weighted_fair_int * (1.0 - mos_rate), -1))

    gap_pct = round(((weighted_fair_int - cur_p) / cur_p) * 100.0, 1) if cur_p > 0 else 0.0
    mos_gap_pct = round(((mos_buy_price - cur_p) / cur_p) * 100.0, 1) if cur_p > 0 else 0.0

    # 안전마진 3단계 엄격 판정 (+ 중대 거버넌스·회계·매매정지 리스크 감지 시 별점 상한 및 보수 판정 강제 동기화)
    if arch["code"] == "DEFICIT_TURNAROUND":
        mos_stage = "관망 또는 보수적 접근 (적자 지속 및 희석 리스크 점검 우선)"
        final_opinion = "중립·관망" if cur_p <= weighted_fair_int else "매도·주의"
        star_rating = "⭐⭐☆☆☆ (2.0 / 5.0)"
        risk_level = "상"
    elif severe_governance_flag:
        risk_level = "상"
        if cur_p <= mos_buy_price:
            mos_stage = f"🟠 보수적 분할접근 또는 관망 (강화 안전마진 {int(round(mos_rate*100))}% 이하이나 중대 거버넌스 리스크 해소 확인 우선)"
            final_opinion = "분할접근"
            star_rating = "⭐⭐⭐☆☆ (2.8 / 5.0)"
        elif cur_p <= weighted_fair_int * 1.10:
            mos_stage = f"🟠 중립·관망 (중대 회계·거버넌스 리스크 반영 강화 안전마진 {int(round(mos_rate*100))}% 미달)"
            final_opinion = "중립·관망"
            star_rating = "⭐⭐☆☆☆ (2.5 / 5.0)"
        else:
            mos_stage = "🔴 매도·주의 (중대 거버넌스 리스크 상존 및 내재가치 상회)"
            final_opinion = "매도·주의"
            star_rating = "⭐⭐☆☆☆ (2.0 / 5.0)"
    elif cur_p <= mos_buy_price:
        mos_stage = f"🟢 매수 적기 (현재가가 안전마진 적용가 이하로 목표 안전마진 {int(round(mos_rate*100))}% 확보)"
        final_opinion = "강력매수" if gap_pct >= 40.0 and not is_q_shock else "매수"
        star_rating = "⭐⭐⭐⭐⭐ (4.8 / 5.0)" if final_opinion == "강력매수" else "⭐⭐⭐⭐☆ (4.3 / 5.0)"
        risk_level = "하" if arch["code"] in ("FIN_HOLDING_DIV", "STABLE_VALUE") else "중"
    elif cur_p < weighted_fair_int:
        mos_stage = f"🔵 분할매수 또는 관망 (적정가 대비 +{gap_pct}% 저평가이나 목표 안전마진 {int(round(mos_rate*100))}% 미달)"
        final_opinion = "분할접근"
        star_rating = "⭐⭐⭐⭐☆ (3.8 / 5.0)"
        risk_level = "하" if arch["code"] in ("FIN_HOLDING_DIV", "STABLE_VALUE") else "중"
    else:
        mos_stage = "🟡 관망 또는 고평가 주의 (현재가가 가중평균 적정가 이상)"
        final_opinion = "중립·관망" if cur_p <= weighted_fair_int * 1.18 else "매도·주의"
        star_rating = "⭐⭐⭐☆☆ (2.8 / 5.0)" if final_opinion == "중립·관망" else "⭐⭐☆☆☆ (2.0 / 5.0)"
        risk_level = "중" if final_opinion == "중립·관망" else "상"

    # ── 4) 3x3 민감도 매트릭스 (할인율 WACC/Ke -1%p, 0, +1%p × 영구성장률 g -0.5%p, 0, +0.5%p) ──
    ke_steps = [round(max(ke_base - 1.0, 5.5), 1), round(ke_base, 1), round(ke_base + 1.0, 1)]
    g_steps = [round(max(g_base - 0.5, 0.5), 1), round(g_base, 1), round(g_base + 0.5, 1)]
    sensitivity_3x3: List[Dict[str, Any]] = []

    for ke_s in ke_steps:
        row_cells = []
        for g_s in g_steps:
            if arch["code"] == "DEFICIT_TURNAROUND":
                pbr_s = pbr_price or 0.0
            else:
                pbr_s = (bps * min(max(sust_roe / ke_s, 0.70), 2.60) * (0.75 if arch["is_holding"] else 1.0)) if bps > 0 else 0.0
                if arch["is_holding"] and bps > 0:
                    pbr_s = bps * min(max((sust_roe / ke_s) * 0.75, 0.48), 0.75)

            if used_true_dcf:
                dcf_s = _calc_5y_dcf_per_share(base_fcf_uk, shares_out, g5_base, ke_s, g_s, excess_debt_uk)
                if bps > 0:
                    ref_r = _calc_rim_price(bps, sust_roe, ke_s, g_s, holding_disc=0.0)
                    if ref_r > 0 and dcf_s > ref_r * 1.75:
                        dcf_s = dcf_s * 0.55 + ref_r * 0.45
            else:
                rim_roe_s = 4.5 if arch["code"] == "DEFICIT_TURNAROUND" else max(sust_roe, 4.5)
                dcf_s = _calc_rim_price(bps, rim_roe_s, ke_s, g_s, holding_disc=holding_disc) if bps > 0 else 0.0
                if dps > 0 and arch["code"] == "FIN_HOLDING_DIV":
                    ddm_s = (dps * (1.0 + g_s / 100.0)) / max((ke_s - g_s) / 100.0, 0.04)
                    dcf_s = dcf_s * 0.70 + ddm_s * 0.30

            per_s = per_price or 0.0
            cell_fair = int(round(
                per_s * final_weights.get("per", 0)
                + pbr_s * final_weights.get("pbr", 0)
                + dcf_s * final_weights.get("dcf", 0),
                -1
            ))
            if cell_fair <= 0:
                cell_fair = weighted_fair_int
            cell_diff = round(((cell_fair - cur_p) / cur_p * 100.0), 1) if cur_p > 0 else 0.0
            row_cells.append({
                "g": f"{g_s:.1f}%",
                "price": cell_fair,
                "diff_pct": f"{cell_diff:+.1f}%",
                "is_base": (ke_s == round(ke_base, 1) and g_s == round(g_base, 1)),
            })
        disc_prefix = "WACC" if used_true_dcf else "할인율(Ke)"
        sensitivity_3x3.append({
            "ke_label": f"{disc_prefix} {ke_s:.1f}%" + (" (기준)" if ke_s == round(ke_base, 1) else ""),
            "cells": row_cells,
        })

    # ── 5) Bull / Base / Bear 3-시나리오 기대값 및 손익비(R:R) ──
    bull_raw = sensitivity_3x3[0]["cells"][2]["price"]
    bear_raw = sensitivity_3x3[2]["cells"][0]["price"]
    bull_price = max(bull_raw, int(round(weighted_fair_int * 1.15, -1)))
    base_price = weighted_fair_int
    bear_floor = int(round(min(bear_raw, cur_p * 0.88), -1)) if cur_p > 0 else bear_raw
    if l52 > 0:
        bear_price = int(round((bear_floor * 0.5 + l52 * 0.5), -1))
        bear_price = min(bear_price, int(round(cur_p * 0.92, -1)))
    else:
        bear_price = bear_floor

    expected_price = int(round(bull_price * 0.25 + base_price * 0.50 + bear_price * 0.25, -1))
    upside_bull_pct = round((bull_price - cur_p) / cur_p * 100.0, 1) if cur_p > 0 else 0.0
    upside_base_pct = round((base_price - cur_p) / cur_p * 100.0, 1) if cur_p > 0 else 0.0
    downside_bear_pct = round(abs((cur_p - bear_price) / cur_p * 100.0), 1) if cur_p > 0 else 10.0
    weighted_upside = max((upside_base_pct * 0.65 + upside_bull_pct * 0.35), 0.0)
    rr_ratio = round(weighted_upside / max(downside_bear_pct, 1.0), 2)

    scenario_warning = ""
    if h52 > 0 and bull_price > h52 * 1.10:
        mdd_ref = f" (52주 고저 기준 MDD(최대낙폭) -{((h52 - l52)/h52*100.0):.1f}%)" if l52 > 0 else ""
        scenario_warning = f"⚠️ 낙관(Bull) 목표가(￦{bull_price:,})가 52주 최고가(￦{int(h52):,})를 상회하므로 전고점 매물대 소화 확인이 필수입니다{mdd_ref}."

    # 분할 매수 및 가격·펀더멘털 이중 손절 기준
    if cur_p > 0:
        if cur_p <= mos_buy_price:
            buy_1_zone = f"￦{int(round(cur_p * 0.97, -1)):,} ~ ￦{int(cur_p):,} (현재가가 안전마진 적용가 ￦{mos_buy_price:,} 이하로 1차 분할 진입 유효)"
        elif cur_p < weighted_fair_int:
            buy_1_zone = f"￦{mos_buy_price:,} ~ ￦{int(round((mos_buy_price + cur_p) / 2, -1)):,} (안전마진 적용가 ￦{mos_buy_price:,} 인접 조정 시 1차 진입)"
        else:
            buy_1_zone = f"￦{mos_buy_price:,} 이하 (현재가 고평가 구간으로 안전마진 적용가 도달 전까지 추격 매수 보류)"

        buy_2_low = int(round(bear_price, -1))
        buy_2_high = int(round(min(mos_buy_price, cur_p * 0.94), -1))
        if buy_2_low > buy_2_high:
            buy_2_low, buy_2_high = buy_2_high, buy_2_low
        buy_2_zone = f"￦{buy_2_low:,} ~ ￦{buy_2_high:,} (비관[Bear] 시나리오 지지선 및 역사적 하단 테스트 시 2차 매집)"

        stop_price = int(round(min(bear_price * 0.94, l52 * 0.96 if l52 > 0 else cur_p * 0.85), -1))
        stop_reason = f"52주 최저가(￦{int(l52):,}) 및 Bear 시나리오 하단 6% 이탈 시 추세 훼손 반영" if l52 > 0 else "변동성 감안 주요 지지선 이탈 기준"
    else:
        buy_1_zone = "시세 조회 실패"
        buy_2_zone = "시세 조회 실패"
        stop_price = 0
        stop_reason = "시세 조회 실패"

    if arch["is_holding"]:
        fund_stops = [
            "핵심 자회사 배당 축소 또는 본사 배당성향 하향·중간배당 중단 공시 발생 시",
            "자체 사업부문 2개 분기 연속 영업적자 전환 또는 계열사 부당지원 제재·대규모 지분 희석 발생 시",
        ]
    elif arch["code"] == "DEFICIT_TURNAROUND":
        fund_stops = [
            "주주배정 유상증자 또는 대규모 전환사채(CB)/신주인수권부사채(BW) 발행으로 주주가치 희석이 공시될 때",
            "당좌비율이 70% 미만으로 하락하거나 분기 매출액까지 전년 동기 대비 역성장 전환할 때",
        ]
    elif arch["code"] == "CYCLICAL":
        fund_stops = [
            "전방 제품 판가 하락과 함께 2개 분기 연속 영업이익률(OPM)이 3%p 이상 급락(피크아웃 확정)할 때",
            "재고자산·매출채권 급증 및 부채비율 150% 돌파 등 영업활동현금흐름 악화 징후 발생 시",
        ]
    else:
        fund_stops = [
            "주력 사업의 분기 영업이익률(OPM)이 전년 동기 대비 절반 이하로 급락하고 2분기 연속 회복하지 못할 때",
            "주주가치를 훼손하는 대규모 유상증자·메자닌(CB/BW) 발행 또는 핵심 고객사 수주 취소 공시 발생 시",
        ]

    if severe_governance_flag and severe_governance_reason:
        fund_stops.insert(0, f"회계·사법·매매정지 리스크 후속 악화 또는 감사의견 비적정 발생 시 즉시 비중 축소 ({severe_governance_reason})")

    gov_mos_note = f" + 중대 거버넌스 리스크({severe_governance_reason})로 안전마진 +10%p·할인율 +1%p 가산" if severe_governance_flag else ""
    custom_tag = " (사용자 지정 가정 반영)" if has_custom else ""
    cf_fact_str = (
        f"OCF {ocf_latest:.1f}억 / CAPEX {capex_latest:.1f}억 / FCF {fcf_latest:.1f}억"
        if isinstance(fcf_latest, (int, float)) and isinstance(ocf_latest, (int, float)) and isinstance(capex_latest, (int, float))
        else (f"FCF {fcf_latest:.1f}억" if isinstance(fcf_latest, (int, float)) else "현금흐름 세부 비공시")
    )

    assumptions = [
        {"item": "분류된 기업 유형", "value": arch["label"], "basis": f"근거: {arch['adjustment_note']}"},
        {"item": "5년 성장률 · 영구성장률", "value": f"가정: 5년 연평균 {g5_base:.1f}% → 영구 {g_base:.1f}%{custom_tag}", "basis": f"근거: 최근 3개년 매출 CAGR({fin_data.get('revenue_cagr_3y', '비공시')}) 및 국내 명목 GDP 성장률 수렴 반영"},
        {"item": "할인율 WACC(가중평균자본비용)/Ke", "value": f"가정: 연 {ke_base:.1f}%{custom_tag}", "basis": f"근거: 한국 증시 무위험수익률+ERP 및 {arch['label']} 변동성 프리미엄(Damodaran 기준){gov_mos_note}"},
        {"item": "현금흐름 · 발행주식수 기반", "value": f"{cf_fact_str} / {f'{shares_out:,}주' if shares_out else '비공시'}", "basis": f"근거: {'실측 양(+)의 FCF 확인으로 5년 DCF 직접 산출' if used_true_dcf else 'FCF 음수/비공시 또는 업종 특성으로 RIM(잔여이익모델) 공식 Fallback 적용'}"},
        {"item": "모델별 가중치 · 안전마진", "value": f"가정: PER {int(round(final_weights['per']*100))}% / PBR {int(round(final_weights['pbr']*100))}% / {'DCF' if used_true_dcf else 'RIM'} {int(round(final_weights['dcf']*100))}% (안전마진 {int(round(mos_rate*100))}%{custom_tag})", "basis": redistribution_note or f"근거: {arch['label']} 표준 멀티플 가중치 및 차등 안전마진 배정{gov_mos_note}"},
    ]

    models_detail = [
        {
            "name": "PER 모델 (TTM)",
            "fair_price": int(round(per_price, -1)) if per_price else None,
            "weight": f"{int(round(final_weights['per']*100))}%",
            "upside": f"{((per_price - cur_p)/cur_p*100.0):+.1f}%" if (per_price and cur_p > 0) else "산출 불가",
            "basis": per_basis or "당기순손실(적자)로 PER 산출 불가 — Fallback 규칙에 따라 제외",
        },
        {
            "name": pbr_model_name,
            "fair_price": int(round(pbr_price, -1)) if pbr_price else None,
            "weight": f"{int(round(final_weights['pbr']*100))}%",
            "upside": f"{((pbr_price - cur_p)/cur_p*100.0):+.1f}%" if (pbr_price and cur_p > 0) else "산출 불가",
            "basis": pbr_basis or "BPS 비공시",
        },
        {
            "name": dcf_model_name,
            "fair_price": int(round(dcf_price, -1)) if dcf_price else None,
            "weight": f"{int(round(final_weights['dcf']*100))}%",
            "upside": f"{((dcf_price - cur_p)/cur_p*100.0):+.1f}%" if (dcf_price and cur_p > 0) else "산출 불가",
            "basis": dcf_basis or "자본·현금흐름 데이터 비공시",
        },
    ]

    return {
        "archetype": arch,
        "used_true_dcf": used_true_dcf,
        "peg_ratio": peg_val,
        "psr_ratio": cur_psr,
        "assumptions": assumptions,
        "models": models_detail,
        "weighted_fair_price": weighted_fair_int,
        "mos_rate": mos_rate,
        "mos_buy_price": mos_buy_price,
        "gap_pct": gap_pct,
        "mos_gap_pct": mos_gap_pct,
        "mos_stage": mos_stage,
        "final_opinion": final_opinion,
        "star_rating": star_rating,
        "risk_level": risk_level,
        "sensitivity_3x3": sensitivity_3x3,
        "g_headers": [f"영구성장률 {g:.1f}%" + (" (기준)" if g == round(g_base, 1) else "") for g in g_steps],
        "scenarios": {
            "bull": {"prob": "가정: 25% (근거: 업황 호조·멀티플 리레이팅)", "price": bull_price, "change_pct": f"{upside_bull_pct:+.1f}%"},
            "base": {"prob": "가정: 50% (근거: 현재 컨센서스·기본 가정 유지)", "price": base_price, "change_pct": f"{upside_base_pct:+.1f}%"},
            "bear": {"prob": "가정: 25% (근거: 할인율 상승·전방 둔화)", "price": bear_price, "change_pct": f"{-downside_bear_pct:+.1f}%"},
            "expected_price": expected_price,
            "rr_ratio": rr_ratio,
            "warning": scenario_warning,
        },
        "trading_plan": {
            "buy_1": buy_1_zone,
            "buy_2": buy_2_zone,
            "price_stop": f"￦{stop_price:,} ({stop_reason})" if stop_price > 0 else "조회 실패",
            "fundamental_stops": fund_stops,
        },
        "avg_3y_per": avg_3y_per,
        "applied_params": {
            "growth_pct": g5_base,
            "discount_pct": ke_base,
            "terminal_g_pct": g_base,
            "mos_pct": round(mos_rate * 100, 1),
        },
    }


def build_beginner_explanations(
    market_data: Dict[str, Any],
    fin_data: Dict[str, Any],
    val_res: Dict[str, Any],
    peer_stats: Optional[Dict[str, Any]] = None,
) -> List[str]:
    """
    Core Rule 3: 초보자 눈높이 '🔰 쉽게 풀면' (핵심 4개 지표 집중, ~예요/~이에요 문체, 4요소 필수 포함:
      1. 일상어 뜻 번역  2. 업종평균/우량기준 대비 % 차이  3. 싼지/비싼지 결론  4. 왜곡 전제 경고)
    """
    arch = val_res["archetype"]
    cur_p = _to_float(market_data.get("current_price"), 0.0) or 0.0
    per = _to_float(market_data.get("pe_ratio"))
    pbr = _to_float(market_data.get("pb_ratio"))
    roe = _to_float(fin_data.get("roe"), 0.0) or 0.0
    peer_per = _to_float((peer_stats or {}).get("avg_per")) or (8.0 if arch["is_holding"] else 12.5)
    peer_pbr = _to_float((peer_stats or {}).get("avg_pbr")) or (0.60 if arch["is_holding"] else 1.20)
    fair_p = val_res["weighted_fair_price"]
    mos_p = val_res["mos_buy_price"]
    gap = val_res["gap_pct"]
    lq_shock = fin_data.get("latest_q_yoy", {}).get("is_earnings_shock", False)

    blocks: List[str] = []

    # 1. PER(주가수익비율)
    if per and per > 0:
        diff_per = round(((per - peer_per) / peer_per) * 100.0, 1)
        cmp_word = f"동종·비교 기준({peer_per:.1f}배)보다 {abs(diff_per):.1f}% {'낮아서 이익 대비 저평가된(싼)' if diff_per < 0 else '높아서 성장 프리미엄이 반영된(비싼)'} 상태예요."
        trap = (
            "단, 최근 분기 이익이 둔화되고 있어 향후 연간 이익이 줄어들면 실제 PER 부담이 높아질 수 있으니 다음 분기 실적 회복을 꼭 확인해야 해요."
            if lq_shock else
            "단, 일회성 이익이나 업황 고점(피크아웃) 때문에 일시적으로 낮아 보이는 착시일 수 있으니 영업이익률이 유지되는지 함께 봐야 해요."
        )
        blocks.append(
            f"**PER(주가수익비율) {per}배(TTM)**: 회사가 최근 1년간 벌어들인 순이익을 {per}년 동안 모으면 현재 시가총액이 된다는 뜻이에요. "
            f"{cmp_word} {trap}"
        )
    else:
        psr_v = val_res.get("psr_ratio")
        psr_note = f" (현재 매출 대비 시가총액 비율인 PSR은 {psr_v}배 수준이에요)" if psr_v else ""
        blocks.append(
            f"**PER(주가수익비율) 산출 불가(적자)**: 현재 순손실 상태여서 이익 기준으로는 몇 년 만에 본전을 찾는지 계산할 수 없다는 뜻이에요{psr_note}. "
            "흑자 우량 기준(10~12배) 대비 실적 가시성이 낮은 주의 구간이며, 흑자 전환이 지연되면 유상증자 등 희석 위험이 커질 수 있으니 현금 보유량을 먼저 확인해야 해요."
        )

    # 2. PBR(주가순자산비율)
    if pbr and pbr > 0:
        diff_pbr = round(((pbr - peer_pbr) / peer_pbr) * 100.0, 1)
        asset_meaning = (
            f"회사가 가진 순자산(장부가치)의 {int(round(pbr*100))}% 가격에 주식이 거래되고 있다는 뜻이에요."
            if pbr < 1.0 else f"회사가 가진 순자산(장부가치)의 {pbr}배 가격에 주식이 거래되고 있다는 뜻이에요."
        )
        pbr_concl = (
            f"비교 기준({peer_pbr:.2f}배) 대비 {abs(diff_pbr):.1f}% {'낮아 자산가치 기준으로 저평가 구간이에요.' if diff_pbr < 0 else '높은 편이므로 수익성(ROE)이 계속 뒷받침되는지 확인해야 해요.'}"
        )
        pbr_trap = (
            "다만 한국 지주회사는 자회사 중복상장 등으로 만성적인 자산 할인을 받으므로, 배당 확대나 자사주 소각 같은 주주환원이 동반되어야 주가가 제값을 받아요."
            if arch["is_holding"] else
            "다만 보유 설비나 재고·매출채권의 수익성이 떨어지면 장부가치 자체가 훼손될 수 있다는 점은 유의해야 해요."
        )
        blocks.append(f"**PBR(주가순자산비율) {pbr}배**: {asset_meaning} {pbr_concl} {pbr_trap}")

    # 3. ROE(자기자본이익률)
    std_roe = 10.0
    roe_diff = round(((roe - std_roe) / std_roe) * 100.0, 1)
    if roe >= std_roe:
        roe_txt = (
            f"**ROE(자기자본이익률) {roe}%**: 주주 돈(자기자본) 100원을 굴려서 1년에 {roe}원의 순이익을 남겼다는 뜻이에요. "
            f"우량 기업 기준인 10%보다 {abs(roe_diff):.1f}% 더 높은 수준이라 자본을 효율적으로 잘 굴리고 있다는 긍정적 결론이에요. "
            f"단, 차입금(부채)을 많이 써서 억지로 높인 ROE가 아닌지 부채비율과 함께 점검하는 게 안전해요."
        )
    elif roe >= 0:
        roe_txt = (
            f"**ROE(자기자본이익률) {roe}%**: 주주 자본 100원으로 1년에 {roe}원을 벌었다는 뜻이에요. "
            f"시장 우량 기준(10%)보다는 {abs(roe_diff):.1f}% 낮아서 자본 효율성이 다소 아쉬운 수준이며, 이것이 주가(PBR)가 할인받는 주된 이유예요. "
            f"향후 마진율 상승이나 자사주 소각으로 ROE가 10% 위로 올라서야 본격적인 재평가가 가능해요."
        )
    else:
        roe_txt = (
            f"**ROE(자기자본이익률) {roe}%**: 이익을 내는 대신 주주 자본이 1년에 {abs(roe)}%씩 줄어들고 있다는 뜻이에요. "
            f"우량 기준(+10%) 대비 {abs(roe_diff):.1f}% 낮은 위험 구간이므로 보수적으로 접근해야 해요. "
            f"신사업 투자가 실제 영업흑자로 돌아서는 시점이 늦어지면 자본 확충(증자) 부담이 생길 수 있어요."
        )
    blocks.append(roe_txt)

    # 4. 적정주가 괴리율 및 안전마진 적용가
    if cur_p > 0 and fair_p > 0:
        mos_pct = int(round(val_res["mos_rate"] * 100))
        if cur_p <= mos_p:
            val_concl = f"현재가(￦{int(cur_p):,})가 보수적 안전마진 적용가(￦{mos_p:,})보다도 {abs(val_res['mos_gap_pct']):.1f}% 더 낮아서 분할 매수 매력이 충분한 구간이에요."
        elif cur_p < fair_p:
            val_concl = f"적정가보다는 {abs(gap):.1f}% 낮지만 목표 안전마진({mos_pct}%)을 뺀 매수 목표가(￦{mos_p:,})보다는 {abs(val_res['mos_gap_pct']):.1f}% 위에 있어 조정 시 분할 접근이 유리해요."
        else:
            val_concl = f"현재가가 계산된 적정가 대비 {abs(gap):.1f}% 높은 수준에 도달해 있어 신규 매수는 신중히 관망하는 것이 안전해요."
        blocks.append(
            f"**적정주가 괴리율 ({gap:+.1f}%)**: 다중 평가 모델로 계산한 회사의 내재가치(￦{fair_p:,})와 지금 주가(￦{int(cur_p):,}) 사이의 가격 차이를 뜻해요. "
            f"{val_concl} 단, 이 적정가는 향후 실적 성장률과 할인율 가정이 유지된다는 전제이므로 전방 업황이나 금리 급변 시 적정가도 함께 달라질 수 있어요."
        )

    return blocks
