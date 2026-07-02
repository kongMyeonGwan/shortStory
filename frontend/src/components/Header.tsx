export default function Header() {
  return (
    <header className="pt-6 pb-4 sm:pt-8 sm:pb-6">
      <div className="flex items-center justify-between">
        {/* Logo */}
        <div className="flex items-center gap-3.5">
          <span className="text-3xl drop-shadow-[0_0_12px_rgba(108,92,231,0.4)]">
            🎬
          </span>
          <div>
            <h1 className="text-gradient text-lg sm:text-xl font-extrabold tracking-tight leading-tight">
              AI Shorts Studio
            </h1>
            <p className="text-xs text-[var(--color-txt-muted)] mt-0.5">
              주제 하나로 숏폼 영상을 자동 생성
            </p>
          </div>
        </div>

        {/* Badge */}
        <span className="text-[0.65rem] font-semibold uppercase tracking-wider px-2.5 py-1 rounded-md bg-[var(--color-bg-glass)] border border-[var(--color-border)] text-[var(--color-txt-secondary)]">
          Beta
        </span>
      </div>
    </header>
  );
}
