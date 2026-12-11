"""
gdrive_monitor.py
─────────────────
Step 2 제5축 (필수): 구글 드라이브 '관심종목 공시·뉴스 모니터링 리포트' 폴더 사전 조회 및 교차 검증 모듈
  - 대상 폴더 ID: 1_ARsQKCVTUgjWo_kTnVUAJ0Tz0hvA2S5 ('관심종목 공시·뉴스 모니터링 리포트')
  - 로컬 환경에서는 gdrive CLI(readonly ls / export / download)로 실시간 증분 동기화 수행 (파일별 modifiedTime 디스크 캐시로 API 쿼터 초과 방지)
  - 클라우드(Render) 환경에서는 동기화된 스냅샷(gdrive_monitoring_cache.json)을 즉시 조회하여 로컬·클라우드 동일 결과 보장
  - 개별 종목 문서뿐만 아니라 '일일리포트' 및 '모음' 문서 내부의 종목별 섹션까지 정밀 추출
"""

import os
import re
import json
import time
import shutil
import tempfile
import subprocess
from pathlib import Path
from typing import Dict, Any, List, Optional

GDRIVE_MONITOR_FOLDER_ID = os.getenv("GDRIVE_MONITOR_FOLDER_ID", "1_ARsQKCVTUgjWo_kTnVUAJ0Tz0hvA2S5")
GDRIVE_MONITOR_FOLDER_NAME = "관심종목 공시·뉴스 모니터링 리포트"

_DATA_DIR = Path(__file__).resolve().parent.parent / "data"
_DATA_DIR.mkdir(parents=True, exist_ok=True)
_SNAPSHOT_PATH = _DATA_DIR / "gdrive_monitoring_cache.json"

_GDRIVE_CMD_CANDIDATES = [
    "gdrive",
    r"C:\Users\user\.gemini\config\plugins\gdrive\skills\gdrive\scripts\gdrive.cmd",
]

# 폴더 목록 메모리 캐시 (10분 TTL — 분당 쿼터 보호)
_FOLDER_LIST_CACHE: List[Dict[str, Any]] = []
_FOLDER_LIST_TS: float = 0.0
_FOLDER_LIST_TTL: float = 600.0


def _load_snapshot() -> Dict[str, Any]:
    if _SNAPSHOT_PATH.exists():
        try:
            return json.loads(_SNAPSHOT_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"folder_id": GDRIVE_MONITOR_FOLDER_ID, "folder_name": GDRIVE_MONITOR_FOLDER_NAME, "files": {}}


def _save_snapshot(data: Dict[str, Any]) -> None:
    try:
        _SNAPSHOT_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as e:
        print(f"[GDrive Snapshot Save Warning] {e}")


def _find_gdrive_bin() -> Optional[str]:
    # 1순위: 직접 실행 가능한 gdrive-*.exe 바이너리 탐색 (Windows CreateProcess 호환 & 고속 실행)
    appdata_bin = Path.home() / ".gemini" / "antigravity" / "plugin_data" / "gdrive" / "bin"
    if appdata_bin.exists():
        exes = sorted(appdata_bin.glob("gdrive-*.exe"), reverse=True)
        if exes:
            return str(exes[0])

    found = shutil.which("gdrive")
    if found:
        return found
    for cand in _GDRIVE_CMD_CANDIDATES:
        if os.path.exists(cand):
            return cand
    return None


def _build_gdrive_cmd(gbin: str, args: List[str]) -> List[str]:
    if gbin.lower().endswith((".cmd", ".bat")):
        return ["cmd.exe", "/c", gbin] + args
    return [gbin] + args


