/* ═══════════════════════════════════════════════════════════════
   Type definitions for the AI Short-form Video Pipeline UI
   ═══════════════════════════════════════════════════════════════ */

export interface GenerateRequest {
  topic: string;
  language: string;
  duration_seconds: number;
  voice_id?: string;
  bgm_name?: string;
  use_crossfade?: boolean;
  crossfade_duration?: number;
  visual_style?: string;
  voice_speed_factor?: number;
  bypass_validation?: boolean;
  story?: string;
  story_profile?: string;
  manual_verbatim?: boolean;
}

export type JobStep =
  | 'queued'
  | 'script'
  | 'images'
  | 'tts'
  | 'render'
  | 'completed'
  | 'failed';

export interface SSEEvent {
  step: JobStep;
  progress: number;
  message: string;
  result_url?: string;
  error?: string;
  data?: any;
}

export interface ScriptScene {
  scene_number: number;
  narration: string;
  image_prompt: string;
  duration_hint?: number;
  imageUrl?: string;
}

export interface ScriptData {
  title: string;
  character_sheet?: string;
  scenes: ScriptScene[];
}

export interface PipelineState {
  status: 'idle' | 'generating' | 'completed' | 'error';
  events: SSEEvent[];
  progress: number;
  currentStep: JobStep | null;
  currentMessage: string;
  resultUrl: string | null;
  error: string | null;
  scriptData: ScriptData | null;
  lastRequest: GenerateRequest | null;
}

/* Manual (semi-auto) image-to-video mode */
export interface ManualScene {
  scene_number: number;
  narration: string;
  image_url: string;
  image_path: string;
  suggested_motion_prompt: string;
}

export interface ManualSelection {
  scene_number: number;
  motion_prompt?: string;
}

export type ManualPhase =
  | 'idle'          // before starting
  | 'images'        // phase 1 running (script + images)
  | 'selecting'     // paused: user picks scenes to animate
  | 'rendering'     // phase 2 running (animate + render)
  | 'completed'
  | 'error';

export interface ManualState {
  phase: ManualPhase;
  jobId: string | null;
  title: string | null;
  scenes: ManualScene[];
  progress: number;
  currentMessage: string;
  resultUrl: string | null;
  error: string | null;
}

/* Pipeline step metadata */
export const PIPELINE_STEPS: JobStep[] = ['script', 'images', 'tts', 'render'];

export const STEP_META: Record<JobStep, { label: string; icon: string; desc: string }> = {
  queued:    { label: '대기 중',       icon: '⏳', desc: '파이프라인 준비 중' },
  script:    { label: '대본 생성',     icon: '📝', desc: 'AI가 대본을 작성합니다' },
  images:    { label: '이미지 생성',   icon: '🎨', desc: '장면 이미지를 그립니다' },
  tts:       { label: '음성 합성',     icon: '🎙️', desc: '나레이션을 녹음합니다' },
  render:    { label: '영상 렌더링',   icon: '🎬', desc: 'FFmpeg 영상 합성' },
  completed: { label: '완료',          icon: '✅', desc: '영상이 완성되었습니다' },
  failed:    { label: '실패',          icon: '❌', desc: '오류가 발생했습니다' },
};

export const LANGUAGE_OPTIONS = [
  { value: 'ko', label: '🇰🇷 한국어', short: 'KO' },
  { value: 'en', label: '🇺🇸 English', short: 'EN' },
  { value: 'ja', label: '🇯🇵 日本語',  short: 'JA' },
  { value: 'zh', label: '🇨🇳 中文',    short: 'ZH' },
];

export const DURATION_OPTIONS = [
  { value: 20,  label: '20초 (테스트)' },
  { value: 30,  label: '30초 (테스트)' },
  { value: 60,  label: '60초 (1분)' },
  { value: 70,  label: '70초' },
  { value: 80,  label: '80초' },
  { value: 90,  label: '90초 (1분 30초)' },
  { value: 120, label: '2분' },
  { value: 180, label: '3분' },
  { value: 300, label: '5분' },
  { value: 600, label: '10분' },
  { value: 900, label: '15분' },
];

/* Longform durations (minutes → seconds). Separate from shortform options. */
export const LONGFORM_DURATION_OPTIONS = [
  { value: 180,  label: '3분 (빠른 테스트)' },
  { value: 600,  label: '10분' },
  { value: 1200, label: '20분' },
  { value: 1800, label: '30분' },
  { value: 3600, label: '1시간' },
  { value: 7200, label: '2시간' },
];
