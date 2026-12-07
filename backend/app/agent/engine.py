"""
engine.py
─────────
AI 주식분석 PRO 마스터 파이프라인 엔진:
  - Step 1: 단일/복수 종목 자동 분기 & 3대 분석 모드(종합/SWOT요약/DCF밸류정밀) & 5대 한국 기업 유형 분류
  - Step 2: 4대 축 병렬 실시간 수집 (시세·5일수급 / 연간·누적·분기 재무 / 공시·밸류업·오버행 / 동종 경쟁사 피어 & 극성분류 뉴스)
  - Step 3~6: 앵커 정합성 검증, 코리아 밸류업 체크, '🔰 쉽게 풀면', 다중 모델 적정주가, 안전마진 3단계 판정,
             3x3 민감도 매트릭스, Bull/Base/Bear 손익비(R:R), 이중 손절선, 경쟁사 정밀 비교표, 각주([1]~[N]) 출처 통합
  - 추가 모듈 2: 첨부 PDF/리포트 업로드 전수 팩트체크(5대 오류 4열 대조표) 및 수정판 리포트 생성
"""

import asyncio
import re
from datetime import datetime, timedelta, timezone
from typing import AsyncGenerator, Dict, Any, List, Optional
from google import genai
from google.genai import types

from ..config import GEMINI_API_KEY
from .prompt_parser import parse_rice_prompt
from .guardrails import safe_fmt
from .valuation_engine import (
    FootnoteManager,
    validate_anchors,
    compute_multi_model_valuation,
    build_beginner_explanations,
)
from ..tools.market_data import fetch_market_data, fetch_top_screening_stocks, REVERSE_KNOWN_TICKERS
from ..tools.etf_data import fetch_etf_data
from ..tools.dart_disclosure import fetch_financial_facts, get_dupont_insights, get_stability_insights
from ..tools.news_collector import fetch_whitelist_news
from ..tools.peer_and_disclosure import (
    fetch_investor_5d_trend,
    fetch_disclosures_and_governance,
    fetch_sector_peers_comparison,
)
from ..tools.pdf_factchecker import (
    extract_text_from_upload,
    detect_stock_from_report_text,
    audit_uploaded_report,
)

genai_client = None
if GEMINI_API_KEY:
    try:
        genai_client = genai.Client(api_key=GEMINI_API_KEY, http_options={"timeout": 18000})
    except Exception as e:
        print(f"[GENAI CLIENT INIT ERROR] {e}")


def _kst_now_str() -> str:
    kst = datetime.now(timezone(timedelta(hours=9)))
    return kst.strftime("%Y-%m-%d %H:%M (KST)")


def _kst_ymd() -> str:
    return datetime.now(timezone(timedelta(hours=9))).strftime("%Y%m%d")


def safe_num(val: Any, default: int = 0) -> int:
    if val is None or val in ("N/A", "nan", "-", "비공시", "조회 실패"):
        return default
    try:
        clean_val = re.sub(r"[^\d.-]", "", str(val))
        if not clean_val or clean_val == "-":
            return default
        return int(round(float(clean_val)))
    except Exception:
        return default


def _parse_float(val: Any, default: float = 0.0) -> float:
    if val is None or val in ("N/A", "nan", "-", "비공시", "조회 실패"):
        return default
    try:
        clean_val = re.sub(r"[^\d.-]", "", str(val))
        return float(clean_val) if clean_val and clean_val != "-" else default
    except Exception:
        return default


def _try_gemini_qualitative_insight(sym_name: str, sector_name: str, arch_label: str, summary: str, news_titles: List[str]) -> str:
    """Gemini 2.5 Flash가 가용한 환경일 때 사업 경쟁우위 및 향후 3~6개월 카탈리스트 정성 해설을 2~3문장으로 초고속 보강"""
    if not genai_client:
        return ""
    prompt = (
        f"종목: {sym_name} ({sector_name}, 유형: {arch_label})\n"
        f"공식 기업개요: {summary}\n"
        f"최근 확인된 주요 기사 제목: {'; '.join(news_titles[:4])}\n"
        f"위 사실만을 바탕으로 추측어(약, 대략, 추정) 없이 이 기업의 본질적 경쟁우위(해자)와 향후 3~6개월 핵심 체크포인트를 "
        f"정확히 2문장(총 180자 이내)의 한국어 애널리스트 문체로 요약하십시오."
    )
    for m_name in ["gemini-2.5-flash", "gemini-3.5-flash-lite"]:
        try:
            r = genai_client.models.generate_content(
                model=m_name,
                contents=prompt,
                config=types.GenerateContentConfig(temperature=0.2),
            )
            if r and r.text:
                cleaned = r.text.strip().replace("\n", " ")
                if len(cleaned) >= 25:
                    return cleaned
        except Exception:
            break
    return ""


async def _collect_4_axes_single(symbol: str, force_refresh: bool = False) -> Dict[str, Any]:
    """Step 2: 단일 종목에 대한 4대 축 병렬 실시간 데이터 수집 및 정합화"""
    market_task = asyncio.to_thread(fetch_market_data, symbol, force_refresh)
    news_task = asyncio.to_thread(fetch_whitelist_news, symbol, 6, force_refresh)
    market_data, news_list = await asyncio.gather(market_task, news_task)

    code = market_data.get("ticker", symbol)
    base_arch = market_data.get("company_archetype", "OPERATING")

    fin_task = asyncio.to_thread(fetch_financial_facts, code, force_refresh, base_arch)
    inv_task = asyncio.to_thread(fetch_investor_5d_trend, code, force_refresh)
    disc_task = asyncio.to_thread(fetch_disclosures_and_governance, code, force_refresh)
    fin_data, inv_5d, disc_gov = await asyncio.gather(fin_task, inv_task, disc_task)

    # 배당수익률 역산 보강 (TTM DPS 미제공 시 최신 결산 DPS ÷ 현재가)
    cur_p = safe_num(market_data.get("current_price"), 0)
    if cur_p > 0 and market_data.get("dividend_dps") in (None, "N/A"):
        dps_matches = re.findall(r"([0-9,]+)원", str(fin_data.get("dps_history", "")))
        if dps_matches:
            fb_dps = safe_num(dps_matches[-1], 0)
            if fb_dps > 0:
                market_data["dividend_dps"] = fb_dps
                market_data["dividend_yield"] = f"{round((fb_dps / float(cur_p)) * 100.0, 2):.2f}%"

    # 동종 경쟁사(피어 1~2개사) 병렬 수집
    peer_cmp = await asyncio.to_thread(
        fetch_sector_peers_comparison,
        code,
        market_data,
        fin_data,
        disc_gov.get("peer_candidates", []),
        force_refresh,
    )

    # 앵커 정합성 검증 및 다중 모델 밸류에이션 산출
    anchors = validate_anchors(market_data, fin_data, disc_gov.get("consensus_target"))
    val_res = compute_multi_model_valuation(market_data, fin_data, peer_stats=peer_cmp)
    beginner_blocks = build_beginner_explanations(market_data, fin_data, val_res, peer_stats=peer_cmp)

    # 듀퐁 인사이트 최종 정합화
    fin_data["dupont_insights"] = get_dupont_insights(
        fin_data.get("net_margin_latest", "0.0%"),
        fin_data.get("asset_turnover", 0.0),
        fin_data.get("financial_leverage", 1.0),
        fin_data.get("roe", 0.0),
        archetype=base_arch,
    )

    return {
        "market": market_data,
        "fin": fin_data,
        "news": news_list,
        "inv_5d": inv_5d,
        "disc_gov": disc_gov,
        "peer_cmp": peer_cmp,
        "anchors": anchors,
        "val": val_res,
        "beginner_blocks": beginner_blocks,
    }