def _run_gdrive_json(args: List[str], timeout: int = 8) -> Optional[Any]:
    gbin = _find_gdrive_bin()
    if not gbin:
        return None
    try:
        proc = subprocess.run(
            _build_gdrive_cmd(gbin, args),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
            timeout=timeout,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return json.loads(proc.stdout)
    except Exception as e:
        print(f"[GDrive CLI List Warning] {e}")
    return None


def _export_gdrive_file_text(file_meta: Dict[str, Any]) -> str:
    """Google Docs는 md로 export, PDF/TXT는 download 후 텍스트 추출 (실패/쿼터 초과 시 빈 문자열 반환)"""
    gbin = _find_gdrive_bin()
    if not gbin:
        return ""
    fid = file_meta.get("id", "")
    mime = file_meta.get("mimeType", "")
    name = file_meta.get("name", "")
    if not fid:
        return ""

    with tempfile.TemporaryDirectory() as tmpdir:
        if "google-apps.document" in mime:
            out_path = os.path.join(tmpdir, "doc.md")
            cmd = _build_gdrive_cmd(gbin, ["readonly", "export", fid, out_path, "--format", "md"])
        elif "pdf" in mime or name.lower().endswith(".pdf"):
            out_path = os.path.join(tmpdir, "doc.pdf")
            cmd = _build_gdrive_cmd(gbin, ["readonly", "download", fid, "--out", out_path])
        else:
            out_path = os.path.join(tmpdir, "doc.txt")
            cmd = _build_gdrive_cmd(gbin, ["readonly", "download", fid, "--out", out_path])

        for attempt in range(2):
            try:
                proc = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="ignore",
                    timeout=10,
                )
                if proc.returncode == 0 and os.path.exists(out_path):
                    if out_path.endswith(".pdf"):
                        from pypdf import PdfReader
                        reader = PdfReader(out_path)
                        return "\n".join((p.extract_text() or "") for p in reader.pages).strip()
                    return Path(out_path).read_text(encoding="utf-8", errors="ignore").strip()
                if "rateLimitExceeded" in (proc.stderr or "") and attempt == 0:
                    time.sleep(2.5)
                    continue
                break
            except Exception:
                break
    return ""


def list_monitoring_folder_files(force_refresh: bool = False) -> List[Dict[str, Any]]:
    global _FOLDER_LIST_CACHE, _FOLDER_LIST_TS
    now = time.time()
    if not force_refresh and _FOLDER_LIST_CACHE and (now - _FOLDER_LIST_TS) < _FOLDER_LIST_TTL:
        return _FOLDER_LIST_CACHE

    live_items = _run_gdrive_json(["readonly", "ls", GDRIVE_MONITOR_FOLDER_ID, "--max", "50", "--json"])
    if isinstance(live_items, list) and live_items:
        _FOLDER_LIST_CACHE = live_items
        _FOLDER_LIST_TS = now
        return live_items

    # CLI 미설치 환경(Render 클라우드 등)에서는 동기화 스냅샷 메타데이터 활용
    snap = _load_snapshot()
    files_dict = snap.get("files", {})
    return list(files_dict.values())


def _mentions_stock(text: str, stock_name: str, code: str) -> bool:
    if not text:
        return False
    if code and len(code) == 6 and code in text:
        return True
    if not stock_name:
        return False
    if len(stock_name) <= 3 and stock_name.isascii():
        return bool(re.search(rf"(?<![A-Za-z]){re.escape(stock_name)}(?![A-Za-z])", text))
    return stock_name in text


def _extract_relevant_passages(content: str, stock_name: str, code: str) -> str:
    """단일 종목 문서면 핵심 본문 전체 요약, 다종목 일일리포트면 해당 종목 언급 단락만 정밀 추출"""
    if not _mentions_stock(content, stock_name, code):
        return ""

    # 문서 제목이나 상단 대상 종목이 해당 종목 전용인 경우
    head_300 = content[:350]
    if f"— {stock_name}" in head_300 or f"**{stock_name} ({code})**" in head_300 or f"{stock_name}({code})" in head_300:
        return content[:3500]

    # 일일리포트/다종목 모음 문서인 경우 섹션(# 또는 ## 또는 불릿) 단위 추출
    blocks = re.split(r"\n(?=#{1,3}\s|\*\s+\*\*|-\s+\*\*|\d+\.\s+\*\*)", content)
    matched_blocks = [b.strip() for b in blocks if _mentions_stock(b, stock_name, code)]
    if matched_blocks:
        return "\n\n".join(matched_blocks)[:2800]

    # 문단 단위 폴백
    paras = [p.strip() for p in content.split("\n\n") if _mentions_stock(p, stock_name, code)]
    return "\n\n".join(paras)[:2200]


