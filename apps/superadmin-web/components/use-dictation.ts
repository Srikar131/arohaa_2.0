"use client";

import { Room, RoomEvent } from "livekit-client";
import { useCallback, useEffect, useRef, useState } from "react";

import { readJson } from "@/components/ui-client";

export type DictationState = "idle" | "starting" | "listening" | "finishing";
export type DictationLanguage = "auto" | "te-IN" | "hi-IN" | "en-IN";

interface Started {
  livekit_url: string;
  token: string;
}

interface Message {
  type?: string;
  text?: string;
}

const TOPIC = "dictation";
// After "stop", how long to wait for the last sentence before leaving anyway.
const FINISH_WAIT_MS = 6000;

/**
 * Writes down what the founder says, while they say it. The microphone goes to a LiveKit room of
 * its own, the server's speech-to-text listens (Telugu and Hindi in their scripts, English words in
 * English letters), and each finished sentence is handed to `onWords`. Nothing is stored on the
 * server.
 */
export function useDictation(onWords: (text: string) => void) {
  const [state, setState] = useState<DictationState>("idle");
  const [partial, setPartial] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const room = useRef<Room | null>(null);
  const words = useRef(onWords);
  const finished = useRef<(() => void) | null>(null);

  useEffect(() => {
    words.current = onWords;
  }, [onWords]);

  const close = useCallback(async () => {
    const live = room.current;
    room.current = null;
    setPartial("");
    setState("idle");
    await live?.disconnect();
  }, []);

  const start = useCallback(
    async (language: DictationLanguage = "auto") => {
      if (room.current) return;
      setProblem(null);
      setPartial("");
      setState("starting");
      const live = new Room();
      room.current = live;
      live.on(RoomEvent.DataReceived, (payload, _participant, _kind, topic) => {
        if (topic !== TOPIC) return;
        let message: Message;
        try {
          message = JSON.parse(new TextDecoder().decode(payload)) as Message;
        } catch {
          return;
        }
        if (message.type === "ready") {
          setState((current) => (current === "starting" ? "listening" : current));
        } else if (message.type === "partial") {
          setPartial(message.text ?? "");
        } else if (message.type === "final") {
          setPartial("");
          if (message.text) words.current(message.text);
        } else if (message.type === "done") {
          finished.current?.();
          void close();
        } else if (message.type === "error") {
          setProblem(message.text ?? "Listening stopped.");
          finished.current?.();
          void close();
        }
      });
      live.on(RoomEvent.Disconnected, () => {
        if (room.current === live) room.current = null;
        setPartial("");
        setState("idle");
      });
      try {
        const started = await readJson<Started>(
          await fetch("/api/lab/dictate", {
            method: "POST",
            headers: { "content-type": "application/json" },
            body: JSON.stringify({ language }),
          }),
        );
        await live.connect(started.livekit_url, started.token);
        await live.localParticipant.setMicrophoneEnabled(true);
      } catch (error) {
        if (room.current === live) room.current = null;
        await live.disconnect();
        const message = error instanceof Error ? error.message : "Listening could not start.";
        setProblem(
          /permission|notallowed/i.test(message)
            ? "The browser did not allow the microphone. Allow it for this page and try again."
            : /could not establish|signal|websocket/i.test(message)
              ? "The call server did not answer. Is the tunnel running?"
              : message,
        );
        setState("idle");
      }
    },
    [close],
  );

  const stop = useCallback(async () => {
    const live = room.current;
    if (!live) return;
    setState("finishing");
    await live.localParticipant.setMicrophoneEnabled(false).catch(() => undefined);
    await live.localParticipant
      .publishData(new TextEncoder().encode(JSON.stringify({ type: "stop" })), { reliable: true, topic: TOPIC })
      .catch(() => undefined);
    await new Promise<void>((resolve) => {
      const timer = setTimeout(resolve, FINISH_WAIT_MS);
      finished.current = () => {
        clearTimeout(timer);
        resolve();
      };
    });
    finished.current = null;
    await close();
  }, [close]);

  useEffect(
    () => () => {
      void room.current?.disconnect();
    },
    [],
  );

  return { state, partial, problem, start, stop };
}
