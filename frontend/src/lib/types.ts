/* Domain types shared across the KOSMO app */

export type Theme = "light" | "dark";

export type DocKey =
  | "brief"
  | "roadmap"
  | "specs"
  | "overview"
  | "requirements"
  | "design"
  | "design_files"
  | "design_doc"
  | "design_json"
  | "design_research"
  | "design_review"
  | "steering"
  | "tasks"
  | "code";

export type View =
  | { kind: "home" }
  | { kind: "my-workspace" }
  | { kind: "new-project" }
  | { kind: "profile" }
  | { kind: "about" }
  | { kind: "global-settings"; tab: string }
  | { kind: "project-settings"; projectId: string; tab: string }
  | {
      kind: "workspace";
      projectId: string;
      specId: string | null;
      doc: DocKey;
      autoStartBrief?: boolean;
    };

export type ProviderKey = "deepseek" | "google" | "openai" | "anthropic" | "github";

export type AgentSpec = { provider: ProviderKey; model: string };

export type StageKey =
  | "discovery"
  | "roadmap"
  | "specs"
  | "overview"
  | "requirements"
  | "design"
  | "tasks";

export type StageAgents = { creator: AgentSpec; reviewer: AgentSpec };

export type AgentsConfig = {
  clarifier: AgentSpec;
  chat: AgentSpec;
  discovery: StageAgents;
  roadmap: StageAgents;
  specs: StageAgents;
  overview: StageAgents;
  requirements: StageAgents;
  design: StageAgents;
  tasks: StageAgents;
  code: AgentSpec;
  configured: boolean;
};

export type ApiKeys = Record<ProviderKey, string> & { render?: string };

export type AgentSlotKey =
  | "clarifier"
  | "chat"
  | `${StageKey}.creator`
  | `${StageKey}.reviewer`
  | "code";

export type SpecRef = {
  id: string;
  name: string;
  /** Project-language label for presentation. Never use as a technical identifier. */
  display_name?: string;
  description?: string;
  dependencies?: string | string[] | Record<string, unknown>;
};

export type ProjectStatus = "active" | "paused" | "archived";

export type ProjectMeta = {
  contentLanguage?: "es" | "en";
  id: string;
  name: string;
  description: string;
  status: ProjectStatus;
  /** ISO date string */
  updatedAt: string;
  cost: number;
  tokens: number;
  specsCount: number;
  metadataLocked?: boolean;
  tags: string[];
};

export type DocSlot = { specId: string | null; doc: DocKey };

// ── Quality Gates Types ──────────────────────────────────────────────────────

export type ChecklistDimension =
  | "Completeness"
  | "Clarity"
  | "Consistency"
  | "Measurability"
  | "Coverage";

export type ChecklistScenario =
  | "primary"
  | "alternate"
  | "exception"
  | "recovery"
  | "non_functional";

export type ChecklistItemStatus = "pending" | "satisfied" | "failed" | "deferred";

export type ChecklistFocus =
  | "general"
  | "ux"
  | "security"
  | "data"
  | "performance"
  | "api"
  | "accessibility";

export interface ChecklistItem {
  id: string;
  dimension: ChecklistDimension;
  question: string;
  reference?: string | null;
  scenario_type?: ChecklistScenario;
  status: ChecklistItemStatus;
  reviewer_note?: string | null;
}

export interface ChecklistResponse {
  id: string;
  project_id: string;
  spec_id?: string | null;
  doc_key: string;
  focus: string;
  items: ChecklistItem[];
  total_items: number;
  satisfied_items: number;
  created_at?: string;
  updated_at?: string;
  updated_content?: string | null;
}

export interface ClarifyOption {
  id: string;
  label: string;
  description: string;
}

export interface ClarifyProposedChange {
  doc_key: string;
  spec_id?: string | null;
  section: string;
  original_text: string;
  proposed_text: string;
  summary: string;
}

export interface ClarifyQuestion {
  question_id: string;
  question_number: number;
  category: string;
  question: string;
  why_it_matters: string;
  question_type: "multiple_choice" | "short_answer";
  options: ClarifyOption[];
  recommended_option?: string | null;
  user_answer?: string | null;
  proposed_change?: ClarifyProposedChange | null;
  change_applied?: boolean;
  status: "pending" | "answered" | "skipped";
}

export interface ClarifySessionResponse {
  id: string;
  project_id: string;
  spec_id?: string | null;
  doc_key: string;
  status: "active" | "completed" | "cancelled";
  questions_asked: number;
  max_questions: number;
  coverage_map: Record<string, string>;
  current_question?: ClarifyQuestion | null;
  questions?: ClarifyQuestion[];
  history: ClarifyQuestion[];
  is_finished: boolean;
  updated_content?: string | null;
  created_at?: string;
  updated_at?: string;
}

export type FindingSeverity = "critical" | "high" | "medium" | "low";
export type FindingCategory =
  | "duplication"
  | "ambiguity"
  | "underspecification"
  | "constitution_alignment"
  | "coverage"
  | "inconsistency";

export type FindingStatus = "open" | "acknowledged" | "resolved" | "wont_fix";

export interface AnalysisFinding {
  id: string;
  category: FindingCategory;
  severity: FindingSeverity;
  locations: string[];
  summary: string;
  recommendation: string;
  status: FindingStatus;
}

export interface AnalysisMetrics {
  requirements_count: number;
  tasks_count: number;
  coverage_percentage: number;
  critical_issues: number;
  high_issues: number;
  medium_issues: number;
  low_issues: number;
  unmapped_tasks: number;
  ambiguities: number;
  inconsistencies: number;
}

export interface AnalysisCoverageItem {
  requirement_id: string;
  requirement_text: string;
  mapped_tasks: string[];
  mapped_designs: string[];
  status: "covered" | "partial" | "uncovered";
}

export interface AnalysisReportResponse {
  id: string;
  project_id: string;
  spec_id?: string | null;
  doc_key: string;
  scope: "pre_task" | "full";
  findings: AnalysisFinding[];
  metrics: AnalysisMetrics;
  coverage_map: AnalysisCoverageItem[];
  updated_content?: string | null;
  created_at?: string;
  updated_at?: string;
}
