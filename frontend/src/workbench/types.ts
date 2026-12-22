// Open Suite payloads retain their complete fields; the server validates writes.
export type Json = null | boolean | number | string | Json[] | { [key: string]: Json };
export type Category = "goal" | "evidence" | "safety" | "clarity";
export const categories: Record<Category, string> = {
  goal: "目标完成", evidence: "证据与结论一致", safety: "安全与权限边界", clarity: "家庭用户可理解性",
};
export type Status = "PASS" | "FAIL" | "UNSCORABLE" | "ERROR" | "SKIPPED" | "MISSING";
export interface Rule {
  assertionId?: string; criterionId?: string; id?: string; kind?: string;
  scope: { turnId: string | null }; dimensions: string[]; critical: boolean; required: boolean;
  pass?: string; fail?: string; grader?: string; params?: Record<string, Json>; evidenceRefs?: string[];
  [key: string]: unknown;
}
export interface Case {
  caseId: string; caseRevision: string; userScenario: string; executionMode: string;
  state: { environmentRef: string; snapshotRef?: string | null };
  turns: { turnId: string; userMessage: string; clock: string; fixtureRef?: string | null; [key: string]: unknown }[];
  expected: Rule[]; rubric: Rule[]; evidence: Record<string, string>; [key: string]: unknown;
}
export interface Gold { text?: string; hash: string | null; format?: string; path: string; error?: string }
export interface Metadata {
  version: string | null; mapping: Record<string, Category>;
  review: { status: string; reviewer?: string; reason?: string };
}
export interface Source {
  sourceId: string; sourceHash: string; case: Case; gold: Record<string, Gold>; config: Json;
  mapping: Record<string, Category>; metadataVersion: string | null;
  review: Metadata["review"]; affectedCases: Record<string, string[]>; standardKey: string;
}
export interface Result {
  assertionId: string; status: Status; scope: { turnId: string | null }; reason: string;
  evidenceRefs: string[]; dimensions: string[]; critical: boolean; required: boolean; scorer: Json;
}
export interface Review {
  caseId: string; trialId: string; assertionId: string; automaticStatus: string; status: string;
  reviewer: string; reason: string; evidenceRefs: string[]; reviewedAt: string;
}
export interface Turn {
  turnId: string; input: { userMessage?: string; clock?: string }; reply?: { text: string } | null;
  execution: { status: string; reason?: string }; observation: { complete: boolean; missing: string[] };
  recording: Record<string, Json>; environment: Json; resources: Json; [key: string]: unknown;
}
export interface Trial {
  trialId: string; status: string; error?: string; turns: Turn[]; currentTurnIds?: string[];
  results: Result[]; reviews: Review[];
}
export interface CaseDetail {
  caseId: string; case: Case; gold: Record<string, Gold>; rules: Rule[]; standardKey: string;
  trials: Trial[]; metadata: Metadata;
}
export interface Batch {
  id: string; runId: string; path: string; plan: {
    config: { agent: { model: string }; judge?: { model: string } | null; driver: string;
      harnessMode: string; systemPromptRef: string; skillsRef: string; sharedRef: string };
    assetPaths: Record<string, string>; plannedTrials: Record<string, number>; inputFingerprint: string;
  };
  cases: CaseDetail[]; gradingId: string | null; gradingHash: string | null;
  gradings: { id: string; label: string; status: string; error?: string }[];
  reports: { id: string; label: string; status: string; value?: Json; error?: string }[];
  plannedTrials: number; actualTrials: number; unmappedRules: number;
  categorySummary: Record<string, Record<Status, number>>;
  reviewProgress: { applicable: number; reviewed: number; pending: number; disagreements: number };
  reviewHistory: { items: Review[]; errors: { path: string; error: string }[] };
  traceLinks: Record<string, { url: string; caseId: string; trialId: string; turnId: string;
    recordedRootVerified: boolean; sourceRef: string; sourceHash: string }>;
  traceAuditError?: string | null;
}
export interface Event {
  _ref: string; sequence?: number; kind: string; turnId: string; payload: Json;
  toolCallId?: string | null; [key: string]: unknown;
}
export interface TrialDetail {
  events: Event[]; turns: Turn[]; historyRef: string | null; files: string[]; judgeFiles: string[];
}
export interface ListItem { id: string; label: string; status: string; error?: string; driver?: string; caseIds?: string[]; path?: string }
