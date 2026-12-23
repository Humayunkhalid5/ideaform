export type Category = "business" | "software" | "technology";
export type HelpLevel = "evaluate" | "research" | "blueprint" | "everything";
export type ProjectStatus = "draft" | "analysing" | "ready" | "failed" | "archived";
export type RequirementType = "functional" | "non_functional" | "constraint" | "assumption";
export type Priority = "must" | "should" | "could";
/** non_technical: IdeaForm decides every detail; technical: the user reviews and edits. */
export type Expertise = "non_technical" | "technical";
export type Confidence = "low" | "medium" | "high";
export type ClaimLabel = "verified_fact" | "assumption" | "ai_suggestion";
export type DimensionKey =
  | "technical_feasibility"
  | "market_opportunity"
  | "competition"
  | "business_model"
  | "resource_requirements"
  | "execution_complexity";

export interface StructuredIdea {
  category?: Category;
  problem?: string;
  target_users?: string[];
  key_features?: string[];
  technologies_mentioned?: string[];
  missing_information?: string[];
  clarity?: IdeaClarity;
  requirement_suggestions?: RequirementSuggestion[];
  /** non-technical projects: the founder's own words (idea_text holds IdeaForm's brief) */
  user_text?: string;
  auto_completed?: AutoCompleted;
}

export interface AutoCompleted {
  answers: { question: string; answer: string }[];
  decisions: string[];
}

export interface IdeaClarity {
  vague: boolean;
  reasons: string[];
  questions: string[];
  auto_completed?: boolean;
}

export interface Requirement {
  id: string;
  req_type: RequirementType;
  description: string;
  priority: Priority | null;
  source: string | null;
  confirmed: boolean;
  /** research suggestions: why, and the focused excerpts behind it */
  rationale?: string | null;
  evidence?: { title: string | null; url: string | null; excerpt: string; need?: string | null }[] | null;
}