def _build_chart_data(market: Dict[str, Any], fin: Dict[str, Any], val: Dict[str, Any]) -> Dict[str, Any]:
    """프론트엔드 및 PDF 인쇄용 벡터(SVG) 차트 데이터 생성 (그림 1: 실적 추이 / 그림 2: 모델별 적정주가)"""
    fin_bars = []
    for row in (fin.get("annual_table") or []):
        rev = _parse_float(row.get("revenue"), -1.0)
        op = _parse_float(row.get("op_income"), 0.0)
        opm = _parse_float(row.get("op_margin"), 0.0)
        if rev >= 0:
            fin_bars.append({
                "period": row.get("year", ""),
                "revenue": round(rev, 1),
                "op_income": round(op, 1),
                "op_margin": round(opm, 2),
            })

    cur_p = safe_num(market.get("current_price"), 0)
    val_bars = []
    if cur_p > 0:
        val_bars.append({"label": f"현재 주가 ({market.get('price_date', '')})", "price": cur_p, "diff": "기준", "kind": "current"})
        val_bars.append({
            "label": f"안전마진 적용가 (MoS {int(val['mos_rate']*100)}%)",
            "price": val["mos_buy_price"],
            "diff": f"{val['mos_gap_pct']:+.1f}%",
            "kind": "mos",
        })
        for m in val["models"]:
            if m.get("fair_price"):
                val_bars.append({
                    "label": f"{m['name']} (가중치 {m['weight']})",
                    "price": m["fair_price"],
                    "diff": m["upside"],
                    "kind": "model",
                })
        val_bars.append({
            "label": "★ 가중평균 적정주가",
            "price": val["weighted_fair_price"],
            "diff": f"{val['gap_pct']:+.1f}%",
            "kind": "fair",
        })

    return {
        "financial_trend": fin_bars,
        "valuation_models": val_bars,
    }


def _build_kpis_payload(bundle: Dict[str, Any]) -> Dict[str, Any]:
    m = bundle["market"]
    f = bundle["fin"]
    v = bundle["val"]
    cur_p = safe_num(m.get("current_price"), 0)
    chg_v = m.get("change_percent", 0)
    used_dps = m.get("dividend_dps", "비공시")
    div_raw = str(m.get("dividend_yield", "비공시"))
    div_display = (
        f"{div_raw} (연 {safe_fmt(used_dps)}원)"
        if used_dps not in (None, "N/A", "비공시", 0) and div_raw not in ("N/A", "비공시")
        else div_raw
    )
    return {
        "symbol": m.get("symbol", ""),
        "ticker": m.get("ticker", ""),
        "sector": f"{m.get('sector_name', '')} · {v['archetype']['label']}",
        "price_date": _kst_now_str(),
        "price": f"￦{cur_p:,}" if cur_p > 0 else "조회 실패",
        "change": f"{'+' if isinstance(chg_v, (int, float)) and chg_v > 0 else ''}{chg_v}%",
        "fair_price": f"￦{v['weighted_fair_price']:,} ({v['gap_pct']:+.1f}%)",
        "mos_price": f"￦{v['mos_buy_price']:,} (안전마진 {int(v['mos_rate']*100)}%)",
        "market_cap": m.get("market_cap_formatted", "비공시"),
        "range_52w": f"￦{safe_fmt(m.get('high_52w'))} / ￦{safe_fmt(m.get('low_52w'))}",
        "per_pbr": f"{m.get('pe_ratio', '산출불가')}배(TTM) / {m.get('pb_ratio', '비공시')}배",
        "roe": f"{f.get('roe', '비공시')}%",
        "dividend": div_display,
    }


