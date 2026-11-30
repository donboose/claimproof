import { useEffect, useRef } from "react";
import type { ServerEvent } from "./types";

/** Subscribe to server-sent events; EventSource reconnects on its own after network blips. */
export function useServerEvents(onEvent: (e: ServerEvent) => void): void {
  const handler = useRef(onEvent);
  handler.current = onEvent;
  useEffect(() => {
    const source = new EventSource("/api/events");
    source.onmessage = (msg) => {
      try {
        handler.current(JSON.parse(msg.data) as ServerEvent);
      } catch {
        /* ignore malformed events */
      }
    };
    return () => source.close();
  }, []);
}
