import { useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  fetchSddWorkflowCatalog,
  type AgentSlotDefinition,
  type SddPhaseDefinition,
  type SddQualityGatesSupport,
  type SddWorkflowCatalog,
} from "@/lib/api/api";
import type { DocKey } from "@/lib/types";

export const DEFAULT_SDD_WORKFLOW_CATALOG: SddWorkflowCatalog = {
  phases: [
    {
      phase_id: "discovery",
      document_key: "brief",
      scope: "project_global",
      order: 1,
      visibility: "user_facing",
      depends_on_phase_ids: [],
      supported_quality_gates: { clarify: true, analyze: false, checklist: false },
      supports_chat: true,
      supports_ai_generation: true,
      supports_translation: true,
      short_indicator: "",
    },
    {
      phase_id: "roadmap",
      document_key: "roadmap",
      scope: "project_global",
      order: 2,
      visibility: "user_facing",
      depends_on_phase_ids: ["discovery"],
      supported_quality_gates: { clarify: true, analyze: true, checklist: false },
      supports_chat: true,
      supports_ai_generation: true,
      supports_translation: true,
      short_indicator: "",
    },
    {
      phase_id: "specs",
      document_key: "specs",
      scope: "project_global",
      order: 3,
      visibility: "user_facing",
      depends_on_phase_ids: ["roadmap"],
      supported_quality_gates: { clarify: false, analyze: false, checklist: false },
      supports_chat: false,
      supports_ai_generation: true,
      supports_translation: false,
      short_indicator: "",
    },
    {
      phase_id: "overview",
      document_key: "overview",
      scope: "per_specification",
      order: 4,
      visibility: "user_facing",
      depends_on_phase_ids: ["roadmap", "specs"],
      supported_quality_gates: { clarify: false, analyze: true, checklist: true },
      supports_chat: true,
      supports_ai_generation: true,
      supports_translation: true,
      short_indicator: "O",
    },
    {
      phase_id: "requirements",
      document_key: "requirements",
      scope: "per_specification",
      order: 5,
      visibility: "user_facing",
      depends_on_phase_ids: ["overview"],
      supported_quality_gates: { clarify: true, analyze: true, checklist: true },
      supports_chat: true,
      supports_ai_generation: true,
      supports_translation: true,
      short_indicator: "R",
    },
    {
      phase_id: "code",
      document_key: "code",
      scope: "per_specification",
      order: 9,
      visibility: "user_facing",
      depends_on_phase_ids: ["requirements"],
      supported_quality_gates: { clarify: false, analyze: false, checklist: false },
      supports_chat: false,
      supports_ai_generation: false,
      supports_translation: false,
      short_indicator: "C",
    },
  ],
  agent_slots: [
    {
      slot_key: "clarifier",
      phase_id: "transversal",
      slot_role: "assistant",
      visibility: "user_facing",
      required_for_workspace_readiness: true,
      uses_opencode_catalog: false,
    },
    {
      slot_key: "chat",
      phase_id: "transversal",
      slot_role: "assistant",
      visibility: "user_facing",
      required_for_workspace_readiness: true,
      uses_opencode_catalog: false,
    },
    {
      slot_key: "translator",
      phase_id: "transversal",
      slot_role: "translator",
      visibility: "user_facing",
      required_for_workspace_readiness: false,
      uses_opencode_catalog: false,
    },
    {
      slot_key: "discovery.creator",
      phase_id: "discovery",
      slot_role: "creator",
      visibility: "user_facing",
      required_for_workspace_readiness: true,
      uses_opencode_catalog: false,
    },
    {
      slot_key: "discovery.reviewer",
      phase_id: "discovery",
      slot_role: "reviewer",
      visibility: "user_facing",
      required_for_workspace_readiness: true,
      uses_opencode_catalog: false,
    },
    {
      slot_key: "roadmap.creator",
      phase_id: "roadmap",
      slot_role: "creator",
      visibility: "user_facing",
      required_for_workspace_readiness: true,
      uses_opencode_catalog: false,
    },
    {
      slot_key: "roadmap.reviewer",
      phase_id: "roadmap",
      slot_role: "reviewer",
      visibility: "user_facing",
      required_for_workspace_readiness: true,
      uses_opencode_catalog: false,
    },
    {
      slot_key: "specs.creator",
      phase_id: "specs",
      slot_role: "creator",
      visibility: "user_facing",
      required_for_workspace_readiness: true,
      uses_opencode_catalog: false,
    },
    {
      slot_key: "specs.reviewer",
      phase_id: "specs",
      slot_role: "reviewer",
      visibility: "user_facing",
      required_for_workspace_readiness: true,
      uses_opencode_catalog: false,
    },
    {
      slot_key: "overview.creator",
      phase_id: "overview",
      slot_role: "creator",
      visibility: "user_facing",
      required_for_workspace_readiness: true,
      uses_opencode_catalog: false,
    },
    {
      slot_key: "overview.reviewer",
      phase_id: "overview",
      slot_role: "reviewer",
      visibility: "user_facing",
      required_for_workspace_readiness: true,
      uses_opencode_catalog: false,
    },
    {
      slot_key: "requirements.creator",
      phase_id: "requirements",
      slot_role: "creator",
      visibility: "user_facing",
      required_for_workspace_readiness: true,
      uses_opencode_catalog: false,
    },
    {
      slot_key: "requirements.reviewer",
      phase_id: "requirements",
      slot_role: "reviewer",
      visibility: "user_facing",
      required_for_workspace_readiness: true,
      uses_opencode_catalog: false,
    },
    {
      slot_key: "code",
      phase_id: "code",
      slot_role: "code_generator",
      visibility: "user_facing",
      required_for_workspace_readiness: true,
      uses_opencode_catalog: true,
    },
  ],
  translatable_document_keys: ["brief", "overview", "requirements", "roadmap", "steering"],
};

