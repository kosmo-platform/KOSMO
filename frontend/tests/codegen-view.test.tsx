import { beforeEach, describe, expect, mock, test } from "bun:test";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import * as reactI18next from "react-i18next";
import * as codegen from "../src/hooks/use-codegen";
import type { DeploymentStatus } from "../src/lib/api/api";

let state = {
  status: "idle",
  projectId: "project",
  specId: "spec",
  isGenerating: false,
  commitSha: null as string | null,
  repoUrl: null as string | null,
};
let result: { status: string; commit_sha?: string; repo_url?: string } | null = null;
let deployment: DeploymentStatus | null = null;
let renderConnected = false;
mock.module("../src/hooks/use-codegen", () => ({
  ...codegen,
  useCodeGen: () => ({
    ...state,
    steps: [],
    currentStepIndex: 0,
    lastError: null,
    resetState: () => {},
    startGeneration: () => {},
  }),
}));
mock.module("../src/hooks/use-codegen-result", () => ({
  useCodegenResult: () => ({ data: result }),
}));
mock.module("../src/hooks/use-codegen-settings", () => ({
  useCodegenSettings: () => ({ sync_github: false, retention: "keep", level: "full" }),
}));
mock.module("../src/hooks/use-project-github", () => ({
  useProjectGithub: () => ({
    linked: true,
    patConfigured: true,
    isLoading: false,
    keysLoading: false,
  }),
}));
mock.module("../src/hooks/use-deployment", () => ({
  useDeployment: () => ({
    deployment,
    renderConnected,
    deployUrl: "https://render.com/deploy",
    expectedUrls: {},
    isOpening: false,
  }),
}));
mock.module("../src/hooks/use-auth", () => ({
  useAuth: () => ({ user: { id: "user" }, session: { access_token: "session" } }),
}));
mock.module("react-i18next", () => ({
  ...reactI18next,
  useTranslation: () => ({
    t: (key: string, options?: unknown) =>
      options && typeof options === "object"
        ? `${key} ${Object.values(options as Record<string, unknown>).join(" ")}`
        : key,
    i18n: { language: "es", resolvedLanguage: "es", changeLanguage: async () => {} },
  }),
}));
const { CodeGenView } = await import("../src/components/kosmo/workspace/CodeGenView");

function render() {
  return renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <CodeGenView projectId="project" specId="spec" specName="Catalog" />
    </QueryClientProvider>,
  );
}

describe("Generation and deployment prerequisites", () => {
  beforeEach(() => {
    state = {
      status: "idle",
      projectId: "project",
      specId: "spec",
      isGenerating: false,
      commitSha: null,
      repoUrl: null,
    };
    result = null;
    deployment = null;
    renderConnected = false;
  });
  test("completed local code offers publication instead of asking to generate again", () => {
    state.status = "completed";
    const html = render();
    expect(html).toContain("codegen.successTitle");
    expect(html).toContain('id="codegen-publish-existing"');
    expect(html).toContain("codegen.publishBeforeDeploy");
    expect(html).not.toContain("codegen.generateBeforeDeploy");
    expect(html).not.toContain("codegen.deployOnRender");
  });
  test("a persisted result enables deployment after the global run is reset", () => {
    result = {
      status: "completed",
      commit_sha: "abc123",
      repo_url: "https://github.com/owner/demo",
    };
    expect(render()).toContain("codegen.deployOnRender");
    expect(render()).not.toContain('id="codegen-publish-existing"');
  });
  test("tracks a manual Render deploy and shows the app URL when both services are live", () => {
    result = { status: "completed", commit_sha: "a".repeat(40) };
    renderConnected = true;
    deployment = { provider: "render_blueprint", status: "awaiting_blueprint" };
    const pending = render();
    expect(pending).toContain("renderDeployment.waitingForServices");
    expect(pending).not.toContain("codegen.confirmDeployUrl");

    deployment = {
      provider: "render_tracked",
      status: "live",
      commit_sha: "a".repeat(40),
      urls: { web: "https://app-web.onrender.com", api: "https://app-api.onrender.com" },
    };
    const live = render();
    expect(live).toContain("renderDeployment.live");
    expect(live).toContain('href="https://app-web.onrender.com"');
    expect(live).toContain("codegen.openApp");
    expect(live).not.toContain("codegen.confirmDeployUrl");
  });
  test("failed Render deployment offers retry and manual fallback, and deploying keeps previous live link", () => {
    result = { status: "completed", commit_sha: "a".repeat(40) };
    renderConnected = true;
    deployment = {
      provider: "render_automatic",
      status: "failed",
      error: "render_plan_failed",
    };
    const failedHtml = render();
    expect(failedHtml).toContain("codegen.deployOnRender");
    expect(failedHtml).toContain("renderDeployment.manual");
    expect(failedHtml).toContain("backendErrors.render_plan_failed");

    deployment = {
      provider: "render_automatic",
      status: "deploying",
      urls: { web: "https://app-web.onrender.com", api: "https://app-api.onrender.com" },
    };
    const rebuildingHtml = render();
    expect(rebuildingHtml).toContain('href="https://app-web.onrender.com"');
    expect(rebuildingHtml).toContain("renderDeployment.openPrevious");
  });
  test("a completed run of another specification is not presented as this result", () => {
    state.status = "completed";
    state.specId = "other-spec";
    expect(render()).not.toContain("codegen.successTitle");
  });
  test("old persisted success is hidden while a new run is active", () => {
    state.isGenerating = true;
    state.status = "generating";
    result = { status: "completed", commit_sha: "abc123" };
    expect(render()).not.toContain("codegen.deployOnRender");
    expect(render()).not.toContain("codegen.successTitle");
  });
  test("ready state includes a collapsed technology stack disclosure for IT inspection", () => {
    const html = render();
    expect(html).toContain("codegen.readyTitle");
    expect(html).toContain("<details");
    expect(html).not.toContain("<details open");
    expect(html).toContain("codegen.techStackTitle");
    expect(html).toContain("React 18 · Vite 5 · TypeScript · Tailwind 3");
    expect(html).toContain("FastAPI · Python 3.12 · SQLAlchemy 2.x");
    expect(html).toContain("codegen.stackDatabaseValue");
  });
});
