import type { AssistantRole } from "../types/supply";

/** Assistant UI constants (kept in sync with CopilotRequest limits in backend/app/models.py). */
export const NEXT_ACTIONS_QUESTION = "What should I do next?";

export const SUGGESTED_QUESTIONS: readonly string[] = [
  NEXT_ACTIONS_QUESTION,
  "Which facilities will run out first, and why?",
  "Which batches will expire unused?",
  "What do we need to purchase urgently?",
];

export const MAX_QUESTION_LENGTH = 500;

export const ROLE_OPTIONS: ReadonlyArray<{ value: AssistantRole; label: string }> = [
  { value: "network_coordinator", label: "Network supply coordinator" },
  { value: "facility_pharmacist", label: "Facility pharmacist" },
  { value: "procurement_officer", label: "Procurement officer" },
];
