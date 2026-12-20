/**
 * JSON-RPC 2.0 client placeholder.
 * Implemented in Milestone M2 alongside backend /api/v1/rpc.
 */
export interface JsonRpcRequest {
  jsonrpc: "2.0";
  id: string;
  method: string;
  params?: Record<string, unknown>;
}
