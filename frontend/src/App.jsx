import React, { useState, useEffect } from 'react';
import Header from './components/Header';
import PromptInput from './components/PromptInput';
import ExecutionConsole from './components/ExecutionConsole';
import ReportViewer from './components/ReportViewer';
import ReportArchive from './components/ReportArchive';
import './App.css';

import krxStocks from './krx_stocks.json';

// 종목코드 -> 종목명 역매핑 테이블 생성
const CODE_TO_NAME = {};
for (const [name, code] of Object.entries(krxStocks)) {
  CODE_TO_NAME[code] = name;
}

export default function App() {
  const [activeTab, setActiveTab] = useState('analyze'); // 'analyze' | 'archive'
  const [logs, setLogs] = useState([]);
  const [report, setReport] = useState(null);
  const [sources, setSources] = useState([]);
  const [kpis, setKpis] = useState(null);
  const [chartData, setChartData] = useState(null);
  const [pdfFilename, setPdfFilename] = useState('');
  const [isAnalyzing, setIsAnalyzing] = useState(false);
  const [isSaved, setIsSaved] = useState(false);
  const [reportCount, setReportCount] = useState(0);
  const [currentPromptStock, setCurrentPromptStock] = useState('');
  const [serverState, setServerState] = useState('warming'); // 'warming' | 'online' | 'local'

  const apiBaseUrl = import.meta.env.VITE_API_URL || 'https://ai-stock-backend-4d3m.onrender.com';

  // 저장된 리포트 개수 조회
  const updateReportCount = async () => {
    try {
      let count = 0;
      const res = await fetch(`${apiBaseUrl}/api/reports`);
      if (res.ok) {
        const data = await res.json();
        count = data.total || 0;
      }
      
      const local = localStorage.getItem('ai_stock_saved_reports');
      if (local) {
        const parsed = JSON.parse(local);
        count = Math.max(count, parsed.length);
      }
      setReportCount(count);
    } catch (e) {
      try {
        const local = localStorage.getItem('ai_stock_saved_reports');
        if (local) setReportCount(JSON.parse(local).length);
      } catch (err) {}
    }
  };

  // 앱 접속 즉시 백그라운드 서버 예열(Render 무료 슬립 선제 해제) 및 보관함 개수 조회
  useEffect(() => {
    let mounted = true;
    const warmUpBackend = async () => {
      try {
        const res = await fetch(`${apiBaseUrl}/api/health`);
        if (res.ok && mounted) {
          setServerState('online');
          return;
        }
      } catch (e) {}
      try {
        const localRes = await fetch('http://127.0.0.1:8000/api/health');
        if (localRes.ok && mounted) {
          setServerState('local');
          return;
        }
      } catch (e) {}
    };
    warmUpBackend();
    updateReportCount();
    return () => {
      mounted = false;
    };
  }, []);

  const addLog = (tag, message, type = 'info') => {
    const now = new Date();
    const timeStr = `${String(now.getHours()).padStart(2, '0')}:${String(now.getMinutes()).padStart(2, '0')}:${String(now.getSeconds()).padStart(2, '0')}`;
    setLogs((prev) => [...prev, { time: timeStr, tag, message, type }]);
  };

  // 리포트 보관함에 저장하기 (.md) — 신형 # cospi 및 KPI 페이로드 완벽 연동
  const handleSaveReport = async (reportText, fallbackPrompt = '', kpisHint = null) => {
    if (!reportText) return;

    const effKpis = kpisHint || kpis;
    let symbol = effKpis?.symbol || '종목분석';
    let ticker = effKpis?.ticker || '';

    // 1. 리포트 본문 대제목에서 추출 (신형: # 📋 일진파워(094820, KOSDAQ) | ... / 구형: # 📋 [일진파워 (094820)])
    const cospiTitle = reportText.match(/#\s*📋\s*([가-힣A-Za-z0-9&.\-_]+)\s*\(\s*([0-9A-Za-z]{6})\s*(?:,\s*(?:KOSPI|KOSDAQ))?\s*\)/);
    if (cospiTitle) {
      symbol = cospiTitle[1].trim();
      ticker = cospiTitle[2].trim();
    } else {
      const cmpTitle = reportText.match(/#\s*📋\s*\[복수 종목 정밀 비교\]\s*([^\n|]+)/);
      if (cmpTitle) {
        symbol = cmpTitle[1].trim().slice(0, 28);
      } else {
        const titleMatch = reportText.match(/📋\s*\[\s*([^(\]\s\n]+)(?:\s*\(([^)]+)\))?\s*\]/);
        if (titleMatch) {
          const rawSym = titleMatch[1].trim();
          const rawTick = titleMatch[2] ? titleMatch[2].trim() : '';
          if (/^[0-9A-Za-z]{6}$/.test(rawSym) && CODE_TO_NAME[rawSym]) {
            symbol = CODE_TO_NAME[rawSym];
            ticker = rawSym;
          } else if (rawSym !== '종목분석' && rawSym !== '종목') {
            symbol = rawSym;
            if (rawTick) ticker = rawTick;
          }
        }
      }
    }

    // 2. 프롬프트 텍스트 폴백
    const pText = (fallbackPrompt || currentPromptStock || '').replace(/\[[^\]]+\]/g, '').trim();
    if ((!symbol || symbol === '종목분석') && pText) {
      const codeInPrompt = pText.match(/\b([0-9A-Za-z]{6})\b/);
      if (codeInPrompt && CODE_TO_NAME[codeInPrompt[1]]) {
        ticker = codeInPrompt[1];
        symbol = CODE_TO_NAME[codeInPrompt[1]];
      } else {
        const nameMatch = pText.match(/([가-힣A-Za-z0-9]+)(?:\s*\(([0-9A-Za-z]{6})\))?/);
        if (nameMatch && nameMatch[1] && nameMatch[1].length > 1) {
          symbol = nameMatch[1];
          if (nameMatch[2]) ticker = nameMatch[2];
        }
      }
    }

    if (/^[0-9A-Za-z]{6}$/.test(symbol) && CODE_TO_NAME[symbol]) {
      ticker = symbol;
      symbol = CODE_TO_NAME[symbol];
    }
    if (!ticker && krxStocks[symbol]) {
      ticker = krxStocks[symbol];
    }

    // 3. 가격 추출
    let price = effKpis?.price && effKpis.price !== '조회 실패' ? effKpis.price : 'N/A';
    if (price === 'N/A') {
      const cospiPrice = reportText.match(/\|\s*\*\*현재가\s*\/\s*시가총액\*\*\s*\|\s*\*\*￦([0-9,]+)\*\*/);
      if (cospiPrice) {
        price = `￦${cospiPrice[1]}`;
      } else {
        const priceTableMatch = reportText.match(/\|\s*\*\*현재가\*\*\s*\|\s*([0-9,]+원?)/);
        if (priceTableMatch) {
          price = priceTableMatch[1].endsWith('원') ? priceTableMatch[1] : `${priceTableMatch[1]}원`;
        }
      }
    }

    // 4. PER / PBR 추출
    let per = 'N/A';
    let pbr = 'N/A';
    const cospiMult = reportText.match(/\|\s*\*\*PER(?:\([^)]+\))?\s*\/\s*PBR(?:\([^)]+\))?\*\*\s*\|\s*\*\*([0-9.]+배|적자\(산출 불가\))[^|]*?\*\*\s*\/\s*\*\*([0-9.]+배)\*\*/);
    if (cospiMult) {
      per = cospiMult[1].includes('적자') ? '적자' : cospiMult[1];
      pbr = cospiMult[2];
    } else {
      const perMatch = reportText.match(/PER(?:\([^)]+\))?[^0-9\n]{0,15}([0-9.]+배)/);
      if (perMatch) per = perMatch[1];
      const pbrMatch = reportText.match(/PBR(?:\([^)]+\))?[^0-9\n]{0,15}([0-9.]+배)/);
      if (pbrMatch) pbr = pbrMatch[1];
    }

    // 5. 투자 등급 추출 (신형 5단계 최우선)
    let verdict = '분석완료';
    const cospiVerdict = reportText.match(/\*\*\[(강력매수|매수|분할접근|중립·관망|매도·주의)\]\*\*/);
    if (cospiVerdict) {
      verdict = cospiVerdict[1];
    } else if (reportText.includes('강력매수') || reportText.includes('적극 매수')) verdict = '강력매수';
    else if (reportText.includes('분할접근') || reportText.includes('분할 매수')) verdict = '분할접근';
    else if (reportText.includes('매도·주의') || reportText.includes('투자 부적합')) verdict = '매도·주의';
    else if (reportText.includes('중립')) verdict = '중립·관망';

    const meta = {
      symbol,
      ticker,
      verdict,
      price,
      per,
      pbr,
      created_at: new Date().toLocaleString()
    };

    // 1. 백엔드 저장 API 호출
    let savedFilename = '';
    try {
      const res = await fetch(`${apiBaseUrl}/api/reports`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ symbol, content: reportText, meta })
      });
      if (res.ok) {
        const data = await res.json();
        savedFilename = data.report?.filename || '';
      }
    } catch (err) {
      console.warn('백엔드 저장 실패, 로컬 스토리지에 백업 저장:', err);
    }

    // 2. LocalStorage 동기화 백업
    try {
      const localItem = {
        filename: savedFilename || `${Date.now()}_${symbol}_${verdict}.md`,
        symbol,
        ticker,
        verdict,
        price,
        per,
        pbr,
        content: reportText,
        created_at: new Date().toLocaleString()
      };
      const existing = JSON.parse(localStorage.getItem('ai_stock_saved_reports') || '[]');
      existing.unshift(localItem);
      localStorage.setItem('ai_stock_saved_reports', JSON.stringify(existing));
    } catch (e) {
      console.error('LocalStorage 저장 오류:', e);
    }

    setIsSaved(true);
    updateReportCount();
  };

  const handleExecute = async (prompt, forceRefresh) => {
    setIsAnalyzing(true);
    setIsSaved(false);
    setLogs([]);
    setReport(null);
    setSources([]);
    setKpis(null);
    setChartData(null);
    setPdfFilename('');
    setCurrentPromptStock(prompt);

    addLog('INFO', '요청 수신 및 5대 축(KRX·DART·구글드라이브) 파이프라인 가동 시작', 'info');
    if (serverState === 'warming') {
      addLog('INFO', '클라우드 백엔드 엔진 절전 해제(예열) 중입니다 — 첫 실행 시 15~30초가 소요될 수 있습니다.', 'market');
    }

    let backendSuccess = false;

    try {
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 90000);

      let response = null;
      try {
        response = await fetch(`${apiBaseUrl}/api/analyze`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ prompt, force_refresh: forceRefresh }),
          signal: controller.signal
        });
      } catch (err) {
        console.warn('1차 API 호출 실패, 백업 로컬 주소로 재시도:', err);
      }

      if (!response || !response.ok) {
        try {
          response = await fetch(`http://127.0.0.1:8000/api/analyze`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ prompt, force_refresh: forceRefresh }),
            signal: controller.signal
          });
        } catch (err) {
          console.error('로컬 백엔드 직접 연결 실패:', err);
        }
      }

      clearTimeout(timeoutId);

      if (response && response.ok) {
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';

        while (true) {
          const { value, done } = await reader.read();
          if (done) break;

          buffer += decoder.decode(value, { stream: true });
          const lines = buffer.split('\n\n');
          buffer = lines.pop() || '';

          for (const line of lines) {
            if (line.startsWith('data: ')) {
              const dataStr = line.replace('data: ', '').trim();
              if (dataStr === '[DONE]') break;
              try {
                const parsed = JSON.parse(dataStr);
                if (parsed.type === 'log') {
                  addLog(parsed.tag, parsed.message, parsed.level || 'info');
                } else if (parsed.type === 'result') {
                  setReport(parsed.report);
                  setSources(parsed.sources || []);
                  setKpis(parsed.kpis || null);
                  setChartData(parsed.chart_data || null);
                  setPdfFilename(parsed.pdf_filename || '');
                  setServerState('online');
                  backendSuccess = true;
                  // 분석 완료 시 자동 저장
                  handleSaveReport(parsed.report, prompt, parsed.kpis || null);
                }
              } catch (e) {
                console.error('JSON 파싱 오류:', e, dataStr);
              }
            }
          }
        }
      } else {
        addLog('ERROR', `백엔드 서버 응답 오류 (상태 코드: ${response?.status || '연결불가'})`, 'error');
      }
    } catch (err) {
      if (err.name === 'AbortError') {
        addLog('ERROR', '요청 시간이 초과되었습니다 (90초 제한). 백엔드 서버가 절전 모드에서 깨어나는 중일 수 있으니 잠시 후 다시 시도해 주세요.', 'error');
      } else {
        addLog('ERROR', `백엔드 통신 오류: ${err.message}`, 'error');
      }
    }

    if (!backendSuccess && !report) {
      addLog('WARN', '실시간 팩트체크 리포트를 생성하지 못했습니다. 상단 [캐시 무시 강제 갱신]을 켜고 다시 실행해 주세요.', 'warn');
    }

    setIsAnalyzing(false);
  };

  // 첨부 PDF/MD 리포트 업로드 -> 5대 오류 전수 팩트체크 및 수정판 리포트 생성
  const handleUploadFactcheck = async (filename, fileBase64, stockHint = '') => {
    setIsAnalyzing(true);
    setIsSaved(false);
    setLogs([]);
    setReport(null);
    setSources([]);
    setKpis(null);
    setChartData(null);
    setPdfFilename('');

    addLog('UPLOAD', `첨부 리포트 수신 완료: [${filename}] 텍스트 추출 및 대상 종목 식별 중...`, 'info');

    const payload = {
      filename,
      file_base64: fileBase64,
      stock_hint: stockHint,
    };

    let res = null;
    try {
      res = await fetch(`${apiBaseUrl}/api/factcheck-upload`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
    } catch (e) {
      console.warn('1차 업로드 검증 호출 실패, 로컬 백엔드로 재시도:', e);
    }

    if (!res || !res.ok) {
      try {
        res = await fetch(`http://127.0.0.1:8000/api/factcheck-upload`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        });
      } catch (e) {
        console.error('로컬 업로드 검증 연결 실패:', e);
      }
    }

    if (res && res.ok) {
      const data = await res.json();
      const audit = data.audit || {};
      addLog('AUDIT', `5대 오류 전수 점검 완료 (${data.symbol} · ${data.ticker}): 정상 ${audit.pass_count || 0}건 / 교정·보완 ${audit.issue_count || 0}건`, 'success');
      addLog('SUCCESS', `수정판 종합 심층 리포트 생성 완료 → PDF 저장 파일명: ${data.pdf_filename}.pdf`, 'success');
      setReport(data.report);
      setSources(data.sources || []);
      setKpis(data.kpis || null);
      setChartData(data.chart_data || null);
      setPdfFilename(data.pdf_filename || '');
      setServerState('online');
      handleSaveReport(data.report, `${data.symbol} (${data.ticker})`, data.kpis || null);
    } else {
      let errMsg = `첨부 파일 팩트체크 실패 (상태 코드: ${res?.status || '연결불가'})`;
      try {
        const errJson = await res.json();
        if (errJson?.detail) errMsg = errJson.detail;
      } catch (e) {}
      addLog('ERROR', errMsg, 'error');
    }

    setIsAnalyzing(false);
  };

  return (
    <div className="dashboard-container">
      <Header 
        status={isAnalyzing ? 'analyzing' : 'ready'} 
        serverState={serverState}
        activeTab={activeTab}
        onTabChange={setActiveTab}
        reportCount={reportCount}
      />

      {activeTab === 'analyze' && (
        <>
          <PromptInput
            onExecute={handleExecute}
            onUploadFactcheck={handleUploadFactcheck}
            isAnalyzing={isAnalyzing}
          />
          <ExecutionConsole logs={logs} isAnalyzing={isAnalyzing} />
          <ReportViewer 
            report={report} 
            sources={sources} 
            kpis={kpis}
            chartData={chartData}
            pdfFilename={pdfFilename}
            isAnalyzing={isAnalyzing} 
            onSaveReport={handleSaveReport}
            isSaved={isSaved}
          />
        </>
      )}

      {activeTab === 'archive' && (
        <ReportArchive apiBaseUrl={apiBaseUrl} />
      )}
    </div>
  );
}