export interface Project {
  id: string;
  title: string;
  category: Category;
  help_level: HelpLevel;
  status: ProjectStatus;
  expertise: Expertise;
  /** where the founder is based ("Lahore, Pakistan"); drives the launch plan's local search */
  location: string | null;
  current_version_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface ProjectVersion {
  id: string;
  version_no: number;
  idea_text: string;
  structured_idea: Record<string, unknown> | null;
  change_summary: string | null;
  created_at: string;
}

export interface VersionSummary {
  id: string;
  version_no: number;
  change_summary: string | null;
  parent_version_id: string | null;
  has_structure: boolean;
  is_current: boolean;
  created_at: string;
}

export interface VersionDetail extends ProjectVersion {
  parent_version_id: string | null;
  is_current: boolean;
  requirements: Requirement[];
}

export interface ProjectDetail extends Project {
  version: ProjectVersion | null;
  requirements: Requirement[];
  /** where the automatic pipeline stands for the current version */
  analysis: AnalysisState;
}

/** full: everything again; resume: only what is missing; refresh: follow changed requirements */
export type AnalysisMode = "full" | "resume" | "refresh";

export interface AnalysisState {
  evaluated: boolean;
  blueprint_missing: string[];
  complete: boolean;
  active_run_id: string | null;
  last_run_id: string | null;
  last_run_status: string | null;
  /** why the last run stopped early (e.g. the AI provider's daily limit), if it did */
  last_run_stopped: string | null;
  last_run_finished_at: string | null;
  /** the requirements changed after the last evaluation: the analysis updates itself */
  stale: boolean;
  spec_changed_at: string | null;
  /** newest result written for this version; moves as each step of a run lands */
  progress_at?: string | null;
}

export interface User {
  id: string;
  email: string;
  full_name: string | null;
  daily_token_limit: number | null;
  created_at: string;
}

export interface Run {
  id: string;
  project_id: string;
  version_id: string | null;
  agent_name: string;
  status: "queued" | "running" | "succeeded" | "failed";
  model_name: string | null;
  tokens_in: number | null;
  tokens_out: number | null;
  error_message: string | null;
  started_at: string | null;
  finished_at: string | null;
}

export type KnowledgeBase = "A" | "B" | "C";

export interface Source {
  id: string;
  kb: KnowledgeBase;
  title: string | null;
  url: string | null;
  publisher: string | null;
  source_type: string | null;
  published_at: string | null;
  retrieved_at: string;
  licence_note: string | null;
  attribution: string | null;
  restricted: boolean;
  adapter: string | null;
  category: string | null;
  chunk_count: number;
  preview: string | null;
  /** requirement-focused view: only what in this document serves the project's needs */
  relevance: number;
  relevant: boolean;
  highlights: { text: string; need: string | null }[];
  needs: string[];
}

export interface Passage {
  chunk_id: string;
  source_id: string;
  kb: KnowledgeBase;
  chunk_index: number;
  content: string;
  title: string | null;
  url: string | null;
  publisher: string | null;
  source_type: string | null;
  published_at: string | null;
  retrieved_at: string | null;
  licence_note: string | null;
  score: number;
  ranks: Record<string, number | boolean>;
}

export interface SourceDetail extends Source {
  passages: Passage[];
}

export interface SearchResult {
  query: string;
  mode: "hybrid" | "vector" | "keyword";
  passages: Passage[];
  evidence_block: string;
}

export interface CrawlPage {
  id: string;
  url: string;
  final_url: string | null;
  domain: string;
  http_status: number | null;
  robots_allowed: boolean;
  skip_reason: string | null;
  fetch_ms: number | null;
  discovery_source: string | null;
  source_id: string | null;
  error_message: string | null;
  fetched_at: string;
}

export interface ScrapeJob {
  id: string;
  run_id: string | null;
  status: string;
  pages_requested: number | null;
  pages_fetched: number | null;
  pages_skipped_robots: number | null;
  pages_rejected: number | null;
  started_at: string | null;
  finished_at: string | null;
  pages: CrawlPage[];
}

export interface ResearchSummary {
  queries: { query: string; intent: string; hits: number; origin: string }[];
  pages_requested: number;
  pages_fetched: number;
  pages_stored: number;
  pages_skipped_robots: number;
  pages_rejected: number;
  sources: number;
  unanswered_questions: string[];
  seconds: number;
}

export interface RunWithOutput extends Run {
  output: ResearchSummary | Record<string, unknown> | null;
}

export interface KnowledgeStats {
  kb: Record<KnowledgeBase, number>;
  chunks: Record<KnowledgeBase, number>;
  embedding_column: string;
  web_lookups_today: number;
  web_sources: string[];
}

// ------------------------------------------------------------------ Phase 3: evaluation

export interface Claim {
  text: string;
  label: ClaimLabel;
  evidence_ids: string[];
}

export interface EvidenceRef {
  id: string;
  chunk_id: string;
  source_id: string;
  kb: KnowledgeBase;
  title: string | null;
  url: string | null;
  publisher: string | null;
  published_at: string | null;
  snippet: string;
}

export interface DimensionScore {
  dimension: DimensionKey;
  label: string;
  score: number;
  confidence: Confidence;
  explanation: string;
  evidence_ids: string[];
  claims: Claim[];
  assumptions: string[];
  recommendations: string[];
  change_reason: string | null;
  previous_score: number | null;
}

export type Level = "low" | "medium" | "high";

export interface EvaluationRisk {
  id: string;
  title: string;
  description: string;
  severity: Level;
  likelihood: Level;
  mitigation: string;
  dimension: DimensionKey | null;
  evidence_ids: string[];
}

export type Decision = "accepted" | "rejected" | "edited";

export interface ImprovementSuggestion {
  id: string;
  title: string;
  rationale: string;
  change: string;
  expected_effect: string;
  dimension_affected: DimensionKey | null;
  dimension_label: string;
  evidence_ids: string[];
  /** requirement rows this change adds to the next version */
  requirements?: { req_type: RequirementType; description: string; priority: Priority }[];
  decision: Decision | null;
  edited_text?: string;
}

export interface CompetitorRow {
  id: string;
  name: string;
  website: string | null;
  description: string | null;
  target_customers: string | null;
  pricing: string | null;
  strengths: string[] | null;
  weaknesses: string[] | null;
  differentiation_opportunity: string | null;
  source_url: string | null;
  evidence_ids: string[] | null;
}

export interface BusinessModel {
  customer_segments: string[];
  value_proposition: string;
  channels: string[];
  revenue_streams: string[];
  cost_structure: string[];
  pricing_options: { name: string; model: string; price_point: string; rationale: string }[];
  key_metrics: string[];
  assumptions: string[];
  evidence_ids: string[];
}

export interface Evaluation {
  id: string;
  version_id: string;
  version_no: number;
  created_at: string;
  summary: string | null;
  overall_score: number | null;
  disclaimer: string | null;
  dimensions: DimensionScore[];
  risks: EvaluationRisk[];
  devils_advocate: string | null;
  critique: { hidden_assumptions?: string[]; must_be_true?: string[] };
  improvements: ImprovementSuggestion[];
  alternatives: string[];
  business_model: BusinessModel | null;
  competitors: CompetitorRow[];
  evidence: EvidenceRef[];
  notices: string[];
  baseline_evaluation_id: string | null;
  run_id: string | null;
  model_name: string | null;
  prompt_version: string | null;
  /** quick scores a running analysis shows before its research is in; the full evaluation replaces them */
  preliminary?: boolean;
}

export interface DimensionDiff {
  dimension: DimensionKey;
  label: string;
  score_a: number | null;
  score_b: number | null;
  delta: number | null;
  confidence_a: Confidence | null;
  confidence_b: Confidence | null;
  reason: string;
}

export interface Comparison {
  project_id: string;
  a: number;
  b: number;
  evaluation_a: string;
  evaluation_b: string;
  overall_a: number | null;
  overall_b: number | null;
  overall_delta: number | null;
  summary: string;
  dimensions: DimensionDiff[];
  risks_added: string[];
  risks_removed: string[];
  requirements_added: string[];
  requirements_removed: string[];
  idea_diff: { op: "equal" | "added" | "removed"; text: string }[];
  change_summary: string | null;
}

// ---------------------------------------------------------------- Phase 4: blueprint

export type ArtifactType =
  | "ui_ux"
  | "architecture"
  | "database_schema"
  | "api_spec"
  | "prd"
  | "roadmap"
  /** business projects only: the real-world startup launch plan */
  | "launch_plan";

export type ReportType = "feasibility_report" | "business_model";

export interface Artifact {
  id: string;
  artifact_type: ArtifactType | ReportType;
  title: string;
  format: string;
  content: string;
  data: {
    result?: Record<string, unknown>;
    review_notes?: string[];
    references?: { id: string; title: string | null; url: string | null }[];
    based_on?: Record<string, number>;
    notices?: string[];
    model?: string | null;
    prompt_version?: string;
  } | null;
  artifact_version: number;
  edited_by_user: boolean;
  instructions: string | null;
  run_id: string | null;
  created_at: string;
  stale_inputs: ArtifactType[];
  /** a running analysis shows this earlier version's section until the new version has its own */
  from_version_no?: number | null;
}

export interface Blueprint {
  project_id: string;
  version_no: number;
  artifacts: Artifact[];
  missing: ArtifactType[];
  has_evaluation: boolean;
}

// ---------------------------------------------------------------- Phase 5: orchestration, export, history

export type StepName =
  | "understanding"
  | "first_sources"
  | "research"
  | "knowledge_insights"
  | "preliminary_evaluation"
  | "evaluation"
  | "evidence_validation"
  | "improvement"
  | "business"
  | "product_design"
  | "technical_architect"
  | "documentation";

export interface AnalysisStep {
  step: StepName;
  label: string;
  status: "running" | "succeeded" | "failed" | "skipped";
  run_id?: string | null;
  attempt?: number;
  seconds?: number;
  reason?: string;
  error?: string;
  /** improvement step (non-technical projects): the automatic apply-and-re-evaluate rounds */
  rounds?: ImprovementRound[];
  stop_reason?: string;
  best_overall_score?: number | null;
}

export interface ImprovementRound {
  round: number;
  version_no: number;
  from: number | null;
  to: number | null;
  changes: number;
}

export interface AnalysisOutput {
  steps: AnalysisStep[];
  depth?: string;
  evaluation_id?: string | null;
  overall_score?: number | null;
  evidence?: number | null;
  sources?: number | null;
  artifacts?: Record<string, number>;
  low_confidence: string[];
  notices: string[];
  errors: string[];
  stopped?: string | null;
  tokens?: number;
  seconds?: number;
}

export interface TrackedRun extends Run {
  parent_run_id: string | null;
  prompt_version: string | null;
  duration_seconds: number | null;
  input: Record<string, unknown> | null;
  output: Record<string, unknown> | null;
  steps?: TrackedRun[];
}

export interface ReportsResponse {
  version_no: number;
  has_evaluation: boolean;
  reports: Artifact[];
}

export interface HistoryArtifactVersion {
  id: string;
  artifact_version: number;
  edited_by_user: boolean;
  instructions: string | null;
  created_at: string;
  run_id: string | null;
}

export interface HistoryVersion {
  id: string;
  version_no: number;
  is_current: boolean;
  parent_version_id: string | null;
  idea_text: string;
  created_at: string;
  understood: boolean;
  evaluations: { id: string; overall_score: number | null; created_at: string; model_name: string | null }[];
  artifacts: { artifact_type: string; title: string; versions: HistoryArtifactVersion[] }[];
}

export interface ProjectHistory {
  project_id: string;
  versions: HistoryVersion[];
  runs: TrackedRun[];
}

export type ExportFormat = "pdf" | "docx" | "md" | "zip";

/** What the whole knowledge says about the project's requirements (authentic excerpts only) */
export interface Insights {
  groups: {
    need: string;
    items: { text: string; title: string | null; url: string | null; kb: string; source_type: string | null }[];
  }[];
  by_kb: Record<string, number>;
  knowledge_size: Record<string, number>;
}

/** Which requirements the knowledge supports (RAG), most important first */
export interface Coverage {
  checked: number;
  total: number;
  rows: {
    description: string;
    priority: Priority | null;
    covered: boolean;
    excerpt: Insights["groups"][number]["items"][number] | null;
  }[];
}

export type SuggestionStatus = "open" | "added" | "dismissed";

/** A suggested next requirement that closes a gap the idea text leaves open. */
export interface RequirementSuggestion {
  id: string;
  req_type: RequirementType;
  description: string;
  priority: Priority;
  addresses: string;
  rationale: string;
  status: SuggestionStatus;
}

export type AdviceKind = "add_requirement" | "update_requirement" | "remove_requirement" | "update_idea";
export type AdviceStatus = "open" | "accepted" | "edited" | "dismissed" | "skipped";
export type AdviceDecision = "accepted" | "edited" | "dismissed";

export interface AdviceRecommendation {
  id: string;
  kind: AdviceKind;
  title: string;
  rationale: string;
  text: string;
  req_type: RequirementType;
  priority: Priority;
  target_requirement_id: string | null;
  target_text: string | null;
  expected_effect: string;
  dimension_affected: DimensionKey | null;
  dimension_label: string;
  evidence_ids: string[];
  status: AdviceStatus;
  edited_text?: string;
}

export interface Advice {
  run_id: string | null;
  created_at?: string;
  is_current?: boolean;
  current_version_no?: number;
  version_no?: number;
  evaluation_id?: string | null;
  summary?: string;
  recommendations: AdviceRecommendation[];
  evidence?: EvidenceRef[];
  evidence_total?: number;
  business_evidence?: number;
  notes?: string[];
  applied_version_no?: number;
}

export interface AdviceApplyResult {
  added: number;
  updated: number;
  removed: number;
  idea_changes: number;
  new_version_no: number | null;
  skipped: string[];
  advice: Advice;
}

// ---------------------------------------------------------------- source insights (NLP enrichment)

export interface EnrichmentReference {
  ref_id: string;
  chunk_id: string;
  kb: string;
  title: string | null;
  url: string | null;
  section: string | null;
  publisher: string | null;
  published_at: string | null;
  chunk_index: number;
  quote: string;
  note: string;
}

export interface EnrichmentInsight {
  insight: string;
  ref_ids: string[];
  citations: string[];
  requirement: string;
  cross_domain: boolean;
}

export interface EnrichmentImprovement {
  title: string;
  change: string;
  ref_ids: string[];
  citations: string[];
  dimension: string;
  requirements: string[];
}

export interface Enrichment {
  prompt: string;
  core_intent: string;
  sub_queries: string[];
  hyde_passage: string;
  verified_references: EnrichmentReference[];
  extracted_insights: EnrichmentInsight[];
  project_improvements: EnrichmentImprovement[];
  missing_data: string[];
  dropped: string[];
  retrieval: { candidates?: number; reranked?: number; queries?: number };
  timings_ms: Record<string, number>;
  model: string | null;
}

/** One geocoder result; also an area saved on a project. */
export interface GeoPlace {
  id: string;
  name: string;
  label: string;
  kind: string;
  lat: number;
  lon: number;
  /** south, north, west, east */
  bbox: [number, number, number, number] | null;
  origin: "search" | "device" | "saved";
}

/** The first area is the project's location. */
export interface AreasResponse {
  areas: GeoPlace[];
  location: string | null;
}

export type PlaceCategory =
  | "incubator" | "innovation" | "coworking" | "rental" | "commercial" | "university" | "support" | "company"
  /** a rent advert, shown on the map with the other places */
  | "space";

export type SpaceType = "office" | "shop" | "building" | "warehouse" | "factory" | "house" | "land";

/** What kind of place the project's idea needs. */
export interface PlaceNeeds {
  needs_space: boolean;
  summary: string;
  not_needed: string;
  space_types: SpaceType[];
  min_area_sqm: number;
  max_area_sqm: number;
  must_have: string[];
  place_kinds: PlaceCategory[];
}

export interface Rental {
  id: string;
  title: string;
  space_type: SpaceType;
  /** asking rent per month */
  price: number;
  currency: string;
  /** 0: not stated */
  area_sqm: number;
  locality: string;
  lat: number;
  lon: number;
  distance_m: number;
  url: string;
  updated: string | null;
  size_fits: boolean;
  /** far below similar adverts */
  price_check: boolean;
  best_value: boolean;
  reason: string;
}

export interface RentalsResponse {
  area_id: string;
  status: "ok" | "none" | "no_source" | "busy";
  source: string;
  city: string;
  listings: Rental[];
  radius_m: number;
  advertised: number;
  read: number;
  more_url: Partial<Record<SpaceType, string>>;
  checked_at: string;
}

export interface PlaceProof {
  source: "openstreetmap" | "wikidata" | "website" | "advert";
  url: string;
  /** words copied from the source */
  snippet: string;
  checked_at: string;
  updated: string | null;
}

export interface PlaceListing {
  id: string;
  name: string;
  category: PlaceCategory;
  kind: string;
  lat: number;
  lon: number;
  distance_m: number;
  address: string;
  /** "listed": written by the source; "mapped": read from the place's position on the map */
  address_source: "listed" | "mapped";
  approximate: boolean;
  phone: string;
  website: string;
  opening_hours: string;
  offers_rent: boolean;
  proofs: PlaceProof[];
}

export interface PlacesResponse {
  area_id: string;
  radius_m: number;
  wide_radius_m: number;
  listings: PlaceListing[];
  excluded: number;
  capped: number;
  /** categories that have more places than are listed */
  more_in: PlaceCategory[];
  websites_checked: boolean;
  websites_read: number;
  partial: boolean;
  /** some official pages are still being read: the same request again returns the rest */
  pending: boolean;
  notices: string[];
  fetched_at: string;
}

/** A question of an improved prompt that only the user can answer. */
export type PromptQuestion = { area: string; area_label: string; question: string; why: string };

/** POST /projects/improve-prompt: the completed text and what it covers. */
export type ImprovedPrompt = {
  prompt: string;
  /** details found in the user's words (stated) and added by IdeaForm (assumed), per area */
  areas: { key: string; label: string; stated: number; assumed: number }[];
  questions: PromptQuestion[];
};