let cachedSddWorkflowCatalog: SddWorkflowCatalog = DEFAULT_SDD_WORKFLOW_CATALOG;

export function getLatestSddWorkflowCatalog(): SddWorkflowCatalog {
  return cachedSddWorkflowCatalog;
}

/**
 * Catálogo canónico de fases SDD y slots de agentes servido por GET /api/v1/agents/sdd-workflow.
 */
export function useSddWorkflowCatalog(): SddWorkflowCatalog {
  const { data } = useQuery({
    queryKey: ["sdd_workflow_catalog"],
    staleTime: 60_000,
    queryFn: fetchSddWorkflowCatalog,
    placeholderData: DEFAULT_SDD_WORKFLOW_CATALOG,
  });

  const resolved = data ?? DEFAULT_SDD_WORKFLOW_CATALOG;
  useEffect(() => {
    cachedSddWorkflowCatalog = resolved;
  }, [resolved]);

  return resolved;
}

export function getUserFacingSddPhases(catalog: SddWorkflowCatalog): SddPhaseDefinition[] {
  return catalog.phases
    .filter((phase) => phase.visibility === "user_facing")
    .sort((a, b) => a.order - b.order);
}

export function getUserFacingGlobalPhases(catalog: SddWorkflowCatalog): SddPhaseDefinition[] {
  return getUserFacingSddPhases(catalog).filter((phase) => phase.scope === "project_global");
}

export function getUserFacingSpecificationPhases(
  catalog: SddWorkflowCatalog,
): SddPhaseDefinition[] {
  return getUserFacingSddPhases(catalog).filter((phase) => phase.scope === "per_specification");
}

export function getUserFacingSpecificationDocumentKeys(catalog: SddWorkflowCatalog): DocKey[] {
  return getUserFacingSpecificationPhases(catalog).map((phase) => phase.document_key as DocKey);
}

export function getRequiredReadinessSlotKeys(catalog: SddWorkflowCatalog): string[] {
  return catalog.agent_slots
    .filter((slot: AgentSlotDefinition) => slot.required_for_workspace_readiness)
    .map((slot) => slot.slot_key);
}

export function getQualityGatesSupportForDocumentKey(
  catalog: SddWorkflowCatalog,
  documentKey: string,
): SddQualityGatesSupport {
  const matched = catalog.phases.find(
    (phase) => phase.document_key === documentKey || phase.phase_id === documentKey,
  );
  return matched?.supported_quality_gates ?? { clarify: false, analyze: false, checklist: false };
}

export function getAssignedAgentCountForPhase(
  catalog: SddWorkflowCatalog,
  phaseId: string,
): number {
  const phase = catalog.phases.find((entry) => entry.phase_id === phaseId);
  const directSlotsCount = catalog.agent_slots.filter((slot) => slot.phase_id === phaseId).length;
  if (!phase) return directSlotsCount;
  const qualityGateAgentsCount =
    (phase.supported_quality_gates.clarify ? 1 : 0) +
    (phase.supported_quality_gates.analyze ? 1 : 0) +
    (phase.supported_quality_gates.checklist ? 1 : 0);
  return directSlotsCount + qualityGateAgentsCount;
}
