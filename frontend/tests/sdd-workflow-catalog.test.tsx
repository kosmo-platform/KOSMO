import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { expect, test } from "bun:test";
import { createInstance } from "i18next";
import { renderToStaticMarkup } from "react-dom/server";
import { I18nextProvider } from "react-i18next";
import { ProjectTree } from "../src/components/kosmo/common";
import {
  getLatestSddWorkflowCatalog,
  getRequiredReadinessSlotKeys,
  getUserFacingGlobalPhases,
  getUserFacingSpecificationDocumentKeys,
} from "../src/hooks/use-sdd-workflow-catalog";
import en from "../src/i18n/locales/en.json";
import type { SddWorkflowCatalog } from "../src/lib/api/api";

test("default SDD workflow catalog omits removed metadata fields", () => {
  const catalog = getLatestSddWorkflowCatalog();
  const removedPhaseFields = new Set([
    "supports_ai_generation",
    "depends_on_phase_ids",
    "supports_chat",
  ]);
  const removedSlotFields = new Set(["slot_role", "visibility", "uses_opencode_catalog"]);

  for (const phase of catalog.phases) {
    for (const key of Object.keys(phase)) {
      expect(removedPhaseFields.has(key)).toBe(false);
    }
  }

  for (const slot of catalog.agent_slots) {
    for (const key of Object.keys(slot)) {
      expect(removedSlotFields.has(key)).toBe(false);
    }
    expect(Object.keys(slot).sort()).toEqual([
      "phase_id",
      "required_for_workspace_readiness",
      "slot_key",
    ]);
  }

  expect(getRequiredReadinessSlotKeys(catalog)).toContain("requirements.creator");
});

test("global and per-specification helpers order custom user-facing phases dynamically", () => {
  const baseCatalog = getLatestSddWorkflowCatalog();
  const customCatalog: SddWorkflowCatalog = {
    ...baseCatalog,
    phases: [
      ...baseCatalog.phases,
      {
        phase_id: "architecture_notes",
        document_key: "architecture_notes",
        scope: "project_global",
        order: 2.5,
        visibility: "user_facing",
        supported_quality_gates: { clarify: false, analyze: false, checklist: false },
        supports_translation: true,
        short_indicator: "",
      },
      {
        phase_id: "acceptance_criteria",
        document_key: "acceptance_criteria",
        scope: "per_specification",
        order: 6,
        visibility: "user_facing",
        supported_quality_gates: { clarify: false, analyze: true, checklist: false },
        supports_translation: true,
        short_indicator: "A",
      },
      {
        phase_id: "internal_only",
        document_key: "internal_only",
        scope: "project_global",
        order: 0,
        visibility: "headless_codegen",
        supported_quality_gates: { clarify: false, analyze: false, checklist: false },
        supports_translation: false,
        short_indicator: "",
      },
    ],
  };

  expect(getUserFacingGlobalPhases(customCatalog).map((phase) => phase.document_key)).toEqual([
    "brief",
    "roadmap",
    "architecture_notes",
    "specs",
  ]);

  expect(getUserFacingSpecificationDocumentKeys(customCatalog)).toEqual([
    "overview",
    "requirements",
    "acceptance_criteria",
    "code",
  ]);
});

test("ProjectTree renders custom project_global phase from workflow catalog", async () => {
  const i18nInstance = createInstance();
  await i18nInstance.init({
    lng: "en",
    resources: { en: { translation: en } },
  });

  const baseCatalog = getLatestSddWorkflowCatalog();
  const customCatalog: SddWorkflowCatalog = {
    ...baseCatalog,
    phases: [
      ...baseCatalog.phases,
      {
        phase_id: "glossary",
        document_key: "glossary",
        scope: "project_global",
        order: 2.5,
        visibility: "user_facing",
        supported_quality_gates: { clarify: false, analyze: false, checklist: false },
        supports_translation: false,
        short_indicator: "",
      },
    ],
  };

  const queryClient = new QueryClient();
  queryClient.setQueryData(["sdd_workflow_catalog"], customCatalog);

  const html = renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <I18nextProvider i18n={i18nInstance}>
        <ProjectTree
          projectId="proj-1"
          view={{ kind: "workspace", projectId: "proj-1", specId: null, doc: "brief" }}
          onPick={() => {}}
          onSettings={() => {}}
        />
      </I18nextProvider>
    </QueryClientProvider>,
  );

  expect(html).toContain("glossary");
});