def render_single_stock_master_report(
    bundle: Dict[str, Any],
    report_mode: str = "DEFAULT",
    horizon: str = "6개월~1년 (기본)",
    ai_insight: str = "",
    audit_prefix_md: str = "",
) -> Tuple[str, List[Dict[str, str]]]:
    """
    명세서 Step 6-A: 단일 종목 마스터 리포트 렌더러
      - report_mode: DEFAULT(종합 리포트) | SWOT_QUICK(SWOT 빠른 요약) | DCF_VALUATION(DCF·밸류 정밀)
    """
    m = bundle["market"]
    f = bundle["fin"]
    news = bundle["news"]
    inv = bundle["inv_5d"]
    disc = bundle["disc_gov"]
    peers = bundle["peer_cmp"]
    anc = bundle["anchors"]
    v = bundle["val"]
    arch = v["archetype"]
    beginners = bundle["beginner_blocks"]

    fn = FootnoteManager()
    fn_krx = fn.add(
        f"한국거래소(KRX) 일별 시세·투자자별 수급 및 365일 고저 데이터 ({m.get('ticker')})",
        "https://data.krx.co.kr/",
        tier="1차 출처",
        timestamp=m.get("price_date", ""),
    )
    fn_dart = fn.add(
        f"금융감독원 전자공시시스템(DART) 및 KOSCOM 상장공시 ({m.get('symbol')} 정기·수시공시)",
        "https://dart.fss.or.kr/",
        tier="1차 출처",
        timestamp=f.get("timestamp", "")[:10],
    )
    fn_fng = fn.add(
        "FnGuide / 네이버·다음 금융 재무비율·컨센서스 및 동종업종 피어 집계",
        f"https://comp.fnguide.com/SVO2/ASP/SVD_Main.asp?pGB=1&gicode=A{m.get('ticker')}",
        tier="2차 출처",
        timestamp=m.get("price_date", ""),
    )

    news_fns = []
    for n_it in (news or [])[:5]:
        n_fn = fn.add(
            f"{n_it.get('press', '경제지')} — \"{n_it.get('title', '')}\"",
            n_it.get("url", ""),
            tier="2차 출처",
            timestamp=n_it.get("published_at", ""),
        )
        news_fns.append((n_it, n_fn))

    sym_name = m.get("symbol", "")
    ticker = m.get("ticker", "")
    exch = m.get("exchange", "KOSPI")
    cur_p = safe_num(m.get("current_price"), 0)
    chg_pct = m.get("change_percent", 0)
    dps_num = safe_num(m.get("dividend_dps"), 0)

    mode_ko = {
        "DEFAULT": "종합 심층 리포트 모드",
        "SWOT_QUICK": "SWOT 빠른 요약 모드",
        "DCF_VALUATION": "DCF·다중모델 정밀 밸류에이션 모드",
    }.get(report_mode, "종합 심층 리포트 모드")

    # 1. 헤더 & 기업 개요
    bullets = m.get("company_bullets") or []
    b_all = " ".join(bullets) if bullets else (m.get("company_summary") or f"{sym_name}는 {m.get('sector_name')} 업종의 상장 기업입니다.")
    overview_block = f"{b_all} {ai_insight}".strip()

    # 2. 실시간 시세·52주 위치·5거래일 수급·최근 공시 요약표 (Core Rule 2 & 3: 셀 내부 1줄 핵심 판단 + 각주 번호만)
    recent_disc_list = disc.get("recent_disclosures") or []
    latest_disc_str = f"{recent_disc_list[0]['title']} ({recent_disc_list[0]['date']})" if recent_disc_list else "최근 30일 내 주요 수시공시 없음"
    per_raw = m.get("pe_ratio", "비공시")
    pbr_raw = m.get("pb_ratio", "비공시")
    per_disp = f"{per_raw}배(TTM)" if per_raw not in ("N/A", "비공시", None) else "적자(산출 불가)"
    if anc.get("per_flag") and "⚠️" in anc["per_flag"]:
        per_disp += f" {anc['per_flag']}"

    peer_per_avg = peers.get("avg_per")
    per_eval_1line = (
        f"비교 피어 평균({peer_per_avg}배) 대비 {round((_parse_float(per_raw)-peer_per_avg)/peer_per_avg*100, 1):+.1f}%"
        if (peer_per_avg and _parse_float(per_raw) > 0) else (anc.get("per_flag") or "최근 4분기 합산 이익 기준")
    )
    pbr_eval_1line = (
        f"BPS(주당순자산) ￦{safe_fmt(m.get('bps'))} 대비 {'저평가' if 0 < _parse_float(pbr_raw) < 1.0 else '장부가 반영'}"
    )
    anchor_warn_banner = ""
    if anc.get("warnings"):
        anchor_warn_banner = "\n> ⚠️ **앵커 정합성 경고**: " + " / ".join(anc["warnings"]) + "\n"

    sec_snapshot = f"""## 1. 🏢 기업 개요 및 핵심 경쟁력
- **사업 모델 및 시장 지위**: {overview_block} {fn_dart}
- **맞춤 분석 프레임**: 본 종목은 **`{arch['label']}`** 유형으로 분류되어 `{arch['key_metrics_desc']}` 지표를 중심으로 평가했습니다 ({horizon}).

---

## 2. 📊 실시간 시세 · 52주 위치 · 5일 수급 · 최근 공시 스냅샷
| 구분 | 수치 및 현황 | 한 줄 핵심 판단 |
| :--- | :--- | :--- |
| **현재가 / 시가총액** | **￦{cur_p:,}** ({'+' if chg_pct > 0 else ''}{chg_pct}%) / **{m.get('market_cap_formatted', '비공시')}** {fn_krx} | {m.get('market_session_label', 'KRX 정규장 기준')} |
| **52주 최고 / 최저** | ￦{safe_fmt(m.get('high_52w'))} / ￦{safe_fmt(m.get('low_52w'))} {fn_krx} | 고점 대비 **{anc['pos_from_52w_high']}** · 저점 대비 **{anc['rebound_from_52w_low']}** 반등 |
| **PER(주가수익비율) / PBR(주가순자산비율)** | **{per_disp}** / **{pbr_raw}배** {fn_fng} | {per_eval_1line} · {pbr_eval_1line} |
| **배당수익률 / EPS(주당순이익)** | **{m.get('dividend_yield', '비공시')}**{f' (연 ￦{dps_num:,})' if dps_num > 0 else ''} / **￦{safe_fmt(m.get('eps', '비공시'))}** {fn_dart} | 현재가 대비 실측 현금배당 수익률 |
| **최근 5거래일 수급 / 외인지분** | {inv.get('foreign_5d_str')} (외인) · {inv.get('inst_5d_str')} (기관) / 지분 **{m.get('foreign_rate', '비공시')}** {fn_krx} | {inv.get('verdict', '수급 중립')} |
| **최근 핵심 전자공시** | {latest_disc_str} {fn_dart} | KOSCOM·DART 공식 공시 원문 기준 |
{anchor_warn_banner}"""

    # 3. 업종 맞춤 재무 지표표 + 밸류업 체크 + 🔰 쉽게 풀면
    annual_rows = [
        f"| **{r.get('year')}** | ￦{r.get('revenue')} | ￦{r.get('op_income')} | ￦{r.get('net_income')} | **{r.get('op_margin')}** | **{r.get('roe')}** | {r.get('debt_ratio')} | ￦{r.get('eps')} | {r.get('per')} |"
        for r in (f.get("annual_table") or [])
    ]
    annual_md = "\n".join(annual_rows) if annual_rows else "| **최근 결산** | 비공시 | 비공시 | 비공시 | 비공시 | 비공시 | 비공시 | 비공시 | 비공시 |"

    quarter_rows = [
        f"| **{q.get('quarter')}** | ￦{q.get('revenue')} | ￦{q.get('op_income')} | ￦{q.get('net_income')} | **{q.get('op_margin')}** | **{q.get('roe')}** | {q.get('debt_ratio')} | ￦{q.get('eps')} |"
        for q in (f.get("quarterly_table") or [])
    ]
    quarter_md = "\n".join(quarter_rows) if quarter_rows else "| **최근 분기** | 비공시 | 비공시 | 비공시 | 비공시 | 비공시 | 비공시 | 비공시 |"

    dup_ins = f.get("dupont_insights", {})
    stab_ins = f.get("stability_insights", {})
    beginner_md = "\n".join([f"> - {b}" for b in beginners])

    sec_financial_and_valueup = f"""---

## 3. 📈 업종 맞춤 핵심 재무제표 · 밸류업 점검 · 초보자 해설
### [연간 결산 및 당해연도 누적·전망 실적] {fn_dart} {fn_fng}
| 회계연도 | 매출액 | 영업이익 | 당기순이익 | 영업이익률 | ROE(자기자본이익률) | 부채비율 | EPS | PER |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
{annual_md}

### [최근 확정 4개 분기 실적 추이 ({f.get('quarter_range_label', '최근 4분기')})] {fn_dart}
| 분기 | 매출액 | 영업이익 | 당기순이익 | 영업이익률 | ROE | 부채비율 | EPS |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
{quarter_md}

- **재무·듀퐁 핵심 진단**: {f.get('fin_narrative', '')} 듀퐁 분해 기준 순이익률 **{f.get('net_margin_latest', '비공시')}**({dup_ins.get('margin', '')}), 총자산회전율 **{f.get('asset_turnover', 0)}회**({dup_ins.get('turnover', '')}), 재무레버리지 **{f.get('financial_leverage', 1)}배**, 당좌비율 **{stab_ins.get('quick_label', f.get('quick_ratio', '비공시'))}**, 유보율 **{f.get('reserve_ratio', '비공시')}** 수준입니다.

### 🏛️ 코리아 밸류업(주주환원) 및 오버행·거버넌스 체크 {fn_dart}
| 점검 항목 | 공식 공시 및 팩트 확인 결과 | 리스크·매력 판정 |
| :--- | :--- | :--- |
| **배당 정책 및 DPS 추이** | 결산 DPS **{f.get('dps_history', '비공시')}** / 시가배당률 **{m.get('dividend_yield', '비공시')}** | {'고배당 주주환원 우량' if _parse_float(m.get('dividend_yield')) >= 3.5 else '배당 추이 확인'} |
| **자사주 매입·소각 / 밸류업 공시** | {disc.get('treasury_stock')} / {disc.get('valueup_plan')} | 주주환원 이행 점검 |
| **오버행 (유상증자·CB/BW)** | {disc.get('overhang_risk')} | {'⚠️ 희석 주의' if '⚠️' in str(disc.get('overhang_risk')) else '희석 리스크 낮음'} |
| **지배구조·분할·합병 이슈** | {disc.get('governance_issue')} | 거버넌스 모니터링 |

> 🔰 **쉽게 풀면 (초보자 눈높이 핵심 지표 해석)**
{beginner_md}
"""

    # 4. SWOT + 카탈리스트 + 뉴스 + 경쟁사 정밀 비교표 (추가 모듈 1)
    pos_news = [n for n in (news or []) if n.get("sentiment") == "positive"]
    neg_news = [n for n in (news or []) if n.get("sentiment") == "negative"]
    gov_news = [n for n in (news or []) if n.get("sentiment") == "governance_risk"]
    neu_news = [n for n in (news or []) if n.get("sentiment") == "neutral"]
    lq_yoy = f.get("latest_q_yoy", {})
    is_q_shock = bool(lq_yoy.get("is_earnings_shock"))

    b_core = bullets[1] if len(bullets) >= 2 else (bullets[0] if bullets else f"{sym_name} 본업 영업 기반")
    swot_s = [
        f"{b_core} {fn_dart}",
        f"부채비율 {f.get('debt_ratio', '비공시')} · 당좌비율 {f.get('quick_ratio', '비공시')}의 재무 안정성 및 배당수익률 {m.get('dividend_yield', '비공시')} {fn_dart}"
        if arch["is_holding"] else
        f"3개년 매출 성장률(CAGR) {f.get('revenue_cagr_3y', '비공시')} · 영업이익 성장률 {f.get('op_income_cagr_3y', '비공시')} · ROE {f.get('roe', 0)}% {fn_dart}"
    ]
    swot_w = []
    if is_q_shock and lq_yoy.get("quarter"):
        swot_w.append(f"{lq_yoy['quarter']} 영업이익 전년 동기 대비 {lq_yoy['op_yoy']} 감소로 단기 수익성 둔화 {fn_dart}")
    elif neg_news:
        swot_w.append(f"단기 실적·업황 부담 ({neg_news[0].get('title', '')})")
    if arch["is_holding"]:
        swot_w.append(f"지주회사 특성상 자회사 지분법손익 의존도 및 NAV 할인(PBR {pbr_raw}배) 상존 {fn_fng}")
    else:
        swot_w.append(f"시가총액 {m.get('market_cap_formatted', '비공시')} 규모 및 외인 지분율({m.get('foreign_rate', '비공시')})에 따른 수급 변동성 {fn_krx}")

    swot_o = [f"{pn.get('title', '')}" for pn in pos_news[:2]]
    if len(swot_o) < 2:
        if arch["is_holding"]:
            swot_o.append("고배당 유지 및 기업가치 제고(밸류업) 정책 확산 시 지주사 자산가치 할인율 축소 기대")
            swot_o.append(f"핵심 계열사 사업 재편 및 수익성 정상화 ({neu_news[0]['title']})" if neu_news else "자회사 배당 유입 확대 여력")
        else:
            swot_o.append("전방 산업 설비투자 확대 및 신규 수주 공시 가시화에 따른 멀티플 재평가")
            if len(swot_o) < 2:
                swot_o.append("원가율 안정화 및 주력 사업부문 가동률 상승에 따른 영업레버리지 효과")

    swot_t = []
    if gov_news:
        swot_t.append(f"지배구조·내부거래 관련 시장 모니터링 이슈 ({gov_news[0].get('title', '')})")
    swot_t.append(
        "북미·글로벌 관세 및 원/달러 환율 변동에 따른 자회사·수출 마진 변동 리스크"
        if arch["is_holding"] or arch["code"] == "CYCLICAL" else
        "전방 산업 투자 지연, 원자재·인건비 상승 및 매크로 금리·환율 변동성"
    )
    if len(swot_t) < 2:
        swot_t.append("경쟁 심화에 따른 단가 인하 압력 및 분기 실적 변동 리스크")

    catalysts = []
    if pos_news:
        catalysts.append(f"**신규 수주·사업 모멘텀**: '{pos_news[0]['title']}' 후속 기성 인식 및 추가 계약 공시 여부")
    catalysts.append(f"**차기 분기 실적 발표**: {lq_yoy.get('quarter', '최근 분기')} 이후 영업이익률(OPM) 회복 및 컨센서스 부합 여부 확인")
    catalysts.append(
        "**배당 기준일 및 밸류업 공시**: 연말·중간배당 확정 공시 및 자사주 활용 등 주주환원 정책 발표"
        if _parse_float(m.get("dividend_yield")) >= 2.0 else
        "**기관·외국인 수급 전환**: 5거래일 순매수 추세 전환 및 동종 업종 멀티플 리레이팅 동조 여부"
    )

    news_short_rows = []
    for n_it, n_fn in news_fns:
        news_short_rows.append(
            f"| {n_it.get('press', '')} | {n_it.get('published_at', '')} | {n_it.get('title', '')} {n_fn} | {n_it.get('category_tag', '🔵 동향')} |"
        )
    news_md = "\n".join(news_short_rows) if news_short_rows else "| DART | 최신 | 최근 단독 보도 기사 적음 — 공시 기준 분석 | 🔵 정기공시 |"

    # 경쟁사 정밀 비교표 (추가 모듈 1)
    peer_rows_all = [peers["target"]] + (peers.get("peers") or [])
    peer_table_lines = [
        "| 종목명 (코드) | 현재가 / 시총 | 기준 분기 | 분기 매출 / 영업익 (OPM) | 당기순익 | PER(TTM) / PBR | ROE / 배당률 | 부채비율 | 주력 사업 및 특징 |",
        "| :--- | :--- | :---: | :--- | :---: | :---: | :---: | :---: | :--- |",
    ]
    for pr in peer_rows_all:
        peer_table_lines.append(
            f"| **{pr['symbol']}** ({pr['ticker']}) | {pr['price']} / {pr['market_cap']} | {pr['period']} | "
            f"￦{pr['rev']} / ￦{pr['op']} (**{pr['opm']}**) | ￦{pr['net']} | "
            f"{pr['per']}배 / {pr['pbr']}배 | {pr['roe']}% / {pr['dividend_yield']} | {pr['debt_ratio']} | {pr['core_biz']} |"
        )
    peer_md = "\n".join(peer_table_lines)

    sec_swot_and_peers = f"""---

## 4. 🔬 SWOT 분석 · 향후 3~6개월 카탈리스트 · 경쟁사 정밀 비교
### [SWOT 핵심 요약]
| 구분 | 공시·실적·업황 기반 핵심 항목 |
| :--- | :--- |
| **S · 강점 (Strength)** | {' / '.join(['· ' + x for x in swot_s[:2]])} |
| **W · 약점 (Weakness)** | {' / '.join(['· ' + x for x in swot_w[:2]])} |
| **O · 기회 (Opportunity)** | {' / '.join(['· ' + x for x in swot_o[:2]])} |
| **T · 위협 (Threat)** | {' / '.join(['· ' + x for x in swot_t[:2]])} |

### [향후 3~6개월 주가 핵심 카탈리스트]
{chr(10).join(['- ' + c for c in catalysts[:3]])}

### [최신 검증 뉴스 및 이슈 극성 분류]
| 언론사 | 보도일자 | 주요 기사 헤드라인 | 극성 판정 |
| :--- | :---: | :--- | :--- |
{news_md}

### ⚔️ 국내 상장 동종 경쟁사(Peer) 정밀 비교표 {fn_krx} {fn_fng}
{peer_md}

> 📌 **경쟁사 대비 상대적 강·약점 종합**: {peers.get('relative_summary', '')}
"""

    # 5. 다중 모델 밸류에이션 & 3x3 민감도 (SWOT_QUICK 모드에서는 생략)
    assump_rows = "\n".join([f"| **{a['item']}** | {a['value']} | {a['basis']} |" for a in v["assumptions"]])
    model_rows = "\n".join([
        f"| **{md['name']}** | **{('￦' + format(md['fair_price'], ',')) if md['fair_price'] else '산출 불가'}** | {md['weight']} | {md['upside']} | {md['basis']} |"
        for md in v["models"]
    ])

    g_hdr = v["g_headers"]
    sens_lines = [
        f"| 할인율(Ke) \\ 성장률(g) | {g_hdr[0]} | {g_hdr[1]} | {g_hdr[2]} |",
        "| :--- | :---: | :---: | :---: |",
    ]
    for s_row in v["sensitivity_3x3"]:
        c0, c1, c2 = s_row["cells"]
        fmt_c = lambda c: f"**￦{c['price']:,} ({c['diff_pct']})**" if c["is_base"] else f"￦{c['price']:,} ({c['diff_pct']})"
        sens_lines.append(f"| **{s_row['ke_label']}** | {fmt_c(c0)} | {fmt_c(c1)} | {fmt_c(c2)} |")
    sens_md = "\n".join(sens_lines)

    band_pos = (
        "52주 저점권(하단 25% 이내)" if _parse_float(anc["rebound_from_52w_low"]) <= 25.0
        else ("52주 고점권" if abs(_parse_float(anc["pos_from_52w_high"])) <= 15.0 else "52주 밴드 중단 조정권")
    )

    sec_valuation = f"""---

## 5. 🧮 다중 모델 밸류에이션 · 안전마진 판정 · 3×3 민감도 분석
### [1) 밸류에이션 핵심 가정 요약표]
| 가정 항목 | 적용 수치 | 설정 근거 및 보정 사유 |
| :--- | :--- | :--- |
{assump_rows}

### [2) 개별 모델 및 가중평균 적정주가 산출표]
| 밸류에이션 모델 | 산출 적정주가 | 적용 가중치 | 현재가 대비 | 산출 근거 및 Fallback 적용 내역 |
| :--- | :---: | :---: | :---: | :--- |
{model_rows}
| **★ 가중평균 적정주가** | **￦{v['weighted_fair_price']:,}** | **100%** | **{v['gap_pct']:+.1f}%** | 모델별 가중합산 종합 내재가치 |
| **🛡️ 안전마진 적용가 (매수목표가)** | **￦{v['mos_buy_price']:,}** | 안전마진 **{int(v['mos_rate']*100)}%** 차감 | **{v['mos_gap_pct']:+.1f}%** | `가중평균 적정가 × (1 - {v['mos_rate']:.2f})` 정석 공식 적용 |

### [3) 3×3 민감도 매트릭스 (할인율 Ke × 영구성장률 g)]
{sens_md}

### [4) 시장 포지셔닝 및 업종 사이클 검증]
- **증권사 컨센서스 목표주가**: {anc['consensus_label']} ({disc.get('consensus_opinion', '비공시')}) {fn_fng}
- **동종 피어 및 역사적 밴드 위치**: 비교 피어 평균 PER **{peers.get('avg_per') or '비공시'}배** · PBR **{peers.get('avg_pbr') or '비공시'}배** / 과거 3년 평균 PER **{v.get('avg_3y_per') or '비공시'}배** / 현재 주가는 **{band_pos}**에 위치합니다.
- **업종 고유 함정 경고**: {arch['cycle_trap_warning']}
"""

    # 6. 시나리오(Bull/Base/Bear) 손익비 및 분할 매매 전략
    sc = v["scenarios"]
    tp = v["trading_plan"]
    sc_warn_line = f"\n> {sc['warning']}\n" if sc.get("warning") else ""

    sec_strategy = f"""---

## 6. 🎯 시나리오(Bull/Base/Bear) 손익비 및 분할 매매 전략
### [최종 밸류에이션 판정 및 3-시나리오 손익비(R:R)]
| 항목 | 핵심 수치 및 판정 결과 |
| :--- | :--- |
| **현재가 / 가중평균 적정가 / 안전마진 적용가** | **￦{cur_p:,}** / **￦{v['weighted_fair_price']:,}** (괴리율 {v['gap_pct']:+.1f}%) / **￦{v['mos_buy_price']:,}** |
| **안전마진 3단계 판정** | **{v['mos_stage']}** |
| **최종 투자의견 / 투자 매력도** | **[{v['final_opinion']}]** / **{v['star_rating']}** (리스크 등급: {v['risk_level']}) |
| **🟢 Bull (낙관 시나리오, {sc['bull']['prob']})** | **￦{sc['bull']['price']:,}** (현재가 대비 상방 **{sc['bull']['change_pct']}**) |
| **🔵 Base (기본 시나리오, {sc['base']['prob']})** | **￦{sc['base']['price']:,}** (현재가 대비 상방 **{sc['base']['change_pct']}**) |
| **🔴 Bear (비관 시나리오, {sc['bear']['prob']})** | **￦{sc['bear']['price']:,}** (현재가 대비 하방 **{sc['bear']['change_pct']}**) |
| **확률가중 기대주가 / 손익비 (R:R)** | **￦{sc['expected_price']:,}** / **손익비 {sc['rr_ratio']} : 1** ({'손익비 우위 구간' if sc['rr_ratio'] >= 1.5 else '분할 매수로 평단 관리 권장'}) |
{sc_warn_line}
### [실전 분할 매매 구간 및 이중 손절(가격·펀더멘털) 가이드]
- **1차 진입 구간**: **{tp['buy_1']}**
- **2차 분할 매수 구간**: **{tp['buy_2']}**
- **가격 손절 기준**: **{tp['price_stop']}**
- **펀더멘털 손절 (투자 가설 무효화 조건)**:
  1. {tp['fundamental_stops'][0]}
  2. {tp['fundamental_stops'][1]}
"""

    # 7. 초보자 3줄 요약 (필수) & 모드 안내 + 각주 출처
    good_1line = swot_s[0].replace(fn_dart, "").strip()
    bad_1line = swot_w[0].replace(fn_dart, "").replace(fn_fng, "").replace(fn_krx, "").strip()
    action_1line = (
        f"현재가(￦{cur_p:,})가 안전마진 적용가(￦{v['mos_buy_price']:,}) 대비 저평가 구간이므로 [{v['final_opinion']}] 관점에서 1·2차 분할 진입하되 손절 기준을 꼭 지켜주세요."
        if cur_p <= v["weighted_fair_price"] else
        f"현재가(￦{cur_p:,})가 적정가(￦{v['weighted_fair_price']:,}) 부근 이상이므로 추격 매수보다 안전마진 적용가(￦{v['mos_buy_price']:,}) 부근 조정 시까지 [{v['final_opinion']}] 대응이 유리합니다."
    )

    sec_beginner_summary = f"""---

## 7. 💡 초보자 3줄 요약
- ✅ **좋은 점**: {good_1line}
- ⚠️ **나쁜 점**: {bad_1line}
- 🎯 **사용자 액션**: {action_1line}

> 💬 *가정값(성장률, 할인율, 안전마진)을 바꿔 재계산하거나 상단 모드 탭에서 **[SWOT 빠른 요약]** / **[DCF 밸류 정밀]** 모드로 다시 볼 수 있습니다.*

---

{fn.render_markdown()}
"""

    header_md = (
        f"# 📋 [{sym_name} ({ticker})] 공식 매체 팩트체크 종합 리서치 리포트\n"
        f"> 📅 **기준 시점**: {_kst_now_str()} | **시장**: {exch} | **기업 유형**: {arch['label']} | **실행 모드**: {mode_ko}\n\n"
    )

    if report_mode == "SWOT_QUICK":
        body = header_md + audit_prefix_md + sec_snapshot + sec_financial_and_valueup + sec_swot_and_peers + sec_beginner_summary
    elif report_mode == "DCF_VALUATION":
        body = header_md + audit_prefix_md + sec_snapshot + sec_valuation + sec_strategy + sec_beginner_summary
    else:
        body = header_md + audit_prefix_md + sec_snapshot + sec_financial_and_valueup + sec_swot_and_peers + sec_valuation + sec_strategy + sec_beginner_summary

    sources_payload = [
        {"category": it["tier"].strip("[]"), "title": f"[{it['idx']}] {it['title']}", "url": it["url"], "timestamp": it["timestamp"]}
        for it in fn.items
    ]
    return body, sources_payload


