import React, { useRef, useEffect } from 'react';
import { PipelineState, PIPELINE_STEPS, STEP_META } from '../types';

interface Props {
  state: PipelineState;
}

export default function ProgressTracker({ state }: Props) {
  const logEndRef = useRef<HTMLDivElement | null>(null);

  // Auto scroll event log to bottom
  useEffect(() => {
    logEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [state.events]);

  if (state.status === 'idle') return null;

  const currentStepIdx = PIPELINE_STEPS.indexOf(state.currentStep || 'queued');

  return (
    <div className="flex flex-col gap-6 animate-slide-up">
      {/* Progress Card */}
      <div className="glass p-6 sm:p-7">
        <div className="flex justify-between items-center mb-3">
          <span className="text-xs font-semibold uppercase tracking-wider text-[var(--color-txt-secondary)]">
            전체 진행 상황
          </span>
          <span className="text-sm font-bold text-[var(--color-accent-light)]">
            {Math.round(state.progress)}%
          </span>
        </div>

        {/* Progress Bar */}
        <div className="progress-track mb-6">
          <div
            className="progress-fill"
            style={{ width: `${state.progress}%` }}
          />
        </div>

        {/* Step Indicators */}
        <div className="grid grid-cols-4 gap-2 mb-6">
          {PIPELINE_STEPS.map((step, idx) => {
            const meta = STEP_META[step];
            const isCompleted = state.status === 'completed';
            const isDone = isCompleted || idx < currentStepIdx;
            const isActive = !isCompleted && idx === currentStepIdx;

            return (
              <div
                key={step}
                className={`flex flex-col items-center gap-2 p-2.5 rounded-xl border transition-all duration-300 ${
                  isActive
                    ? 'bg-[var(--color-bg-glass-hover)] border-[var(--color-border-glow)] opacity-100 shadow-[0_0_15px_rgba(108,92,231,0.25)] animate-pulse'
                    : isDone
                    ? 'border-transparent opacity-100 text-[var(--color-ok)]'
                    : 'border-transparent opacity-40'
                }`}
              >
                <div className="text-xl sm:text-2xl">
                  {isDone ? '✅' : meta.icon}
                </div>
                <span className="text-[0.7rem] font-bold text-center leading-tight">
                  {meta.label}
                </span>
              </div>
            );
          })}
        </div>

        {/* Status Message */}
        <div className="text-center py-3.5 px-4 mb-5 bg-[var(--color-bg-glass)] rounded-xl border border-[var(--color-border)]">
          <p className="text-sm font-medium leading-relaxed">
            {state.currentMessage}
          </p>
        </div>

        {/* Real-time Event Log */}
        <div className="flex flex-col gap-2 max-h-40 overflow-y-auto pr-1">
          {state.events.map((event, idx) => {
            const meta = STEP_META[event.step];
            return (
              <div
                key={idx}
                className="flex items-start gap-2.5 p-2.5 rounded-lg bg-[var(--color-bg-glass)] text-[0.8rem] animate-[fade-in_250ms_ease-out]"
              >
                <span className="text-base select-none">{meta?.icon || '⚙️'}</span>
                <div className="flex-1 text-[var(--color-txt-secondary)] leading-relaxed">
                  {event.message}
                </div>
              </div>
            );
          })}
          <div ref={logEndRef} />
        </div>
      </div>

      {/* Script & Prompt Render Container */}
      {state.scriptData && (
        <div className="glass p-6 sm:p-7 flex flex-col gap-5">
          <div className="flex flex-col gap-3">
            <div>
              <span className="text-xs font-semibold uppercase tracking-wider text-[var(--color-txt-secondary)] block mb-1">
                생성된 대본 구조
              </span>
              <h3 className="text-base font-bold text-gradient">
                {state.scriptData.title}
              </h3>
            </div>
            {state.scriptData.character_sheet && (
              <div className="p-3.5 rounded-lg bg-[var(--color-bg-glass)] border border-[var(--color-border)] text-xs text-[var(--color-txt-secondary)] flex flex-col gap-1.5">
                <span className="font-bold text-[var(--color-primary)]">👤 Character Design Sheet (인물 일관성 가이드):</span>
                <p className="italic leading-relaxed">{state.scriptData.character_sheet}</p>
              </div>
            )}
          </div>

          <div className="flex flex-col gap-4">
            {state.scriptData.scenes.map((scene, idx) => (
              <div
                key={scene.scene_number}
                className="p-4 rounded-xl bg-[var(--color-bg-glass)] border border-[var(--color-border)] flex flex-col sm:flex-row gap-4"
              >
                {/* Scene Image Preview */}
                <div className="w-full sm:w-28 aspect-[9/16] bg-black/40 rounded-lg flex-shrink-0 flex items-center justify-center overflow-hidden border border-[var(--color-border)] relative">
                  {scene.imageUrl ? (
                    <img
                      src={scene.imageUrl}
                      alt={`Scene ${scene.scene_number}`}
                      className="w-full h-full object-cover"
                    />
                  ) : (
                    <div className="flex flex-col items-center gap-1">
                      <span className="text-lg">🎨</span>
                      <span className="text-[0.62rem] text-[var(--color-txt-muted)] text-center px-2">
                        {state.currentStep === 'script' ? '대기 중' : '생성 중...'}
                      </span>
                    </div>
                  )}
                  <span className="absolute top-2 left-2 text-[0.68rem] font-bold bg-black/60 text-white/90 px-1.5 py-0.5 rounded">
                    #{idx + 1}
                  </span>
                </div>

                {/* Scene Content */}
                <div className="flex-1 flex flex-col gap-2.5">
                  <div>
                    <span className="text-[0.68rem] font-bold text-[var(--color-accent-light)] uppercase tracking-wider block mb-1">
                      🎙️ 나레이션 (자막 연동)
                    </span>
                    <p className="text-sm font-medium leading-relaxed text-[var(--color-txt)] whitespace-pre-wrap">
                      {scene.narration ? (
                        scene.narration.split(/\*\*([^*\n]+)\*\*/g).map((part, index) => {
                          if (index % 2 === 1) {
                            return (
                              <strong key={index} className="text-[var(--color-accent-light)] font-bold">
                                {part}
                              </strong>
                            );
                          }
                          return part;
                        })
                      ) : null}
                    </p>
                  </div>

                  <div>
                    <span className="text-[0.68rem] font-bold text-[var(--color-txt-secondary)] uppercase tracking-wider block mb-1">
                      💡 이미지 프롬프트
                    </span>
                    <p className="text-xs leading-relaxed text-[var(--color-txt-secondary)] bg-black/20 p-2.5 rounded-lg border border-white/[0.02] italic">
                      "{scene.image_prompt}"
                    </p>
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