def _summarize_drive_findings(raw_passage: str, stock_name: str) -> Dict[str, Any]:
    """추출된 모니터링 원문에서 영향 판단(호재/악재/중립), 핵심 이슈 요약, 리스크/체크포인트 구조화"""
    clean_txt = re.sub(r"\\([.~*\-\[\]()])", r"\1", raw_passage)
    clean_txt = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", clean_txt)

    # 영향 판단 추출
    impact = "중립·모니터링"
    m_imp = re.search(r"영향\s*판단\**\s*\|\s*\**([^\n|]+)", clean_txt)
    if m_imp:
        impact = m_imp.group(1).replace("*", "").strip()
    elif any(k in clean_txt for k in ["악재", "소송", "우발부채", "적자", "감소", "하락", "주의"]):
        impact = "단기·중기 리스크 요인 점검 (주의)"
    elif any(k in clean_txt for k in ["호재", "수주", "계약 체결", "흑자", "증가", "상향"]):
        impact = "긍정적 모멘텀 (호재)"

    polarity = "neutral"
    if any(k in impact for k in ["악재", "주의", "리스크", "부정"]):
        polarity = "negative"
    elif any(k in impact for k in ["호재", "긍정", "수주"]):
        polarity = "positive"

    # 핵심 문장 2~3개 추출
    lines = [
        re.sub(r"^[#>*\-\d.\\]+\s*", "", ln).strip()
        for ln in clean_txt.splitlines()
        if len(ln.strip()) >= 22 and not ln.strip().startswith("|") and "----" not in ln
    ]
    skip_prefixes = ("관심종목", "[관심종목", "모니터링 대상", "해당 종목:", "대상 종목:", "작성 시각:", "조회 구간:")
    key_points = []
    for ln in lines:
        clean_ln = ln.replace("**", "").strip()
        if any(clean_ln.startswith(sp) for sp in skip_prefixes):
            continue
        if _mentions_stock(clean_ln, stock_name, "") or any(k in clean_ln for k in ["공시", "계약", "수주", "소송", "실적", "매출", "영업이익", "배당", "자사주", "충당부채", "유동화", "목표가"]):
            if clean_ln not in key_points:
                key_points.append(clean_ln[:190])
        if len(key_points) >= 3:
            break

    if not key_points and lines:
        key_points = [ln.replace("**", "")[:180] for ln in lines[:2]]

    return {
        "impact_label": impact,
        "polarity": polarity,
        "key_points": key_points,
    }