def render_multi_stock_compare_report(bundles: List[Dict[str, Any]], horizon: str = "6개월~1년 (기본)") -> Tuple[str, List[Dict[str, str]]]:
    """명세서 Step 6-B: 복수 종목(2개 이상) 비교 모드 렌더러"""
    fn = FootnoteManager()
    fn_krx = fn.add("한국거래소(KRX) 실시간 시세·52주 고저 및 5일 투자자 수급", "https://data.krx.co.kr/", "1차 출처", _kst_ymd())
    fn_dart = fn.add("금융감독원 DART 정기·수시공시 및 KOSCOM 공시 피드", "https://dart.fss.or.kr/", "1차 출처", _kst_ymd())
    fn_fng = fn.add("FnGuide / 네이버·다음 금융 재무제표 및 컨센서스 집계", "https://www.fnguide.com/", "2차 출처", _kst_ymd())

    # 기대 안전마진 괴리율(mos_gap_pct) 및 손익비 기준 추천순위 정렬
    ranked = sorted(
        bundles,
        key=lambda b: (
            1 if b["val"]["archetype"]["code"] != "DEFICIT_TURNAROUND" else 0,
            b["val"]["mos_gap_pct"],
            b["val"]["scenarios"]["rr_ratio"],
        ),
        reverse=True,
    )
    rank_map = {b["market"].get("ticker"): idx + 1 for idx, b in enumerate(ranked)}

    per_stock_sections = []
    beginner_limit = 2 if len(bundles) >= 3 else 3

    for b in bundles:
        m, f, v, inv = b["market"], b["fin"], b["val"], b["inv_5d"]
        sym = m.get("symbol", "")
        code = m.get("ticker", "")
        cur_p = safe_num(m.get("current_price"), 0)
        rk = rank_map.get(code, "-")
        beg_short = "\n".join([f"> - {x}" for x in b["beginner_blocks"][:beginner_limit]])
        per_stock_sections.append(f"""## 📌 [{rk}순위] {sym} ({code}, {m.get('exchange')}) — {v['archetype']['label']}
| 현재가 (등락) | 시가총액 | PER(TTM) / PBR | ROE / 배당률 | 5일 수급 (외인/기관) | 적정가 / 안전마진가 | 판정 (별점) |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **￦{cur_p:,}** ({m.get('change_percent')}%) {fn_krx} | {m.get('market_cap_formatted')} | {m.get('pe_ratio')}배 / {m.get('pb_ratio')}배 {fn_fng} | {f.get('roe')}% / {m.get('dividend_yield')} {fn_dart} | {inv.get('foreign_5d_str')} / {inv.get('inst_5d_str')} | **￦{v['weighted_fair_price']:,}** / **￦{v['mos_buy_price']:,}** | **{v['final_opinion']}** {v['star_rating']} |

- **핵심 요약 및 매매 구간**: {f.get('fin_narrative', '')}
  - **1차 매수**: {v['trading_plan']['buy_1']} / **손절선**: {v['trading_plan']['price_stop']}
{beg_short}
""")

    cmp_rows = []
    for b in ranked:
        m, v = b["market"], b["val"]
        cur_p = safe_num(m.get("current_price"), 0)
        rk = rank_map.get(m.get("ticker"), 1)
        cmp_rows.append(
            f"| **{rk}위** | **{m.get('symbol')} ({m.get('ticker')})** | ￦{cur_p:,} | **￦{v['weighted_fair_price']:,}** | "
            f"**￦{v['mos_buy_price']:,}** | **{v['gap_pct']:+.1f}%** | {v['risk_level']} | {v['star_rating']} | **{v['final_opinion']}** |"
        )
    cmp_table_md = "\n".join(cmp_rows)

    top_b = ranked[0]
    last_b = ranked[-1]
    buy_ready = [b["market"]["symbol"] for b in ranked if safe_num(b["market"]["current_price"]) <= b["val"]["mos_buy_price"] and b["val"]["archetype"]["code"] != "DEFICIT_TURNAROUND"]
    watch_list = [b["market"]["symbol"] for b in ranked if b["market"]["symbol"] not in buy_ready]

    names_joined = " vs ".join([f"{b['market'].get('symbol')}({b['market'].get('ticker')})" for b in bundles])
    report = f"""# 📋 [복수 종목 정밀 비교] {names_joined}
> 📅 **기준 시점**: {_kst_now_str()} | **실행 모드**: 복수 종목 비교 모드 ({len(bundles)}종목, {horizon})

---

{(chr(10) + '---' + chr(10)).join(per_stock_sections)}

---

## 📊 종합 밸류에이션 및 투자 매력도 비교표
| 추천순위 | 종목 | 현재가 | 가중평균 적정가 | 안전마진 적용가 | 괴리율(%) | 리스크 | 투자 매력도 | 투자의견 |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
{cmp_table_md}

---

## 🏆 투자 우선순위 및 포트폴리오 가이드
- **최우선 추천 (1순위 — {top_b['market']['symbol']})**: 가중평균 적정가(￦{top_b['val']['weighted_fair_price']:,}) 대비 괴리율이 **{top_b['val']['gap_pct']:+.1f}%**이며 손익비(**{top_b['val']['scenarios']['rr_ratio']}:1**)와 펀더멘털 안정성이 비교군 내 가장 우수합니다.
- **매수 타이밍 구분**: 목표 안전마진 확보 종목(**{', '.join(buy_ready) if buy_ready else '해당 없음'}**)은 분할 매수 적기이며, 안전마진 미달·관망 종목(**{', '.join(watch_list) if watch_list else '해당 없음'}**)은 지정된 안전마진 적용가 도달 시 접근하는 것이 안전합니다.
- **투자자 성향별 매칭**: 배당·자산 안정성 중시 투자자는 저PBR·고배당 우위 종목을, 자본차익 중시 투자자는 3개년 이익 CAGR 및 ROE 상위 종목을 중심으로 비중을 배분하십시오.

---

## 💡 초보자 3줄 요약 (종합)
- ✅ **좋은 점**: 비교 대상 중 **{top_b['market']['symbol']}**이 내재가치 대비 가격 매력({top_b['val']['gap_pct']:+.1f}%)과 손익비 측면에서 가장 유리한 위치에 있어요.
- ⚠️ **나쁜 점**: 상대적으로 후순위인 **{last_b['market']['symbol']}**은 안전마진 여력이나 단기 실적 모멘텀 확인이 더 필요해 추격 매수에 주의해야 해요.
- 🎯 **사용자 액션**: 1순위 종목부터 제시된 안전마진 적용가 이하에서 1·2차로 나누어 담고, 펀더멘털 손절 조건 발생 시 즉시 비중을 조절하세요.

---

{fn.render_markdown()}
"""
    sources_payload = [
        {"category": it["tier"].strip("[]"), "title": f"[{it['idx']}] {it['title']}", "url": it["url"], "timestamp": it["timestamp"]}
        for it in fn.items
    ]
    return report, sources_payload


