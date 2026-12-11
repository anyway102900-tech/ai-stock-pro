import React, { useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import {
  FileCheck,
  ExternalLink,
  ShieldCheck,
  BookmarkPlus,
  BookmarkCheck,
  Printer,
  Download,
  Copy,
  Check
} from 'lucide-react';

function FinancialTrendSvgChart({ data = [] }) {
  if (!data || data.length < 2) return null;
  const maxPos = Math.max(...data.map((d) => Math.max(d.revenue || 0, d.op_income || 0)), 10);
  const minNeg = Math.min(...data.map((d) => Math.min(d.op_income || 0, 0)), 0);
  const hasNeg = minNeg < 0;

  const opmVals = data.map((d) => d.op_margin || 0);
  const maxOpm = Math.max(...opmVals, 10);
  const minOpm = Math.min(...opmVals, 0);
  const opmSpan = Math.max(maxOpm - minOpm, 12) * 1.25;

  const w = 640;
  const h = hasNeg ? 232 : 210;
  const padL = 52;
  const padR = 46;
  const padT = 28;
  const padB = 38;
  const plotW = w - padL - padR;
  const plotH = h - padT - padB;
  const stepX = plotW / data.length;

  const totalRange = (maxPos * 1.15) + (hasNeg ? Math.abs(minNeg) * 1.35 : 0);
  const zeroY = hasNeg
    ? padT + ((maxPos * 1.15) / totalRange) * plotH
    : padT + plotH;

  const mapOpmY = (opm) => {
    const ratio = Math.max(0, Math.min(((opm || 0) - minOpm) / opmSpan, 1));
    return padT + plotH - ratio * plotH;
  };

  const opmPoints = data.map((d, idx) => {
    const cx = padL + stepX * idx + stepX / 2;
    return `${cx},${mapOpmY(d.op_margin)}`;
  }).join(' ');

  return (
    <div className="report-svg-card">
      <div className="report-svg-title">그림 1. 연결 매출액·영업손익(억 원) 및 영업이익률(%) 추이</div>
      <svg viewBox={`0 0 ${w} ${h}`} className="report-svg-canvas">
        <line x1={padL} y1={zeroY} x2={w - padR} y2={zeroY} stroke="#64748b" strokeWidth="1" strokeDasharray={hasNeg ? '3,2' : undefined} />
        {data.map((d, idx) => {
          const cx = padL + stepX * idx + stepX / 2;
          const barW = Math.min(28, stepX * 0.28);
          const revH = Math.max(2, ((d.revenue || 0) / totalRange) * plotH);
          const opVal = d.op_income || 0;
          const isLoss = opVal < 0;
          const opH = Math.max(2, (Math.abs(opVal) / totalRange) * plotH);
          const opY = isLoss ? zeroY : zeroY - opH;
          const opLabelY = isLoss ? Math.min(padT + plotH - 2, zeroY + opH + 11) : Math.max(12, opY - 5);
          const opmY = mapOpmY(d.op_margin);
          return (
            <g key={d.period + idx}>
              <rect x={cx - barW - 2} y={zeroY - revH} width={barW} height={revH} rx="3" fill="#1e3a8a" />
              <rect x={cx + 2} y={opY} width={barW} height={opH} rx="3" fill={isLoss ? '#ef4444' : '#3b82f6'} />
              <text x={cx - barW / 2 - 2} y={Math.max(11, zeroY - revH - 5)} textAnchor="middle" fontSize="9.2" fill="#94a3b8">
                {Math.round(d.revenue).toLocaleString()}
              </text>
              <text x={cx + barW / 2 + 2} y={opLabelY} textAnchor="middle" fontSize="9.2" fontWeight={isLoss ? '700' : '500'} fill={isLoss ? '#f87171' : '#60a5fa'}>
                {Math.round(opVal).toLocaleString()}
              </text>
              <circle cx={cx} cy={opmY} r="3.5" fill="#f97316" />
              <text x={cx} y={Math.max(12, opmY - 7)} textAnchor="middle" fontSize="9.2" fontWeight="700" fill="#fb923c">
                {d.op_margin}%
              </text>
              <text x={cx} y={padT + plotH + 16} textAnchor="middle" fontSize="10" fontWeight="600" fill="#cbd5e1" className="svg-axis-label">
                {d.period}
              </text>
            </g>
          );
        })}
        <polyline fill="none" stroke="#f97316" strokeWidth="2" points={opmPoints} />
      </svg>
      <div className="report-svg-legend">
        <span><i style={{ background: '#1e3a8a' }} /> 매출액(억원)</span>
        <span><i style={{ background: '#3b82f6' }} /> 영업흑자(억원)</span>
        {hasNeg && <span><i style={{ background: '#ef4444' }} /> 영업손실(억원)</span>}
        <span><i style={{ background: '#f97316' }} /> 영업이익률(%)</span>
      </div>
    </div>
  );
}

function ValuationComparisonSvgChart({ data = [] }) {
  if (!data || data.length < 2) return null;
  const maxP = Math.max(...data.map((d) => d.price || 0), 100) * 1.22;
  const rowH = 30;
  const padT = 14;
  const padB = 14;
  const padL = 175;
  const padR = 115;
  const w = 640;
  const h = padT + padB + data.length * rowH;
  const barMaxW = w - padL - padR;
  const curItem = data.find((d) => d.kind === 'current');
  const curX = curItem ? padL + (curItem.price / maxP) * barMaxW : null;

  const colorFor = (kind) => {
    if (kind === 'current') return '#475569';
    if (kind === 'mos') return '#10b981';
    if (kind === 'fair') return '#ea580c';
    return '#2563eb';
  };

  return (
    <div className="report-svg-card">
      <div className="report-svg-title">그림 2. 다중 모델별 적정주가 · 안전마진 적용가 및 현재가 비교</div>
      <svg viewBox={`0 0 ${w} ${h}`} className="report-svg-canvas">
        {data.map((d, idx) => {
          const y = padT + idx * rowH;
          const bw = Math.max(6, ((d.price || 0) / maxP) * barMaxW);
          return (
            <g key={d.label + idx}>
              <text x={padL - 10} y={y + 18} textAnchor="end" fontSize="10.5" fontWeight={d.kind === 'fair' ? '700' : '500'} fill="#cbd5e1" className="svg-axis-label">
                {d.label}
              </text>
              <rect x={padL} y={y + 5} width={bw} height={18} rx="3" fill={colorFor(d.kind)} />
              <text x={padL + bw + 7} y={y + 18} fontSize="10.5" fontWeight="700" fill={d.kind === 'fair' ? '#fb923c' : '#e2e8f0'} className="svg-val-label">
                ￦{(d.price || 0).toLocaleString()} ({d.diff})
              </text>
            </g>
          );
        })}
        {curX && (
          <line x1={curX} y1={padT} x2={curX} y2={h - padB} stroke="#94a3b8" strokeDasharray="3,3" strokeWidth="1.2" />
        )}
      </svg>
    </div>
  );
}

export default function ReportViewer({
  report,
  sources = [],
  kpis = null,
  chartData = null,
  pdfFilename = '',
  isAnalyzing,
  onSaveReport,
  isSaved = false
}) {
  const [copied, setCopied] = useState(false);

  const formatReportMarkdown = (text) => {
    if (!text) return '';
    let formatted = text;
    formatted = formatted.replace(/<br\s*\/?>\s*·\s*/gi, ' / · ');
    formatted = formatted.replace(/<br\s*\/?>/gi, ' / ');
    formatted = formatted.replace(/\|[ \t]+\|(?=[ \t]*[^ \t\n|])/g, '|\n|');
    formatted = formatted.replace(/([^\n])\n(###?\s+)/g, '$1\n\n$2');
    return formatted;
  };

  const processedReport = report ? formatReportMarkdown(report) : null;
  const effectiveFilename = pdfFilename || `AI_주식분석_종합심층리포트_${new Date().toISOString().slice(0, 10).replace(/-/g, '')}`;

  const handleCopy = () => {
    if (!report) return;
    navigator.clipboard.writeText(report);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const handleDownload = () => {
    if (!report) return;
    const blob = new Blob([report], { type: 'text/markdown;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `${effectiveFilename}.md`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  };

  // PDF 인쇄 시 브라우저 기본 저장 파일명을 '<종목명>_<코드>_종합심층리포트(_수정판)_<YYYYMMDD>.pdf'로 자동 지정
  const handlePrintPdf = () => {
    const prevTitle = document.title;
    document.title = effectiveFilename;
    window.print();
    setTimeout(() => {
      document.title = prevTitle;
    }, 800);
  };

  return (
    <section className="glass-card report-section-card print-area">
      <div className="card-header-bar no-print">
        <div className="card-title">
          <FileCheck size={18} />
          <span>팩트체크 최종 분석 리포트 {pdfFilename.includes('수정판') ? '(첨부 검증 수정판)' : '(Verified Investment Report)'}</span>
        </div>

        {report && (
          <div className="report-header-actions">
            <span className="badge-verified">
              ✓ 1차/2차 출처 등급 및 앵커 정합성 검증 완료
            </span>

            <div className="report-action-buttons">
              {onSaveReport && (
                <button
                  className={`action-btn action-btn-save ${isSaved ? 'saved' : ''}`}
                  onClick={() => onSaveReport(report)}
                  disabled={isSaved}
                >
                  {isSaved ? <BookmarkCheck size={15} color="#10b981" /> : <BookmarkPlus size={15} />}
                  <span>{isSaved ? '보관함 저장됨' : '보관함에 저장 (.md)'}</span>
                </button>
              )}

              <button className="action-btn action-btn-pdf" onClick={handlePrintPdf} title={`${effectiveFilename}.pdf 파일명으로 저장`}>
                <Printer size={15} />
                <span>PDF 저장 ({effectiveFilename.includes('수정판') ? '수정판 PDF' : 'PDF'})</span>
              </button>

              <button className="action-btn" onClick={handleDownload} title=".md 마크다운 파일 다운로드">
                <Download size={15} />
                <span>.md 다운로드</span>
              </button>

              <button className="action-btn" onClick={handleCopy} title="본문 복사">
                {copied ? <Check size={15} color="var(--accent-green)" /> : <Copy size={15} />}
                <span>{copied ? '복사됨' : '복사'}</span>
              </button>
            </div>
          </div>
        )}
      </div>

      {report && (
        <div className="print-only-header">
          <div style={{ fontSize: '0.78rem', fontWeight: 700, color: '#1e3a8a', letterSpacing: '0.04em', marginBottom: '4px' }}>
            EQUITY RESEARCH · {effectiveFilename.includes('수정판') ? '첨부 리포트 전수 팩트체크 및 수정판 종합 보고서' : '공식 매체 팩트체크 기업 종합 심층 리포트'}
          </div>
          {kpis ? (
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', borderBottom: '2px solid #0f172a', paddingBottom: '8px' }}>
              <span style={{ fontSize: '1.45rem', fontWeight: 800, color: '#0f172a' }}>
                {kpis.symbol} ({kpis.ticker})
              </span>
              <span style={{ fontSize: '0.8rem', color: '#475569' }}>
                {kpis.price_date} | {kpis.sector}
              </span>
            </div>
          ) : (
            <hr />
          )}
        </div>
      )}

      <div className="report-content">
        {isAnalyzing && !report && (
          <div style={{ padding: '20px 0' }}>
            <div className="skeleton-line" style={{ width: '45%' }}></div>
            <div className="skeleton-line" style={{ width: '80%' }}></div>
            <div className="skeleton-line" style={{ width: '70%' }}></div>
            <div className="skeleton-line" style={{ width: '90%' }}></div>
          </div>
        )}

        {!isAnalyzing && !report && (
          <div style={{ textAlign: 'center', padding: '40px 0', color: 'var(--text-muted)' }}>
            상단에서 종목명(단일/복수)을 입력하거나 기존 PDF 리포트를 업로드하면 5대 기업유형·경쟁사 비교·다중모델 밸류에이션·차트가 통합된 리포트가 생성됩니다.
          </div>
        )}

        {kpis && report && (
          <div className="kpi-summary-strip">
            <div className="kpi-cell">
              <span className="kpi-label">현재가 ({kpis.change})</span>
              <strong className="kpi-value">{kpis.price}</strong>
            </div>
            <div className="kpi-cell">
              <span className="kpi-label">가중평균 적정주가</span>
              <strong className="kpi-value" style={{ color: '#38bdf8' }}>{kpis.fair_price || kpis.market_cap}</strong>
            </div>
            <div className="kpi-cell">
              <span className="kpi-label">안전마진 매수목표가</span>
              <strong className="kpi-value" style={{ color: '#34d399' }}>{kpis.mos_price || kpis.range_52w}</strong>
            </div>
            <div className="kpi-cell">
              <span className="kpi-label">PER(TTM) / PBR</span>
              <strong className="kpi-value">{kpis.per_pbr}</strong>
            </div>
            <div className="kpi-cell">
              <span className="kpi-label">ROE / 시가총액</span>
              <strong className="kpi-value">{kpis.roe} · {kpis.market_cap}</strong>
            </div>
            <div className="kpi-cell">
              <span className="kpi-label">배당수익률 (DPS)</span>
              <strong className="kpi-value">{kpis.dividend}</strong>
            </div>
          </div>
        )}

        {chartData && report && (
          <div className="report-charts-grid">
            <FinancialTrendSvgChart data={chartData.financial_trend} />
            <ValuationComparisonSvgChart data={chartData.valuation_models} />
          </div>
        )}

        {processedReport && (
          <>
            <ReactMarkdown
              remarkPlugins={[remarkGfm]}
              components={{
                table: ({ node, ...props }) => (
                  <div className="table-responsive">
                    <table {...props} />
                  </div>
                ),
                a: ({ node, ...props }) => (
                  <a {...props} target="_blank" rel="noopener noreferrer">
                    {props.children} <ExternalLink size={12} style={{ display: 'inline', verticalAlign: 'middle' }} />
                  </a>
                )
              }}
            >
              {processedReport}
            </ReactMarkdown>

            {sources && sources.length > 0 && (
              <div className="source-box no-print">
                <div className="source-title">
                  <ShieldCheck size={16} />
                  <span>각주별 데이터 출처 및 등급 일람 (1차 공시 vs 2차 보도/집계)</span>
                </div>
                {sources.map((src, i) => (
                  <div key={i} className="source-item">
                    <span style={{ color: src.category?.includes('1차') ? '#34d399' : 'var(--accent-cyan)', fontWeight: 600 }}>
                      • [{src.category}]
                    </span>
                    <span>{src.title}</span>
                    {src.url && (
                      <a href={src.url} target="_blank" rel="noopener noreferrer" style={{ marginLeft: '6px' }}>
                        [원문링크]
                      </a>
                    )}
                    <span style={{ color: 'var(--text-muted)', fontSize: '0.76rem', marginLeft: 'auto' }}>
                      {src.timestamp}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </>
        )}
      </div>
    </section>
  );
}
