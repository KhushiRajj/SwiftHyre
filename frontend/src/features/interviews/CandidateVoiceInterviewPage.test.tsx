import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { vi } from 'vitest';

const mockState = vi.hoisted(() => ({
  connectConfigs: [] as Array<{ model: string; config: Record<string, unknown>; callbacks: Record<string, (arg: unknown) => void> }>,
  connection: {
    sendRealtimeInput: vi.fn(),
    sendClientContent: vi.fn(),
    close: vi.fn(),
  },
  audioProcessHandler: null as ((event: { inputBuffer: { getChannelData: (ch: number) => Float32Array } }) => void) | null,
  audioSources: [] as Array<{ stop: ReturnType<typeof vi.fn>; disconnect: ReturnType<typeof vi.fn>; start: ReturnType<typeof vi.fn>; onended?: () => void }>,
  trackStop: vi.fn(),
  getUserMediaMock: vi.fn(),
  audioContextState: 'running' as AudioContextState,
  audioResumeMock: vi.fn(),
}));

vi.mock('@google/genai', () => ({
  ActivityHandling: { START_OF_ACTIVITY_INTERRUPTS: 'START_OF_ACTIVITY_INTERRUPTS' },
  StartSensitivity: { START_SENSITIVITY_HIGH: 'START_SENSITIVITY_HIGH', START_SENSITIVITY_LOW: 'START_SENSITIVITY_LOW' },
  EndSensitivity: { END_SENSITIVITY_LOW: 'END_SENSITIVITY_LOW' },
  Modality: { AUDIO: 'AUDIO' },
  GoogleGenAI: class FakeGoogleGenAI {
    live = {
      connect: async (params: { model: string; config: Record<string, unknown>; callbacks: Record<string, (arg: unknown) => void> }) => {
        mockState.connectConfigs.push(params);
        return mockState.connection;
      },
    };
  },
}));

import CandidateVoiceInterviewPage from './CandidateVoiceInterviewPage';
import HRRoundPanel from './HRRoundPanel';

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status < 400,
    status,
    json: async () => body,
  } as Response;
}