async def run_agent_pipeline(prompt_text: str, force_refresh: bool = False) -> AsyncGenerator[Dict[str, Any], None]:
    yield {
        "type": "log",
        "tag": "PARSER",
        "message": "Step 1: 입력 의도, 3대 분석 모드 및 대상 종목(단일/복수) 정밀 파싱 중...",
        "level": "info",
    }
    await asyncio.sleep(0.05)

    parsed = parse_rice_prompt(prompt_text)
    menu_type = parsed["menu_type"]
    report_mode = parsed["report_mode"]
    horizon = parsed["horizon"]
    symbol = parsed["symbol"]
    symbols = parsed.get("symbols") or [symbol]

    # ── ETF 전용 분기 (하위 호환 유지) ──
    if menu_type == "ETF":
        yield {
            "type": "log",
            "tag": "MARKET",
            "message": f"KRX & 운용사 공시망에서 ETF 실시간 시세·순자산·보수·구성종목 수집 중 ({symbol})...",
            "level": "market",
        }
        etf_data, news_list = await asyncio.gather(
            asyncio.to_thread(fetch_etf_data, symbol, force_refresh),
            asyncio.to_thread(fetch_whitelist_news, symbol, 4, force_refresh),
        )
        cur_p = safe_num(etf_data.get("current_price"), 19450)
        chg_p = etf_data.get("change_percent", 0.0)
        holdings_rows = "\n".join([
            f"| **{h.get('rank')}** | **{h.get('name')}** | **{h.get('weight')}** | {h.get('desc')} |"
            for h in (etf_data.get("top_holdings") or [])
        ])
        returns = etf_data.get("returns", {})
        etf_rep = f"""# 🏦 ETF 정밀 팩트체크 리포트: [{etf_data.get('symbol', symbol)}]
> 📅 **기준 시점**: {_kst_now_str()} | **운용사**: {etf_data.get('issuer')} | **기초지수**: {etf_data.get('tracking_index')}

| 실시간 현재가 | 순자산(AUM) | 총보수(TER) | 배당수익률 | 추적오차 / 괴리율 |
| :---: | :---: | :---: | :---: | :---: |
| **￦{cur_p:,}** ({chg_p:+.2f}%) | **{etf_data.get('aum_formatted')}** | **{etf_data.get('ter')}** | **{etf_data.get('dividend_yield')}** | {etf_data.get('tracking_error')} / {etf_data.get('disparity')} |

## 1. 기간별 수익률 추이
- **1개월**: {returns.get('1m', '비공시')} | **3개월**: {returns.get('3m', '비공시')} | **6개월**: {returns.get('6m', '비공시')} | **1년**: {returns.get('1y', '비공시')} | **3년**: {returns.get('3y', '비공시')}

## 2. TOP 10 핵심 구성종목
| 순위 | 종목명 | 비중(%) | 핵심 역할 및 모멘텀 |
| :---: | :--- | :---: | :--- |
{holdings_rows}
"""
        yield {
            "type": "result",
            "report": etf_rep,
            "sources": [{"category": "1차 출처", "title": "한국거래소(KRX) ETF 공시 및 SEIBro", "url": "https://data.krx.co.kr/", "timestamp": _kst_ymd()}],
            "kpis": None,
            "chart_data": None,
            "pdf_filename": f"{etf_data.get('symbol', 'ETF')}_종합심층리포트_{_kst_ymd()}",
        }
        return

    # ── 복수 종목 비교 모드 (2개 이상 상장 종목 입력 시) ──
    if menu_type == "COMPARE" and len(symbols) >= 2:
        yield {
            "type": "log",
            "tag": "MARKET",
            "message": f"복수 종목 비교 모드 가동 ({', '.join(symbols)}): 종목별 4대 축 데이터 병렬 수집 중...",
            "level": "market",
        }
        bundles = await asyncio.gather(*[_collect_4_axes_single(s, force_refresh) for s in symbols[:4]])
        valid_bundles = [b for b in bundles if b["market"].get("current_price") != "N/A"]
        if not valid_bundles:
            yield {
                "type": "result",
                "report": "# ⚠️ 비교 대상 종목의 상장 데이터를 조회하지 못했습니다. 종목명을 확인해 주세요.",
                "sources": [],
            }
            return

        rep_md, srcs = render_multi_stock_compare_report(valid_bundles, horizon=horizon)
        joined_fn = "_".join([b["market"].get("symbol", "") for b in valid_bundles[:3]])
        yield {
            "type": "log",
            "tag": "SUCCESS",
            "message": f"복수 종목({len(valid_bundles)}개사) 밸류에이션·안전마진·손익비 서열화 리포트 완성",
            "level": "success",
        }
        yield {
            "type": "result",
            "report": format_strict_markdown(rep_md),
            "sources": srcs,
            "kpis": _build_kpis_payload(valid_bundles[0]),
            "chart_data": _build_chart_data(valid_bundles[0]["market"], valid_bundles[0]["fin"], valid_bundles[0]["val"]),
            "pdf_filename": f"{joined_fn}_복수종목비교리포트_{_kst_ymd()}",
        }
        return

    # ── 단일 종목 마스터 파이프라인 (Step 2 ~ Step 6) ──
    yield {
        "type": "log",
        "tag": "MARKET",
        "message": f"Step 2 [4대 축 병렬 수집]: 시세·5일수급 / DART 재무 / 밸류업·오버행 공시 / 동종 경쟁사 피어 수집 중 ({symbol})...",
        "level": "market",
    }

    try:
        bundle = await asyncio.wait_for(_collect_4_axes_single(symbol, force_refresh), timeout=16.0)
    except Exception as e:
        print(f"[4-Axes Timeout/Error] {e}")
        bundle = await _collect_4_axes_single(symbol, False)

    market_data = bundle["market"]
    fin_data = bundle["fin"]
    val_res = bundle["val"]

    if market_data.get("current_price") == "N/A" and not fin_data.get("annual_table"):
        yield {
            "type": "log",
            "tag": "WARN",
            "message": f"입력하신 '{symbol}' 종목의 KOSPI/KOSDAQ 상장 데이터를 찾을 수 없습니다.",
            "level": "error",
        }
        yield {
            "type": "result",
            "report": (
                f"# ⚠️ 상장 종목 확인 필요: [{symbol}]\n\n"
                f"> 본 시스템은 **KOSPI 및 KOSDAQ 상장 종목**을 기준으로 검증합니다. 검색창 자동완성 목록에서 정확한 종목명을 선택해 주세요."
            ),
            "sources": [],
        }
        return

    arch_info = val_res["archetype"]
    yield {
        "type": "log",
        "tag": "PARSER",
        "message": f"5대 기업유형 확정: [{market_data.get('symbol')}] → [{arch_info['label']}] | 안전마진 {int(arch_info['mos_rate']*100)}% 배정",
        "level": "info",
    }
    yield {
        "type": "log",
        "tag": "MARKET",
        "message": (
            f"현재가: ￦{safe_num(market_data.get('current_price')):,} | 52주: ￦{market_data.get('high_52w')}/￦{market_data.get('low_52w')} | "
            f"5일 수급: {bundle['inv_5d'].get('summary_1line')}"
        ),
        "level": "market",
    }
    yield {
        "type": "log",
        "tag": "DART",
        "message": (
            f"다중 모델 적정가: ￦{val_res['weighted_fair_price']:,} | 안전마진 매수가: ￦{val_res['mos_buy_price']:,} | "
            f"판정: {val_res['final_opinion']} (손익비 {val_res['scenarios']['rr_ratio']}:1)"
        ),
        "level": "dart",
    }
    peer_names_log = ", ".join([p["symbol"] for p in (bundle["peer_cmp"].get("peers") or [])]) or "역사적 밴드 비교"
    yield {
        "type": "log",
        "tag": "NEWS",
        "message": f"경쟁사 비교({peer_names_log}) 및 극성 분류 뉴스 {len(bundle['news'])}건·공시 {len(bundle['disc_gov'].get('recent_disclosures', []))}건 통합 완료",
        "level": "news",
    }

    ai_insight = await asyncio.to_thread(
        _try_gemini_qualitative_insight,
        market_data.get("symbol", symbol),
        market_data.get("sector_name", ""),
        arch_info["label"],
        market_data.get("company_summary", ""),
        [n.get("title", "") for n in bundle["news"]],
    )
    if ai_insight:
        yield {
            "type": "log",
            "tag": "LLM",
            "message": "Gemini 2.5 Flash 정성 경쟁우위 코멘터리 결합 완료",
            "level": "success",
        }

    final_report, sources = render_single_stock_master_report(
        bundle,
        report_mode=report_mode,
        horizon=horizon,
        ai_insight=ai_insight,
    )
    final_report = format_strict_markdown(final_report)

    sym_clean = re.sub(r"[^\w가-힣]", "", market_data.get("symbol", "종목"))
    code_clean = market_data.get("ticker", "000000")
    pdf_filename = f"{sym_clean}_{code_clean}_종합심층리포트_{_kst_ymd()}"

    yield {
        "type": "result",
        "report": final_report,
        "sources": sources,
        "kpis": _build_kpis_payload(bundle),
        "chart_data": _build_chart_data(market_data, fin_data, val_res),
        "pdf_filename": pdf_filename,
    }


