import { useState } from 'react';
import { ManualScene, ManualSelection } from '../types';

interface Props {
  scenes: ManualScene[];
  onRender: (selections: ManualSelection[]) => void;
  disabled?: boolean;
}

/**
 * Manual mode scene picker: shown after phase 1 (images ready). The user checks
 * which scenes to animate (image-to-video); each selected scene reveals an
 * editable motion-prompt field pre-filled with the auto-suggested prompt. The
 * "영상 생성 시작" button triggers phase 2 with the selections.
 */
export default function ManualSceneSelect({ scenes, onRender, disabled }: Props) {
  const [selected, setSelected] = useState<Record<number, boolean>>({});
  const [prompts, setPrompts] = useState<Record<number, string>>({});

  const toggle = (scene: ManualScene) => {
    const n = scene.scene_number;
    setSelected(prev => ({ ...prev, [n]: !prev[n] }));
    setPrompts(prev => (prev[n] === undefined ? { ...prev, [n]: scene.suggested_motion_prompt } : prev));
  };

  const selectedCount = Object.values(selected).filter(Boolean).length;

  const handleRender = () => {
    const selections: ManualSelection[] = scenes
      .filter(s => selected[s.scene_number])
      .map(s => ({ scene_number: s.scene_number, motion_prompt: prompts[s.scene_number] ?? s.suggested_motion_prompt }));
    onRender(selections);
  };

  return (
    <div className="glass p-6 sm:p-7 flex flex-col gap-5 animate-slide-up">
      <div className="flex items-center gap-2">
        <span className="text-2xl">🎞️</span>
        <h2 className="text-lg font-bold text-gradient">움직일 장면 선택</h2>
        <span className="ml-auto text-[0.65rem] px-2 py-1 rounded-full bg-white/5 text-[var(--color-txt-muted)]">
          {selectedCount}개 선택됨
        </span>
      </div>
      <p className="text-xs text-[var(--color-txt-secondary)] leading-relaxed">
        애니메이션(image-to-video)을 적용할 장면을 고르세요. 선택하지 않은 장면은 기존 정지 이미지로 만들어집니다.
        선택한 장면의 움직임 설명은 필요하면 직접 수정할 수 있습니다.
      </p>

      <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
        {scenes.map(scene => {
          const isOn = !!selected[scene.scene_number];
          return (
            <div key={scene.scene_number} className="flex flex-col gap-2">
              <button
                onClick={() => toggle(scene)}
                className={`relative aspect-[9/16] rounded-xl overflow-hidden border-2 transition cursor-pointer ${isOn ? 'border-[var(--color-accent)] shadow-[0_0_0_2px_var(--color-accent-glow)]' : 'border-white/10 hover:border-white/25'}`}
              >
                <img src={scene.image_url} alt={`장면 ${scene.scene_number}`} className="w-full h-full object-cover" />
                <span className="absolute top-1.5 left-1.5 text-[0.6rem] font-bold px-1.5 py-0.5 rounded bg-black/60 text-white">
                  #{scene.scene_number}
                </span>
                {isOn && (
                  <span className="absolute top-1.5 right-1.5 w-5 h-5 rounded-full bg-[var(--color-accent)] text-white text-[0.7rem] flex items-center justify-center">✓</span>
                )}
                {isOn && (
                  <span className="absolute bottom-0 inset-x-0 text-[0.6rem] font-semibold text-center py-1 bg-[var(--color-accent)]/80 text-white">
                    🎬 움직임 적용
                  </span>
                )}
              </button>
              {isOn && (
                <textarea
                  value={prompts[scene.scene_number] ?? scene.suggested_motion_prompt}
                  onChange={e => setPrompts(prev => ({ ...prev, [scene.scene_number]: e.target.value }))}
                  className="input-field text-[0.68rem] min-h-[54px] resize-y leading-snug"
                  placeholder="움직임 설명 (예: 바람에 수염이 흔들림)"
                />
              )}
            </div>
          );
        })}
      </div>

      <button
        onClick={handleRender}
        disabled={disabled}
        className="btn-accent py-3 text-sm cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
      >
        🎬 영상 생성 시작 {selectedCount > 0 ? `(${selectedCount}개 장면 움직임)` : '(움직임 없이)'}
      </button>
    </div>
  );
}