def fetch_gdrive_monitoring_context(stock_name: str, code: str, force_refresh: bool = False) -> Dict[str, Any]:
    """
    대상 종목(stock_name, code)에 대해 구글 드라이브 '관심종목 공시·뉴스 모니터링 리포트' 폴더를 사전 조회:
      - 매칭 파일이 있으면 본문 로드 -> 핵심 이슈·리스크·체크포인트 추출
      - 매칭 파일이 없으면 명세서 표준 문구("구글 드라이브 '관심종목 공시·뉴스 모니터링 리포트' 폴더 내 해당 종목 자료 없음") 반환
    """
    snap = _load_snapshot()
    snap_files: Dict[str, Any] = snap.get("files", {})
    folder_items = list_monitoring_folder_files(force_refresh=force_refresh)

    # 1순위: 파일명에 종목명이 직접 포함된 문서 -> 2순위: 일일리포트/모음 문서(최신순 최대 3개)
    direct_matches = []
    aggregate_docs = []
    for it in folder_items:
        fname = str(it.get("name", ""))
        if _mentions_stock(fname, stock_name, code):
            direct_matches.append(it)
        elif any(k in fname for k in ["일일리포트", "모음"]):
            aggregate_docs.append(it)

    direct_matches.sort(key=lambda x: x.get("modifiedTime", ""), reverse=True)
    aggregate_docs.sort(key=lambda x: x.get("modifiedTime", ""), reverse=True)
    search_targets = direct_matches[:3] + (aggregate_docs[:2] if not direct_matches else aggregate_docs[:1])

    matched_files_info = []
    combined_points: List[str] = []
    overall_polarity = "neutral"
    overall_impact = ""
    snapshot_dirty = False

    for meta in search_targets:
        fid = meta.get("id", "")
        fname = meta.get("name", "")
        mod_time = meta.get("modifiedTime", "")
        cached_entry = snap_files.get(fid)

        content = ""
        if cached_entry and cached_entry.get("modifiedTime") == mod_time and cached_entry.get("content"):
            content = cached_entry["content"]
        else:
            # 로컬 gdrive CLI가 있을 때만 실시간 export 후 스냅샷 갱신
            exported = _export_gdrive_file_text(meta)
            if exported:
                content = exported
                snap_files[fid] = {
                    "id": fid,
                    "name": fname,
                    "mimeType": meta.get("mimeType", ""),
                    "modifiedTime": mod_time,
                    "webViewLink": meta.get("webViewLink", f"https://docs.google.com/document/d/{fid}/edit"),
                    "content": content,
                }
                snapshot_dirty = True
            elif cached_entry and cached_entry.get("content"):
                content = cached_entry["content"]

        if not content:
            continue

        passage = _extract_relevant_passages(content, stock_name, code)
        if not passage:
            continue

        parsed = _summarize_drive_findings(passage, stock_name)
        matched_files_info.append({
            "id": fid,
            "name": fname,
            "modified_date": mod_time[:16].replace("T", " ") if mod_time else "",
            "url": meta.get("webViewLink") or snap_files.get(fid, {}).get("webViewLink") or f"https://docs.google.com/document/d/{fid}/edit",
            "impact_label": parsed["impact_label"],
            "polarity": parsed["polarity"],
            "key_points": parsed["key_points"],
        })
        for pt in parsed["key_points"]:
            if pt not in combined_points:
                combined_points.append(pt)
        if not overall_impact:
            overall_impact = parsed["impact_label"]
            overall_polarity = parsed["polarity"]

    if snapshot_dirty:
        snap["files"] = snap_files
        _save_snapshot(snap)

    if not matched_files_info:
        return {
            "found": False,
            "folder_name": GDRIVE_MONITOR_FOLDER_NAME,
            "files": [],
            "polarity": "none",
            "impact_label": "",
            "key_points": [],
            "cross_check_note": "",
            "source_footer_line": f"구글 드라이브 '{GDRIVE_MONITOR_FOLDER_NAME}' 폴더 내 해당 종목 자료 없음",
        }

    file_names_str = ", ".join([f"`{f['name']}` ({f['modified_date']})" for f in matched_files_info])
    return {
        "found": True,
        "folder_name": GDRIVE_MONITOR_FOLDER_NAME,
        "files": matched_files_info,
        "polarity": overall_polarity,
        "impact_label": overall_impact,
        "key_points": combined_points[:4],
        "cross_check_note": (
            f"구글 드라이브 누적 모니터링 자료({len(matched_files_info)}건)와 현재 KRX·DART 실시간 데이터를 교차 검증하여 반영함 "
            f"(수치 상충 시 최신 1차 실시간 공시·시세 우선 적용)"
        ),
        "source_footer_line": f"구글 드라이브 '{GDRIVE_MONITOR_FOLDER_NAME}' 자료 반영 완료 — 참조 파일: {file_names_str}",
    }


def sync_all_monitoring_folder_to_snapshot() -> Dict[str, Any]:
    """폴더 내 모든 모니터링 문서를 스냅샷에 일괄 동기화 (쿼터 보호를 위해 미동기화/변경 파일만 증분 export)"""
    snap = _load_snapshot()
    snap_files = snap.get("files", {})
    items = list_monitoring_folder_files(force_refresh=True)
    synced_count = 0

    for meta in items:
        fid = meta.get("id", "")
        mod_time = meta.get("modifiedTime", "")
        if not fid:
            continue
        if fid in snap_files and snap_files[fid].get("modifiedTime") == mod_time and snap_files[fid].get("content"):
            continue
        txt = _export_gdrive_file_text(meta)
        if txt:
            snap_files[fid] = {
                "id": fid,
                "name": meta.get("name", ""),
                "mimeType": meta.get("mimeType", ""),
                "modifiedTime": mod_time,
                "webViewLink": meta.get("webViewLink", f"https://docs.google.com/document/d/{fid}/edit"),
                "content": txt,
            }
            synced_count += 1
            time.sleep(1.3)  # Google Drive export 분당 쿼터 안전 간격

    snap["files"] = snap_files
    _save_snapshot(snap)
    return {"total_files": len(snap_files), "newly_synced": synced_count, "files": [v["name"] for v in snap_files.values()]}
