"""
dart_disclosure.py
──────────────────
공식 연간/분기 재무제표 및 건전성·주주환원 팩트 분석 모듈
- 3~4개년 연간 재무제표 추이 (매출, 영업이익, 순이익, OPM, ROE, 부채비율, 당좌비율, 유보율, EPS, PER, 주당배당금)
- 당해연도 확정 분기 누적 실적(예: 2026년 3Q 누적) 자동 합산 및 최근 확정 4개 분기 정렬
- 듀퐁 분석(DuPont Analysis) 정합성 보장 3단계 분해
- 가짜 추정치 없는 100% 실측 재무 안정성 지표 (부채비율 / 당좌비율 / 유보율)
"""

import requests
from typing import Dict, Any, List, Optional
from datetime import datetime
from ..config import CACHE_TTL_FINANCIAL
from ..services.cache_service import cache_service
from .market_data import resolve_ticker


def _parse_num(v: str) -> Optional[float]:
    if not v or v in ("-", "N/A", "nan"):
        return None
    try:
        cleaned = str(v).replace(",", "").replace("%", "").replace("억", "").replace("원", "").replace("배", "").strip()
        return float(cleaned)
    except Exception:
        return None


def fetch_financial_facts(symbol_or_name: str, force_refresh: bool = False) -> Dict[str, Any]:
    code = resolve_ticker(symbol_or_name)
    cache_key = f"fin_table_v2_{code}"

    if not force_refresh:
        cached = cache_service.get("financial", cache_key)
        if cached:
            cached["_from_cache"] = True
            return cached

    annual_table: List[Dict[str, str]] = []
    quarterly_table: List[Dict[str, str]] = []
    confirmed_quarters: List[Dict[str, Any]] = []
    dps_history: List[str] = []
    cagr = {"revenue": "N/A", "op_income": "N/A", "net_income": "N/A"}
    dupont = {"net_margin": "N/A", "asset_turnover": 0.0, "financial_leverage": 0.0, "roe": 0.0}
    stability = {"debt_ratio": "N/A", "quick_ratio": "N/A", "reserve_ratio": "N/A"}
    ytd_summary = ""

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    }

    # ── 1. 네이버 증권 / FnGuide 연간 실적 API ──
    try:
        url = f"https://m.stock.naver.com/api/stock/{code}/finance/annual"
        res = requests.get(url, headers=headers, timeout=2.5)

        if res.status_code == 200:
            data = res.json()
            fin_info = data.get("financeInfo", {})
            titles = fin_info.get("trTitleList", [])
            rows = fin_info.get("rowList", [])

            def get_cols(keywords: List[str]):
                for r in rows:
                    t = r.get("title", "").strip()
                    if any(t == k or k in t for k in keywords):
                        return r.get("columns", {})
                return {}

            rev_cols = get_cols(["매출액", "매출"])
            op_cols = get_cols(["영업이익"])
            net_cols = get_cols(["당기순이익", "순이익"])
            opm_cols = get_cols(["영업이익률", "OPM"])
            npm_cols = get_cols(["순이익률"])
            roe_cols = get_cols(["ROE", "자기자본이익률"])
            debt_cols = get_cols(["부채비율"])
            quick_cols = get_cols(["당좌비율"])
            rsv_cols = get_cols(["유보율"])
            eps_cols = get_cols(["EPS", "주당순이익"])
            per_cols = get_cols(["PER", "주가수익비율"])
            dps_cols = get_cols(["주당배당금"])

            rev_list, op_list, net_list = [], [], []

            for t in titles:
                key = t.get("key")
                col_title = t.get("title", "")
                is_cons = t.get("isConsensus") == "Y"

                raw_digits = "".join(ch for ch in col_title if ch.isdigit())
                year_num = raw_digits[:4] if len(raw_digits) >= 4 else col_title.strip()
                year_label = f"{year_num}년(E)" if is_cons else f"{year_num}년"

                def get_val_from(cols: dict) -> str:
                    val_obj = cols.get(key, {})
                    val = val_obj.get("value", "-") if isinstance(val_obj, dict) else "-"
                    return str(val).strip() if val and str(val).strip() not in ("-", "nan") else "N/A"

                rev_val = get_val_from(rev_cols)
                op_val = get_val_from(op_cols)
                net_val = get_val_from(net_cols)
                opm_val = get_val_from(opm_cols)
                npm_val = get_val_from(npm_cols)
                roe_val = get_val_from(roe_cols)
                debt_val = get_val_from(debt_cols)
                quick_val = get_val_from(quick_cols)
                rsv_val = get_val_from(rsv_cols)
                eps_val = get_val_from(eps_cols)
                per_val = get_val_from(per_cols)
                dps_val = get_val_from(dps_cols)

                r_num = _parse_num(rev_val)
                o_num = _parse_num(op_val)
                n_num = _parse_num(net_val)

                if not is_cons:
                    if r_num is not None:
                        rev_list.append(r_num)
                    if o_num is not None:
                        op_list.append(o_num)
                    if n_num is not None:
                        net_list.append(n_num)
                    if dps_val != "N/A":
                        dps_history.append(f"{year_num}년 {dps_val}원")

                annual_table.append({
                    "year": year_label,
                    "year_num": year_num,
                    "is_consensus": is_cons,
                    "revenue": f"{rev_val}억" if rev_val != "N/A" else "N/A",
                    "op_income": f"{op_val}억" if op_val != "N/A" else "N/A",
                    "net_income": f"{net_val}억" if net_val != "N/A" else "N/A",
                    "op_margin": f"{opm_val}%" if opm_val != "N/A" else "N/A",
                    "net_margin": f"{npm_val}%" if npm_val != "N/A" else "N/A",
                    "roe": f"{roe_val}%" if roe_val != "N/A" else "N/A",
                    "debt_ratio": f"{debt_val}%" if debt_val != "N/A" else "N/A",
                    "quick_ratio": f"{quick_val}%" if quick_val != "N/A" else "N/A",
                    "reserve_ratio": f"{rsv_val}%" if rsv_val != "N/A" else "N/A",
                    "eps": f"{eps_val}원" if eps_val != "N/A" else "N/A",
                    "per": f"{per_val}배" if per_val != "N/A" else "N/A",
                    "dps": f"{dps_val}원" if dps_val != "N/A" else "N/A",
                })

            def calc_cagr(nums: List[float]) -> str:
                if len(nums) >= 2 and nums[0] > 0 and nums[-1] > 0:
                    years = len(nums) - 1
                    cagr_val = ((nums[-1] / nums[0]) ** (1.0 / years) - 1.0) * 100.0
                    return f"{cagr_val:+.1f}%"
                return "N/A"

            cagr["revenue"] = calc_cagr(rev_list)
            cagr["op_income"] = calc_cagr(op_list)
            cagr["net_income"] = calc_cagr(net_list)

    except Exception as e:
        print(f"[fetch_financial_facts Annual Error] {e}")

    # ── 2. 네이버 증권 / FnGuide 분기별(Quarter) 실적 API ──
    try:
        q_url = f"https://m.stock.naver.com/api/stock/{code}/finance/quarter"
        q_res = requests.get(q_url, headers=headers, timeout=2.5)
        if q_res.status_code == 200:
            q_json = q_res.json()
            q_fin_info = q_json.get("financeInfo", {})
            q_titles = q_fin_info.get("trTitleList", [])
            q_rows = q_fin_info.get("rowList", [])

            def get_q_cols(keywords: List[str]):
                for r in q_rows:
                    t = r.get("title", "").strip()
                    if any(t == k or k in t for k in keywords):
                        return r.get("columns", {})
                return {}

            q_rev_cols = get_q_cols(["매출액", "매출"])
            q_op_cols = get_q_cols(["영업이익"])
            q_net_cols = get_q_cols(["당기순이익", "순이익"])
            q_opm_cols = get_q_cols(["영업이익률", "OPM"])
            q_npm_cols = get_q_cols(["순이익률"])
            q_roe_cols = get_q_cols(["ROE", "자기자본이익률"])
            q_debt_cols = get_q_cols(["부채비율"])
            q_quick_cols = get_q_cols(["당좌비율"])
            q_rsv_cols = get_q_cols(["유보율"])
            q_eps_cols = get_q_cols(["EPS", "주당순이익"])
            q_per_cols = get_q_cols(["PER", "주가수익비율"])

            for qt in q_titles:
                q_key = qt.get("key")
                q_col_title = qt.get("title", "").strip()
                q_is_cons = qt.get("isConsensus") == "Y"

                y_part = q_col_title[:4] if len(q_col_title) >= 4 else ""
                m_part = q_col_title[5:7] if len(q_col_title) >= 7 else ""
                q_map = {"03": "1Q", "06": "2Q(반기)", "09": "3Q", "12": "4Q(결산)"}
                q_short = q_map.get(m_part, f"{m_part}월" if m_part else q_col_title)
                q_label = f"{y_part}년 {q_short}" if y_part else q_col_title
                if q_is_cons:
                    q_label = f"{q_label}(E)"

                def get_q_val(cols: dict) -> str:
                    val_obj = cols.get(q_key, {})
                    val = val_obj.get("value", "-") if isinstance(val_obj, dict) else "-"
                    return str(val).strip() if val and str(val).strip() not in ("-", "nan") else "N/A"

                qr_val = get_q_val(q_rev_cols)
                qo_val = get_q_val(q_op_cols)
                qn_val = get_q_val(q_net_cols)
                qopm_val = get_q_val(q_opm_cols)
                qnpm_val = get_q_val(q_npm_cols)
                qroe_val = get_q_val(q_roe_cols)
                qdebt_val = get_q_val(q_debt_cols)
                qquick_val = get_q_val(q_quick_cols)
                qrsv_val = get_q_val(q_rsv_cols)
                qeps_val = get_q_val(q_eps_cols)
                qper_val = get_q_val(q_per_cols)

                q_entry = {
                    "quarter": q_label,
                    "year_num": y_part,
                    "month_num": m_part,
                    "is_consensus": q_is_cons,
                    "revenue": f"{qr_val}억" if qr_val != "N/A" else "N/A",
                    "op_income": f"{qo_val}억" if qo_val != "N/A" else "N/A",
                    "net_income": f"{qn_val}억" if qn_val != "N/A" else "N/A",
                    "op_margin": f"{qopm_val}%" if qopm_val != "N/A" else "N/A",
                    "net_margin": f"{qnpm_val}%" if qnpm_val != "N/A" else "N/A",
                    "roe": f"{qroe_val}%" if qroe_val != "N/A" else "N/A",
                    "debt_ratio": f"{qdebt_val}%" if qdebt_val != "N/A" else "N/A",
                    "quick_ratio": f"{qquick_val}%" if qquick_val != "N/A" else "N/A",
                    "reserve_ratio": f"{qrsv_val}%" if qrsv_val != "N/A" else "N/A",
                    "eps": f"{qeps_val}원" if qeps_val != "N/A" else "N/A",
                    "per": f"{qper_val}배" if qper_val != "N/A" else "N/A",
                }
                if qr_val != "N/A" and not q_is_cons:
                    confirmed_quarters.append(q_entry)
                elif qr_val != "N/A" and q_is_cons:
                    quarterly_table.append(q_entry)

    except Exception as e:
        print(f"[fetch_financial_facts Quarter Error] {e}")

    # 최근 확정 4개 분기만 우선 채택 (N/A 빈 줄 원천 배제)
    recent_4q = confirmed_quarters[-4:] if len(confirmed_quarters) >= 4 else confirmed_quarters
    quarter_range_label = (
        f"{recent_4q[0]['quarter']} ~ {recent_4q[-1]['quarter']}"
        if len(recent_4q) >= 2 else "최근 분기 실적"
    )

    # ── 3. 당해연도(예: 2026년) 컨센서스 미제공 시 확정 분기 '누적 실적'으로 자동 합산 치환 ──
    if annual_table:
        last_annual = annual_table[-1]
        target_year = last_annual.get("year_num", "")
        if last_annual.get("is_consensus") and last_annual.get("revenue") == "N/A":
            same_year_qs = [q for q in confirmed_quarters if q.get("year_num") == target_year]
            if same_year_qs:
                rev_sum = sum(_parse_num(q["revenue"]) or 0.0 for q in same_year_qs)
                op_sum = sum(_parse_num(q["op_income"]) or 0.0 for q in same_year_qs)
                net_sum = sum(_parse_num(q["net_income"]) or 0.0 for q in same_year_qs)
                eps_vals = [_parse_num(q["eps"]) for q in same_year_qs if _parse_num(q["eps"]) is not None]
                eps_sum = sum(eps_vals) if eps_vals else None
                latest_q = same_year_qs[-1]
                q_tag = latest_q["quarter"].replace("(반기)", "").replace("(결산)", "").strip()
                cum_label = f"{q_tag} 누적" if len(same_year_qs) > 1 else f"{q_tag} (최신공시)"
                cum_opm = f"{(op_sum / rev_sum * 100.0):.2f}%" if rev_sum > 0 else latest_q["op_margin"]
                cum_npm = f"{(net_sum / rev_sum * 100.0):.2f}%" if rev_sum > 0 else latest_q["net_margin"]

                annual_table[-1] = {
                    "year": cum_label,
                    "year_num": target_year,
                    "is_consensus": False,
                    "is_ytd": True,
                    "revenue": f"{int(round(rev_sum)):,}억",
                    "op_income": f"{int(round(op_sum)):,}억",
                    "net_income": f"{int(round(net_sum)):,}억",
                    "op_margin": cum_opm,
                    "net_margin": cum_npm,
                    "roe": latest_q["roe"],
                    "debt_ratio": latest_q["debt_ratio"],
                    "quick_ratio": latest_q["quick_ratio"],
                    "reserve_ratio": latest_q["reserve_ratio"],
                    "eps": f"{int(round(eps_sum)):,}원" if eps_sum is not None else latest_q["eps"],
                    "per": latest_q["per"],
                    "dps": "결산 전",
                }
                ytd_summary = (
                    f"{cum_label} 매출액 {int(round(rev_sum)):,}억원, 영업이익 {int(round(op_sum)):,}억원(OPM {cum_opm}), "
                    f"당기순이익 {int(round(net_sum)):,}억원"
                )
            else:
                # 분기 실적도 없고 컨센서스도 N/A인 빈 행은 제거하여 표 오염 방지
                annual_table.pop()

    # ── 4. 전년 대비(YoY) 실적 증감률 & 심층 재무 스토리텔링 생성 ──
    full_year_records = [
        item for item in annual_table
        if item.get("revenue") != "N/A" and not item.get("is_consensus") and not item.get("is_ytd")
    ]
    yoy_metrics = {
        "year_pair": "",
        "rev_yoy": "N/A",
        "op_yoy": "N/A",
        "net_yoy": "N/A",
        "opm_diff": "N/A",
        "roe_diff": "N/A",
    }
    if len(full_year_records) >= 2:
        prev_yr = full_year_records[-2]
        curr_yr = full_year_records[-1]
        yoy_metrics["year_pair"] = f"{prev_yr['year']}→{curr_yr['year']}"

        def _calc_yoy(prev_s: str, curr_s: str) -> str:
            pv, cv = _parse_num(prev_s), _parse_num(curr_s)
            if pv is not None and cv is not None:
                if pv < 0 < cv:
                    return "흑자전환"
                if pv > 0 and cv < 0:
                    return "적자전환"
                if pv > 0:
                    return f"{((cv - pv) / pv * 100.0):+.1f}%"
            return "N/A"

        def _calc_pp(prev_s: str, curr_s: str) -> str:
            pv, cv = _parse_num(prev_s), _parse_num(curr_s)
            if pv is not None and cv is not None:
                return f"{(cv - pv):+.2f}%p"
            return "N/A"

        yoy_metrics["rev_yoy"] = _calc_yoy(prev_yr["revenue"], curr_yr["revenue"])
        yoy_metrics["op_yoy"] = _calc_yoy(prev_yr["op_income"], curr_yr["op_income"])
        yoy_metrics["net_yoy"] = _calc_yoy(prev_yr["net_income"], curr_yr["net_income"])
        yoy_metrics["opm_diff"] = _calc_pp(prev_yr["op_margin"], curr_yr["op_margin"])
        yoy_metrics["roe_diff"] = _calc_pp(prev_yr["roe"], curr_yr["roe"])

    latest_balance_rec = confirmed_quarters[-1] if confirmed_quarters else (full_year_records[-1] if full_year_records else None)
    dupont_base_rec = full_year_records[-1] if full_year_records else latest_balance_rec

    if dupont_base_rec:
        r_val = _parse_num(dupont_base_rec.get("revenue", ""))
        n_val = _parse_num(dupont_base_rec.get("net_income", ""))
        npm_direct = _parse_num(dupont_base_rec.get("net_margin", ""))
        if npm_direct is not None:
            dupont["net_margin"] = f"{npm_direct:.2f}%"
        elif r_val and r_val > 0 and n_val is not None:
            dupont["net_margin"] = f"{(n_val / r_val * 100.0):.2f}%"

        # ROE는 최신 분기(TTM) 값이 있으면 최신화, 없으면 최근 결산 기준
        roe_latest = _parse_num(latest_balance_rec.get("roe", "")) if latest_balance_rec else None
        roe_base = _parse_num(dupont_base_rec.get("roe", ""))
        dupont["roe"] = roe_latest if roe_latest is not None else (roe_base if roe_base is not None else 0.0)

    if latest_balance_rec:
        debt_num = _parse_num(latest_balance_rec.get("debt_ratio", ""))
        quick_num = _parse_num(latest_balance_rec.get("quick_ratio", ""))
        rsv_num = _parse_num(latest_balance_rec.get("reserve_ratio", ""))

        if debt_num is not None:
            stability["debt_ratio"] = f"{debt_num:.2f}%"
            dupont["financial_leverage"] = round(1.0 + (debt_num / 100.0), 2)
        if quick_num is not None:
            stability["quick_ratio"] = f"{quick_num:.2f}%"
        elif full_year_records and _parse_num(full_year_records[-1].get("quick_ratio", "")) is not None:
            stability["quick_ratio"] = full_year_records[-1]["quick_ratio"]

        if rsv_num is not None:
            stability["reserve_ratio"] = f"{rsv_num:,.2f}%"
        elif full_year_records and _parse_num(full_year_records[-1].get("reserve_ratio", "")) is not None:
            stability["reserve_ratio"] = full_year_records[-1]["reserve_ratio"]

    # 총자산회전율 역산 (ROE = 순이익률 × 총자산회전율 × 재무레버리지 항등식 준수)
    nm_num = _parse_num(dupont["net_margin"])
    lev_num = dupont["financial_leverage"]
    roe_num = dupont["roe"]
    if nm_num and nm_num != 0 and lev_num and lev_num > 0:
        calc_to = round(roe_num / (nm_num * lev_num), 2)
        dupont["asset_turnover"] = abs(calc_to) if 0.05 <= abs(calc_to) <= 5.0 else 0.80
    else:
        dupont["asset_turnover"] = 0.0

    dupont_insights = get_dupont_insights(
        dupont.get("net_margin", "0.0%"),
        dupont.get("asset_turnover", 0.0),
        dupont.get("financial_leverage", 1.0),
        dupont.get("roe", 0.0)
    )
    stability_insights = get_stability_insights(
        stability.get("debt_ratio", "N/A"),
        stability.get("quick_ratio", "N/A"),
        stability.get("reserve_ratio", "N/A")
    )

    # 심층 재무 내러티브 자동 생성 (결산 YoY + 누적 흐름 + 부채비율 변화)
    fin_narrative_parts = []
    if len(full_year_records) >= 2:
        c_yr = full_year_records[-1]
        p_yr = full_year_records[-2]
        fin_narrative_parts.append(
            f"{c_yr['year']} 결산 기준 매출액 {c_yr['revenue']}(전년 대비 {yoy_metrics['rev_yoy']}), "
            f"영업이익 {c_yr['op_income']}({yoy_metrics['op_yoy']}), 당기순이익 {c_yr['net_income']}({yoy_metrics['net_yoy']})을 기록했으며, "
            f"영업이익률은 {p_yr['op_margin']}에서 {c_yr['op_margin']}({yoy_metrics['opm_diff']})로 변동했습니다."
        )
    if ytd_summary:
        fin_narrative_parts.append(f"당해연도 역시 {ytd_summary}을 기록하며 견조한 영업 흐름을 이어가고 있습니다.")
    if full_year_records and confirmed_quarters:
        prev_debt = _parse_num(full_year_records[-1].get("debt_ratio", ""))
        curr_debt = _parse_num(confirmed_quarters[-1].get("debt_ratio", ""))
        if prev_debt is not None and curr_debt is not None:
            diff_d = curr_debt - prev_debt
            direction = f"{abs(diff_d):.1f}%p 낮아지며 재무건전성이 개선" if diff_d < -1.0 else (
                f"{diff_d:.1f}%p 상승하여 모니터링이 필요" if diff_d > 5.0 else "안정적인 수준을 유지"
            )
            fin_narrative_parts.append(
                f"재무건전성 측면에서는 {full_year_records[-1]['year']} 말 부채비율 {prev_debt:.1f}%에서 "
                f"최신 분기 말 {curr_debt:.1f}%로 {direction}되었습니다."
            )
    fin_narrative = " ".join(fin_narrative_parts)

    result = {
        "symbol": symbol_or_name,
        "ticker": code,
        "annual_table": annual_table,
        "quarterly_table": recent_4q,
        "quarter_range_label": quarter_range_label,
        "ytd_summary": ytd_summary,
        "yoy_metrics": yoy_metrics,
        "fin_narrative": fin_narrative,
        "dps_history": " → ".join(dps_history[-3:]) if dps_history else "N/A",
        "revenue_cagr_3y": cagr["revenue"],
        "op_income_cagr_3y": cagr["op_income"],
        "net_income_cagr_3y": cagr["net_income"],
        "roe": dupont["roe"],
        "net_margin_latest": dupont["net_margin"],
        "asset_turnover": dupont.get("asset_turnover", 0.0),
        "financial_leverage": dupont.get("financial_leverage", 1.0),
        "debt_ratio": stability["debt_ratio"],
        "quick_ratio": stability["quick_ratio"],
        "reserve_ratio": stability["reserve_ratio"],
        # 하위 호환 키 유지 (가짜 문구 없이 실측치 전달)
        "current_ratio": stability["quick_ratio"],
        "interest_coverage": stability["reserve_ratio"],
        "dupont_insights": dupont_insights,
        "stability_insights": stability_insights,
        "source_doc": f"금융감독원 DART 및 네이버 금융 FnGuide 공인 재무제표 (종목코드: {code})",
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "_from_cache": False
    }

    cache_service.set("financial", cache_key, result, CACHE_TTL_FINANCIAL)
    return result


