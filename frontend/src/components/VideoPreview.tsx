import React from 'react';

interface Props {
  resultUrl: string;
  onReset: () => void;
}

export default function VideoPreview({ resultUrl, onReset }: Props) {
  return (
    <div className="flex flex-col gap-6 animate-slide-up">
      <div className="glass p-6 sm:p-7 flex flex-col items-center">
        <div className="text-center mb-6">
          <h2 className="text-base sm:text-lg font-bold text-gradient mb-1">
            🎉 숏폼 영상이 완성되었습니다!
          </h2>
          <p className="text-xs text-[var(--color-txt-secondary)]">
            아래 플레이어에서 결과물을 확인하고 다운로드하세요.
          </p>
        </div>

        {/* Premium Mobile Frame Overlay */}
        <div className="relative w-full max-w-[280px] sm:max-w-[300px] aspect-[9/16] rounded-3xl p-3 bg-neutral-900 border-4 border-neutral-800 shadow-[0_24px_50px_rgba(0,0,0,0.6),0_0_0_1px_rgba(255,255,255,0.05)] mb-6 overflow-hidden">
          {/* Speaker ear piece slot */}
          <div className="absolute top-0 left-1/2 -translate-x-1/2 w-20 h-4 bg-neutral-950 rounded-b-xl z-20 flex items-center justify-center">
            <div className="w-8 h-1 bg-neutral-700 rounded-full" />
          </div>

          <video
            className="w-full h-full object-cover rounded-2xl bg-black"
            src={resultUrl}
            controls
            autoPlay
            playsInline
            loop
          />
        </div>

        {/* Action buttons */}
        <div className="flex flex-col sm:flex-row gap-3 w-full sm:justify-center">
          <a
            href={resultUrl}
            download="ai_shortform_video.mp4"
            className="btn-accent text-sm py-3 px-6 text-center"
          >
            📥 MP4 다운로드
          </a>
          <button
            onClick={onReset}
            className="btn-ghost text-sm py-3 px-6 flex items-center justify-center"
          >
            🔄 새 영상 만들기
          </button>
        </div>
      </div>
    </div>
  );
}
