export interface HealthStatus {
  status: "ok";
  service: "termux-ai-os";
  environment: string;
  timestamp: string;
}

export interface ApiErrorBody {
  code: string;
  message: string;
  details: Record<string, unknown>;
  request_id: string;
}

export interface ApiErrorEnvelope {
  error: ApiErrorBody;
}
