export interface DashboardOverview {
  headline: {
    title: string;
    subtitle: string;
    primary_cta: { label: string; href: string };
    secondary_cta: { label: string; href: string };
    practice_topics: Array<{
      topic_key: string;
      topic_label: string;
      status: string;
      mastery_score: number;
      href: string;
    }>;
  };
  urgent_interview: {
    event_id: string;
    start_at: string;
    minutes_left: number;
    application_id: string | null;
    company: string | null;
    title: string;
    hours_left: number;
    sprint_href: string;
  } | null;
  timeline: Array<{
    id: string;
    occurred_at: string;
    kind: string;
    title: string;
    detail: string;
    href: string;
  }>;
  quick_cards: Record<string, { label: string; summary: string; href: string }>;
  open_issues_count: number;
  latest_score?: number | null;
}

export interface KnowledgeGraphNode {
  id: string;
  type: string;
  position: { x: number; y: number };
  data: {
    topic_key: string;
    label: string;
    domain_group: string;
    status: "mastered" | "proficient" | "at_risk" | "gap" | "unassessed";
    score: number;
    confidence: number;
  };
}

export interface KnowledgeGraphEdge {
  id: string;
  source: string;
  target: string;
  type: string;
  data: { weight: number };
}

export interface KnowledgeGraph {
  nodes: KnowledgeGraphNode[];
  edges: KnowledgeGraphEdge[];
  summary: {
    total: number;
    mastered: number;
    at_risk: number;
    gap: number;
    unassessed: number;
  };
}

export interface NodeDetailPayload {
  state: {
    topic_key: string;
    topic_label: string;
    domain_group: string;
    status: string;
    mastery_score: number;
    confidence: number;
    prob_below_threshold: number;
    last_assessed_at: string | null;
    next_review_at: string | null;
  };
  issues: Array<{
    issue_key: string;
    type: string;
    title: string;
    severity: string;
    status: string;
    evidence_ids: string[];
  }>;
  recent_observations: Array<{
    id: string;
    quote: string;
    observation_type: string;
    score: number;
    reliability: number;
    source_type: string;
    observed_at: string;
  }>;
  score_history: Array<{ observed_at: string; score: number }>;
  related_resumes: Array<{ id: string; title: string; version: number }>;
}

export interface ResumeBasics {
  name: string;
  headline: string;
  phone: string;
  email: string;
  city: string;
  links: Array<{ label: string; url: string }>;
  avatar_url?: string | null;
}

export interface ResumeEducation {
  id: string;
  school: string;
  degree: string;
  major: string;
  start: string;
  end: string;
  gpa?: string;
  highlights: string[];
}

export interface ResumeExperience {
  id: string;
  company?: string;
  name?: string;
  role: string;
  start: string;
  end: string;
  tech_stack?: string[];
  bullets: string[];
}

export interface ResumeSkillGroup {
  group: string;
  items: string[];
}

export interface ResumeAward {
  title: string;
  date: string;
  detail?: string;
}

export interface ResumeContent {
  basics: ResumeBasics;
  education: ResumeEducation[];
  internships: ResumeExperience[];
  projects: ResumeExperience[];
  skills: ResumeSkillGroup[];
  awards: ResumeAward[];
  section_order: string[];
}

export interface ResumeStyleConfig {
  font_family: string;
  font_size_pt: number;
  line_height: number;
  page_margin_mm: number;
  accent_color: string;
  smart_one_page: boolean;
}

export interface ResumeSuggestion {
  id: string;
  section_path: string;
  source_quote: string;
  suggested_text: string;
  reason: string;
  status: string;
  created_at?: string;
}

export interface ResumeItem {
  id: string;
  user_id: string;
  title: string;
  template_id: string;
  target_job_id: string | null;
  target_job?: { id: string; company: string; title: string } | null;
  content_json: ResumeContent;
  style_config: ResumeStyleConfig;
  version: number;
  is_primary: boolean;
  created_at: string;
  updated_at: string;
  pending_suggestions_count?: number;
  pending_suggestions?: ResumeSuggestion[];
}

export interface ResumeRevision {
  id: string;
  version: number;
  content_json: ResumeContent;
  change_summary: string;
  created_at: string;
}

export interface QuestionBankItem {
  id: string;
  topic_key: string;
  topic_label: string;
  role_category: string;
  domain_group: string;
  difficulty_level: number;
  question_text: string;
  rubric: Array<{ point: string; weight: number; detail: string }>;
  followups: string[];
  reference_outline: string;
  common_pitfalls: string[];
  company_tags: string[];
  source_type: string;
}

