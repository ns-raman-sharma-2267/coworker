import { useCallback, useEffect, useRef, useState } from "react";

interface RecognitionResult {
  isFinal: boolean;
  0: { transcript: string };
}
interface RecognitionEvent {
  resultIndex: number;
  results: ArrayLike<RecognitionResult>;
}
interface Recognition {
  continuous: boolean;
  interimResults: boolean;
  lang: string;
  onresult: ((event: RecognitionEvent) => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
}
type RecognitionCtor = new () => Recognition;

function recognitionCtor(): RecognitionCtor | undefined {
  const w = window as unknown as {
    SpeechRecognition?: RecognitionCtor;
    webkitSpeechRecognition?: RecognitionCtor;
  };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition;
}

const FATAL: Record<string, string> = {
  "not-allowed": "Microphone access was blocked. Allow the microphone for Coworker and try again.",
  "service-not-allowed": "Speech recognition is not available in this window.",
  "audio-capture": "No microphone was found.",
  network: "Speech recognition needs an internet connection and could not reach its service.",
  "language-not-supported": "Speech recognition does not support this language.",
};

export function useSpeechRecognition(onFinal: (text: string) => void) {
  const supported = recognitionCtor() !== undefined;
  const [listening, setListening] = useState(false);
  const [interim, setInterim] = useState("");
  const [error, setError] = useState<string | null>(null);
  const recognition = useRef<Recognition | null>(null);
  const wanted = useRef(false);
  const onFinalRef = useRef(onFinal);
  onFinalRef.current = onFinal;

  const stop = useCallback(() => {
    wanted.current = false;
    recognition.current?.stop();
    recognition.current = null;
    setListening(false);
    setInterim("");
  }, []);

  const start = useCallback(() => {
    const Ctor = recognitionCtor();
    if (!Ctor || wanted.current) return;
    setError(null);
    wanted.current = true;

    const launch = () => {
      const instance = new Ctor();
      instance.continuous = true;
      instance.interimResults = true;
      instance.lang = navigator.language || "en-US";
      instance.onresult = (event) => {
        let partial = "";
        for (let i = event.resultIndex; i < event.results.length; i += 1) {
          const result = event.results[i];
          if (result.isFinal) {
            const text = result[0].transcript.trim();
            if (text) onFinalRef.current(text);
          } else {
            partial += result[0].transcript;
          }
        }
        setInterim(partial.trim());
      };
      instance.onerror = (event) => {
        const message = FATAL[event.error];
        if (message) {
          setError(message);
          wanted.current = false;
        }
      };
      instance.onend = () => {
        setInterim("");
        if (wanted.current) {
          window.setTimeout(() => {
            if (wanted.current) launch();
          }, 300);
        } else {
          setListening(false);
        }
      };
      recognition.current = instance;
      try {
        instance.start();
        setListening(true);
      } catch {
        wanted.current = false;
        setListening(false);
        setError("Could not start the microphone.");
      }
    };
    launch();
  }, []);

  useEffect(() => stop, [stop]);

  return { supported, listening, interim, error, start, stop };
}

export function speak(text: string) {
  if (!("speechSynthesis" in window)) return;
  window.speechSynthesis.cancel();
  const clean = text
    .replace(/```[\s\S]*?```/g, " code block omitted. ")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/[#*_>|~-]{1,}/g, " ")
    .replace(/\[(.*?)\]\(.*?\)/g, "$1")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 4000);
  if (clean) window.speechSynthesis.speak(new SpeechSynthesisUtterance(clean));
}

export function stopSpeaking() {
  if ("speechSynthesis" in window) window.speechSynthesis.cancel();
}
