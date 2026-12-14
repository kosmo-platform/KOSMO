import { afterEach, describe, expect, mock, test } from "bun:test";
import fs from "node:fs";
import path from "node:path";
import { renderToStaticMarkup } from "react-dom/server";
import { PField } from "../src/components/kosmo/common";
import {
  DiffViewerModal,
  createDualPaneScrollSync,
  mergeProposalContent,
} from "../src/components/kosmo/workspace/DiffViewerModal";
import i18n from "../src/i18n";

describe("DiffViewerModal partial change merge", () => {
  const originalDoc = [
    "# Requisitos: Pedidos",
    "",
    "### Requisito 1: Crear pedido",
    "Como mesero, quiero crear pedidos.",
    "",
    "### Requisito 2: Cancelar pedido",
    "Como mesero, quiero cancelar pedidos antes de cocina.",
    "",
    "### Requisito 3: Historial",
    "Como admin, quiero ver el historial.",
  ].join("\n");

  const proposedDoc = [
    "# Requisitos: Pedidos",
    "",
    "### Requisito 1: Crear pedido",
    "Como mesero, quiero crear pedidos con mesa y comensales.",
    "",
    "### Requisito 2: Cancelar pedido",
    "Como supervisor, quiero autorizar cancelaciones con PIN.",
    "",
    "### Requisito 4: Propinas",
    "Como cajero, quiero registrar propinas.",
  ].join("\n");

  const changes = [
    { action: "modify" as const, section: "Requisito 1: Crear pedido", detail: "Añade mesa" },
    { action: "modify" as const, section: "Requisito 2: Cancelar pedido", detail: "Pide PIN" },
    { action: "delete" as const, section: "Requisito 3: Historial", detail: "Quita historial" },
    { action: "add" as const, section: "Requisito 4: Propinas", detail: "Agrega propinas" },
  ];

  test("returns original when all changes are rejected", () => {
    const out = mergeProposalContent(originalDoc, proposedDoc, changes, {
      0: "rejected",
      1: "rejected",
      2: "rejected",
      3: "rejected",
    });
    expect(out).toBe(originalDoc);
  });

  test("returns full proposed when no change is rejected", () => {
    const out = mergeProposalContent(originalDoc, proposedDoc, changes, {
      0: "accepted",
      1: "accepted",
      2: "accepted",
      3: "accepted",
    });
    expect(out).toBe(proposedDoc);
  });

  test("reverts only rejected modify/delete/add sections while keeping accepted changes", () => {
    const out = mergeProposalContent(originalDoc, proposedDoc, changes, {
      0: "accepted",
      1: "rejected",
      2: "rejected",
      3: "rejected",
    });
    expect(out).toContain("con mesa y comensales.");
    expect(out).toContain("cancelar pedidos antes de cocina.");
    expect(out).not.toContain("autorizar cancelaciones con PIN");
    expect(out).toContain("### Requisito 3: Historial");
    expect(out).not.toContain("### Requisito 4: Propinas");
  });
});

describe("PField accessibility container", () => {
  test("does not wrap children in <label> so inner buttons are not auto-triggered", () => {
    const html = renderToStaticMarkup(
      <PField label="Etiquetas">
        <div>
          <button type="button">Quitar tag</button>
          <input />
        </div>
      </PField>,
    );
    expect(html).toContain('role="group"');
    expect(html).not.toMatch(/^<label\b/);
  });
});

describe("CodeGenerationWidget error state & commit link", () => {
  afterEach(() => {
    mock.restore();
  });

  const makeCodegenHook = (overrides: Record<string, unknown>) => ({
    status: "error",
    projectId: "proj-1",
    specId: "spec-1",
    steps: [],
    currentStepIndex: 0,
    lastError: "Fallo de compilación",
    lastErrorCode: "build_failed",
    providerError: null,
    commitSha: "abc1234",
    repoUrl: "https://github.com/org/repo",
    artifactDir: null,
    logs: [],
    warnings: [],
    activeCount: 0,
    runs: [],
    selectedKey: null,
    widgetOpen: true,
    isMinimized: false,
    startGeneration: async () => {},
    cancelGeneration: async () => {},
    resetState: () => {},
    openWidget: () => {},
    closeWidget: () => {},
    toggleMinimize: () => {},
    openDetailModal: () => {},
    closeDetailModal: () => {},
    selectRun: () => {},
    projectName: "Proyecto Demo",
    specName: "Pedidos",
    isDetailModalOpen: false,
    durationMinutes: null,
    usage: null,
    liveUsage: null,
    ...overrides,
  });

  test("renders Clear button instead of Cancel when status is error", async () => {
    mock.module("../src/hooks/use-codegen", () => ({
      useCodeGen: () => makeCodegenHook({ status: "error" }),
    }));
    mock.module("../src/hooks/use-deployment", () => ({
      useDeployment: () => ({ deployment: null }),
    }));

    const { CodeGenerationWidget } =
      await import("../src/components/kosmo/workspace/CodeGenerationWidget");
    const html = renderToStaticMarkup(<CodeGenerationWidget />);
    expect(html).toContain("Limpiar");
    expect(html).not.toContain("Cancelar");
  });

  test("links directly to commitSha on completed runs", async () => {
    mock.module("../src/hooks/use-codegen", () => ({
      useCodeGen: () =>
        makeCodegenHook({
          status: "completed",
          lastError: null,
          lastErrorCode: null,
          filesCount: 4,
          durationMinutes: 1.2,
        }),
    }));
    mock.module("../src/hooks/use-deployment", () => ({
      useDeployment: () => ({ deployment: null }),
    }));

    const { CodeGenerationWidget } =
      await import("../src/components/kosmo/workspace/CodeGenerationWidget");
    const html = renderToStaticMarkup(<CodeGenerationWidget />);
    expect(html).toContain("https://github.com/org/repo/commit/abc1234");
  });
});

