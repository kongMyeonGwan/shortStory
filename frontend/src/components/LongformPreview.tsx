interface Props {
  resultUrl: string;
  onReset: () => void;
}

/**
 * Longform result preview — a horizontal 16:9 player (contrast with the shortform
 * VideoPreview, which is a vertical 9:16 phone frame). Non-looping, download as a
 * longform-named file.
 */
export default function LongformPreview({ resultUrl, onReset }: Props) {
  return (
    <div className="flex flex-col gap-6 animate-slide-up">
      <div className="glass p-6 sm:p-7 flex flex-col items-center">
        <div className="text-center mb-6">
          <h2 className="text-base sm:text-lg font-bold text-gradient mb-1">
            🎉 롱폼 영상이 완성되었습니다!
          </h2>
          <p className="text-xs text-[var(--color-txt-secondary)]">
            아래 플레이어에서 결과물을 확인하고 다운로드하세요.
          </p>
        </div>

        {/* Landscape 16:9 frame */}
        <div className="relative w-full aspect-video rounded-2xl p-2 bg-neutral-900 border-2 border-neutral-800 shadow-[0_24px_50px_rgba(0,0,0,0.6),0_0_0_1px_rgba(255,255,255,0.05)] mb-6 overflow-hidden">
          <video
            className="w-full h-full object-contain rounded-xl bg-black"
            src={resultUrl}
            controls
            playsInline
          />
        </div>

        <div className="flex flex-col sm:flex-row gap-3 w-full sm:justify-center">
          <a
            href={resultUrl}
            download="ai_longform_video.mp4"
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
