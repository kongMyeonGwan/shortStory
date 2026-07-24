import { useState } from 'react';
import Header from './components/Header';
import TopicInput from './components/TopicInput';
import LongformInput from './components/LongformInput';
import ManualSceneSelect from './components/ManualSceneSelect';
import ProgressTracker from './components/ProgressTracker';
import VideoPreview from './components/VideoPreview';
import LongformPreview from './components/LongformPreview';
import { useVideoGeneration } from './hooks/useVideoGeneration';
import { useManualGeneration } from './hooks/useManualGeneration';
import { GenerateRequest } from './types';

type Mode = 'shortform' | 'longform';
type ShortMode = 'auto' | 'manual';

/* ── Shortform MANUAL (semi-auto image-to-video) sub-screen ── */
function ShortformManual() {
  const { state, startImages, startRender, reset } = useManualGeneration();

  if (state.phase === 'idle') {
    return <TopicInput onSubmit={(req) => startImages(req)} disabled={false} />;
  }
  if (state.phase === 'selecting') {
    return (
      <ManualSceneSelect
        scenes={state.scenes}
        onRender={(selections) => startRender(selections)}
      />
    );
  }
  if (state.phase === 'completed' && state.resultUrl) {
    return <VideoPreview resultUrl={state.resultUrl} onReset={reset} />;
  }
  if (state.phase === 'error') {
    return (
      <div className="glass p-6 sm:p-7 text-center flex flex-col items-center gap-5 border-red-500/20 animate-slide-up">
        <div className="text-4xl">❌</div>
        <div>
          <h3 className="text-base font-bold mb-1 text-red-400">오류가 발생했습니다</h3>
          <p className="text-xs text-[var(--color-txt-secondary)] max-w-sm mx-auto leading-relaxed">
            {state.error || '알 수 없는 오류'}
          </p>
        </div>
        <button onClick={reset} className="btn-ghost text-xs py-2.5 px-5 cursor-pointer">🔄 다시 시도하기</button>
      </div>
    );
  }
  // images / rendering: simple progress card
  return (
    <div className="glass p-6 sm:p-7 flex flex-col items-center gap-4 animate-slide-up">
      <div className="spinner" />
      <p className="text-sm text-[var(--color-txt-secondary)]">{state.currentMessage}</p>
      <div className="progress-track w-full"><div className="progress-fill" style={{ width: `${state.progress}%` }} /></div>
    </div>
  );
}

/* ── Shortform AUTO screen (UNCHANGED behavior) ── */
function ShortformAuto() {
  const { state, startGeneration, reset } = useVideoGeneration();
  const handleSubmit = (request: GenerateRequest) => startGeneration(request);

  return (
    <>
      {state.status === 'idle' && <TopicInput onSubmit={handleSubmit} disabled={false} />}
      {state.status !== 'idle' && <ProgressTracker state={state} />}
      {state.status === 'completed' && state.resultUrl && (
        <VideoPreview resultUrl={state.resultUrl} onReset={reset} />
      )}
      {state.status === 'error' && (
        <div className="glass p-6 sm:p-7 text-center flex flex-col items-center gap-5 border-red-500/20 animate-slide-up">
          <div className="text-4xl">{state.error === '원작 정보 부족' ? '⚠️' : '❌'}</div>
          {state.error === '원작 정보 부족' ? (
            <div className="flex flex-col gap-4 items-center">
              <div>
                <h3 className="text-base font-bold mb-1.5 text-yellow-400">원작 정보 부족</h3>
                <p className="text-xs text-[var(--color-txt-secondary)] max-w-sm mx-auto leading-relaxed px-4">
                  입력하신 주제에 대한 원작 도서나 역사적 사실을 찾지 못했습니다.
                  <br />
                  그래도 일반 AI 창작 모드로 영상을 생성하시겠습니까?
                </p>
              </div>
              <div className="flex gap-3 justify-center w-full max-w-xs mt-1">
                <button
                  onClick={() => {
                    if (state.lastRequest) {
                      startGeneration({ ...state.lastRequest, bypass_validation: true });
                    }
                  }}
                  className="btn-accent text-xs py-2.5 px-6 flex-1 cursor-pointer"
                >👍 예, 만들래요</button>
                <button onClick={reset} className="btn-ghost text-xs py-2.5 px-6 flex-1 cursor-pointer">취소</button>
              </div>
            </div>
          ) : (
            <>
              <div>
                <h3 className="text-base font-bold mb-1 text-red-400">오류가 발생했습니다</h3>
                <p className="text-xs text-[var(--color-txt-secondary)] max-w-sm mx-auto leading-relaxed">
                  {state.error || '알 수 없는 서버 오류가 발생했습니다.'}
                </p>
              </div>
              <button onClick={reset} className="btn-ghost text-xs py-2.5 px-5 cursor-pointer">🔄 다시 시도하기</button>
            </>
          )}
        </div>
      )}
    </>
  );
}