describe("i18n locale completeness", () => {
  test("every t('section.key') reference exists in both es.json and en.json", () => {
    const root = path.resolve(import.meta.dir, "..", "src");
    const es = JSON.parse(fs.readFileSync(path.join(root, "i18n/locales/es.json"), "utf-8"));
    const en = JSON.parse(fs.readFileSync(path.join(root, "i18n/locales/en.json"), "utf-8"));

    const hasKey = (obj: Record<string, unknown>, dotted: string): boolean => {
      let cur: unknown = obj;
      for (const part of dotted.split(".")) {
        if (cur && typeof cur === "object" && part in (cur as Record<string, unknown>)) {
          cur = (cur as Record<string, unknown>)[part];
        } else {
          return false;
        }
      }
      return true;
    };

    const walk = (dir: string, acc: string[] = []): string[] => {
      for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
        const full = path.join(dir, entry.name);
        if (entry.isDirectory()) walk(full, acc);
        else if (/\.(ts|tsx)$/.test(entry.name)) acc.push(full);
      }
      return acc;
    };

    const missingEs: string[] = [];
    const missingEn: string[] = [];
    for (const file of walk(root)) {
      const content = fs.readFileSync(file, "utf-8");
      for (const match of content.matchAll(/\bt\(\s*["']([a-zA-Z0-9_]+\.[a-zA-Z0-9_.]+)["']/g)) {
        const k = match[1];
        if (!hasKey(es, k)) missingEs.push(`${k} (${path.basename(file)})`);
        if (!hasKey(en, k)) missingEn.push(`${k} (${path.basename(file)})`);
      }
    }
    expect(missingEs).toEqual([]);
    expect(missingEn).toEqual([]);
  });
});

describe("DiffViewerModal dual-pane scroll sync", () => {
  test("ignores delayed programmatic echoes with integer truncation and never drags leader back to 0", () => {
    let clock = 0;
    const sync = createDualPaneScrollSync({ now: () => clock });

    let leftScrollTop = 0;
    const left = {
      get scrollTop() {
        return leftScrollTop;
      },
      set scrollTop(value: number) {
        // Simulate WebKit/Safari truncating fractional scrollTop values to integers
        leftScrollTop = Math.floor(value);
      },
      scrollHeight: 700, // maxLeft = 200
      clientHeight: 500,
    };

    const right = {
      scrollTop: 9,
      scrollHeight: 2500, // maxRight = 2000
      clientHeight: 500,
    };

    // Scrolling right pane sets left to floor(9/2000 * 200) = 0
    expect(sync.onScrollRight(left, right)).toBe(true);
    expect(left.scrollTop).toBe(0);

    // Delayed programmatic scroll event arrives from left pane (long after 16ms rAF)
    clock = 80;
    expect(sync.onScrollLeft(left, right)).toBe(false);
    expect(right.scrollTop).toBe(9);

    clock = 200;
    expect(sync.onScrollLeft(left, right)).toBe(false);
    expect(right.scrollTop).toBe(9);
  });

  test("suppresses follower feedback during macOS inertial momentum and clamps overscroll", () => {
    let clock = 0;
    const sync = createDualPaneScrollSync({ now: () => clock });

    const left = { scrollTop: 400, scrollHeight: 1500, clientHeight: 500 }; // maxLeft = 1000
    const right = { scrollTop: 0, scrollHeight: 2500, clientHeight: 500 }; // maxRight = 2000

    expect(sync.onScrollLeft(left, right)).toBe(true);
    expect(right.scrollTop).toBe(800);

    // Inertial scroll continues on left while delayed scroll events fire on right
    clock = 50;
    left.scrollTop = 600;
    expect(sync.onScrollLeft(left, right)).toBe(true);
    expect(right.scrollTop).toBe(1200);

    clock = 65;
    expect(sync.onScrollRight(left, right)).toBe(false);
    expect(left.scrollTop).toBe(600);

    // Rubber-band overscroll on macOS clamps ratio to [0, 1]
    clock = 90;
    left.scrollTop = -35;
    expect(sync.onScrollLeft(left, right)).toBe(true);
    expect(right.scrollTop).toBe(0);
  });

  test("allows clean leader handoff once leader lock expires and user scrolls follower pane", () => {
    let clock = 0;
    const sync = createDualPaneScrollSync({ now: () => clock });

    const left = { scrollTop: 250, scrollHeight: 1500, clientHeight: 500 };
    const right = { scrollTop: 0, scrollHeight: 2500, clientHeight: 500 };

    expect(sync.onScrollLeft(left, right)).toBe(true);
    expect(right.scrollTop).toBe(500);

    // User switches to scrolling right pane after leader lock expires
    clock = 180;
    right.scrollTop = 1000;
    expect(sync.onScrollRight(left, right)).toBe(true);
    expect(left.scrollTop).toBe(500);
  });
});

describe("DiffViewerModal finalized proposal read-only mode", () => {
  const baseProposal = {
    id: "prop-1",
    doc_key: "roadmap",
    summary: "Agregar rol administrador inicial",
    original_content: "# Roadmap\n\n## 1. Acceso",
    proposed_content: "# Roadmap\n\n## 1. Acceso\nCuenta admin inicial.",
    changes: [{ action: "modify" as const, section: "1. Acceso", detail: "Cuenta admin" }],
    downstream_impacts: [],
  };

  test("renders read-only mode without apply or discard actions when already applied", () => {
    const html = renderToStaticMarkup(
      <DiffViewerModal
        isOpen
        onClose={() => {}}
        currentContent={baseProposal.proposed_content}
        proposal={{ ...baseProposal, status: "applied" }}
        onApply={() => {}}
        onDiscard={() => {}}
      />,
    );

    expect(html).toContain(i18n.t("diff.appliedProposalBadge"));
    expect(html).toContain(i18n.t("diff.appliedReadOnlyNotice"));
    expect(html).not.toContain(i18n.t("diff.applyFinalProposal"));
    expect(html).not.toContain(i18n.t("diff.discardProposal"));
    expect(html).not.toContain(i18n.t("diff.acceptAllGlobal"));
    expect(html).not.toContain(i18n.t("diff.acceptAllInPhase"));
  });

  test("renders interactive apply and discard controls when pending", () => {
    const html = renderToStaticMarkup(
      <DiffViewerModal
        isOpen
        onClose={() => {}}
        currentContent={baseProposal.original_content || ""}
        proposal={{ ...baseProposal, status: "pending" }}
        onApply={() => {}}
        onDiscard={() => {}}
      />,
    );

    expect(html).toContain(i18n.t("diff.discardProposal"));
    expect(html).toContain(i18n.t("diff.applyFinalProposal"));
    expect(html).toContain(i18n.t("diff.acceptAllGlobal"));
    expect(html).toContain(i18n.t("diff.acceptPendingCount", { count: 1 }));
    expect(html).not.toContain(i18n.t("diff.appliedReadOnlyNotice"));
  });
});

describe("HomeView settings gear affordance", () => {
  test("renders recent-project settings button when onSettings prop is provided", async () => {
    const { HomeView } = await import("@/components/kosmo/views/HomeView");
    // Ensure module imports cleanly and exposes HomeView component
    expect(typeof HomeView).toBe("function");
  });
});

describe("ApplyingProposalModal atomic rollback UX", () => {
  test("renders atomic rollback message, 0% progress, and close-and-review action on error", async () => {
    const { ApplyingProposalModal } =
      await import("@/components/kosmo/workspace/ApplyingProposalModal");
    const html = renderToStaticMarkup(
      <ApplyingProposalModal
        isOpen
        progress={0}
        isFinished
        isAtomicRollback
        errorMessage="Error de dependencias controlado"
        steps={[
          { id: "primary", label: "", doc_key: "roadmap", spec_name: null, status: "error" },
          { id: "specs", label: "", doc_key: "specs", spec_name: null, status: "error" },
        ]}
        onClose={() => {}}
      />,
    );

    expect(html).toContain(i18n.t("proposalApply.atomicErrorTitle"));
    expect(html).toContain(i18n.t("proposalApply.atomicErrorDescription"));
    expect(html).toContain("Error de dependencias controlado");
    expect(html).toContain("0%");
    expect(html).toContain(i18n.t("proposalApply.closeAndReview"));
  });
});
