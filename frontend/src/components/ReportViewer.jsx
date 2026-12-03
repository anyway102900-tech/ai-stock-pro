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

export default function ReportViewer({ 
  report, 
  sources = [], 
  kpis = null,
  isAnalyzing, 
  onSaveReport, 
  isSaved = false 
}) {
  const [copied, setCopied] = useState(false);

  // 프론트엔드 마크다운 테이블 보정 (빈 유령 행 및 <br> 태그 노출 방지)
  const formatReportMarkdown = (text) => {
    if (!text) return '';
    let formatted = text;
    // HTML <br> 태그가 그대로 글자로 노출되지 않도록 구분자로 치환
    formatted = formatted.replace(/<br\s*\/?>\s*·\s*/gi, ' / · ');
    formatted = formatted.replace(/<br\s*\/?>/gi, ' / ');
    // 같은 줄에 두 테이블 행이 붙은 경우만 분리 (\n 제외, 수평 공백만 매칭)
    formatted = formatted.replace(/\|[ \t]+\|(?=[ \t]*[^ \t\n|])/g, '|\n|');
    formatted = formatted.replace(/([^\n])\n(###?\s+)/g, '$1\n\n$2');
    return formatted;
  };

  const processedReport = report ? formatReportMarkdown(report) : null;

  // 본문 복사
  const handleCopy = () => {
    if (!report) return;
    navigator.clipboard.writeText(report);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  // .md 다운로드
  const handleDownload = () => {
    if (!report) return;
    const blob = new Blob([report], { type: 'text/markdown;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `AI_주식분석_리포트_${new Date().toISOString().slice(0,10)}.md`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  };

  // PDF 인쇄
  const handlePrintPdf = () => {
    window.print();
  };

  return (
    <section className="glass-card report-section-card print-area">
      <div className="card-header-bar no-print">
        <div className="card-title">
          <FileCheck size={18} />
          <span>팩트체크 최종 분석 리포트 (Verified Investment Report)</span>
        </div>
        
        {report && (
          <div className="report-header-actions">
            <span className="badge-verified">
              ✓ 1차 출처 팩트 검증 완료
            </span>

            {/* 저장 및 내보내기 툴바 */}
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

              <button className="action-btn action-btn-pdf" onClick={handlePrintPdf} title="PDF로 인쇄/저장">
                <Printer size={15} />
                <span>PDF 내보내기</span>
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

      {/* 인쇄 전용 증권사 리서치 헤더 */}
      {report && (
        <div className="print-only-header">
          <div style={{ fontSize: '0.78rem', fontWeight: 700, color: '#1e3a8a', letterSpacing: '0.04em', marginBottom: '4px' }}>
            EQUITY RESEARCH · 기업 종합 심층 분석 리포트
          </div>
          {kpis ? (
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', borderBottom: '2px solid #0f172a', paddingBottom: '8px' }}>
              <span style={{ fontSize: '1.45rem', fontWeight: 800, color: '#0f172a' }}>
                {kpis.symbol} ({kpis.ticker})
              </span>
              <span style={{ fontSize: '0.82rem', color: '#475569' }}>
                기준일: {kpis.price_date} | 업종: {kpis.sector}
              </span>
            </div>
          ) : (
            <hr />
          )}
        </div>
      )}

      <div className="report-content">
        {kpis && report && (
          <div className="kpi-summary-strip">
            <div className="kpi-cell">
              <span className="kpi-label">현재가 ({kpis.change})</span>
              <strong className="kpi-value">{kpis.price}</strong>
            </div>
            <div className="kpi-cell">
              <span className="kpi-label">시가총액</span>
              <strong className="kpi-value">{kpis.market_cap}</strong>
            </div>
            <div className="kpi-cell">
              <span className="kpi-label">52주 최고 / 최저</span>
              <strong className="kpi-value">{kpis.range_52w}</strong>
            </div>
            <div className="kpi-cell">
              <span className="kpi-label">PER / PBR</span>
              <strong className="kpi-value">{kpis.per_pbr}</strong>
            </div>
            <div className="kpi-cell">
              <span className="kpi-label">ROE</span>
              <strong className="kpi-value">{kpis.roe}</strong>
            </div>
            <div className="kpi-cell">
              <span className="kpi-label">배당수익률 (DPS)</span>
              <strong className="kpi-value">{kpis.dividend}</strong>
            </div>
          </div>
        )}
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
            상단에 RICE 프롬프트를 입력하고 분석을 실행하면 공신력 있는 팩트 데이터 기반 최종 리포트가 렌더링됩니다.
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

            {/* 1차 출처 증빙 섹션 */}
            {sources && sources.length > 0 && (
              <div className="source-box no-print">
                <div className="source-title">
                  <ShieldCheck size={16} />
                  <span>조회된 1차 공식 데이터 출처 (Ground Truth Sources)</span>
                </div>
                {sources.map((src, i) => (
                  <div key={i} className="source-item">
                    <span style={{ color: 'var(--accent-cyan)' }}>• [{src.category}]</span>
                    <span>{src.title}</span>
                    {src.url && (
                      <a href={src.url} target="_blank" rel="noopener noreferrer" style={{ marginLeft: '6px' }}>
                        [원문보기]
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
