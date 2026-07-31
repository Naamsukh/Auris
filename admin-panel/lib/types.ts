// Mirrors backend/app/schemas/*.py — kept as plain interfaces (no validation)
// since the backend is the single source of truth for these shapes.

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export interface AdminStats {
  total_calls: number;
  total_bookings: number;
  total_faqs: number;
  total_personalities: number;
  orchestrator_online: boolean;
}

export interface Health {
  status: string;
  app_env: string;
  db_ok: boolean;
  retrieval_ok: boolean;
}

export interface Faq {
  id: number;
  question: string;
  answer: string;
  created_at: string;
  updated_at: string;
}

export interface Booking {
  id: number;
  caller_name: string;
  caller_phone: string | null;
  requested_dt: string;
  reason: string;
  call_sid: string | null;
  caller_context: string | null;
  created_at: string;
}

export interface Call {
  id: number;
  call_sid: string;
  call_id: string | null;
  provider: string;
  direction: string;
  phone_number: string | null;
  caller_context: string | null;
  full_transcript: string | null;
  booking_count: number;
  started_at: string;
  ended_at: string | null;
}

export interface CallTranscriptTurn {
  id: number;
  role: string;
  text: string;
  ts: string;
}

export interface Personality {
  key: string;
  name: string;
  provider: string;
  voice_id: string;
}

export interface ChatSession {
  id: number;
  title: string | null;
  created_at: string;
  closed_at: string | null;
}

export interface ChatSessionListItem extends ChatSession {
  message_count: number;
}

export interface ChatMessage {
  id: number;
  session_id: number;
  role: string;
  content: string;
  tool_call: Record<string, unknown> | null;
  tool_result: Record<string, unknown> | null;
  latency_ms: number | null;
  created_at: string;
}

export interface ChatSessionDetail {
  session: ChatSession;
  messages: ChatMessage[];
}

export interface ChatTurn {
  user_message: ChatMessage;
  assistant_message: ChatMessage;
}

export interface PropertySummary {
  id: string;
  apaleo_property_id: string;
  name: string;
  timezone: string;
  phone_number: string | null;
  personality_key: string;
  has_phone_number: boolean;
}

export interface TenantSummary {
  id: string;
  account_code: string;
  name: string | null;
}

/** Response from the backend's /auth/me — who is signed in, and their hotels. */
export interface Me {
  tenant: TenantSummary;
  properties: PropertySummary[];
}