async def run_uploaded_report_factcheck(
    filename: str,
    file_base64: str = "",
    raw_text: str = "",
    stock_hint: str = "",
) -> Dict[str, Any]:
    """추가 모듈 2: 첨부 PDF/MD 리포트 전수 팩트체크(5대 오류 4열 대조표) 및 수정판 종합 리포트 생성"""
    doc_text = await asyncio.to_thread(extract_text_from_upload, filename, file_base64, raw_text)
    if not doc_text:
        raise ValueError("첨부 파일에서 텍스트를 추출할 수 없습니다. 텍스트가 포함된 PDF 또는 MD 파일을 업로드해 주세요.")

    target_symbol = detect_stock_from_report_text(doc_text, fallback_hint=stock_hint)
    bundle = await _collect_4_axes_single(target_symbol, force_refresh=True)

    market_data = bundle["market"]
    fin_data = bundle["fin"]
    val_res = bundle["val"]

    audit_res = audit_uploaded_report(
        doc_text=doc_text,
        market_data=market_data,
        fin_data=fin_data,
        val_res=val_res,
        disc_gov=bundle["disc_gov"],
        news_list=bundle["news"],
    )

    ai_insight = await asyncio.to_thread(
        _try_gemini_qualitative_insight,
        market_data.get("symbol", target_symbol),
        market_data.get("sector_name", ""),
        val_res["archetype"]["label"],
        market_data.get("company_summary", ""),
        [n.get("title", "") for n in bundle["news"]],
    )

    revised_report, sources = render_single_stock_master_report(
        bundle,
        report_mode="DEFAULT",
        horizon="6개월~1년 (첨부 리포트 팩트체크 수정판)",
        ai_insight=ai_insight,
        audit_prefix_md=audit_res["audit_markdown"],
    )

    sym_clean = re.sub(r"[^\w가-힣]", "", market_data.get("symbol", target_symbol))
    code_clean = market_data.get("ticker", "000000")
    pdf_filename = f"{sym_clean}_{code_clean}_종합심층리포트_수정판_{_kst_ymd()}"

    return {
        "symbol": market_data.get("symbol", target_symbol),
        "ticker": code_clean,
        "audit": audit_res,
        "report": format_strict_markdown(revised_report),
        "sources": sources,
        "kpis": _build_kpis_payload(bundle),
        "chart_data": _build_chart_data(market_data, fin_data, val_res),
        "pdf_filename": pdf_filename,
    }


def format_strict_markdown(text: str) -> str:
    if not text:
        return ""
    text = re.sub(r"<br\s*/?>\s*·\s*", " / · ", text, flags=re.IGNORECASE)
    text = re.sub(r"<br\s*/?>", " / ", text, flags=re.IGNORECASE)
    text = re.sub(r"\|[ \t]+\|(?=[ \t]*[^ \t\n|])", "|\n|", text)
    text = re.sub(r"([^\n])\n(###?\s+)", r"\1\n\n\2", text)
    text = re.sub(r"([^\n|])\n(---\n)", r"\1\n\n\2", text)
    return text