/* ── Shortform screen: AUTO / MANUAL sub-mode toggle above the flow ── */
function ShortformApp() {
  const [shortMode, setShortMode] = useState<ShortMode>('auto');
  return (
    <main className="flex flex-col gap-6">
      <div className="glass p-1.5 flex gap-1.5 self-center rounded-full">
        <button
          onClick={() => setShortMode('auto')}
          className={`text-xs font-semibold py-1.5 px-4 rounded-full cursor-pointer transition ${shortMode === 'auto' ? 'btn-accent' : 'text-[var(--color-txt-secondary)] hover:text-[var(--color-txt)]'}`}
        >⚡ 자동</button>
        <button
          onClick={() => setShortMode('manual')}
          className={`text-xs font-semibold py-1.5 px-4 rounded-full cursor-pointer transition ${shortMode === 'manual' ? 'btn-accent' : 'text-[var(--color-txt-secondary)] hover:text-[var(--color-txt)]'}`}
        >🎞️ 수동 (움직임 선택)</button>
      </div>
      {shortMode === 'auto' ? <ShortformAuto key="auto" /> : <ShortformManual key="manual" />}
    </main>
  );
}

/* ── Longform screen (separate hook + endpoint; horizontal preview) ── */
function LongformApp() {
  const { state, startGeneration, reset } = useVideoGeneration();
  const handleSubmit = (request: GenerateRequest) =>
    startGeneration(request, '/api/generate/longform/stream');

  return (
    <main className="flex flex-col gap-6">
      {state.status === 'idle' && <LongformInput onSubmit={handleSubmit} disabled={false} />}
      {state.status !== 'idle' && <ProgressTracker state={state} />}
      {state.status === 'completed' && state.resultUrl && (
        <LongformPreview resultUrl={state.resultUrl} onReset={reset} />
      )}
      {state.status === 'error' && (
        <div className="glass p-6 sm:p-7 text-center flex flex-col items-center gap-5 border-red-500/20 animate-slide-up">
          <div className="text-4xl">❌</div>
          <div>
            <h3 className="text-base font-bold mb-1 text-red-400">오류가 발생했습니다</h3>
            <p className="text-xs text-[var(--color-txt-secondary)] max-w-sm mx-auto leading-relaxed">
              {state.error || '알 수 없는 서버 오류가 발생했습니다.'}
            </p>
          </div>
          <button onClick={reset} className="btn-ghost text-xs py-2.5 px-5 cursor-pointer">🔄 다시 시도하기</button>
        </div>
      )}
    </main>
  );
}

export default function App() {
  const [mode, setMode] = useState<Mode>('shortform');

  return (
    <div className="relative min-h-dvh overflow-hidden pb-12 z-10">
      {/* Premium background effects */}
      <div className="bg-aurora" />
      <div className="absolute inset-0 pointer-events-none overflow-hidden z-0">
        <div className="blob blob-1" />
        <div className="blob blob-2" />
        <div className="blob blob-3" />
        <div className="blob blob-4" />
      </div>

      <div className="relative z-10 max-w-[620px] mx-auto px-4 sm:px-6 flex flex-col gap-6">
        <Header />

        {/* Mode selector */}
        <div className="glass p-1.5 flex gap-1.5 self-center rounded-full">
          <button
            onClick={() => setMode('shortform')}
            className={`text-xs font-semibold py-2 px-5 rounded-full cursor-pointer transition ${mode === 'shortform' ? 'btn-accent' : 'text-[var(--color-txt-secondary)] hover:text-[var(--color-txt)]'}`}
          >📱 숏폼 (세로)</button>
          <button
            onClick={() => setMode('longform')}
            className={`text-xs font-semibold py-2 px-5 rounded-full cursor-pointer transition ${mode === 'longform' ? 'btn-accent' : 'text-[var(--color-txt-secondary)] hover:text-[var(--color-txt)]'}`}
          >🎬 롱폼 (가로)</button>
        </div>

        {/* Remount on mode switch so each screen's pipeline state is isolated */}
        {mode === 'shortform' ? <ShortformApp key="short" /> : <LongformApp key="long" />}

        <footer className="text-center mt-6">
          <p className="text-[0.68rem] text-[var(--color-txt-muted)] font-medium tracking-wide">
            Powered by GPT-4o · GPT Image · ElevenLabs · FFmpeg
          </p>
        </footer>
      </div>
    </div>
  );
}