describe('CandidateVoiceInterviewPage (Google Meet Voice Call)', () => {
  beforeEach(() => {
    mockState.connectConfigs = [];
    mockState.connection.sendRealtimeInput.mockClear();
    mockState.connection.sendClientContent.mockClear();
    mockState.connection.close.mockClear();
    mockState.audioProcessHandler = null;
    mockState.audioSources = [];
    mockState.trackStop.mockClear();
    mockState.audioContextState = 'running';
    mockState.audioResumeMock.mockClear();
    mockState.getUserMediaMock.mockReset().mockResolvedValue({
      getTracks: () => [{ stop: mockState.trackStop }],
    });

    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: { getUserMedia: mockState.getUserMediaMock },
    });

    class FakeAudioContext {
      currentTime = 0;
      state = mockState.audioContextState;
      destination = {};
      resume = mockState.audioResumeMock.mockImplementation(async () => {
        this.state = 'running';
      });
      createMediaStreamSource() {
        return { connect: vi.fn() };
      }
      createScriptProcessor() {
        return {
          connect: vi.fn(),
          disconnect: vi.fn(),
          set onaudioprocess(fn: typeof mockState.audioProcessHandler) {
            mockState.audioProcessHandler = fn;
          },
          get onaudioprocess() {
            return mockState.audioProcessHandler;
          },
        };
      }
      createGain() {
        return { gain: { value: 0 }, connect: vi.fn() };
      }
      createBuffer(_channels: number, length: number, sampleRate: number) {
        const data = new Float32Array(length);
        return {
          duration: length / sampleRate,
          getChannelData: () => data,
        };
      }
      createBufferSource() {
        const src = {
          buffer: null as unknown,
          connect: vi.fn(),
          disconnect: vi.fn(),
          start: vi.fn(),
          stop: vi.fn(),
          onended: undefined as (() => void) | undefined,
        };
        mockState.audioSources.push(src);
        return src;
      }
      close() {
        return Promise.resolve();
      }
    }

    vi.stubGlobal('AudioContext', FakeAudioContext);
    vi.stubGlobal('scrollTo', vi.fn());
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('renders voice-only Google Meet lobby without listing rigid questions or requesting camera', async () => {
    vi.spyOn(window, 'fetch').mockResolvedValueOnce(
      jsonResponse({
        status: 'invited',
        job_title: 'Full Stack Team Lead',
        company_name: 'Acme Cloud',
        candidate_name: 'Ada Lovelace',
        questions: [{ question: 'Secret rigid question 1?', competency: 'Leadership' }],
      }),
    );

    render(<CandidateVoiceInterviewPage token="tok-1" />);

    expect(await screen.findByRole('heading', { name: /full stack team lead/i })).toBeInTheDocument();
    expect(screen.getByText(/acme cloud/i)).toBeInTheDocument();
    expect(screen.getByText(/voice-only call/i)).toBeInTheDocument();
    expect(screen.queryByText(/secret rigid question 1/i)).not.toBeInTheDocument();
    expect(document.querySelector('video')).toBeNull();
  });

  it('joins two-sided Meet call with 5s silence config, barge-in cutoff, and 5s pause wait', async () => {
    vi.spyOn(window, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : String(input);
      if (url === '/api/hr-interviews/tok-2') {
        return jsonResponse({
          status: 'invited',
          job_title: 'Full Stack Team Lead',
          company_name: 'Acme Cloud',
          candidate_name: 'Ada Lovelace',
          questions: [],
        });
      }
      if (url === '/api/hr-interviews/tok-2/session') {
        return jsonResponse({ token: 'ephemeral-tok', model: 'models/gemini-3.8-live', api_version: 'v1beta' });
      }
      return jsonResponse({}, 404);
    });

    render(<CandidateVoiceInterviewPage token="tok-2" />);

    const consentCheckbox = await screen.findByRole('checkbox');
    fireEvent.click(consentCheckbox);
    fireEvent.click(screen.getByRole('button', { name: /join interview/i }));

    expect(await screen.findByLabelText(/live hr interview call/i)).toBeInTheDocument();
    expect(screen.getByText('SwiftHyre AI HR')).toBeInTheDocument();
    expect(screen.getByText('Ada Lovelace')).toBeInTheDocument();
    expect(document.querySelector('video')).toBeNull();

    // Audio-only getUserMedia (no video)
    expect(mockState.getUserMediaMock).toHaveBeenCalledWith(
      expect.objectContaining({ audio: expect.any(Object) }),
    );
    expect(mockState.getUserMediaMock.mock.calls[0][0].video).toBeUndefined();

    // Gemini Live configured with 5s silence + START_OF_ACTIVITY_INTERRUPTS
    const liveCall = mockState.connectConfigs[0];
    expect(liveCall.config.realtimeInputConfig).toMatchObject({
      activityHandling: 'START_OF_ACTIVITY_INTERRUPTS',
      automaticActivityDetection: expect.objectContaining({
        silenceDurationMs: 5000,
      }),
    });
    expect(mockState.connection.sendClientContent).toHaveBeenCalledTimes(1);

    vi.useFakeTimers();

    // AI HR speaks and plays audio
    const pcmBase64 = btoa('\x00\x00\x00\x00');
    act(() => {
      liveCall.callbacks.onmessage({
        serverContent: {
          outputTranscription: { text: 'Hi Ada, tell me about your Realtime Ledger project.' },
          modelTurn: { parts: [{ inlineData: { data: pcmBase64 } }] },
        },
      });
    });

    expect(mockState.audioSources.length).toBe(1);
    expect(screen.getByText(/realtime ledger project/i)).toBeInTheDocument();

    // User interrupts -> playback stops immediately
    act(() => {
      liveCall.callbacks.onmessage({ serverContent: { interrupted: true } });
    });
    expect(mockState.audioSources[0].stop).toHaveBeenCalled();

    // User speaks and pauses -> 5-second pause wait indicator ticks down and resets on new speech
    act(() => {
      liveCall.callbacks.onmessage({
        serverContent: { inputTranscription: { text: 'I built the event pipeline in Go' } },
      });
    });
    act(() => {
      vi.advanceTimersByTime(1700);
    });
    expect(screen.getByText(/waiting 4s before proceeding/i)).toBeInTheDocument();

    // Resume speaking before 5s expires -> resets timer
    act(() => {
      liveCall.callbacks.onmessage({
        serverContent: { interimInputTranscription: { text: 'and React on the frontend.' } },
      });
    });
    act(() => {
      vi.advanceTimersByTime(400);
    });
    expect(screen.queryByText(/waiting \d+s before proceeding/i)).not.toBeInTheDocument();
  });

  it('supports mute toggle, interactive chat drawer, empty submission guard, and call completion', async () => {
    const fetchMock = vi.spyOn(window, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : String(input);
      if (url === '/api/hr-interviews/tok-3') {
        return jsonResponse({
          status: 'invited',
          job_title: 'Full Stack Team Lead',
          company_name: 'Acme Cloud',
          candidate_name: 'Ada Lovelace',
          questions: [],
        });
      }
      if (url === '/api/hr-interviews/tok-3/session') {
        return jsonResponse({ token: 'ephemeral-tok', model: 'models/gemini-3.8-live', api_version: 'v1beta' });
      }
      if (url === '/api/hr-interviews/tok-3/complete') {
        return jsonResponse({ status: 'completed' });
      }
      return jsonResponse({}, 404);
    });

    render(<CandidateVoiceInterviewPage token="tok-3" />);

    fireEvent.click(await screen.findByRole('checkbox'));
    fireEvent.click(screen.getByRole('button', { name: /join interview/i }));
    await screen.findByLabelText(/live hr interview call/i);

    // Mute sends audioStreamEnd: true
    fireEvent.click(screen.getByRole('button', { name: /mute microphone/i }));
    expect(mockState.connection.sendRealtimeInput).toHaveBeenCalledWith({ audioStreamEnd: true });
    expect(screen.getByRole('button', { name: /unmute microphone/i })).toBeInTheDocument();

    // End call without any candidate turn blocks submission
    fireEvent.click(screen.getByRole('button', { name: /end call/i }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/share at least one response/i);
    expect(fetchMock).not.toHaveBeenCalledWith('/api/hr-interviews/tok-3/complete', expect.anything());

    // Open chat drawer and send typed message
    fireEvent.click(screen.getByRole('button', { name: /toggle transcript and chat/i }));
    const chatInput = screen.getByLabelText(/send a message to the interviewer/i);
    fireEvent.change(chatInput, { target: { value: 'I led a team of four engineers on our billing platform.' } });
    fireEvent.click(screen.getByRole('button', { name: /^send$/i }));

    expect(mockState.connection.sendClientContent).toHaveBeenLastCalledWith({
      turns: [{ role: 'user', parts: [{ text: 'I led a team of four engineers on our billing platform.' }] }],
      turnComplete: true,
    });

    // End call now succeeds and posts conversation
    fireEvent.click(screen.getByRole('button', { name: /end call/i }));
    expect(await screen.findByRole('heading', { name: /thank you for your time/i })).toBeInTheDocument();

    const completeCall = fetchMock.mock.calls.find(([url]) => url === '/api/hr-interviews/tok-3/complete');
    expect(completeCall).toBeDefined();
    const body = JSON.parse(String(completeCall?.[1]?.body));
    expect(body.conversation).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          speaker: 'candidate',
          text: 'I led a team of four engineers on our billing platform.',
        }),
      ]),
    );
  });

  it('cuts off AI HR playback immediately on sustained local speech energy (RMS barge-in)', async () => {
    vi.spyOn(window, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : String(input);
      if (url === '/api/hr-interviews/tok-rms') {
        return jsonResponse({
          status: 'invited',
          job_title: 'Full Stack Team Lead',
          company_name: 'Acme Cloud',
          candidate_name: 'Ada Lovelace',
          questions: [],
        });
      }
      if (url === '/api/hr-interviews/tok-rms/session') {
        return jsonResponse({ token: 'ephemeral-tok', model: 'models/gemini-3.8-live', api_version: 'v1beta' });
      }
      return jsonResponse({}, 404);
    });

    render(<CandidateVoiceInterviewPage token="tok-rms" />);
    fireEvent.click(await screen.findByRole('checkbox'));
    fireEvent.click(screen.getByRole('button', { name: /join interview/i }));
    await screen.findByLabelText(/live hr interview call/i);

    const liveCall = mockState.connectConfigs[0];
    const pcmBase64 = btoa('\x00\x00\x00\x00');
    act(() => {
      liveCall.callbacks.onmessage({
        serverContent: {
          outputTranscription: { text: 'Let me ask about your backend architecture.' },
          modelTurn: { parts: [{ inlineData: { data: pcmBase64 } }] },
        },
      });
    });
    expect(mockState.audioSources.length).toBe(1);
    expect(mockState.audioSources[0].stop).not.toHaveBeenCalled();

    const loudFrame = new Float32Array(256).fill(0.1);
    act(() => {
      for (let i = 0; i < 3; i += 1) {
        mockState.audioProcessHandler?.({ inputBuffer: { getChannelData: () => loudFrame } });
      }
    });

    expect(mockState.audioSources[0].stop).toHaveBeenCalled();
    expect(screen.getByText(/interrupted — listening/i)).toBeInTheDocument();
  });

  it('renders full speaker-labeled conversation in HRRoundPanel when completed', async () => {
    vi.spyOn(window, 'fetch').mockResolvedValueOnce(
      jsonResponse({
        status: 'completed',
        questions: [{ question: 'Walk me through your project.', competency: 'Projects' }],
        conversation: [
          { speaker: 'hr', text: 'Hi Ada, tell me about your Realtime Ledger project.' },
          { speaker: 'candidate', text: 'I built the Go event pipeline and React console.' },
        ],
        answers: [
          {
            question: 'Hi Ada, tell me about your Realtime Ledger project.',
            competency: 'HR conversation',
            candidate_answer: 'I built the Go event pipeline and React console.',
            recruiter_notes: '',
          },
        ],
        result: {
          score: 88,
          summary: 'Clear architecture ownership.',
          recommendation: 'strong_fit',
          criteria: [{ name: 'Ownership', score: 90, evidence: 'Led Go and React delivery.' }],
        },
        review_notice: 'Model-generated job-related evidence summary for recruiter review; not a hiring decision.',
      }),
    );

    render(<HRRoundPanel jobId="job-1" applicationId="app-1" />);

    const summaryToggle = await screen.findByText(/view interview conversation/i);
    expect(summaryToggle).toBeInTheDocument();
    expect(screen.getByText(/AI HR/i)).toBeInTheDocument();
    expect(screen.getByText(/I built the Go event pipeline and React console\./i)).toBeInTheDocument();
  });

  it('preserves subword/punctuation transcription spacing without forced spaces', async () => {
    vi.spyOn(window, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : String(input);
      if (url === '/api/hr-interviews/tok-space') {
        return jsonResponse({ status: 'invited', job_title: 'Lead', company_name: 'Acme', candidate_name: 'Ada', questions: [] });
      }
      if (url === '/api/hr-interviews/tok-space/session') {
        return jsonResponse({ token: 'ephemeral-tok', model: 'models/gemini-3.8-live', api_version: 'v1beta' });
      }
      return jsonResponse({}, 404);
    });

    render(<CandidateVoiceInterviewPage token="tok-space" />);
    fireEvent.click(await screen.findByRole('checkbox'));
    fireEvent.click(screen.getByRole('button', { name: /join interview/i }));
    await screen.findByLabelText(/live hr interview call/i);

    const liveCall = mockState.connectConfigs[0];
    act(() => {
      liveCall.callbacks.onmessage({ serverContent: { outputTranscription: { text: 'Hi Ada' } } });
      liveCall.callbacks.onmessage({ serverContent: { outputTranscription: { text: ', tell me about' } } });
      liveCall.callbacks.onmessage({ serverContent: { outputTranscription: { text: ' Real' } } });
      liveCall.callbacks.onmessage({ serverContent: { outputTranscription: { text: 'time?' } } });
    });

    expect(screen.getByText('Hi Ada, tell me about Realtime?')).toBeInTheDocument();
  });

  it('moves to retryable submit_error state on /complete failure and stops media on unexpected close', async () => {
    let shouldFail = true;
    mockState.audioContextState = 'suspended';
    vi.spyOn(window, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : String(input);
      if (url === '/api/hr-interviews/tok-err') {
        return jsonResponse({ status: 'invited', job_title: 'Lead', company_name: 'Acme', candidate_name: 'Ada', questions: [] });
      }
      if (url === '/api/hr-interviews/tok-err/session') {
        return jsonResponse({ token: 'ephemeral-tok', model: 'models/gemini-3.8-live', api_version: 'v1beta' });
      }
      if (url === '/api/hr-interviews/tok-err/complete') {
        return shouldFail ? jsonResponse({ error: 'Temporary provider outage' }, 503) : jsonResponse({ status: 'completed' });
      }
      return jsonResponse({}, 404);
    });

    render(<CandidateVoiceInterviewPage token="tok-err" />);
    fireEvent.click(await screen.findByRole('checkbox'));
    fireEvent.click(screen.getByRole('button', { name: /join interview/i }));
    await screen.findByLabelText(/live hr interview call/i);

    expect(mockState.audioResumeMock).toHaveBeenCalled();

    const liveCall = mockState.connectConfigs[0];
    act(() => {
      liveCall.callbacks.onmessage({ serverContent: { inputTranscription: { text: 'My project summary.' } } });
    });

    // Click End call when /complete fails -> enters submit_error retry state with disabled mute
    fireEvent.click(screen.getByRole('button', { name: /end call/i }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/temporary provider outage/i);
    expect(screen.getByRole('button', { name: /mute microphone/i })).toBeDisabled();
    const retryBtn = screen.getByRole('button', { name: /retry submission/i });

    // Retry succeeds
    shouldFail = false;
    fireEvent.click(retryBtn);
    expect(await screen.findByRole('heading', { name: /thank you for your time/i })).toBeInTheDocument();
  });

  it('suppresses stale in-flight AI audio after local RMS barge-in and stops mic on unexpected close', async () => {
    vi.spyOn(window, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : String(input);
      if (url === '/api/hr-interviews/tok-barge') {
        return jsonResponse({ status: 'invited', job_title: 'Lead', company_name: 'Acme', candidate_name: 'Ada', questions: [] });
      }
      if (url === '/api/hr-interviews/tok-barge/session') {
        return jsonResponse({ token: 'ephemeral-tok', model: 'models/gemini-3.8-live', api_version: 'v1beta' });
      }
      return jsonResponse({}, 404);
    });

    render(<CandidateVoiceInterviewPage token="tok-barge" />);
    fireEvent.click(await screen.findByRole('checkbox'));
    fireEvent.click(screen.getByRole('button', { name: /join interview/i }));
    await screen.findByLabelText(/live hr interview call/i);

    const liveCall = mockState.connectConfigs[0];
    const pcmBase64 = btoa('\x00\x00\x00\x00');
    act(() => {
      liveCall.callbacks.onmessage({
        serverContent: {
          outputTranscription: { text: 'First part' },
          modelTurn: { parts: [{ inlineData: { data: pcmBase64 } }] },
        },
      });
    });
    expect(mockState.audioSources.length).toBe(1);

    const loudFrame = new Float32Array(256).fill(0.1);
    act(() => {
      for (let i = 0; i < 3; i += 1) {
        mockState.audioProcessHandler?.({ inputBuffer: { getChannelData: () => loudFrame } });
      }
    });
    expect(mockState.audioSources[0].stop).toHaveBeenCalled();

    // In-flight chunk before server sends interrupted must NOT restart playback
    act(() => {
      liveCall.callbacks.onmessage({
        serverContent: {
          outputTranscription: { text: ' trailing tail' },
          modelTurn: { parts: [{ inlineData: { data: pcmBase64 } }] },
        },
      });
    });
    expect(mockState.audioSources.length).toBe(1);

    // Unexpected close stops media tracks
    act(() => {
      liveCall.callbacks.onclose({ code: 1006 });
    });
    expect(mockState.trackStop).toHaveBeenCalled();
  });

  it('clears 5s pause countdown when muted and runs 5s countdown on interim-only speech', async () => {
    vi.spyOn(window, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : String(input);
      if (url === '/api/hr-interviews/tok-pause') {
        return jsonResponse({ status: 'invited', job_title: 'Lead', company_name: 'Acme', candidate_name: 'Ada', questions: [] });
      }
      if (url === '/api/hr-interviews/tok-pause/session') {
        return jsonResponse({ token: 'ephemeral-tok', model: 'models/gemini-3.8-live', api_version: 'v1beta' });
      }
      return jsonResponse({}, 404);
    });

    render(<CandidateVoiceInterviewPage token="tok-pause" />);
    fireEvent.click(await screen.findByRole('checkbox'));
    fireEvent.click(screen.getByRole('button', { name: /join interview/i }));
    await screen.findByLabelText(/live hr interview call/i);

    vi.useFakeTimers();
    const liveCall = mockState.connectConfigs[0];
    act(() => {
      liveCall.callbacks.onmessage({ serverContent: { interimInputTranscription: { text: 'I worked on' } } });
    });
    act(() => {
      vi.advanceTimersByTime(1700);
    });
    expect(screen.getByText(/waiting 4s before proceeding/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /mute microphone/i }));
    expect(screen.queryByText(/waiting \d+s before proceeding/i)).not.toBeInTheDocument();
  });
});
