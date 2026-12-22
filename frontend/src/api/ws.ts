import { apiPost } from "./http";

export type WsConnectionStatus = "connecting" | "connected" | "reconnecting" | "disconnected";

export interface WsEnvelope<TPayload = Record<string, unknown>> {
  version?: number;
  id: string;
  type: string;
  channel: string;
  sequence?: number;
  timestamp: string;
  payload: TPayload;
}

type EventListener = (event: WsEnvelope) => void;
type StatusListener = (status: WsConnectionStatus) => void;
type ReconnectListener = () => void;

const MAX_RECONNECT_ATTEMPTS = 10;
const MAX_SEEN_IDS = 512;

export class RealtimeClient {
  private socket: WebSocket | null = null;
  private status: WsConnectionStatus = "disconnected";
  private intentionalClose = false;
  private hasConnectedOnce = false;
  private reconnectAttempt = 0;
  private reconnectTimer: number | null = null;
  private pingTimer: number | null = null;
  private channelRefs = new Map<string, number>();
  private eventListeners = new Set<EventListener>();
  private statusListeners = new Set<StatusListener>();
  private reconnectListeners = new Set<ReconnectListener>();
  private seenIds = new Set<string>();
  private seenQueue: string[] = [];
  private networkListenersAttached = false;

  private readonly handleOnline = () => {
    if (!this.intentionalClose && !this.socket) {
      this.reconnectAttempt = 0;
      void this.connect();
    }
  };

  private readonly handleOffline = () => {
    this.clearTimers();
    if (!this.intentionalClose) {
      this.setStatus("reconnecting");
    }
  };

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

  onReconnect(listener: ReconnectListener): () => void {
    this.reconnectListeners.add(listener);
    return () => this.reconnectListeners.delete(listener);
  }

  private setStatus(next: WsConnectionStatus): void {
    this.status = next;
    for (const listener of this.statusListeners) {
      listener(next);
    }
  }

  private rememberEventId(id: string): boolean {
    if (this.seenIds.has(id)) return false;
    this.seenIds.add(id);
    this.seenQueue.push(id);
    if (this.seenQueue.length > MAX_SEEN_IDS) {
      const oldest = this.seenQueue.shift();
      if (oldest) this.seenIds.delete(oldest);
    }
    return true;
  }

  private attachNetworkListeners(): void {
    if (this.networkListenersAttached || typeof window === "undefined") return;
    window.addEventListener("online", this.handleOnline);
    window.addEventListener("offline", this.handleOffline);
    this.networkListenersAttached = true;
  }

  private detachNetworkListeners(): void {
    if (!this.networkListenersAttached || typeof window === "undefined") return;
    window.removeEventListener("online", this.handleOnline);
    window.removeEventListener("offline", this.handleOffline);
    this.networkListenersAttached = false;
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
    if (this.socket?.readyState === WebSocket.OPEN || this.socket?.readyState === WebSocket.CONNECTING) {
      return;
    }
    this.intentionalClose = false;
    this.clearTimers();
    this.attachNetworkListeners();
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

    if (this.intentionalClose) return;

    const ws = new WebSocket(wsUrl);
    this.socket = ws;

    ws.onopen = () => {
      const isReconnect = this.hasConnectedOnce;
      this.hasConnectedOnce = true;
      this.reconnectAttempt = 0;
      this.setStatus("connected");
      const activeChannels = Array.from(this.channelRefs.keys());
      if (activeChannels.length > 0) {
        ws.send(JSON.stringify({ type: "subscribe", channels: activeChannels }));
      }
      if (isReconnect) {
        for (const listener of this.reconnectListeners) {
          listener();
        }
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
        if (
          parsed.type === "pong" ||
          parsed.type === "connection.ready" ||
          parsed.type === "subscribed" ||
          parsed.type === "unsubscribed"
        ) {
          return;
        }
        if (parsed.id && parsed.type && parsed.channel && parsed.payload) {
          if (!this.rememberEventId(parsed.id)) return;
          for (const listener of this.eventListeners) {
            listener(parsed as WsEnvelope);
          }
        }
      } catch {
        // Ignore malformed server frame gracefully.
      }
    };

    ws.onclose = (evt) => {
      this.clearTimers();
      this.socket = null;
      // Stop reconnecting on auth rejection (4401) or explicit close.
      if (this.intentionalClose || evt.code === 4401) {
        this.setStatus("disconnected");
        return;
      }
      this.scheduleReconnect();
    };
  }

  private scheduleReconnect(): void {
    if (this.intentionalClose) return;
    if (this.reconnectAttempt >= MAX_RECONNECT_ATTEMPTS) {
      this.setStatus("disconnected");
      return;
    }
    this.setStatus("reconnecting");
    const baseDelay = Math.min(15_000, 1000 * 2 ** Math.min(this.reconnectAttempt, 4));
    const jitter = Math.floor(Math.random() * 400);
    this.reconnectAttempt += 1;
    this.reconnectTimer = window.setTimeout(() => {
      void this.connect();
    }, baseDelay + jitter);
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
    this.detachNetworkListeners();
    if (this.socket) {
      this.socket.close(1000, "CLIENT_CLOSE");
      this.socket = null;
    }
    this.hasConnectedOnce = false;
    this.reconnectAttempt = 0;
    this.setStatus("disconnected");
  }
}
