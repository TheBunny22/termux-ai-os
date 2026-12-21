import { apiPost } from "./http";

export interface JsonRpcRequest {
  jsonrpc: "2.0";
  id: string;
  method: string;
  params?: Record<string, unknown>;
}

interface JsonRpcError {
  code: number;
  message: string;
  data?: Record<string, unknown>;
}

interface JsonRpcResponse<T> {
  jsonrpc: "2.0";
  id: string;
  result?: T;
  error?: JsonRpcError;
}

let rpcSeq = 1;

export async function rpcCall<T>(
  method: string,
  params: Record<string, unknown> = {},
): Promise<T> {
  const payload: JsonRpcRequest = {
    jsonrpc: "2.0",
    id: `rpc-${rpcSeq++}`,
    method,
    params,
  };
  const response = await apiPost<JsonRpcResponse<T>>("/api/v1/rpc", payload);
  if (response.error) {
    throw new Error(`${response.error.message} (${response.error.code})`);
  }
  return response.result as T;
}
