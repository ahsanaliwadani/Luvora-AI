export interface AdminProfile {
  id: string;
  username: string;
  email: string;
  role: string;
}

export interface HostResources {
  arch: string;
  platform: string;
  cpu_count: number;
  load_1m: number;
  cpu_percent: number;
  ram_total_mb: number;
  ram_used_mb: number;
  ram_available_mb: number;
  ram_percent: number;
  uptime_seconds: number;
}

export interface OverviewData {
  total_users: number;
  active_users_24h: number;
  total_messages: number;
  today_messages: number;
  enabled_characters: number;
  database_status: string;
  telegram_mode: string;
  telegram_configured: boolean;
  resources: HostResources;
  ai: {
    primary_model: string;
    fallback_model: string;
    ollama_reachable: boolean;
    installed_models: string[];
    ollama_error: string | null;
    active_host: string;
    concurrency_limit: number;
    queue_max_size: number;
    num_ctx: number;
  };
}

export interface CharacterItem {
  id: string;
  slug: string;
  name: string;
  tagline: string;
  avatar_url: string;
  description: string;
  personality: string;
  speaking_style: string;
  interests: string;
  language_preferences: string;
  system_instructions: string;
  welcome_message: string;
  is_enabled: number;
  tier: 'free' | 'premium';
  sort_order: number;
}

export interface UserItem {
  id: string;
  telegram_user_id: number;
  telegram_username: string | null;
  display_name: string;
  preferred_nickname: string;
  preferred_language: string;
  response_mode: string;
  memory_enabled: number;
  status: 'active' | 'suspended' | 'blocked';
  status_reason: string;
  selected_character_id: string | null;
  character_name: string | null;
  plan_code: 'free' | 'premium' | 'admin';
  subscription_expires_at: string | null;
  credit_balance: number;
  daily_message_limit: number;
  total_messages: number;
  memory_count: number;
  created_at: string;
  last_active_at: string;
}

export interface ConversationMeta {
  id: string;
  user_id: string;
  character_name: string | null;
  channel: string;
  message_count: number;
  detected_language: string;
  is_flagged: number;
  flag_reason: string;
  updated_at: string;
}

export interface PlanItem {
  code: string;
  name: string;
  description: string;
  daily_message_limit: number;
  context_message_limit: number;
  memory_item_limit: number;
  allow_premium_characters: number;
  monthly_credits: number;
  price_usd_cents: number;
}

export interface CreditTxItem {
  id: string;
  user_id: string;
  display_name: string | null;
  amount: number;
  balance_after: number;
  tx_type: string;
  reason: string;
  actor_admin_id: string | null;
  created_at: string;
}

export interface AuditLogItem {
  id: string;
  actor_id: string;
  action: string;
  target_type: string;
  target_id: string;
  details: string;
  created_at: string;
}

export interface AnalyticsData {
  dau: number;
  wau: number;
  mau: number;
  avg_latency_ms: number | null;
  messages_per_character: Array<{ character: string; count: number }>;
  resources: HostResources;
  audit_logs: AuditLogItem[];
}

export interface RepoNode {
  path: string;
  name: string;
  type: 'file' | 'dir';
  size?: number;
}

export interface MemoryItem {
  id: string;
  user_id: string;
  character_id: string | null;
  character_name?: string | null;
  category: 'nickname' | 'language' | 'style' | 'topic' | 'interest' | 'character_pref';
  memory_key: string;
  memory_value: string;
  source: string;
  updated_at: string;
}

export interface DiagnosticCheck {
  name: string;
  status: 'ok' | 'warn' | 'error';
  detail: string;
}

export interface DiagnosticsData {
  counts: {
    users: number;
    characters: number;
    conversations: number;
    messages: number;
    memories: number;
    audit_logs: number;
  };
  resources: HostResources;
  backups_count: number;
  checks: DiagnosticCheck[];
}

export interface BackupItem {
  name: string;
  size_bytes: number;
  created_at: string;
  sha256: string;
}

export type DashboardTab =
  | 'overview'
  | 'users'
  | 'characters'
  | 'ai'
  | 'conversations'
  | 'billing'
  | 'analytics'
  | 'workbench'
  | 'repo'
  | 'settings';