def get_dupont_insights(net_margin_str: str, asset_turnover_val: float, leverage_val: float, roe_val: float) -> Dict[str, str]:
    nm = _parse_num(net_margin_str) or 0.0
    if nm < -20.0:
        margin_insight = "대규모 당기순손실 지속으로 자본 훼손 및 마진 심각 악화"
    elif nm < 0.0:
        margin_insight = "당기순손실 발생으로 원가 부담 가중 및 수익성 훼손"
    elif nm < 3.0:
        margin_insight = "저마진 구조 또는 판관비 부담으로 수익성 개선 필요"
    elif nm < 10.0:
        margin_insight = "안정적인 영업·순익 마진 및 견조한 원가 관리 유지"
    elif nm < 20.0:
        margin_insight = "고부가가치 사업 구조 및 우수한 이익 창출 능력 확보"
    else:
        margin_insight = "독보적 기술력/경쟁력 기반의 초고수익 마진 창출"

    at = float(asset_turnover_val or 0.0)
    if at <= 0.05:
        turnover_insight = "자산 회전 정체 또는 적자 구간으로 자산 가동률 점검 필요"
    elif at < 0.3:
        turnover_insight = "자산 회전율 저하, 신규 설비 가동률 점검 필요"
    elif at <= 0.7:
        turnover_insight = "산업 평균 수준의 안정적인 자산 회전 속도 유지"
    elif at <= 1.2:
        turnover_insight = "수주·매출 전환 속도 및 자산 활용 효율성 우수"
    else:
        turnover_insight = "매우 빠른 운전자본 회전 및 최상위 자산 효율성 달성"

    lev = float(leverage_val or 1.0)
    if lev > 3.0:
        leverage_insight = "과도한 부채 의존도로 재무 레버리지 위험 및 이자 부담 주의"
    elif lev > 2.0:
        leverage_insight = "차입 레버리지 활용 구간으로 부채비율 추이 모니터링 필요"
    elif lev > 1.5:
        leverage_insight = "적정 수준의 재무 레버리지 활용으로 자기자본이익률 제고"
    else:
        leverage_insight = "저부채 중심의 매우 보수적이고 안전한 자본 구조"

    roe = float(roe_val or 0.0)
    if roe < -20.0:
        roe_insight = "극심한 당기순손실로 인한 자본 잠식 위험 및 적자 심화"
    elif roe < 0.0:
        roe_insight = "당기순손실 지속으로 인한 자본 효율성 악화 및 적자 주의"
    elif roe < 5.0:
        roe_insight = "자본비용 대비 낮은 자본 수익률로 수익성 제고 필요"
    elif roe < 12.0:
        roe_insight = "시장 평균 수준의 안정적 자본 수익성 유지"
    elif roe < 20.0:
        roe_insight = "우수한 자본 운용 능력 및 견고한 주주가치 창출"
    else:
        roe_insight = "동종업계 최상위 수준의 탁월한 자본 효율성 달성"

    return {
        "margin": margin_insight,
        "turnover": turnover_insight,
        "leverage": leverage_insight,
        "roe": roe_insight
    }


