import { apiPost } from "./http";

export type WsConnectionStatus = "connecting" | "connected" | "reconnecting" | "disconnected";

export interface WsEnvelope<TPayload = Record<string, unknown>> {
  id: string;
  type: string;
  channel: string;
  timestamp: string;
  payload: TPayload;
}

type EventListener = (event: WsEnvelope) => void;
type StatusListener = (status: WsConnectionStatus) => void;

export class RealtimeClient {
  private socket: WebSocket | null = null;
  private status: WsConnectionStatus = "disconnected";
  private intentionalClose = false;
  private reconnectAttempt = 0;
  private reconnectTimer: number | null = null;
  private pingTimer: number | null = null;
  private channelRefs = new Map<string, number>();
  private eventListeners = new Set<EventListener>();
  private statusListeners = new Set<StatusListener>();

  getStatus(): WsConnectionStatus {
    return this.status;
  }

  onStatus(listener: StatusListener): () => void {
    this.statusListeners.add(listener);
    listener(this.status);
    return () => this.statusListeners.delete(listener);
  }

  onEvent(listener: EventListener): () => void {
    this.eventListeners.add(listener);
    return () => this.eventListeners.delete(listener);
  }

  private setStatus(next: WsConnectionStatus): void {
    this.status = next;
    for (const listener of this.statusListeners) {
      listener(next);
    }
  }

  subscribe(channels: string[]): () => void {
    const newlyAdded: string[] = [];
    for (const ch of channels) {
      const count = this.channelRefs.get(ch) ?? 0;
      this.channelRefs.set(ch, count + 1);
      if (count === 0) newlyAdded.push(ch);
    }
    if (newlyAdded.length > 0 && this.socket?.readyState === WebSocket.OPEN) {
      this.socket.send(JSON.stringify({ type: "subscribe", channels: newlyAdded }));
    }
    return () => {
      const removed: string[] = [];
      for (const ch of channels) {
        const count = this.channelRefs.get(ch) ?? 0;
        if (count <= 1) {
          this.channelRefs.delete(ch);
          removed.push(ch);
        } else {
          this.channelRefs.set(ch, count - 1);
        }
      }
      if (removed.length > 0 && this.socket?.readyState === WebSocket.OPEN) {
        this.socket.send(JSON.stringify({ type: "unsubscribe", channels: removed }));
      }
    };
  }

  async connect(): Promise<void> {
    this.intentionalClose = false;
    this.clearTimers();
    this.setStatus(this.reconnectAttempt > 0 ? "reconnecting" : "connecting");

    let wsUrl: string;
    try {
      const ticketRes = await apiPost<{ ticket: string; expires_in_sec: number }>(
        "/api/v1/auth/ws-ticket",
      );
      const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
      wsUrl = `${proto}//${window.location.host}/api/v1/ws?ticket=${encodeURIComponent(ticketRes.ticket)}`;
    } catch {
      this.scheduleReconnect();
      return;
    }

    const ws = new WebSocket(wsUrl);
    this.socket = ws;

    ws.onopen = () => {
      this.reconnectAttempt = 0;
      this.setStatus("connected");
      const activeChannels = Array.from(this.channelRefs.keys());
      if (activeChannels.length > 0) {
        ws.send(JSON.stringify({ type: "subscribe", channels: activeChannels }));
      }
      this.pingTimer = window.setInterval(() => {
        if (ws.readyState === WebSocket.OPEN) {
          ws.send(JSON.stringify({ type: "ping", ts: new Date().toISOString() }));
        }
      }, 25_000);
    };

    ws.onmessage = (evt) => {
      try {
        const parsed = JSON.parse(String(evt.data)) as Partial<WsEnvelope>;
        if (parsed.type === "pong" || parsed.type === "connection.ready" || parsed.type === "subscribed" || parsed.type === "unsubscribed") {
          return;
        }
        if (parsed.id && parsed.type && parsed.channel && parsed.payload) {
          for (const listener of this.eventListeners) {
            listener(parsed as WsEnvelope);
          }
        }
      } catch {
        // Ignore malformed server frame gracefully.
      }
    };

    ws.onclose = () => {
      this.clearTimers();
      this.socket = null;
      if (this.intentionalClose) {
        this.setStatus("disconnected");
        return;
      }
      this.scheduleReconnect();
    };
  }

  private scheduleReconnect(): void {
    if (this.intentionalClose) return;
    this.setStatus("reconnecting");
    const delay = Math.min(15_000, 1000 * 2 ** Math.min(this.reconnectAttempt, 4));
    this.reconnectAttempt += 1;
    this.reconnectTimer = window.setTimeout(() => {
      void this.connect();
    }, delay);
  }

  private clearTimers(): void {
    if (this.reconnectTimer !== null) {
      window.clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    if (this.pingTimer !== null) {
      window.clearInterval(this.pingTimer);
      this.pingTimer = null;
    }
  }

  disconnect(): void {
    this.intentionalClose = true;
    this.clearTimers();
    if (this.socket) {
      this.socket.close(1000, "CLIENT_CLOSE");
      this.socket = null;
    }
    this.setStatus("disconnected");
  }
}
