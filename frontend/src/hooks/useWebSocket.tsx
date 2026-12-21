/* eslint-disable react-refresh/only-export-components */
import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { RealtimeClient, type WsConnectionStatus, type WsEnvelope } from "../api/ws";

interface WebSocketContextValue {
  status: WsConnectionStatus;
  client: RealtimeClient;
}

const defaultClient = new RealtimeClient();

const WebSocketContext = createContext<WebSocketContextValue>({
  status: "disconnected",
  client: defaultClient,
});

export function WebSocketProvider({ enabled, children }: { enabled: boolean; children: ReactNode }) {
  const client = useMemo(() => new RealtimeClient(), []);
  const [status, setStatus] = useState<WsConnectionStatus>("disconnected");

  useEffect(() => {
    const off = client.onStatus(setStatus);
    if (enabled) {
      void client.connect();
    } else {
      client.disconnect();
    }
    return () => {
      off();
      client.disconnect();
    };
  }, [client, enabled]);

  return (
    <WebSocketContext.Provider value={{ status, client }}>{children}</WebSocketContext.Provider>
  );
}

export function useWebSocketStatus(): WsConnectionStatus {
  return useContext(WebSocketContext).status;
}

export function useWebSocketEvents(
  channels: string[],
  handler: (event: WsEnvelope) => void,
): void {
  const { client } = useContext(WebSocketContext);
  const key = channels.join("|");

  useEffect(() => {
    if (!key) return;
    const unsubChannels = client.subscribe(key.split("|"));
    const unsubEvents = client.onEvent(handler);
    return () => {
      unsubEvents();
      unsubChannels();
    };
  }, [client, key, handler]);
}

export function useWebSocketReconnect(handler: () => void): void {
  const { client } = useContext(WebSocketContext);
  useEffect(() => client.onReconnect(handler), [client, handler]);
}
