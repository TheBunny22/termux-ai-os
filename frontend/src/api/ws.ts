/**
 * WebSocket client placeholder.
 * Implemented in Milestone M6 alongside backend /api/v1/ws.
 */
export interface WsEnvelope<TPayload = unknown> {
  id: string;
  type: string;
  channel: string;
  timestamp: string;
  payload: TPayload;
}
