import { RetellWebClient } from "retell-client-js-sdk";
import { useEffect, useRef, useState } from "react";
import { createController, INITIAL_CALL, type CallState, type Controller, type SdkClient } from "./retell";

export type RetellControls = Omit<Controller, "dispose">;

/** Nothing runs until begin() is called from a tap: no session request, no mic. */
export function useRetell(onFallback: () => void): [CallState, RetellControls] {
  const [state, setState] = useState<CallState>(INITIAL_CALL);
  const fallback = useRef(onFallback);
  fallback.current = onFallback;
  const controller = useRef<Controller | null>(null);
  if (!controller.current) {
    controller.current = createController({
      fetch: (...a) => fetch(...a),
      makeClient: () => new RetellWebClient() as unknown as SdkClient,
      setInterval: (fn, ms) => window.setInterval(fn, ms),
      clearInterval: (h) => window.clearInterval(h as number),
      onChange: setState,
      onFallback: () => fallback.current(),
    });
  }
  useEffect(() => () => controller.current?.dispose(), []);
  return [state, controller.current];
}
