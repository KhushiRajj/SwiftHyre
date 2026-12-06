import { useEffect, useRef, useState, type MutableRefObject } from 'react';
import { requestJson } from '../../api';

type Turn = { question: string; answer: string };
type LiveSession = { token: string; model: string; api_version: string };

function bytesToBase64(bytes: Uint8Array) {
  let binary = '';
  for (let index = 0; index < bytes.length; index += 0x8000) binary += String.fromCharCode(...bytes.subarray(index, index + 0x8000));
  return btoa(binary);
}

export default function CandidateVoiceInterviewPage({ token }: { token: string }) {
  const [consent, setConsent] = useState(false);
  const [started, setStarted] = useState(false);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [maxReached, setMaxReached] = useState(false);
  const [transcript, setTranscript] = useState<Turn[]>([]);
  const [status, setStatus] = useState('Your audio is processed live to conduct the interview. SwiftHyre stores the submitted transcript, not raw audio. You can use the text interview instead.');
  const [error, setError] = useState('');
  const socketRef = useRef<WebSocket | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const audioContextRef = useRef<AudioContext | null>(null);
  const processorRef = useRef<ScriptProcessorNode | null>(null);
  const playAtRef = useRef(0);
  const transcriptRef = useRef<Turn[]>([]);
  const currentQuestionRef = useRef('');
  const currentAnswerRef = useRef('');
  const outputTextRef = useRef('');
  const setupReadyRef = useRef(false);

  const release = () => {
    processorRef.current?.disconnect(); processorRef.current = null;
    streamRef.current?.getTracks().forEach((track) => track.stop()); streamRef.current = null;
    socketRef.current?.close(); socketRef.current = null;
    void audioContextRef.current?.close(); audioContextRef.current = null;
  };
  useEffect(() => () => release(), []);

  const start = async () => {
    setBusy(true); setError('');
    try {
      const session = await requestJson<LiveSession>(`/api/voice-interviews/${encodeURIComponent(token)}/session`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ consent: true }),
      });
      const socket = new WebSocket(`wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent?access_token=${encodeURIComponent(session.token)}`);
      socketRef.current = socket;
      socket.onopen = () => socket.send(JSON.stringify({ setup: { model: session.model, generationConfig: { responseModalities: ['AUDIO'] }, inputAudioTranscription: {}, outputAudioTranscription: {}, sessionResumption: {} } }));
      socket.onmessage = (event) => {
        const message = JSON.parse(event.data) as { setupComplete?: unknown; serverContent?: { inputTranscription?: { text?: string }; outputTranscription?: { text?: string }; turnComplete?: boolean; modelTurn?: { parts?: Array<{ inlineData?: { data?: string; mimeType?: string } }> } } };
        const content = message.serverContent;
        if (message.setupComplete && !setupReadyRef.current) {
          setupReadyRef.current = true;
          void beginAudio(socket).then(() => {
            setStarted(true); setStatus('Live interview connected. Speak naturally; you can stop when you are ready to submit.');
            socket.send(JSON.stringify({ clientContent: { turns: [{ role: 'user', parts: [{ text: 'Begin the interview now.' }] }], turnComplete: true } }));
          }).catch((cause: unknown) => { release(); setError(cause instanceof Error ? cause.message : 'Could not access the microphone.'); });
        }
        if (!content) return;
        if (content.inputTranscription?.text) currentAnswerRef.current += content.inputTranscription.text;
        if (content.outputTranscription?.text) outputTextRef.current += content.outputTranscription.text;
        for (const part of content.modelTurn?.parts ?? []) {
          const audio = part.inlineData?.data;
          if (audio) void playAudio(audio, audioContextRef, playAtRef);
        }
        if (content.turnComplete && outputTextRef.current.trim()) {
          if (currentQuestionRef.current.trim() && currentAnswerRef.current.trim()) {
            transcriptRef.current = [...transcriptRef.current, { question: currentQuestionRef.current.trim(), answer: currentAnswerRef.current.trim() }].slice(0, 5);
            setTranscript(transcriptRef.current);
            if (transcriptRef.current.length >= 5) {
              processorRef.current?.disconnect(); processorRef.current = null;
              streamRef.current?.getTracks().forEach((track) => track.stop()); streamRef.current = null;
              setMaxReached(true); setStatus('You have completed five questions. Finish and submit your transcript when ready.');
              outputTextRef.current = '';
              return;
            }
          }
          currentQuestionRef.current = outputTextRef.current.trim();
          outputTextRef.current = '';
          currentAnswerRef.current = '';
        }
      };
      socket.onerror = () => setError('The voice connection failed. You can retry or use the text interview.');
      socket.onclose = () => { if (!done) setStatus('Voice connection closed. Submit the transcript or start a new session.'); };
      setStatus('Connecting to the live interview…');
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not start the voice interview.');
      release();
    } finally { setBusy(false); }
  };

  const beginAudio = async (socket: WebSocket) => {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } });
    streamRef.current = stream;
    const context = new AudioContext({ sampleRate: 16000 });
    audioContextRef.current = context;
    const source = context.createMediaStreamSource(stream);
    const processor = context.createScriptProcessor(4096, 1, 1);
    const mutedOutput = context.createGain();
    mutedOutput.gain.value = 0;
    processorRef.current = processor;
    processor.onaudioprocess = (event) => {
      if (socket.readyState !== WebSocket.OPEN || !setupReadyRef.current) return;
      const input = event.inputBuffer.getChannelData(0);
      const pcm = new Int16Array(input.length);
      for (let i = 0; i < input.length; i++) pcm[i] = Math.max(-1, Math.min(1, input[i])) * 0x7fff;
      socket.send(JSON.stringify({ realtimeInput: { audio: { mimeType: 'audio/pcm;rate=16000', data: bytesToBase64(new Uint8Array(pcm.buffer)) } } }));
    };
    source.connect(processor); processor.connect(mutedOutput); mutedOutput.connect(context.destination);
  };

  const finish = async () => {
    const turns = [...transcriptRef.current];
    if (currentQuestionRef.current.trim() && currentAnswerRef.current.trim() && turns.length < 5) turns.push({ question: currentQuestionRef.current.trim(), answer: currentAnswerRef.current.trim() });
    if (!turns.length) { setError('Complete at least one question before submitting.'); return; }
    setBusy(true); setError(''); release();
    try {
      await requestJson(`/api/voice-interviews/${encodeURIComponent(token)}/complete`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ transcript: turns }) });
      setDone(true); setStatus('Your interview transcript has been submitted for recruiter review.');
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not submit the interview.'); }
    finally { setBusy(false); }
  };

  if (done) return <section className="interview-card interview-complete"><p className="section-eyebrow">Interview complete</p><h1>Thank you for your time.</h1><p>{status}</p></section>;
  return <section className="interview-card">
    <p className="section-eyebrow">Live voice interview</p><h1>Interview with SwiftHyre</h1>
    <p role="status">{status}</p>{error ? <p role="alert">{error}</p> : null}
    {!started ? <><label className="consent-control"><input type="checkbox" checked={consent} onChange={(event) => setConsent(event.target.checked)} /> I agree to process my interview audio with the configured voice provider and my transcript with the configured AI model for evaluation. I understand my transcript and a model-generated summary will be shared with the recruiter for review.</label><p>You can choose the text interview at any time instead.</p><button className="button button-primary" type="button" disabled={!consent || busy} onClick={() => void start()}>{busy ? 'Connecting…' : 'Consent and start voice interview'}</button><a className="button button-secondary" href={`/interviews/${encodeURIComponent(token)}`}>Use text interview</a></> : <><ol>{transcript.map((turn, index) => <li key={`${index}-${turn.question}`}><strong>{turn.question}</strong><p>{turn.answer}</p></li>)}</ol>{maxReached ? <p>Maximum question count reached.</p> : null}<button className="button button-primary" type="button" disabled={busy} onClick={() => void finish()}>{busy ? 'Submitting…' : 'Finish and submit transcript'}</button></>}
  </section>;
}

async function playAudio(encoded: string, contextRef: MutableRefObject<AudioContext | null>, playAtRef: MutableRefObject<number>) {
  const context = contextRef.current;
  if (!context) return;
  const raw = atob(encoded);
  const samples = new Int16Array(raw.length / 2);
  for (let i = 0; i < samples.length; i++) samples[i] = (raw.charCodeAt(i * 2) | (raw.charCodeAt(i * 2 + 1) << 8));
  const buffer = context.createBuffer(1, samples.length, 24000);
  const channel = buffer.getChannelData(0);
  for (let i = 0; i < samples.length; i++) channel[i] = samples[i] / 32768;
  const source = context.createBufferSource(); source.buffer = buffer; source.connect(context.destination);
  const startAt = Math.max(context.currentTime, playAtRef.current);
  source.start(startAt); playAtRef.current = startAt + buffer.duration;
}
