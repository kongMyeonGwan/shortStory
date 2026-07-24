import { useState, useEffect } from 'react';
import { GenerateRequest, LONGFORM_DURATION_OPTIONS } from '../types';

interface Props {
  onSubmit: (request: GenerateRequest) => void;
  disabled: boolean;
}

interface VoiceOption { id: string; name: string; }
interface StyleOption { id: string; name: string; category: string; is_animation: boolean; }

/**
 * Longform input form — separate from the shortform TopicInput. Collects a topic
 * (AI-generated) OR a long pasted story, a minutes-scale duration, voice, style,
 * and BGM. Reuses the shared design-system classes (.glass, .input-field, ...).
 */
export default function LongformInput({ onSubmit, disabled }: Props) {
  const [genMode, setGenMode] = useState<'auto' | 'manual'>('auto');
  const [topic, setTopic] = useState('');
  const [story, setStory] = useState('');
  const [duration, setDuration] = useState(600);
  const [voiceId, setVoiceId] = useState('');
  const [visualStyle, setVisualStyle] = useState('storybook');
  const [bgmName, setBgmName] = useState('none');
  const [voiceSpeedFactor, setVoiceSpeedFactor] = useState(1.0);

  const [voices, setVoices] = useState<VoiceOption[]>([]);
  const [styleOptions, setStyleOptions] = useState<StyleOption[]>([]);
  const [bgmOptions, setBgmOptions] = useState<{ id: string; name: string }[]>([
    { id: 'none', name: '없음' },
    { id: 'moonlight', name: 'Moonlight Sonata' },
    { id: 'window-seat-daydream', name: 'Window Seat Daydream' },
  ]);

  useEffect(() => {
    fetch('/api/generate/voices').then(r => r.json())
      .then(d => { if (d.voices?.length) setVoices(d.voices); }).catch(() => {});
    fetch('/api/generate/styles').then(r => r.json())
      .then(d => { if (d.styles?.length) setStyleOptions(d.styles); }).catch(() => {});
    fetch('/api/generate/bgms').then(r => r.json())
      .then(d => { if (d.bgms?.length) setBgmOptions([{ id: 'none', name: '없음' }, ...d.bgms]); })
      .catch(() => {});
  }, []);

  const handleSubmit = () => {
    if (genMode === 'auto' && !topic.trim()) return;
    if (genMode === 'manual' && !story.trim()) return;
    const request: GenerateRequest = {
      topic: topic.trim() || (story.trim().slice(0, 40) || '롱폼 이야기'),
      language: 'ko',
      duration_seconds: duration,
      bgm_name: bgmName,
      use_crossfade: false,
      visual_style: visualStyle,
      voice_speed_factor: voiceSpeedFactor,
      ...(genMode === 'manual' ? { story: story.trim(), manual_verbatim: false } : {}),
      ...(voiceId ? { voice_id: voiceId } : {}),
    };
    onSubmit(request);
  };

  const grouped = styleOptions.reduce<Record<string, StyleOption[]>>((acc, s) => {
    (acc[s.category] ||= []).push(s);
    return acc;
  }, {});

  return (
    <div className="glass p-6 sm:p-7 flex flex-col gap-5 animate-slide-up">
      <div className="flex items-center gap-2">
        <span className="text-2xl">🎬</span>
        <h2 className="text-lg font-bold text-gradient">롱폼 영상 만들기</h2>
        <span className="ml-auto text-[0.65rem] px-2 py-1 rounded-full bg-white/5 text-[var(--color-txt-muted)]">
          가로 16:9 · 오디오 서사
        </span>
      </div>

      {/* auto vs manual */}
      <div className="flex gap-2">
        <button
          onClick={() => setGenMode('auto')}
          className={`flex-1 text-xs py-2 rounded-lg cursor-pointer transition ${genMode === 'auto' ? 'btn-accent' : 'btn-ghost'}`}
        >✨ 주제로 AI 생성</button>
        <button
          onClick={() => setGenMode('manual')}
          className={`flex-1 text-xs py-2 rounded-lg cursor-pointer transition ${genMode === 'manual' ? 'btn-accent' : 'btn-ghost'}`}
        >📖 내 이야기 붙여넣기</button>
      </div>

      {genMode === 'auto' ? (
        <div className="flex flex-col gap-1.5">
          <label className="text-xs text-[var(--color-txt-secondary)]">주제</label>
          <input
            className="input-field"
            placeholder="예: 계모에게 시집간 복래 이야기"
            value={topic}
            onChange={e => setTopic(e.target.value)}
          />
        </div>
      ) : (
        <div className="flex flex-col gap-1.5">
          <label className="text-xs text-[var(--color-txt-secondary)]">이야기 원문 (길게 붙여넣기)</label>
          <textarea
            className="input-field min-h-[160px] resize-y"
            placeholder="레퍼런스 영상의 자막/대본이나 직접 쓴 긴 이야기를 여기에 붙여넣으세요."
            value={story}
            onChange={e => setStory(e.target.value)}
          />
        </div>
      )}

      <div className="grid grid-cols-2 gap-3">
        <div className="flex flex-col gap-1.5">
          <label className="text-xs text-[var(--color-txt-secondary)]">길이</label>
          <select className="select-field" value={duration} onChange={e => setDuration(Number(e.target.value))}>
            {LONGFORM_DURATION_OPTIONS.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
          </select>
        </div>
        <div className="flex flex-col gap-1.5">
          <label className="text-xs text-[var(--color-txt-secondary)]">비주얼 스타일</label>
          <select className="select-field" value={visualStyle} onChange={e => setVisualStyle(e.target.value)}>
            {Object.keys(grouped).length === 0 && <option value="storybook">Storybook</option>}
            {Object.entries(grouped).map(([cat, opts]) => (
              <optgroup key={cat} label={cat}>
                {opts.map(o => <option key={o.id} value={o.id}>{o.name}</option>)}
              </optgroup>
            ))}
          </select>
        </div>
        <div className="flex flex-col gap-1.5">
          <label className="text-xs text-[var(--color-txt-secondary)]">성우</label>
          <select className="select-field" value={voiceId} onChange={e => setVoiceId(e.target.value)}>
            <option value="">기본 성우</option>
            {voices.map(v => <option key={v.id} value={v.id}>{v.name}</option>)}
          </select>
        </div>
        <div className="flex flex-col gap-1.5">
          <label className="text-xs text-[var(--color-txt-secondary)]">배경음악</label>
          <select className="select-field" value={bgmName} onChange={e => setBgmName(e.target.value)}>
            {bgmOptions.map(b => <option key={b.id} value={b.id}>{b.name}</option>)}
          </select>
        </div>
      </div>

      <div className="flex flex-col gap-1.5">
        <label className="text-xs text-[var(--color-txt-secondary)]">
          내레이션 속도 <span className="text-[var(--color-txt-muted)]">({voiceSpeedFactor.toFixed(1)}x)</span>
        </label>
        <input type="range" min={0.8} max={1.5} step={0.1} value={voiceSpeedFactor}
          onChange={e => setVoiceSpeedFactor(Number(e.target.value))} className="w-full accent-[var(--color-accent)]" />
      </div>

      <p className="text-[0.68rem] text-[var(--color-txt-muted)] leading-relaxed">
        ⏱️ 롱폼은 길이에 비례해 생성 시간이 오래 걸립니다. 이미지는 장면 전체에 걸쳐 소수만 생성해
        재사용하며, 세로 숏폼과는 완전히 별개로 처리됩니다.
      </p>

      <button
        onClick={handleSubmit}
        disabled={disabled || (genMode === 'auto' ? !topic.trim() : !story.trim())}
        className="btn-accent py-3 text-sm cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
      >🎬 롱폼 영상 생성하기</button>
    </div>
  );
}
