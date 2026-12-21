import { Button, Text, Tooltip } from "@fluentui/react-components";
import {
  Mic24Filled,
  Mic24Regular,
  MicOff24Regular,
  Speaker224Filled,
  Speaker224Regular,
  WeatherMoon24Regular,
  WeatherSunny24Regular,
} from "@fluentui/react-icons";
import type { ThemeMode } from "../theme";

interface VoiceControlProps {
  supported: boolean;
  listening: boolean;
  interim: string;
  error: string | null;
  feedback: string | null;
  speakReplies: boolean;
  themeMode: ThemeMode;
  onToggleListening: () => void;
  onToggleSpeak: () => void;
  onToggleTheme: () => void;
}

export function VoiceControl({
  supported,
  listening,
  interim,
  error,
  feedback,
  speakReplies,
  themeMode,
  onToggleListening,
  onToggleSpeak,
  onToggleTheme,
}: VoiceControlProps) {
  const status = error ?? (interim ? `“${interim}”` : feedback);
  return (
    <div className="mr-1.5 flex min-w-0 items-center gap-0.5">
      {(listening || error || feedback) && (
        <span className={`mr-2 inline-flex max-w-[340px] min-w-0 items-center gap-2 rounded-full border px-3 py-1 max-[1100px]:max-w-[220px] ${error ? "border-err-line bg-err-bg text-err-text" : "border-accent-line bg-accent-soft text-accent-strong"}`} role="status" aria-live="polite">
          {listening && !error && <span className="size-[9px] shrink-0 animate-[voice-pulse_1.4s_ease-in-out_infinite] rounded-full bg-accent" aria-hidden="true" />}
          <Text size={200} className="truncate" title={status ?? undefined}>
            {status ?? "Listening… say “help” for commands"}
          </Text>
        </span>
      )}
      <Tooltip
        relationship="label"
        content={supported ? (listening ? "Stop voice control" : "Start voice control") : "Voice input is not supported here"}
      >
        <Button
          appearance={listening ? "primary" : "subtle"}
          shape="circular"
          aria-pressed={listening}
          disabled={!supported}
          icon={!supported ? <MicOff24Regular /> : listening ? <Mic24Filled /> : <Mic24Regular />}
          onClick={onToggleListening}
          aria-label="Voice control"
        />
      </Tooltip>
      <Tooltip relationship="label" content={speakReplies ? "Stop reading replies aloud" : "Read replies aloud"}>
        <Button
          appearance="subtle"
          shape="circular"
          aria-pressed={speakReplies}
          icon={speakReplies ? <Speaker224Filled /> : <Speaker224Regular />}
          onClick={onToggleSpeak}
          aria-label="Read replies aloud"
        />
      </Tooltip>
      <Tooltip relationship="label" content={themeMode === "dark" ? "Switch to light theme" : "Switch to dark theme"}>
        <Button
          appearance="subtle"
          shape="circular"
          icon={themeMode === "dark" ? <WeatherSunny24Regular /> : <WeatherMoon24Regular />}
          onClick={onToggleTheme}
          aria-label="Toggle theme"
        />
      </Tooltip>
    </div>
  );
}
