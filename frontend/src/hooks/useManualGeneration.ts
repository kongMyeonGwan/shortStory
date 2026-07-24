import { useState, useCallback, useRef } from 'react';
import { GenerateRequest, SSEEvent, ManualState, ManualScene, ManualSelection } from '../types';

const INITIAL: ManualState = {
  phase: 'idle',
  jobId: null,
  title: null,
  scenes: [],
  progress: 0,
  currentMessage: '',
  resultUrl: null,
  error: null,
};

/**
 * Two-phase manual (semi-auto) image-to-video flow:
 *  - startImages(request): POST /api/generate/manual/images (SSE). Pauses at
 *    phase 'selecting' with the generated scene images.
 *  - startRender(selections): POST /api/generate/manual/render (SSE). Animates
 *    the chosen scenes and renders the final video.
 * Reuses the same SSE-over-fetch parsing pattern as useVideoGeneration.
 */
export function useManualGeneration() {
  const [state, setState] = useState<ManualState>(INITIAL);
  const abortRef = useRef<AbortController | null>(null);

  const streamSSE = useCallback(async (
    url: string,
    body: unknown,
    onEvent: (event: SSEEvent) => void,
  ) => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    const response = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal: controller.signal,
    });
    if (!response.ok) {
      const text = await response.text().catch(() => '');
      throw new Error(`서버 오류 (${response.status}): ${text.slice(0, 200)}`);
    }
    const reader = response.body?.getReader();
    if (!reader) throw new Error('응답 스트림을 열 수 없습니다');
    const decoder = new TextDecoder();
    let buffer = '';
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split('\n');
      buffer = lines.pop() || '';
      for (const line of lines) {
        if (!line.startsWith('data: ')) continue;
        try {
          onEvent(JSON.parse(line.slice(6)) as SSEEvent);
        } catch {
          /* skip malformed */
        }
      }
    }
  }, []);

  const startImages = useCallback(async (request: GenerateRequest) => {
    setState({ ...INITIAL, phase: 'images', currentMessage: '🚀 대본과 이미지를 생성합니다...' });
    try {
      await streamSSE('/api/generate/manual/images', request, (event) => {
        setState(prev => {
          if (event.step === 'failed') {
            return { ...prev, phase: 'error', error: event.error || '오류', currentMessage: event.message };
          }
          const awaiting = event.data?.phase === 'awaiting_selection';
          return {
            ...prev,
            phase: awaiting ? 'selecting' : 'images',
            jobId: event.data?.job_id ?? prev.jobId,
            title: event.data?.title ?? prev.title,
            scenes: (event.data?.scenes as ManualScene[]) ?? prev.scenes,
            progress: event.progress,
            currentMessage: event.message,
          };
        });
      });
    } catch (err: any) {
      if (err.name === 'AbortError') return;
      setState(prev => ({ ...prev, phase: 'error', error: err.message, currentMessage: `❌ ${err.message}` }));
    }
  }, [streamSSE]);

  const startRender = useCallback(async (selections: ManualSelection[]) => {
    const jobId = state.jobId;
    if (!jobId) return;
    setState(prev => ({ ...prev, phase: 'rendering', currentMessage: '🎬 최종 영상을 생성합니다...' }));
    try {
      await streamSSE('/api/generate/manual/render', { job_id: jobId, selections }, (event) => {
        setState(prev => ({
          ...prev,
          phase: event.step === 'completed' ? 'completed' : event.step === 'failed' ? 'error' : 'rendering',
          progress: event.progress,
          currentMessage: event.message,
          resultUrl: event.result_url || prev.resultUrl,
          error: event.error || prev.error,
        }));
      });
    } catch (err: any) {
      if (err.name === 'AbortError') return;
      setState(prev => ({ ...prev, phase: 'error', error: err.message, currentMessage: `❌ ${err.message}` }));
    }
  }, [streamSSE, state.jobId]);

  const reset = useCallback(() => {
    abortRef.current?.abort();
    setState(INITIAL);
  }, []);

  return { state, startImages, startRender, reset };
}
