import { useState, useEffect } from 'react';
import { GenerateRequest, LANGUAGE_OPTIONS, DURATION_OPTIONS } from '../types';

interface Props {
  onSubmit: (request: GenerateRequest) => void;
  disabled: boolean;
}

interface VoiceOption {
  id: string;
  name: string;
}

interface StyleOption {
  id: string;
  name: string;
  category: string;
  is_animation: boolean;
}

export default function TopicInput({ onSubmit, disabled }: Props) {
  const [topic, setTopic] = useState('');
  const [language, setLanguage] = useState('ko');
  const [duration, setDuration] = useState(60);
  const [voiceId, setVoiceId] = useState('7oLyBHyhxAjrctX6ZQlw');
  const [bgmName, setBgmName] = useState('none');
  const [useCrossfade, setUseCrossfade] = useState(false);
  const [crossfadeDuration, setCrossfadeDuration] = useState(0.6);
  const [visualStyle, setVisualStyle] = useState('storybook');
  const [voiceSpeedFactor, setVoiceSpeedFactor] = useState(1.1);
  const [genMode, setGenMode] = useState<'auto' | 'manual'>('auto');
  const [story, setStory] = useState('');
  // manual sub-mode: 'verbatim' = use my text as-is (only split into cards),
  // 'reconstruct' = let AI rewrite/hook/expand (previous behavior).
  const [manualMode, setManualMode] = useState<'verbatim' | 'reconstruct'>('verbatim');

  const [voices, setVoices] = useState<VoiceOption[]>([]);
  const [styleOptions, setStyleOptions] = useState<StyleOption[]>([]);
  const [bgmOptions, setBgmOptions] = useState<{id: string, name: string}[]>([
    { id: 'moonlight', name: 'Moonlight Sonata' },
    { id: 'bright', name: 'Bright Lo-Fi' },
    { id: 'dreams', name: 'Dreams Lo-Fi' },
    { id: 'chasing_dreams', name: 'Chasing Dreams' },
    { id: 'window-seat-daydream', name: 'Window Seat Daydream' }
  ]);
  const [showAdvanced, setShowAdvanced] = useState(true);

  // Fetch available voices, bgms, and styles on mount.
  // These lists gate whether the voice/style dropdowns render, so a transient
  // failure (e.g. the backend briefly restarting) used to make those selectors
  // vanish permanently until a manual reload. We retry a few times until the
  // list is populated so the UI recovers on its own.
  useEffect(() => {
    let cancelled = false;

    const loadWithRetry = async (
      url: string,
      pick: (data: any) => any[] | undefined,
      apply: (list: any[]) => void,
      attempts = 5,
    ) => {
      for (let i = 0; i < attempts && !cancelled; i++) {
        try {
          const res = await fetch(url);
          const data = await res.json();
          const list = pick(data);
          if (list?.length) {
            if (!cancelled) apply(list);
            return;
          }
        } catch {
          /* retry below */
        }
        await new Promise(r => setTimeout(r, 1500));
      }
    };

    loadWithRetry('/api/generate/voices', d => d.voices, list => setVoices(list));
    loadWithRetry('/api/generate/bgms', d => d.bgms, list => setBgmOptions(list));
    loadWithRetry('/api/generate/styles', d => d.styles, list => {
      setStyleOptions(list);
      const hasStorybook = list.some((s: any) => s.id === 'storybook');
      setVisualStyle(hasStorybook ? 'storybook' : list[0].id);
    });

    return () => { cancelled = true; };
  }, []);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!topic.trim() || disabled) return;
    if (genMode === 'manual' && !story.trim()) return;
    const req: GenerateRequest = {
      topic: topic.trim(),
      language,
      duration_seconds: duration,
      bgm_name: bgmName,
      use_crossfade: useCrossfade,
      crossfade_duration: crossfadeDuration,
      visual_style: visualStyle,
      voice_speed_factor: voiceSpeedFactor,
      story: genMode === 'manual' ? story.trim() : undefined,
      manual_verbatim: genMode === 'manual' && manualMode === 'verbatim',
    };
    if (voiceId) req.voice_id = voiceId;
    onSubmit(req);
  };

  // Group styles by category
  const groupedStyles = styleOptions.reduce((acc, style) => {
    if (!acc[style.category]) {
      acc[style.category] = [];
    }
    acc[style.category].push(style);
    return acc;
  }, {} as Record<string, StyleOption[]>);

  return (
    <form onSubmit={handleSubmit} className="animate-slide-up">
      <div className="glass">
        {/* Header */}
        <div className="px-6 pt-6 pb-0 sm:px-7 sm:pt-7">
          <h2 className="text-base sm:text-lg font-bold mb-1">
            ✨ 영상 주제를 입력하세요
          </h2>
          <p className="text-[0.82rem] text-[var(--color-txt-secondary)] leading-relaxed">
            AI가 대본 · 이미지 · 나레이션 · 자막까지 자동으로 만듭니다
          </p>
        </div>

        {/* Body */}
        <div className="px-6 py-5 sm:px-7 flex flex-col gap-4">
          {/* Generation Mode Selector */}
          <div className="flex bg-black/25 p-1 rounded-xl mb-1 border border-white/5">
            <button
              type="button"
              onClick={() => setGenMode('auto')}
              className={`flex-1 text-center py-2.5 text-xs font-bold rounded-lg transition-all cursor-pointer ${
                genMode === 'auto'
                  ? 'bg-[var(--color-accent-light)] text-white shadow-md'
                  : 'text-[var(--color-txt-secondary)] hover:text-white bg-transparent'
              }`}
              disabled={disabled}
            >
              🤖 스토리 자동 생성
            </button>
            <button
              type="button"
              onClick={() => setGenMode('manual')}
              className={`flex-1 text-center py-2.5 text-xs font-bold rounded-lg transition-all cursor-pointer ${
                genMode === 'manual'
                  ? 'bg-[var(--color-accent-light)] text-white shadow-md'
                  : 'text-[var(--color-txt-secondary)] hover:text-white bg-transparent'
              }`}
              disabled={disabled}
            >
              ✍️ 스토리 직접 입력
            </button>
          </div>

          {/* Topic Input */}
          <div>
            <label
              htmlFor="topic-input"
              className="block text-[0.72rem] font-semibold text-[var(--color-txt-secondary)] uppercase tracking-wider mb-2"
            >
              {genMode === 'manual' ? '영상 주제 / 제목' : '주제 / 키워드'}
            </label>
            <div className="relative flex items-center">
              <span className="absolute left-4 text-lg pointer-events-none">🎯</span>
              <input
                id="topic-input"
                type="text"
                className="input-field"
                value={topic}
                onChange={e => setTopic(e.target.value)}
                placeholder={genMode === 'manual' ? '예: 나의 라임오렌지나무, 세상을 바꾸는 발명가들...' : '예: 트럼프 관세, 비트코인 전망, AI 혁명...'}
                disabled={disabled}
                autoFocus
                maxLength={200}
              />
            </div>
          </div>

          {/* Story Text Area (Manual mode only) */}
          {genMode === 'manual' && (
            <div className="animate-slide-up">
              <label
                htmlFor="story-input"
                className="block text-[0.72rem] font-semibold text-[var(--color-txt-secondary)] uppercase tracking-wider mb-2"
              >
                📝 나레이션 / 스토리 입력
              </label>
              <textarea
                id="story-input"
                className="input-field min-h-[140px] resize-y py-3 px-4 text-xs leading-relaxed"
                value={story}
                onChange={e => setStory(e.target.value)}
                placeholder="영상의 전체 스토리를 직접 작성해 주세요. 줄바꿈이나 빈 줄을 활용해 문단을 나누면 각 문단을 장면 카드로 나눕니다.&#13;&#13;예:&#13;아무도 제제를 이해하지 못했습니다. 가난했고 늘 말썽꾸러기 취급을 받았죠.&#13;&#13;다섯 살 제제에게는 비밀 친구가 있었습니다. 바로 작은 라임오렌지나무였습니다."
                disabled={disabled}
                maxLength={8000}
                required
              />

              {/* Manual sub-mode: verbatim vs AI reconstruct */}
              <div className="mt-3">
                <span className="block text-[0.72rem] font-semibold text-[var(--color-txt-secondary)] uppercase tracking-wider mb-2">
                  스토리 처리 방식
                </span>
                <div className="grid grid-cols-2 gap-2">
                  <button
                    type="button"
                    onClick={() => setManualMode('verbatim')}
                    disabled={disabled}
                    className={`rounded-lg border px-3 py-2 text-left transition ${
                      manualMode === 'verbatim'
                        ? 'border-[var(--color-accent)] bg-[var(--color-accent)]/10'
                        : 'border-[var(--color-border)] hover:border-[var(--color-accent)]/50'
                    }`}
                  >
                    <span className="block text-xs font-semibold">내 스토리 그대로</span>
                    <span className="block text-[0.68rem] text-[var(--color-txt-secondary)] mt-0.5">
                      문장을 바꾸지 않고 장면만 나눔
                    </span>
                  </button>
                  <button
                    type="button"
                    onClick={() => setManualMode('reconstruct')}
                    disabled={disabled}
                    className={`rounded-lg border px-3 py-2 text-left transition ${
                      manualMode === 'reconstruct'
                        ? 'border-[var(--color-accent)] bg-[var(--color-accent)]/10'
                        : 'border-[var(--color-border)] hover:border-[var(--color-accent)]/50'
                    }`}
                  >
                    <span className="block text-xs font-semibold">AI가 재구성</span>
                    <span className="block text-[0.68rem] text-[var(--color-txt-secondary)] mt-0.5">
                      훅·교훈 추가, 숏폼용 각색
                    </span>
                  </button>
                </div>
              </div>
            </div>
          )}

          {/* Language + Duration row */}
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label
                htmlFor="lang-select"
                className="block text-[0.72rem] font-semibold text-[var(--color-txt-secondary)] uppercase tracking-wider mb-2"
              >
                나레이션 언어
              </label>
              <select
                id="lang-select"
                className="select-field"
                value={language}
                onChange={e => setLanguage(e.target.value)}
                disabled={disabled}
              >
                {LANGUAGE_OPTIONS.map(o => (
                  <option key={o.value} value={o.value}>
                    {o.label}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label
                htmlFor="dur-select"
                className="block text-[0.72rem] font-semibold text-[var(--color-txt-secondary)] uppercase tracking-wider mb-2"
              >
                영상 길이
              </label>
              <select
                id="dur-select"
                className="select-field"
                value={duration}
                onChange={e => setDuration(Number(e.target.value))}
                disabled={disabled}
              >
                {DURATION_OPTIONS.map(o => (
                  <option key={o.value} value={o.value}>
                    {o.label}
                  </option>
                ))}
              </select>
            </div>
          </div>

          {/* Visual Style Selection (Elegant dropdown with optgroup) */}
          {styleOptions.length > 0 && (
            <div>
              <label
                htmlFor="style-select"
                className="block text-[0.72rem] font-semibold text-[var(--color-txt-secondary)] uppercase tracking-wider mb-2"
              >
                그림체 / 스타일 (Visual Style)
              </label>
              <select
                id="style-select"
                className="select-field font-medium"
                value={visualStyle}
                onChange={e => setVisualStyle(e.target.value)}
                disabled={disabled}
              >
                {Object.entries(groupedStyles).map(([category, items]) => (
                  <optgroup key={category} label={category}>
                    {items.map(item => (
                      <option key={item.id} value={item.id}>
                        {item.name}
                      </option>
                    ))}
                  </optgroup>
                ))}
              </select>
            </div>
          )}

          {/* Advanced toggle: Voice, BGM, Transition */}
          <div>
            <button
              type="button"
              onClick={() => setShowAdvanced(v => !v)}
              className="text-[0.78rem] text-[var(--color-accent-light)] hover:text-[var(--color-accent)] transition-colors cursor-pointer bg-transparent border-none font-medium"
            >
              {showAdvanced ? '▾ 고급 옵션 접기' : '▸ 고급 옵션 (BGM · 성우 · 전환)'}
            </button>

            {showAdvanced && (
              <div className="mt-3 animate-slide-up flex flex-col gap-4">
                {/* Voice Select (only if voices exist) */}
                {voices.length > 0 && (
                  <div>
                    <label
                      htmlFor="voice-select"
                      className="block text-[0.72rem] font-semibold text-[var(--color-txt-secondary)] uppercase tracking-wider mb-2"
                    >
                      성우 보이스 ID
                    </label>
                    <select
                      id="voice-select"
                      className="select-field"
                      value={voiceId}
                      onChange={e => setVoiceId(e.target.value)}
                      disabled={disabled}
                    >
                      <option value="">자동 선택 (기본)</option>
                      {voices.map((v) => (
                        <option key={v.id} value={v.id}>
                          {v.name}
                        </option>
                      ))}
                    </select>
                  </div>
                )}

                {/* Voice Speed Select */}
                <div>
                  <label
                    htmlFor="voice-speed-select"
                    className="block text-[0.72rem] font-semibold text-[var(--color-txt-secondary)] uppercase tracking-wider mb-2"
                  >
                    성우 속도 조절 (Speed)
                  </label>
                  <select
                    id="voice-speed-select"
                    className="select-field"
                    value={voiceSpeedFactor}
                    onChange={e => setVoiceSpeedFactor(Number(e.target.value))}
                    disabled={disabled}
                  >
                    <option value={0.8}>0.8배속 (느리게)</option>
                    <option value={0.9}>0.9배속</option>
                    <option value={1.0}>1.0배속</option>
                    <option value={1.1}>1.1배속 (기본)</option>
                    <option value={1.2}>1.2배속</option>
                    <option value={1.3}>1.3배속</option>
                    <option value={1.4}>1.4배속</option>
                    <option value={1.5}>1.5배속 (빠르게)</option>
                  </select>
                </div>

                {/* BGM Select */}
                <div>
                  <label
                    htmlFor="bgm-select"
                    className="block text-[0.72rem] font-semibold text-[var(--color-txt-secondary)] uppercase tracking-wider mb-2"
                  >
                    배경음악 (BGM)
                  </label>
                  <select
                    id="bgm-select"
                    className="select-field"
                    value={bgmName}
                    onChange={e => setBgmName(e.target.value)}
                    disabled={disabled}
                  >
                    {bgmOptions.map((bgm) => (
                      <option key={bgm.id} value={bgm.id}>
                        {bgm.name} {bgm.id === 'moonlight' ? '(기본)' : ''}
                      </option>
                    ))}
                    <option value="none">배경음악 없음 (BGM Off)</option>
                  </select>
                </div>

                {/* Transition Select */}
                <div>
                  <label
                    htmlFor="crossfade-select"
                    className="block text-[0.72rem] font-semibold text-[var(--color-txt-secondary)] uppercase tracking-wider mb-2"
                  >
                    장면 전환 효과 (Transition)
                  </label>
                  <select
                    id="crossfade-select"
                    className="select-field"
                    value={useCrossfade ? "true" : "false"}
                    onChange={e => setUseCrossfade(e.target.value === "true")}
                    disabled={disabled}
                  >
                    <option value="true">교차 페이드 (Crossfade) 전환</option>
                    <option value="false">컷 전환 (Fast Cut)</option>
                  </select>
                </div>

                {/* Crossfade Duration Select (only if useCrossfade is true) */}
                {useCrossfade && (
                  <div className="animate-slide-up">
                    <label
                      htmlFor="crossfade-duration-select"
                      className="block text-[0.72rem] font-semibold text-[var(--color-txt-secondary)] uppercase tracking-wider mb-2"
                    >
                      교차 페이드 시간 (초)
                    </label>
                    <select
                      id="crossfade-duration-select"
                      className="select-field"
                      value={crossfadeDuration}
                      onChange={e => setCrossfadeDuration(Number(e.target.value))}
                      disabled={disabled}
                    >
                      <option value={0.2}>0.2초 (빠른 전환)</option>
                      <option value={0.4}>0.4초</option>
                      <option value={0.6}>0.6초 (기본/권장)</option>
                      <option value={0.8}>0.8초</option>
                      <option value={1.0}>1.0초 (부드러운 전환)</option>
                    </select>
                  </div>
                )}
              </div>
            )}
          </div>
        </div>

        {/* Submit */}
        <div className="px-6 pb-6 sm:px-7 sm:pb-7">
          <button
            type="submit"
            className="btn-accent w-full text-[1.02rem]"
            disabled={disabled || !topic.trim() || (genMode === 'manual' && !story.trim())}
          >
            {disabled ? (
              <>
                <span className="spinner" />
                생성 중...
              </>
            ) : (
              <>🚀 영상 생성 시작</>
            )}
          </button>
        </div>
      </div>
    </form>
  );
}
