import { useState, useCallback, useRef } from 'react';
import { GenerateRequest, SSEEvent, PipelineState, JobStep, ScriptData } from '../types';

const INITIAL_STATE: PipelineState = {
  status: 'idle',
  events: [],
  progress: 0,
  currentStep: null,
  currentMessage: '',
  resultUrl: null,
  error: null,
  scriptData: null,
  lastRequest: null,
};

export function useVideoGeneration() {
  const [state, setState] = useState<PipelineState>(INITIAL_STATE);
  const abortRef = useRef<AbortController | null>(null);

  const startGeneration = useCallback(async (
    request: GenerateRequest,
    endpoint: string = '/api/generate/stream',
  ) => {
    // Abort any in-flight request
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    setState({
      ...INITIAL_STATE,
      status: 'generating',
      currentMessage: '🚀 파이프라인을 시작합니다...',
      currentStep: 'queued',
      lastRequest: request,
    });

    try {
      const response = await fetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(request),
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
            const event: SSEEvent = JSON.parse(line.slice(6));

            setState(prev => {
              const newStatus: PipelineState['status'] =
                event.step === 'completed' ? 'completed' :
                event.step === 'failed' ? 'error' :
                'generating';

              // Try to extract script data from early events
              let scriptData = prev.scriptData;
              if (event.step === 'script' && event.data) {
                scriptData = event.data as ScriptData;
              } else if (event.step === 'images' && event.data && event.data.images && scriptData) {
                const images = event.data.images as string[];
                scriptData = {
                  ...scriptData,
                  scenes: scriptData.scenes.map((scene, idx) => ({
                    ...scene,
                    imageUrl: images[idx] || undefined,
                  })),
                };
              }

              return {
                ...prev,
                status: newStatus,
                events: [...prev.events, event],
                progress: event.progress,
                currentStep: event.step as JobStep,
                currentMessage: event.message,
                resultUrl: event.result_url || prev.resultUrl,
                error: event.error || prev.error,
                scriptData,
              };
            });

            if (event.step === 'failed' && event.error === '원작 정보 부족') {
              setTimeout(() => {
                const proceed = window.confirm('원작 정보 부족 - 입력하신 주제에 대한 원작 도서나 역사적 사실을 찾지 못했습니다. 그래도 일반 AI 창작 모드로 영상을 생성하시겠습니까?');
                if (proceed) {
                  startGeneration({
                    ...request,
                    bypass_validation: true,
                  }, endpoint);
                } else {
                  reset();
                }
              }, 100);
            }
          } catch {
            // skip malformed JSON lines
          }
        }
      }
    } catch (err: any) {
      if (err.name === 'AbortError') return; // User cancelled

      setState(prev => ({
        ...prev,
        status: 'error',
        error: err.message || '알 수 없는 오류',
        currentMessage: `❌ ${err.message || '오류 발생'}`,
      }));
    }
  }, []);

  const reset = useCallback(() => {
    abortRef.current?.abort();
    setState(INITIAL_STATE);
  }, []);

  return { state, startGeneration, reset };
}
