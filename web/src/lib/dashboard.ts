export interface DashboardCta {
  label: string;
  href: string;
}

export interface DashboardTimelineItem {
  id: string;
  occurred_at: string;
  kind: string;
  title: string;
  detail: string;
  href: string;
}

export interface DashboardQuickCard {
  label: string;
  summary: string;
  href: string;
}

export interface DashboardOverview {
  headline: {
    title: string;
    subtitle: string;
    primary_cta: DashboardCta;
    secondary_cta: DashboardCta;
  };
  urgent_interview: null | {
    application_id: string | null;
    company: string | null;
    title: string;
    hours_left: number;
    sprint_href: string;
  };
  timeline: DashboardTimelineItem[];
  quick_cards: Record<string, DashboardQuickCard>;
  open_issues_count: number;
}

export type KnowledgeStatus = "mastered" | "proficient" | "at_risk" | "gap" | "unassessed";

export interface KnowledgeGraphNode {
  id: string;
  type: "knowledge";
  position: { x: number; y: number };
  data: {
    topic_key: string;
    label: string;
    domain_group: string;
    status: KnowledgeStatus;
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

export interface KnowledgeNodeDetail {
  state: {
    topic_key: string;
    topic_label: string;
    domain_group: string;
    status: KnowledgeStatus;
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
    score: number | null;
    reliability: number;
    source_type: string;
    observed_at: string;
  }>;
  score_history: Array<{ observed_at: string; score: number }>;
  related_resumes: Array<{ id: string; title: string; version: number }>;
}
