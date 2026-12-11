import React, { useState, useEffect, useRef } from 'react';
import { Play, RefreshCw, Search, TrendingUp, UploadCloud, Layers, Zap, Calculator, Sliders } from 'lucide-react';
import krxStocks from '../krx_stocks.json';

const QUICK_STOCKS = [
  { name: '일진파워', code: '094820', desc: '발전정비/5년DCF' },
  { name: 'HJ중공업', code: '097230', desc: '드라이브모니터링' },
  { name: '이수페타시스', code: '007660', desc: '드라이브모니터링' },
  { name: '한국앤컴퍼니', code: '000240', desc: '사업형지주/배당' },
  { name: '한화에어로스페이스', code: '012450', desc: '방산/모니터링' },
  { name: '삼성전자', code: '005930', desc: '반도체/사이클' },
  { name: '한전KPS', code: '051600', desc: '발전정비/배당' },
];

const ANALYSIS_MODES = [
  { id: 'DEFAULT', label: '종합 심층 리포트 (기본)', tag: '', icon: Layers, desc: '5대축(구글드라이브 포함) + SWOT + 밸류업 + 경쟁사 + 다중모델(5년DCF) + 3×3민감도 전체' },
  { id: 'SWOT', label: 'SWOT 빠른 요약', tag: '[모드:SWOT] ', icon: Zap, desc: '시세·5일수급 + 드라이브 교차검증 + 맞춤지표 + 밸류업 + SWOT·경쟁사 + 3줄요약 압축' },
  { id: 'DCF', label: 'DCF·밸류에이션 정밀', tag: '[모드:DCF] ', icon: Calculator, desc: '5년 FCF DCF·다중모델 적정가 + 가정값 재계산 + 안전마진 3단계 + 3×3민감도 집중' },
];

