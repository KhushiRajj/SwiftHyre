import { useCallback, useEffect, useRef, useState, type MutableRefObject } from 'react';
import { ActivityHandling, EndSensitivity, GoogleGenAI, Modality, StartSensitivity } from '@google/genai';
import { requestJson } from '../../api';

export type ConversationTurn = {
  speaker: 'hr' | 'candidate';
  text: string;
  timestamp: string;
};

export type CallPhase = 'loading' | 'lobby' | 'connecting' | 'live' | 'submitting' | 'submit_error' | 'completed';

export type HrInterviewInfo = {
  status: string;
  job_title: string;
  company_name?: string;
  candidate_name?: string;
  questions?: Array<{ question: string; competency: string }>;
};

type LiveSession = { token: string; model: string; api_version: string };
type LiveConnection = Awaited<ReturnType<GoogleGenAI['live']['connect']>>;

const WAIT_SECONDS = 5;
const BARGE_IN_RMS_THRESHOLD = 0.035;
const BARGE_IN_CONSECUTIVE_FRAMES = 3;

function bytesToBase64(bytes: Uint8Array): string {
  let binary = '';
  for (let index = 0; index < bytes.length; index += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(index, index + 0x8000));
  }
  return btoa(binary);
}

function computeRms(samples: Float32Array): number {
  if (!samples.length) return 0;
  let sum = 0;
  for (let i = 0; i < samples.length; i += 1) {
    sum += samples[i] * samples[i];
  }
  return Math.sqrt(sum / samples.length);
}

function appendTranscriptFragment(existing: string, incoming: string): string {
  if (!incoming) return existing;
  if (existing && incoming.startsWith(existing)) return incoming;
  return existing + incoming;
}

function clearPlayback(
  sourcesRef: MutableRefObject<Set<AudioBufferSourceNode>>,
  playAtRef: MutableRefObject<number>,
  contextRef: MutableRefObject<AudioContext | null>,
) {
  for (const source of sourcesRef.current) {
    try {
      source.stop();
    } catch {
      /* already stopped */
    }
    source.disconnect();
  }
  sourcesRef.current.clear();
  playAtRef.current = contextRef.current?.currentTime ?? 0;
}

function playAudioChunk(
  encoded: string,
  contextRef: MutableRefObject<AudioContext | null>,
  playAtRef: MutableRefObject<number>,
  sourcesRef: MutableRefObject<Set<AudioBufferSourceNode>>,
  onEmpty: () => void,
) {
  const context = contextRef.current;
  if (!context) return;
  const raw = atob(encoded);
  const samples = new Int16Array(raw.length / 2);
  for (let i = 0; i < samples.length; i += 1) {
    samples[i] = raw.charCodeAt(i * 2) | (raw.charCodeAt(i * 2 + 1) << 8);
  }
  const buffer = context.createBuffer(1, samples.length, 24000);
  const channel = buffer.getChannelData(0);
  for (let i = 0; i < samples.length; i += 1) {
    channel[i] = samples[i] / 32768;
  }
  const source = context.createBufferSource();
  source.buffer = buffer;
  source.connect(context.destination);
  sourcesRef.current.add(source);
  source.onended = () => {
    sourcesRef.current.delete(source);
    source.disconnect();
    if (sourcesRef.current.size === 0) onEmpty();
  };
  const startAt = Math.max(context.currentTime, playAtRef.current);
  source.start(startAt);
  playAtRef.current = startAt + buffer.duration;
}

