import { RetellWebClient } from "retell-client-js-sdk";
import { useEffect, useRef, useState } from "react";
import { createCall, fetchSession, INITIAL_CALL, type Call, type CallState, type SdkClient } from "./retell";

export interface RetellControls {
  /** Call from the tap handler. Resolves to "retell" when a call started, else "browser". */
  begin(): Promise<"retell" | "browser">;
  end(): void;
  resumeAudio(): void;
}

/** Nothing runs until begin() is called from a tap: no session request, no mic. */
export function useRetell(): [CallState, RetellControls] {
  const [state, setState] = useState<CallState>(INITIAL_CALL);
  const callRef = useRef<Call | null>(null);
  const busy = useRef(false);
  const live = useRef(false);

  useEffect(() => () => callRef.current?.dispose(), []);

  const controls = useRef<RetellControls>({
    async begin() {
      if (busy.current || live.current) return "retell";
      busy.current = true;
      try {
        const session = await fetchSession(fetch);
        if (session.mode !== "retell") return "browser";
        callRef.current?.dispose();
        const call = createCall({
          client: new RetellWebClient() as unknown as SdkClient,
          setInterval: (fn, ms) => window.setInterval(fn, ms),
          clearInterval: (h) => window.clearInterval(h as number),
          onChange: (s) => {
            live.current = s.phase !== "ended";
            setState(s);
          },
          onFallback: () => {},
        });
        callRef.current = call;
        live.current = true;
        void call.start(session);
        return "retell";
      } finally {
        busy.current = false;
      }
    },
    end: () => callRef.current?.end(),
    resumeAudio: () => void callRef.current?.resumeAudio(),
  });
  return [state, controls.current];
}