export interface QuestionBankListResponse {
  items: QuestionBankItem[];
  total: number;
  page: number;
  page_size: number;
}

export interface InterviewOverview {
  memory_summary: {
    assessed_topics: number;
    at_risk_topics: number;
    gap_topics: number;
    mastered_topics: number;
  };
  issues: Array<{ topic_key: string; title: string; severity: string; status: string }>;
  continue_session: { id: string; status: string } | null;
  recommended_topic: { topic_key: string; label?: string | null } | null;
  sessions: Array<{
    id: string;
    session_kind: string;
    is_demo: boolean;
    status: string;
    interview_type: string;
    total_score: number | null;
    verdict: string | null;
    created_at: string | null;
  }>;
}

export interface InterviewTurn {
  id: string;
  turn_index: number;
  quota_type: string;
  topic_key: string;
  difficulty_level: number;
  question_text: string;
  followups: Array<{ question: string; answer?: string | null }>;
  answer_text: string | null;
  score: number | null;
  evaluation: Record<string, unknown> | null;
  retry_question_text: string | null;
  retry_answer_text: string | null;
  retry_score: number | null;
  retry_diff_summary: string | null;
  status: string;
}

export interface InterviewSessionPayload {
  session: {
    id: string;
    application_id: string | null;
    resume_id: string | null;
    interview_type: string;
    days_until_interview: number | null;
    status: string;
    total_score: number | null;
    verdict: string | null;
    report: Record<string, unknown> | null;
    blueprint: {
      mode?: string;
      slots?: Array<{ topic_key?: string; topic_label?: string; domain_group?: string }>;
      strategy?: { mode: string; days_until: number; exploration: number; target_weight: number };
      total_questions?: number;
    } | null;
    created_at: string | null;
    completed_at: string | null;
  };
  turns: InterviewTurn[];
  current_turn_id: string | null;
}

export interface InterviewReportTurn {
  id?: string;
  turn_index: number;
  topic_key: string;
  topic_label?: string;
  question_text: string;
  answer_text: string | null;
  score: number | null;
  evaluation?: Record<string, unknown> | null;
  followups?: Array<{ question: string; answer?: string | null }>;
  strengths?: unknown;
  blindspots?: unknown;
  reference_answer?: string | null;
  quote?: string | null;
}

export interface InterviewReportPayload {
  session: {
    id: string;
    session_kind: string;
    interview_type: string;
    status: string;
    application_id: string | null;
    job_id: string | null;
    resume_id: string | null;
    total_score: number | null;
    verdict: string | null;
    created_at: string | null;
    completed_at: string | null;
  };
  source_reliability: number;
  report: {
    overall_score: number;
    previous_score: number | null;
    verdict: string;
    verdict_label: string;
    speech_stats?: { duration_min: number; words_per_min: number; followup_count: number };
    topic_radar?: Array<{
      turn_index: number;
      topic_key: string;
      topic_label: string;
      score: number;
      target_score: number;
      passed: boolean;
    }>;
    general_abilities?: {
      dimensions: string[];
      current: number[];
      historical_avg: number[];
    };
    mastery_trend?: Array<{ date: string; score: number }>;
    memory_updates?: Array<{
      topic_key: string;
      topic_label?: string;
      before_score?: number;
      after_score?: number;
      delta?: number;
      summary?: string;
    }>;
    turns?: InterviewReportTurn[];
    post_interview_checklist?: {
      asked_topics?: string[];
      notes?: string;
      saved_at?: string;
    } | null;
  };
  turns?: InterviewReportTurn[];
  post_checklist?: {
    asked_topics?: string[];
    notes?: string;
    saved_at?: string;
  } | null;
}

export interface JobItem {
  id: string;
  company: string;
  title: string;
  role_category: string;
  employment_type: string;
  city: string;
  salary_range: string;
  source_url: string | null;
  raw_text: string;
  parsed_requirements: Array<{ topic_key: string; weight?: number; label?: string; requirement?: string }>;
  created_at: string;
  updated_at: string;
  applications?: Array<{ id: string; stage: string }>;
}

export interface ApplicationCard {
  id: string;
  job_id: string;
  company: string;
  title: string;
  employment_type: string;
  stage: string;
  position_order: number;
  resume_id: string | null;
  resume_revision_id: string | null;
  resume_title: string | null;
  resume_version: number | null;
  latest_resume_version: number | null;
  deadline_at: string | null;
  next_interview_id: string | null;
  next_interview_at: string | null;
  notes?: string | null;
}