export function useHrMeetSession({ token }: { token: string }) {
  const [phase, setPhase] = useState<CallPhase>('loading');
  const [hrInfo, setHrInfo] = useState<HrInterviewInfo | null>(null);
  const [consent, setConsent] = useState(false);
  const [muted, setMuted] = useState(false);
  const [captionsEnabled, setCaptionsEnabled] = useState(true);
  const [aiSpeaking, setAiSpeaking] = useState(false);
  const [candidateSpeaking, setCandidateSpeaking] = useState(false);
  const [interrupted, setInterrupted] = useState(false);
  const [waitingSeconds, setWaitingSeconds] = useState(0);
  const [micLevel, setMicLevel] = useState(0);
  const [elapsedSeconds, setElapsedSeconds] = useState(0);
  const [liveCaption, setLiveCaption] = useState<{ speaker: 'hr' | 'candidate'; text: string } | null>(null);
  const [conversation, setConversation] = useState<ConversationTurn[]>([]);
  const [error, setError] = useState('');
  const [statusText, setStatusText] = useState(
    'Voice-only HR conversation. SwiftHyre stores the submitted transcript, never raw audio or video.',
  );

  const mountedRef = useRef(true);
  const sessionRef = useRef<LiveConnection | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const audioContextRef = useRef<AudioContext | null>(null);
  const processorRef = useRef<ScriptProcessorNode | null>(null);
  const playAtRef = useRef(0);
  const playingSourcesRef = useRef(new Set<AudioBufferSourceNode>());
  const setupReadyRef = useRef(false);
  const mutedRef = useRef(false);
  const phaseRef = useRef<CallPhase>('loading');
  const bargeInFramesRef = useRef(0);
  const ignoringInterruptedModelRef = useRef(false);
  const hrBufferRef = useRef('');
  const candidateBufferRef = useRef('');
  const interimTextRef = useRef('');
  const conversationRef = useRef<ConversationTurn[]>([]);
  const pauseTriggerTimerRef = useRef<number | null>(null);
  const countdownIntervalRef = useRef<number | null>(null);

  useEffect(() => {
    phaseRef.current = phase;
  }, [phase]);

  const clearPauseTimers = useCallback(() => {
    if (pauseTriggerTimerRef.current !== null) {
      window.clearTimeout(pauseTriggerTimerRef.current);
      pauseTriggerTimerRef.current = null;
    }
    if (countdownIntervalRef.current !== null) {
      window.clearInterval(countdownIntervalRef.current);
      countdownIntervalRef.current = null;
    }
  }, []);

  const flushTurn = useCallback((speaker: 'hr' | 'candidate') => {
    const bufferRef = speaker === 'hr' ? hrBufferRef : candidateBufferRef;
    const text = bufferRef.current.trim();
    if (!text) return;
    bufferRef.current = '';
    if (speaker === 'candidate') interimTextRef.current = '';
    const updated: ConversationTurn[] = [
      ...conversationRef.current,
      { speaker, text, timestamp: new Date().toISOString() },
    ];
    conversationRef.current = updated;
    setConversation(updated);
  }, []);

  const release = useCallback(() => {
    clearPauseTimers();
    setupReadyRef.current = false;
    ignoringInterruptedModelRef.current = false;
    processorRef.current?.disconnect();
    processorRef.current = null;
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
    sessionRef.current?.close();
    sessionRef.current = null;
    clearPlayback(playingSourcesRef, playAtRef, audioContextRef);
    void audioContextRef.current?.close();
    audioContextRef.current = null;
  }, [clearPauseTimers]);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      release();
    };
  }, [release]);

  useEffect(() => {
    let active = true;
    setPhase('loading');
    requestJson<HrInterviewInfo>(`/api/hr-interviews/${encodeURIComponent(token)}`)
      .then((info) => {
        if (!active) return;
        setHrInfo(info);
        if (info.status === 'completed') {
          setPhase('completed');
          setStatusText('This HR interview has already been submitted.');
        } else {
          setPhase('lobby');
        }
      })
      .catch((cause: unknown) => {
        if (!active) return;
        setError(cause instanceof Error ? cause.message : 'This HR interview link is unavailable.');
        setPhase('lobby');
      });
    return () => {
      active = false;
    };
  }, [token]);

  useEffect(() => {
    if (phase !== 'live') return;
    const timer = window.setInterval(() => {
      setElapsedSeconds((seconds) => seconds + 1);
    }, 1000);
    return () => window.clearInterval(timer);
  }, [phase]);

  const scheduleFiveSecondPause = useCallback(() => {
    clearPauseTimers();
    setWaitingSeconds(0);
    pauseTriggerTimerRef.current = window.setTimeout(() => {
      pauseTriggerTimerRef.current = null;
      setCandidateSpeaking(false);
      if (mutedRef.current) return;
      if (!candidateBufferRef.current.trim() && !interimTextRef.current.trim()) return;
      let remaining = WAIT_SECONDS;
      setWaitingSeconds(remaining);
      setStatusText(`Waiting ${remaining}s in case you want to add more…`);
      countdownIntervalRef.current = window.setInterval(() => {
        remaining -= 1;
        if (remaining <= 0) {
          clearPauseTimers();
          setWaitingSeconds(0);
          if (!mutedRef.current) setStatusText('Listening…');
          return;
        }
        setWaitingSeconds(remaining);
        setStatusText(`Waiting ${remaining}s in case you want to add more…`);
      }, 1000);
    }, 600);
  }, [clearPauseTimers]);

  const beginAudio = useCallback(
    async (connection: LiveConnection) => {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      if (!mountedRef.current) {
        stream.getTracks().forEach((track) => track.stop());
        return false;
      }
      streamRef.current = stream;
      const context = new AudioContext({ sampleRate: 16000 });
      audioContextRef.current = context;
      if (context.state === 'suspended') {
        await context.resume();
      }
      if (!mountedRef.current) {
        release();
        return false;
      }
      const source = context.createMediaStreamSource(stream);
      const processor = context.createScriptProcessor(4096, 1, 1);
      const mutedOutput = context.createGain();
      mutedOutput.gain.value = 0;
      processorRef.current = processor;

      processor.onaudioprocess = (event) => {
        if (sessionRef.current !== connection || !setupReadyRef.current) return;
        const input = event.inputBuffer.getChannelData(0);
        const rms = computeRms(input);
        setMicLevel(mutedRef.current ? 0 : Math.min(1, rms * 6));
        if (mutedRef.current) {
          bargeInFramesRef.current = 0;
          return;
        }
        if (playingSourcesRef.current.size > 0 && rms >= BARGE_IN_RMS_THRESHOLD) {
          bargeInFramesRef.current += 1;
          if (bargeInFramesRef.current >= BARGE_IN_CONSECUTIVE_FRAMES) {
            ignoringInterruptedModelRef.current = true;
            clearPlayback(playingSourcesRef, playAtRef, audioContextRef);
            flushTurn('hr');
            setAiSpeaking(false);
            setInterrupted(true);
            setStatusText('Listening to you…');
            bargeInFramesRef.current = 0;
          }
        } else {
          bargeInFramesRef.current = 0;
        }
        const pcm = new Int16Array(input.length);
        for (let i = 0; i < input.length; i += 1) {
          pcm[i] = Math.max(-1, Math.min(1, input[i])) * 0x7fff;
        }
        connection.sendRealtimeInput({
          audio: { mimeType: 'audio/pcm;rate=16000', data: bytesToBase64(new Uint8Array(pcm.buffer)) },
        });
      };

      source.connect(processor);
      processor.connect(mutedOutput);
      mutedOutput.connect(context.destination);
      return true;
    },
    [flushTurn, release],
  );

  const startCall = useCallback(async () => {
    if (!consent || !hrInfo) return;
    setPhase('connecting');
    setError('');
    setElapsedSeconds(0);
    setStatusText('Connecting to SwiftHyre AI HR…');
    setupReadyRef.current = false;
    ignoringInterruptedModelRef.current = false;
    mutedRef.current = false;
    setMuted(false);
    hrBufferRef.current = '';
    candidateBufferRef.current = '';
    interimTextRef.current = '';
    conversationRef.current = [];
    setConversation([]);
    setLiveCaption(null);

    try {
      const credentials = await requestJson<LiveSession>(
        `/api/hr-interviews/${encodeURIComponent(token)}/session`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ consent: true }),
        },
      );
      if (!mountedRef.current) return;

      const ai = new GoogleGenAI({
        apiKey: credentials.token,
        httpOptions: { apiVersion: credentials.api_version },
      });

      const connection = await ai.live.connect({
        model: credentials.model,
        config: {
          responseModalities: [Modality.AUDIO],
          inputAudioTranscription: {},
          outputAudioTranscription: {},
          sessionResumption: {},
          realtimeInputConfig: {
            activityHandling: ActivityHandling.START_OF_ACTIVITY_INTERRUPTS,
            automaticActivityDetection: {
              disabled: false,
              startOfSpeechSensitivity: StartSensitivity.START_SENSITIVITY_HIGH,
              endOfSpeechSensitivity: EndSensitivity.END_SENSITIVITY_LOW,
              prefixPaddingMs: 200,
              silenceDurationMs: 5000,
            },
          },
        },
        callbacks: {
          onmessage: (message) => {
            const content = message.serverContent;
            if (!content) return;

            if (content.interrupted) {
              ignoringInterruptedModelRef.current = false;
              clearPlayback(playingSourcesRef, playAtRef, audioContextRef);
              flushTurn('hr');
              setAiSpeaking(false);
              setInterrupted(true);
              setStatusText('Interrupted — listening to you…');
            }

            if (content.interimInputTranscription?.text) {
              clearPauseTimers();
              setWaitingSeconds(0);
              setCandidateSpeaking(true);
              setInterrupted(false);
              setStatusText('Listening to you…');
              interimTextRef.current = content.interimInputTranscription.text;
              const preview = appendTranscriptFragment(
                candidateBufferRef.current,
                content.interimInputTranscription.text,
              ).trim();
              setLiveCaption({ speaker: 'candidate', text: preview });
              scheduleFiveSecondPause();
            }

            if (content.inputTranscription?.text) {
              clearPauseTimers();
              setWaitingSeconds(0);
              setCandidateSpeaking(true);
              setInterrupted(false);
              setStatusText('Listening to you…');
              interimTextRef.current = '';
              candidateBufferRef.current = appendTranscriptFragment(
                candidateBufferRef.current,
                content.inputTranscription.text,
              );
              setLiveCaption({ speaker: 'candidate', text: candidateBufferRef.current.trim() });
              scheduleFiveSecondPause();
            }

            const hasAudioPart = Boolean(content.modelTurn?.parts?.some((part) => part.inlineData?.data));
            const suppressStaleModel = ignoringInterruptedModelRef.current && !content.interrupted;

            if (!suppressStaleModel && (content.outputTranscription?.text || hasAudioPart)) {
              clearPauseTimers();
              setWaitingSeconds(0);
              setCandidateSpeaking(false);
              setInterrupted(false);
              interimTextRef.current = '';
              flushTurn('candidate');
              setAiSpeaking(true);
              setStatusText('AI HR is speaking…');
            }

            if (!suppressStaleModel && content.outputTranscription?.text) {
              hrBufferRef.current = appendTranscriptFragment(
                hrBufferRef.current,
                content.outputTranscription.text,
              );
              setLiveCaption({ speaker: 'hr', text: hrBufferRef.current.trim() });
            }

            if (!suppressStaleModel) {
              for (const part of content.modelTurn?.parts ?? []) {
                const audio = part.inlineData?.data;
                if (audio) {
                  playAudioChunk(audio, audioContextRef, playAtRef, playingSourcesRef, () => {
                    setAiSpeaking(false);
                    if (!mutedRef.current) setStatusText('Listening…');
                  });
                }
              }
            }

            if (content.turnComplete) {
              if (ignoringInterruptedModelRef.current) {
                ignoringInterruptedModelRef.current = false;
              } else {
                flushTurn('hr');
              }
              if (playingSourcesRef.current.size === 0) {
                setAiSpeaking(false);
                if (!mutedRef.current && !candidateBufferRef.current.trim()) {
                  setStatusText('Listening…');
                }
              }
            }
          },
          onerror: (event) => {
            setError(`The voice connection encountered an issue: ${event.message || 'please retry or end the call.'}`);
          },
          onclose: (event) => {
            if (phaseRef.current !== 'live') return;
            flushTurn('hr');
            flushTurn('candidate');
            release();
            setAiSpeaking(false);
            setCandidateSpeaking(false);
            setWaitingSeconds(0);
            setMicLevel(0);
            const hasCandidate = conversationRef.current.some(
              (turn) => turn.speaker === 'candidate' && turn.text.trim().length > 0,
            );
            if (hasCandidate) {
              setPhase('submit_error');
              setError(`Voice connection closed (code ${event.code}). Click Submit interview to save your conversation.`);
              setStatusText('Connection closed — ready to submit captured interview.');
            } else {
              setPhase('lobby');
              setError(`Voice connection closed (code ${event.code}) before any response was captured. Please rejoin.`);
            }
          },
        },
      });

      if (!mountedRef.current) {
        connection.close();
        return;
      }

      sessionRef.current = connection;
      setupReadyRef.current = true;
      const startedAudio = await beginAudio(connection);
      if (!startedAudio || !mountedRef.current) {
        connection.close();
        return;
      }
      setPhase('live');
      setStatusText('Connected — AI HR is joining…');
      connection.sendClientContent({
        turns: [
          {
            role: 'user',
            parts: [
              {
                text: 'The candidate has joined the call. Greet them warmly by name and begin the HR interview.',
              },
            ],
          },
        ],
        turnComplete: true,
      });
    } catch (cause) {
      release();
      if (mountedRef.current) {
        setPhase('lobby');
        setError(cause instanceof Error ? cause.message : 'Could not start the voice interview.');
      }
    }
  }, [beginAudio, clearPauseTimers, consent, flushTurn, hrInfo, release, scheduleFiveSecondPause, token]);

  const toggleMute = useCallback(() => {
    if (phaseRef.current !== 'live') return;
    const nextMuted = !mutedRef.current;
    mutedRef.current = nextMuted;
    setMuted(nextMuted);
    if (nextMuted) {
      clearPauseTimers();
      setWaitingSeconds(0);
      interimTextRef.current = '';
      setMicLevel(0);
      setCandidateSpeaking(false);
      sessionRef.current?.sendRealtimeInput({ audioStreamEnd: true });
      setStatusText('Microphone muted');
    } else {
      setStatusText(aiSpeaking ? 'AI HR is speaking…' : 'Listening…');
    }
  }, [aiSpeaking, clearPauseTimers]);

  const sendTextMessage = useCallback(
    (rawText: string) => {
      const text = rawText.trim();
      if (!text || !sessionRef.current || phaseRef.current !== 'live') return;
      clearPauseTimers();
      setWaitingSeconds(0);
      setError('');
      if (playingSourcesRef.current.size > 0 || aiSpeaking) {
        ignoringInterruptedModelRef.current = true;
        clearPlayback(playingSourcesRef, playAtRef, audioContextRef);
        setAiSpeaking(false);
      }
      flushTurn('hr');
      flushTurn('candidate');
      const updated: ConversationTurn[] = [
        ...conversationRef.current,
        { speaker: 'candidate', text, timestamp: new Date().toISOString() },
      ];
      conversationRef.current = updated;
      setConversation(updated);
      setLiveCaption({ speaker: 'candidate', text });
      sessionRef.current.sendClientContent({
        turns: [{ role: 'user', parts: [{ text }] }],
        turnComplete: true,
      });
    },
    [aiSpeaking, clearPauseTimers, flushTurn],
  );

  const endAndSubmitCall = useCallback(async () => {
    flushTurn('hr');
    flushTurn('candidate');
    const turns = conversationRef.current;
    const hasCandidateTurn = turns.some((turn) => turn.speaker === 'candidate' && turn.text.trim().length > 0);
    if (!hasCandidateTurn) {
      setError('Please share at least one response (by voice or chat) before submitting the interview.');
      return;
    }
    setPhase('submitting');
    setError('');
    release();
    setAiSpeaking(false);
    setCandidateSpeaking(false);
    setWaitingSeconds(0);
    setMicLevel(0);
    try {
      await requestJson(`/api/hr-interviews/${encodeURIComponent(token)}/complete`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ conversation: turns }),
      });
      setPhase('completed');
      setStatusText('Your HR interview conversation has been submitted for recruiter review.');
    } catch (cause) {
      setPhase('submit_error');
      setError(cause instanceof Error ? cause.message : 'Could not submit the interview.');
      setStatusText('Call ended — submission failed. Retry below.');
    }
  }, [flushTurn, release, token]);

  return {
    phase,
    hrInfo,
    consent,
    setConsent,
    muted,
    toggleMute,
    captionsEnabled,
    setCaptionsEnabled,
    aiSpeaking,
    candidateSpeaking,
    interrupted,
    waitingSeconds,
    micLevel,
    elapsedSeconds,
    liveCaption,
    conversation,
    error,
    statusText,
    startCall,
    sendTextMessage,
    endAndSubmitCall,
  };
}