export default function PromptInput({ onExecute, onUploadFactcheck, isAnalyzing }) {
  const [prompt, setPrompt] = useState('일진파워 (094820)');
  const [selectedMode, setSelectedMode] = useState('DEFAULT');
  const [forceRefresh, setForceRefresh] = useState(true);
  const [showAssumptions, setShowAssumptions] = useState(false);
  const [growthPct, setGrowthPct] = useState('');
  const [discountPct, setDiscountPct] = useState('');
  const [terminalGPct, setTerminalGPct] = useState('');
  const [mosPct, setMosPct] = useState('');
  const [suggestions, setSuggestions] = useState([]);
  const [showDropdown, setShowDropdown] = useState(false);
  const dropdownRef = useRef(null);
  const fileInputRef = useRef(null);

  useEffect(() => {
    const trimmed = prompt.trim();
    const lastSegment = trimmed.split(',').pop().trim();
    if (!lastSegment || lastSegment.includes('\n') || lastSegment.length > 30) {
      setSuggestions([]);
      return;
    }
    if (lastSegment.includes('(') && lastSegment.includes(')')) {
      setSuggestions([]);
      return;
    }

    const query = lastSegment.toLowerCase();
    const matches = [];
    const seen = new Set();

    for (const [name, code] of Object.entries(krxStocks)) {
      if (name.toLowerCase().includes(query) || code.includes(query)) {
        if (!seen.has(code)) {
          seen.add(code);
          matches.push({ name, code });
          if (matches.length >= 8) break;
        }
      }
    }
    setSuggestions(matches);
  }, [prompt]);

  useEffect(() => {
    const handleClickOutside = (e) => {
      if (dropdownRef.current && !dropdownRef.current.contains(e.target)) {
        setShowDropdown(false);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  const handleSubmit = (e) => {
    e.preventDefault();
    if (!prompt.trim() || isAnalyzing) return;
    setShowDropdown(false);
    const modeObj = ANALYSIS_MODES.find((m) => m.id === selectedMode) || ANALYSIS_MODES[0];
    const cleanText = prompt.replace(/\[(?:모드|성장률|할인율|영구성장률|안전마진):[^\]]+\]\s*/g, '').trim();

    let overrideTags = '';
    if (growthPct.trim()) overrideTags += `[성장률:${growthPct.trim()}] `;
    if (discountPct.trim()) overrideTags += `[할인율:${discountPct.trim()}] `;
    if (terminalGPct.trim()) overrideTags += `[영구성장률:${terminalGPct.trim()}] `;
    if (mosPct.trim()) overrideTags += `[안전마진:${mosPct.trim()}] `;

    onExecute(`${modeObj.tag}${overrideTags}${cleanText}`, forceRefresh);
  };

  const handleSelectStock = (stock) => {
    const parts = prompt.split(',');
    if (parts.length > 1) {
      parts[parts.length - 1] = ` ${stock.name} (${stock.code})`;
      setPrompt(parts.join(',').replace(/^\s+/, ''));
    } else {
      setPrompt(`${stock.name} (${stock.code})`);
    }
    setSuggestions([]);
    setShowDropdown(false);
  };

  const handleFileChange = (e) => {
    const file = e.target.files?.[0];
    if (!file || !onUploadFactcheck) return;
    const reader = new FileReader();
    reader.onload = () => {
      const base64Str = String(reader.result || '');
      const cleanHint = prompt.replace(/\[(?:모드|성장률|할인율|영구성장률|안전마진):[^\]]+\]\s*/g, '').trim();
      onUploadFactcheck(file.name, base64Str, cleanHint);
      e.target.value = '';
    };
    reader.readAsDataURL(file);
  };

  const resetAssumptions = () => {
    setGrowthPct('');
    setDiscountPct('');
    setTerminalGPct('');
    setMosPct('');
  };

  const assumptionOpen = showAssumptions || selectedMode === 'DCF';

  return (
    <section className="glass-card prompt-card no-print" style={{ position: 'relative' }}>
      <div className="card-header-bar">
        <div className="card-title">
          <Search size={18} />
          <span>종목 검색 · 복수 종목 비교 · 구글 드라이브 교차검증 · PDF 팩트체크</span>
        </div>
        <div style={{ display: 'flex', gap: '12px', alignItems: 'center', flexWrap: 'wrap' }}>
          <input
            ref={fileInputRef}
            type="file"
            accept=".pdf,.md,.txt"
            style={{ display: 'none' }}
            onChange={handleFileChange}
          />
          <button
            type="button"
            className="action-btn action-btn-pdf"
            onClick={() => fileInputRef.current?.click()}
            disabled={isAnalyzing}
            title="기존 PDF 또는 마크다운 리포트를 업로드하면 5대 오류를 전수 검증하고 수정판 리포트를 생성합니다."
          >
            <UploadCloud size={15} />
            <span>기존 리포트(PDF/MD) 업로드 팩트체크</span>
          </button>

          <label className="checkbox-label">
            <input
              type="checkbox"
              checked={forceRefresh}
              onChange={(e) => setForceRefresh(e.target.checked)}
              disabled={isAnalyzing}
            />
            <RefreshCw size={13} style={{ verticalAlign: 'middle' }} />
            <span>캐시 무시 (실시간 갱신)</span>
          </label>
        </div>
      </div>

      {/* 3대 분석 모드 선택 탭 + 가정값 조정 토글 */}
      <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap', marginBottom: '12px', alignItems: 'center' }}>
        {ANALYSIS_MODES.map((m) => {
          const IconComp = m.icon;
          const active = selectedMode === m.id;
          return (
            <button
              key={m.id}
              type="button"
              onClick={() => setSelectedMode(m.id)}
              disabled={isAnalyzing}
              title={m.desc}
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: '6px',
                padding: '6px 12px',
                borderRadius: '8px',
                fontSize: '0.8rem',
                fontWeight: active ? '700' : '500',
                cursor: 'pointer',
                background: active ? 'rgba(16, 185, 129, 0.2)' : 'rgba(255, 255, 255, 0.04)',
                border: active ? '1px solid #10b981' : '1px solid rgba(255, 255, 255, 0.1)',
                color: active ? '#34d399' : '#cbd5e1',
                transition: 'all 0.15s',
              }}
            >
              <IconComp size={14} />
              <span>{m.label}</span>
            </button>
          );
        })}

        <button
          type="button"
          onClick={() => setShowAssumptions((prev) => !prev)}
          disabled={isAnalyzing}
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            gap: '5px',
            padding: '6px 11px',
            borderRadius: '8px',
            fontSize: '0.78rem',
            cursor: 'pointer',
            marginLeft: 'auto',
            background: assumptionOpen ? 'rgba(59, 130, 246, 0.2)' : 'rgba(255, 255, 255, 0.04)',
            border: assumptionOpen ? '1px solid #3b82f6' : '1px solid rgba(255, 255, 255, 0.1)',
            color: assumptionOpen ? '#60a5fa' : '#94a3b8',
          }}
        >
          <Sliders size={13} />
          <span>가정값(성장률·할인율·안전마진) 조정</span>
        </button>
      </div>

      {/* DCF 및 안전마진 가정값 직접 조정 패널 */}
      {assumptionOpen && (
        <div
          style={{
            display: 'flex',
            gap: '10px',
            flexWrap: 'wrap',
            alignItems: 'center',
            padding: '10px 12px',
            marginBottom: '12px',
            borderRadius: '10px',
            background: 'rgba(15, 23, 42, 0.65)',
            border: '1px solid rgba(59, 130, 246, 0.28)',
            fontSize: '0.78rem',
          }}
        >
          <span style={{ color: '#93c5fd', fontWeight: 600 }}>🧮 사용자 가정 재계산 (비워두면 기업유형별 보수적 기본값 자동 적용):</span>
          <label style={{ display: 'inline-flex', alignItems: 'center', gap: '4px', color: '#cbd5e1' }}>
            5년 성장률(%)
            <input
              type="number"
              step="0.5"
              placeholder="기본"
              value={growthPct}
              onChange={(e) => setGrowthPct(e.target.value)}
              style={{ width: '62px', padding: '3px 6px', borderRadius: '6px', border: '1px solid rgba(255,255,255,0.18)', background: 'rgba(0,0,0,0.35)', color: '#f8fafc' }}
            />
          </label>
          <label style={{ display: 'inline-flex', alignItems: 'center', gap: '4px', color: '#cbd5e1' }}>
            할인율 WACC/Ke(%)
            <input
              type="number"
              step="0.5"
              placeholder="기본"
              value={discountPct}
              onChange={(e) => setDiscountPct(e.target.value)}
              style={{ width: '62px', padding: '3px 6px', borderRadius: '6px', border: '1px solid rgba(255,255,255,0.18)', background: 'rgba(0,0,0,0.35)', color: '#f8fafc' }}
            />
          </label>
          <label style={{ display: 'inline-flex', alignItems: 'center', gap: '4px', color: '#cbd5e1' }}>
            영구성장률(%)
            <input
              type="number"
              step="0.5"
              placeholder="2.0~2.5"
              value={terminalGPct}
              onChange={(e) => setTerminalGPct(e.target.value)}
              style={{ width: '66px', padding: '3px 6px', borderRadius: '6px', border: '1px solid rgba(255,255,255,0.18)', background: 'rgba(0,0,0,0.35)', color: '#f8fafc' }}
            />
          </label>
          <label style={{ display: 'inline-flex', alignItems: 'center', gap: '4px', color: '#cbd5e1' }}>
            안전마진(%)
            <input
              type="number"
              step="5"
              placeholder="20~45"
              value={mosPct}
              onChange={(e) => setMosPct(e.target.value)}
              style={{ width: '62px', padding: '3px 6px', borderRadius: '6px', border: '1px solid rgba(255,255,255,0.18)', background: 'rgba(0,0,0,0.35)', color: '#f8fafc' }}
            />
          </label>
          {(growthPct || discountPct || terminalGPct || mosPct) && (
            <button
              type="button"
              onClick={resetAssumptions}
              style={{ padding: '3px 8px', borderRadius: '6px', border: '1px solid rgba(255,255,255,0.15)', background: 'transparent', color: '#94a3b8', cursor: 'pointer', fontSize: '0.75rem' }}
            >
              초기화
            </button>
          )}
        </div>
      )}

      {/* 빠른 종목 원클릭 칩 */}
      <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap', marginBottom: '14px' }}>
        <span style={{ fontSize: '0.82rem', color: 'var(--text-muted)', alignSelf: 'center', marginRight: '4px' }}>
          주요 검증 종목:
        </span>
        {QUICK_STOCKS.map((s) => (
          <button
            key={s.name}
            type="button"
            className="chip-btn"
            style={{
              background: prompt.includes(s.name) ? 'rgba(59, 130, 246, 0.25)' : 'rgba(255, 255, 255, 0.05)',
              border: prompt.includes(s.name) ? '1px solid #3b82f6' : '1px solid rgba(255, 255, 255, 0.1)',
              color: prompt.includes(s.name) ? '#60a5fa' : 'var(--text-color)',
              padding: '4px 10px',
              borderRadius: '16px',
              fontSize: '0.8rem',
              cursor: 'pointer',
              transition: 'all 0.2s',
            }}
            onClick={() => setPrompt(`${s.name} (${s.code})`)}
            disabled={isAnalyzing}
            title={s.desc}
          >
            <strong>{s.name}</strong> <span style={{ color: '#38bdf8', fontSize: '0.75rem', marginLeft: '3px' }}>[{s.code}]</span>
          </button>
        ))}
      </div>

      <form onSubmit={handleSubmit} className="prompt-input-wrapper" style={{ position: 'relative' }} ref={dropdownRef}>
        <div style={{ position: 'relative', width: '100%' }}>
          <textarea
            className="prompt-textarea"
            rows={2}
            placeholder="단일 종목(예: 일진파워, HJ중공업), 복수 종목 비교(예: 일진파워, 한전KPS), 또는 가정 조정(예: 일진파워 할인율 9% 안전마진 30%)을 입력하세요..."
            value={prompt}
            onChange={(e) => {
              setPrompt(e.target.value);
              setShowDropdown(true);
            }}
            onFocus={() => setShowDropdown(true)}
            disabled={isAnalyzing}
            style={{ fontSize: '0.95rem', paddingRight: '40px' }}
          />

          {showDropdown && suggestions.length > 0 && (
            <div
              style={{
                position: 'absolute',
                top: '100%',
                left: 0,
                right: 0,
                background: 'rgba(15, 23, 42, 0.96)',
                backdropFilter: 'blur(16px)',
                border: '1px solid rgba(59, 130, 246, 0.4)',
                borderRadius: '10px',
                marginTop: '4px',
                zIndex: 999,
                boxShadow: '0 12px 30px rgba(0, 0, 0, 0.6)',
                overflow: 'hidden',
              }}
            >
              <div style={{ padding: '8px 12px', fontSize: '0.75rem', color: '#94a3b8', borderBottom: '1px solid rgba(255,255,255,0.08)' }}>
                ⚡ 실시간 KOSPI·KOSDAQ 상장 종목 자동완성 (쉼표 입력 후 추가 선택 시 복수 종목 비교 가능)
              </div>
              {suggestions.map((item, idx) => (
                <div
                  key={item.code + idx}
                  onClick={() => handleSelectStock(item)}
                  style={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                    padding: '10px 14px',
                    cursor: 'pointer',
                    borderBottom: '1px solid rgba(255, 255, 255, 0.04)',
                    transition: 'background 0.15s',
                  }}
                  onMouseEnter={(e) => (e.currentTarget.style.background = 'rgba(59, 130, 246, 0.2)')}
                  onMouseLeave={(e) => (e.currentTarget.style.background = 'transparent')}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                    <TrendingUp size={14} color="#60a5fa" />
                    <span style={{ fontWeight: '600', color: '#f8fafc', fontSize: '0.9rem' }}>{item.name}</span>
                  </div>
                  <span
                    style={{
                      background: 'rgba(59, 130, 246, 0.2)',
                      color: '#38bdf8',
                      padding: '2px 8px',
                      borderRadius: '6px',
                      fontSize: '0.8rem',
                      fontWeight: 'bold',
                      fontFamily: 'monospace',
                      border: '1px solid rgba(56, 189, 248, 0.3)',
                    }}
                  >
                    {item.code}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="prompt-controls" style={{ marginTop: '8px' }}>
          <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>
            * KRX·DART 실시간 데이터 및 구글 드라이브 관심종목 모니터링 폴더를 자동 사전 조회·교차 검증합니다 (KOSPI·KOSDAQ 전용).
          </span>
          <button
            type="submit"
            className="btn-primary"
            disabled={isAnalyzing || !prompt.trim()}
          >
            {isAnalyzing ? (
              <>
                <RefreshCw size={16} className="spin-animation" style={{ animation: 'spin 1s linear infinite' }} />
                <span>5대 축(KRX·DART·구글드라이브) 교차 검증 중...</span>
              </>
            ) : (
              <>
                <Play size={16} fill="currentColor" />
                <span>공식 매체 실시간 분석</span>
              </>
            )}
          </button>
        </div>
      </form>
    </section>
  );
}