export interface BoardColumn {
  id: string;
  title: string;
  stages: string[];
  items: ApplicationCard[];
}

export interface ApplicationBoard {
  metrics: {
    total: number;
    active: number;
    interviewed: number;
    offers: number;
    interview_rate: number;
  };
  columns: BoardColumn[];
}

export interface ScheduleEvent {
  id: string;
  application_id: string | null;
  title: string;
  event_type: "written_test" | "interview" | "deadline" | "other";
  start_at: string;
  end_at: string;
  location_or_link: string | null;
  status: string;
  company: string | null;
  job_title: string | null;
  has_sprint_pack: boolean;
}

export interface OfferWeights {
  compensation: number;
  growth: number;
  wlb: number;
  team: number;
  brand: number;
}

export interface OfferItem {
  id: string;
  company: string;
  role: string;
  city: string;
  base_monthly_k: number;
  months: number;
  sign_on_k: number;
  equity_annual_k: number;
  growth_score: number;
  wlb_score: number;
  team_score: number;
  brand_score: number;
  notes: string;
  annual_cash_k: number;
  first_year_total_k: number;
  weighted_score: number;
}

export interface LibraryDocItem {
  id: string;
  visibility: "private" | "system";
  folder: string;
  title: string;
  file_type: string;
  file_size_bytes: number;
  parse_status: string;
  chunk_count: number;
  created_at: string;
  updated_at: string;
}

export interface LibraryDocListResponse {
  items: LibraryDocItem[];
  total: number;
  page: number;
  page_size: number;
  folder_counts?: Record<string, number> | null;
}

export interface LibraryDocPreview {
  id: string;
  title: string;
  visibility?: "private" | "system";
  folder: string;
  chunks: number;
  content: string;
}

export interface ChatThread {
  id: string;
  title: string;
  context_application_id: string | null;
  updated_at: string;
}

export interface ChatCitation {
  index?: number;
  doc_id: string;
  doc_title?: string;
  title?: string;
  chunk_id?: string;
  heading_path?: string;
  snippet?: string;
  content?: string;
  score?: number;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  referenced_doc_ids?: string[];
  citations_json?: ChatCitation[];
  created_at: string;
}

export interface ModelProfile {
  id: string;
  name: string;
  is_default?: boolean;
  llm_provider?: string;
  base_url?: string;
  base_url_host?: string;
  model_fast: string;
  model_strong?: string | null;
  reasoning_effort?: string | null;
  api_key_masked?: string;
  api_key_configured: boolean;
  created_at?: string;
  updated_at?: string;
}

export interface ModelSettingsResponse {
  active_profile_id: string;
  default_profile: ModelProfile;
  profiles: ModelProfile[];
}

export interface SpeechSettings {
  trial_seconds?: number;
  qwen_available?: boolean;
  qwen_dictation?: boolean;
  qwen_read_aloud?: boolean;
  available_voices?: string[];
  asr_provider: "browser" | "openai_compatible" | "dashscope" | "local_sensevoice";
  asr_base_url: string;
  asr_model: string;
  dashscope_model: string;
  local_asr_url: string;
  local_asr_model: string;
  tts_provider: "edge_tts" | "browser";
  tts_voice: string;
  tts_rate: string;
  auto_vad: boolean;
  vad_silence_ms: number;
  asr_api_key_masked?: string;
  asr_api_key_configured?: boolean;
  dashscope_api_key_masked?: string;
  dashscope_api_key_configured?: boolean;
}

export interface MemorySourceItem {
  id: string;
  source_type: string;
  ref_id: string;
  version: number;
  reliability: number;
  occurred_at: string;
  is_superseded: boolean;
  content_preview: string;
}

export interface MemoryIssueItem {
  id: string;
  issue_key: string;
  issue_type: string;
  topic_key: string;
  title: string;
  severity: string;
  status: string;
  correction_note: string | null;
}

export interface SprintPackPayload {
  id?: string;
  application_id: string;
  generated_at?: string;
  content_json?: {
    company?: string;
    title?: string;
    hours_left?: number;
    summary?: string;
    high_prob_questions?: Array<{
      topic_key?: string;
      topic_label?: string;
      question: string;
      why_asked?: string;
      key_points?: string[];
    }>;
    resume_defenses?: Array<{
      claim: string;
      likely_probe: string;
      suggested_defense: string;
    }>;
    reverse_questions?: string[];
    checklist?: string[];
  };
}