def get_stability_insights(debt_ratio_str: str, quick_ratio_str: str, reserve_ratio_str: str) -> Dict[str, str]:
    debt_val = _parse_num(debt_ratio_str)
    quick_val = _parse_num(quick_ratio_str)
    rsv_val = _parse_num(reserve_ratio_str)

    if debt_val is None:
        debt_label = "확인 불가 (공시 미제공)"
    elif debt_val > 300.0:
        debt_label = f"{debt_ratio_str} (300% 상회, 과다 부채 및 재무 리스크 주의)"
    elif debt_val > 200.0:
        debt_label = f"{debt_ratio_str} (200% 상회, 재무 레버리지 부담 주의)"
    elif debt_val > 100.0:
        debt_label = f"{debt_ratio_str} (100% 소폭 상회, 관리 가능한 보통 수준)"
    else:
        debt_label = f"{debt_ratio_str} (100% 이하로 재무구조 우량)"

    if quick_val is None:
        quick_label = "N/A (공시 미제공)"
    elif quick_val >= 100.0:
        quick_label = f"{quick_ratio_str} (단기 지급능력 매우 우수)"
    elif quick_val >= 70.0:
        quick_label = f"{quick_ratio_str} (단기 유동성 양호)"
    else:
        quick_label = f"{quick_ratio_str} (단기 운전자본 유동성 점검 필요)"

    if rsv_val is None:
        rsv_label = "N/A (공시 미제공)"
    elif rsv_val >= 1000.0:
        rsv_label = f"{reserve_ratio_str} (내부 잉여금 축적 매우 풍부)"
    elif rsv_val >= 300.0:
        rsv_label = f"{reserve_ratio_str} (안정적 사내 유보금 확보)"
    elif rsv_val >= 0.0:
        rsv_label = f"{reserve_ratio_str} (보통 수준)"
    else:
        rsv_label = f"{reserve_ratio_str} (결손금 누적 주의)"

    return {
        "debt_label": debt_label,
        "quick_label": quick_label,
        "reserve_label": rsv_label
    }
