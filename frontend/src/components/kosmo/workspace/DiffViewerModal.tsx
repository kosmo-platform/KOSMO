import { useState, useRef, useEffect, useCallback, useMemo } from "react";
import "@tumaet/apollon/style.css";
import {
  Check,
  X,
  FileDiff,
  Eye,
  Sparkles,
  ArrowLeftRight,
  CheckCircle2,
  CheckCheck,
  Ban,
  ShieldCheck,
  AlertCircle,
  Layers,
  ChevronDown,
  ChevronRight,
  FolderTree,
  GripHorizontal,
  GripVertical,
  Loader2,
  Lock,
} from "lucide-react";
import { mdToHtml, sanitizeHtml } from "@/lib/markdown";
import { useTranslation } from "react-i18next";
import i18n from "@/i18n";
import type { SpecRef } from "@/lib/types";
import { specDisplayName, displaySpecHtml, displaySpecReferences } from "@/lib/spec-labels";
import { DirectoryTreeTab } from "./DesignPhaseView";
import {
  parseApollonDesign,
  type ApollonModel,
  type ApollonNode,
  type SemanticDesign,
} from "@/lib/apollon-parser";
import dagre from "dagre";

const HIDDEN_INTERNAL_DOC_KEYS = new Set(["design", "tasks"]);

interface ScrollablePaneLike {
  scrollTop: number;
  readonly scrollHeight: number;
  readonly clientHeight: number;
}

interface DualPaneScrollSyncOptions {
  leaderLockMs?: number;
  echoWindowMs?: number;
  echoTolerancePx?: number;
  now?: () => number;
}

export interface DualPaneScrollSyncController {
  onScrollLeft: (left: ScrollablePaneLike | null, right: ScrollablePaneLike | null) => boolean;
  onScrollRight: (left: ScrollablePaneLike | null, right: ScrollablePaneLike | null) => boolean;
  reset: () => void;
}

/**
 * Coordinates proportional scrolling between two panes while suppressing
 * delayed programmatic scroll echoes, integer/DPR rounding drift, and macOS
 * trackpad momentum feedback loops.
 */
export function createDualPaneScrollSync(
  options: DualPaneScrollSyncOptions = {},
): DualPaneScrollSyncController {
  const leaderLockMs = options.leaderLockMs ?? 120;
  const echoWindowMs = options.echoWindowMs ?? 350;
  const echoTolerancePx = options.echoTolerancePx ?? 2;
  const now =
    options.now ?? (() => (typeof performance !== "undefined" ? performance.now() : Date.now()));

  let activeLeader: "left" | "right" | null = null;
  let lastLeaderAt = -Infinity;
  const expectedEcho: Record<"left" | "right", { top: number; expiresAt: number } | null> = {
    left: null,
    right: null,
  };

  const syncFrom = (
    source: "left" | "right",
    sourcePane: ScrollablePaneLike | null,
    targetPane: ScrollablePaneLike | null,
  ): boolean => {
    if (!sourcePane || !targetPane) return false;

    const currentTime = now();

    if (
      activeLeader !== null &&
      activeLeader !== source &&
      currentTime - lastLeaderAt < leaderLockMs
    ) {
      return false;
    }

    const echo = expectedEcho[source];
    if (echo !== null) {
      if (
        currentTime <= echo.expiresAt &&
        Math.abs(sourcePane.scrollTop - echo.top) <= echoTolerancePx
      ) {
        return false;
      }
      expectedEcho[source] = null;
    }

    const maxSource = sourcePane.scrollHeight - sourcePane.clientHeight;
    const maxTarget = targetPane.scrollHeight - targetPane.clientHeight;
    if (maxSource <= 0 || maxTarget <= 0) return false;

    const ratio = Math.min(1, Math.max(0, sourcePane.scrollTop / maxSource));
    const nextTargetTop = ratio * maxTarget;

    activeLeader = source;
    lastLeaderAt = currentTime;
    expectedEcho[source] = null;

    if (Math.abs(targetPane.scrollTop - nextTargetTop) > 0.5) {
      const targetSide = source === "left" ? "right" : "left";
      targetPane.scrollTop = nextTargetTop;
      expectedEcho[targetSide] = {
        top: targetPane.scrollTop,
        expiresAt: currentTime + echoWindowMs,
      };
    }

    return true;
  };

  return {
    onScrollLeft: (left, right) => syncFrom("left", left, right),
    onScrollRight: (left, right) => syncFrom("right", right, left),
    reset: () => {
      activeLeader = null;
      lastLeaderAt = -Infinity;
      expectedEcho.left = null;
      expectedEcho.right = null;
    },
  };
}

type MarkdownSectionBlock = {
  heading: string;
  normalized: string;
  num: string;
  content: string;
};

function normalizeSectionHeading(raw: string): string {
  return raw
    .toLowerCase()
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/^#{1,6}\s+/, "")
    .replace(/\b(?:requisito|requirement|módul?o|module|sección|section)\b\s*/gi, "")
    .replace(/^\d+\s*[.):-]?\s*/g, "")
    .replace(/[^\w\s]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function extractHeadingNumber(raw: string): string {
  const m =
    raw.match(/(?:requisito|requirement|módul?o|#)?\s*(\d+)\s*[:.)-]/i) ||
    raw.match(/^#{1,6}\s*(\d+)\b/);
  return m ? m[1] : "";
}

function splitMarkdownSections(markdown: string): {
  preamble: string;
  sections: MarkdownSectionBlock[];
} {
  const lines = (markdown || "").replace(/\r\n/g, "\n").split("\n");
  const preambleLines: string[] = [];
  const sections: MarkdownSectionBlock[] = [];
  let currentHeading: string | null = null;
  let currentLines: string[] = [];

  for (const line of lines) {
    if (/^#{1,6}\s+\S/.test(line)) {
      if (currentHeading !== null) {
        sections.push({
          heading: currentHeading,
          normalized: normalizeSectionHeading(currentHeading),
          num: extractHeadingNumber(currentHeading),
          content: currentLines.join("\n").trim(),
        });
      }
      currentHeading = line;
      currentLines = [line];
    } else if (currentHeading !== null) {
      currentLines.push(line);
    } else {
      preambleLines.push(line);
    }
  }
  if (currentHeading !== null) {
    sections.push({
      heading: currentHeading,
      normalized: normalizeSectionHeading(currentHeading),
      num: extractHeadingNumber(currentHeading),
      content: currentLines.join("\n").trim(),
    });
  }
  return { preamble: preambleLines.join("\n").trim(), sections };
}

function findSectionIndex(sections: MarkdownSectionBlock[], sectionLabel: string): number {
  const targetNum = extractHeadingNumber(sectionLabel);
  const targetNorm = normalizeSectionHeading(sectionLabel);
  return sections.findIndex((s) => {
    if (targetNum && s.num && s.num === targetNum) return true;
    if (!targetNorm || !s.normalized) return false;
    return (
      s.normalized === targetNorm ||
      s.normalized.includes(targetNorm) ||
      targetNorm.includes(s.normalized)
    );
  });
}

/**
 * Deterministically merge partially accepted/rejected proposal changes across Markdown headings.
 */
export function mergeProposalContent(
  originalContent: string,
  proposedContent: string,
  changes: Array<{ action: "modify" | "add" | "delete"; section: string; detail: string }>,
  decisionsMap: Record<number, "pending" | "accepted" | "rejected">,
): string {
  if (!changes || changes.length === 0) return proposedContent;
  const accepted = changes.filter((_, idx) => decisionsMap[idx] !== "rejected");
  if (accepted.length === 0) return originalContent;
  if (accepted.length === changes.length) return proposedContent;

  const origParsed = splitMarkdownSections(originalContent);
  const propParsed = splitMarkdownSections(proposedContent);
  if (propParsed.sections.length === 0) {
    return proposedContent;
  }

  const workingSections = propParsed.sections.map((s) => ({ ...s }));
  const rejectedIndices = changes
    .map((_, idx) => idx)
    .filter((idx) => decisionsMap[idx] === "rejected");

  for (const idx of rejectedIndices) {
    const ch = changes[idx];
    const propIdx = findSectionIndex(workingSections, ch.section);
    const origIdx = findSectionIndex(origParsed.sections, ch.section);

    if (ch.action === "add") {
      if (propIdx !== -1) {
        workingSections.splice(propIdx, 1);
      }
    } else if (ch.action === "delete") {
      if (propIdx === -1 && origIdx !== -1) {
        const restored = { ...origParsed.sections[origIdx] };
        const insertAt = Math.min(origIdx, workingSections.length);
        workingSections.splice(insertAt, 0, restored);
      }
    } else if (propIdx !== -1 && origIdx !== -1) {
      workingSections[propIdx] = { ...origParsed.sections[origIdx] };
    }
  }

  const parts = [propParsed.preamble, ...workingSections.map((s) => s.content)].filter(Boolean);
  return parts.join("\n\n").trim();
}

type DownstreamImpact = {
  doc_key: string;
  spec_id: string | null;
  spec_name?: string;
  name: string;
  impact_level: "sin_cambio" | "cambio_menor" | "cambio_mayor";
  reasoning: string;
  proposed_summary: string;
  changes: Array<{
    action: "modify" | "add" | "delete";
    section: string;
    detail: string;
  }>;
  original_content: string;
  proposed_content: string;
};

export type ProposalData = {
  id: string;
  messageId?: string;
  summary: string;
  doc_key?: string;
  spec_id?: string | null;
  spec_name?: string;
  changes: Array<{
    action: "modify" | "add" | "delete";
    section: string;
    detail: string;
  }>;
  proposed_content: string;
  original_content?: string;
  status?: "pending" | "applied" | "discarded";
  downstream_impacts?: DownstreamImpact[];
};

type PhaseTab = {
  key: string;
  label: string;
  doc_key: string;
  spec_id: string | null;
  spec_name?: string;
  category: "global" | "spec";
  impact_level: "source" | "sin_cambio" | "cambio_menor" | "cambio_mayor";
  reasoning?: string;
  proposed_summary: string;
  changes: Array<{ action: "modify" | "add" | "delete"; section: string; detail: string }>;
  original_content: string;
  proposed_content: string;
  isLocked?: boolean;
};

export type ChangeDecision = "accepted" | "rejected" | "pending";

function normalizeDesignContent(content: string): string {
  if (!content || !content.trim()) return "";
  const trimmed = content.trim();

  // If it's already Python code (e.g. starts with class or contains class X:), return it directly
  if (
    /^(?:class\s+\w+|#\s+.*?class\s+\w+)/m.test(trimmed) &&
    !trimmed.startsWith("{") &&
    !trimmed.startsWith("[")
  ) {
    return trimmed;
  }

  // Try to parse as JSON (Apollon model or Semantic Design)
  let parsed: any = null;
  try {
    parsed = JSON.parse(trimmed);
  } catch {
    const match = trimmed.match(/```(?:json)?\s*([\s\S]*?)\s*```/);
    if (match) {
      try {
        parsed = JSON.parse(match[1]);
      } catch {}
    }
  }

  if (!parsed || typeof parsed !== "object") {
    return trimmed;
  }

  const lines: string[] = [];

  // 1. Apollon format: { nodes: [...], edges: [...] }
  if (Array.isArray(parsed.nodes)) {
    parsed.nodes.forEach((node: any) => {
      const data = node.data || {};
      const name = data.name || node.name || "ClaseSinNombre";
      const stereotype = data.stereotype ? `  # <<${data.stereotype}>>` : "";
      lines.push(`class ${name}:${stereotype}`);

      const attributes = Array.isArray(data.attributes) ? data.attributes : [];
      if (attributes.length > 0) {
        attributes.forEach((attr: any) => {
          const attrName = typeof attr === "string" ? attr : attr?.name || "";
          if (attrName) lines.push(`    ${attrName}`);
        });
      } else {
        lines.push(`    # (sin atributos definidos)`);
      }

      const methods = Array.isArray(data.methods) ? data.methods : [];
      if (methods.length > 0) {
        lines.push("");
        methods.forEach((meth: any) => {
          const methName = typeof meth === "string" ? meth : meth?.name || "";
          if (methName) {
            if (methName.startsWith("def ")) {
              lines.push(`    ${methName}`);
              lines.push(`        pass`);
            } else {
              lines.push(`    def ${methName}:`);
              lines.push(`        pass`);
            }
          }
        });
      }

      lines.push("");
    });

    if (Array.isArray(parsed.edges) && parsed.edges.length > 0) {
      lines.push("# ── Relaciones de Arquitectura ──");
      parsed.edges.forEach((edge: any) => {
        const src = edge.source || edge.sourceId || "?";
        const tgt = edge.target || edge.targetId || "?";
        const type = edge.type || edge.data?.type || "asociación";
        lines.push(`# ${src} ──[${type}]──> ${tgt}`);
      });
    }

    return lines.join("\n").trim();
  }

  // 2. Semantic Design format: { classes: [...], relationships: [...] }
  if (Array.isArray(parsed.classes)) {
    parsed.classes.forEach((cls: any) => {
      const name = cls.name || "ClaseSinNombre";
      const stereotype = cls.stereotype ? `  # <<${cls.stereotype}>>` : "";
      lines.push(`class ${name}:${stereotype}`);

      const attributes = Array.isArray(cls.attributes) ? cls.attributes : [];
      if (attributes.length > 0) {
        attributes.forEach((attr: string) => {
          lines.push(`    ${attr}`);
        });
      } else {
        lines.push(`    # (sin atributos definidos)`);
      }

      const methods = Array.isArray(cls.methods) ? cls.methods : [];
      if (methods.length > 0) {
        lines.push("");
        methods.forEach((meth: string) => {
          if (meth.startsWith("def ")) {
            lines.push(`    ${meth}`);
            lines.push(`        pass`);
          } else {
            lines.push(`    def ${meth}:`);
            lines.push(`        pass`);
          }
        });
      }

      lines.push("");
    });

    if (Array.isArray(parsed.relationships) && parsed.relationships.length > 0) {
      lines.push("# ── Relaciones de Arquitectura ──");
      parsed.relationships.forEach((rel: any) => {
        lines.push(`# ${rel.source} ──[${rel.type || "relación"}]──> ${rel.target}`);
      });
    }

    return lines.join("\n").trim();
  }

  return trimmed;
}

interface ParsedDesignClass {
  id: string;
  name: string;
  stereotype?: string;
  attributes: string[];
  methods: string[];
  relationships?: string[];
  status: "add" | "modify" | "existing";
  changeIndex?: number;
}

function extractDesignClasses(
  content: string,
  changes: Array<{ action: "modify" | "add" | "delete"; section: string; detail: string }> = [],
): {
  classes: ParsedDesignClass[];
  relationships: Array<{ source: string; target: string; type: string }>;
} {
  if (!content || !content.trim()) return { classes: [], relationships: [] };
  const trimmed = content.trim();

  let parsed: any = null;
  try {
    parsed = JSON.parse(trimmed);
  } catch {
    const match = trimmed.match(/```(?:json)?\s*([\s\S]*?)\s*```/);
    if (match) {
      try {
        parsed = JSON.parse(match[1]);
      } catch {}
    }
  }

  const resultClasses: ParsedDesignClass[] = [];
  const resultRelationships: Array<{ source: string; target: string; type: string }> = [];

  const matchChangeStatus = (
    name: string,
  ): { status: "add" | "modify" | "existing"; changeIndex?: number } => {
    const cleanLower = name.toLowerCase().replace(/[^a-z0-9]/g, "");
    for (let i = 0; i < changes.length; i++) {
      const ch = changes[i];
      const secLower = (ch.section || "").toLowerCase().replace(/[^a-z0-9]/g, "");
      const detLower = (ch.detail || "").toLowerCase().replace(/[^a-z0-9]/g, "");
      if (
        secLower.includes(cleanLower) ||
        detLower.includes(cleanLower) ||
        cleanLower.includes(secLower)
      ) {
        return {
          status: ch.action === "add" ? "add" : ch.action === "modify" ? "modify" : "modify",
          changeIndex: i,
        };
      }
    }
    return { status: "existing" };
  };

  // 1. Apollon JSON format: { nodes: [...], edges: [...] }
  if (parsed && Array.isArray(parsed.nodes)) {
    parsed.nodes.forEach((node: any, idx: number) => {
      const data = node.data || {};
      const name = data.name || node.name || `Class_${idx + 1}`;
      const stereotype = data.stereotype || "entity";
      const attrs = Array.isArray(data.attributes)
        ? data.attributes
            .map((a: any) => (typeof a === "string" ? a : a?.name || ""))
            .filter(Boolean)
        : [];
      const meths = Array.isArray(data.methods)
        ? data.methods.map((m: any) => (typeof m === "string" ? m : m?.name || "")).filter(Boolean)
        : [];
      const match = matchChangeStatus(name);

      resultClasses.push({
        id: node.id || `cls-${idx}-${name}`,
        name,
        stereotype,
        attributes: attrs,
        methods: meths,
        status: match.status,
        changeIndex: match.changeIndex,
      });
    });

    if (Array.isArray(parsed.edges)) {
      parsed.edges.forEach((edge: any) => {
        resultRelationships.push({
          source: edge.source || edge.sourceId || "?",
          target: edge.target || edge.targetId || "?",
          type: edge.type || edge.data?.type || "asociación",
        });
      });
    }

    return { classes: resultClasses, relationships: resultRelationships };
  }

  // 2. Semantic Design format: { classes: [...], relationships: [...] }
  if (parsed && Array.isArray(parsed.classes)) {
    parsed.classes.forEach((cls: any, idx: number) => {
      const name = cls.name || `Class_${idx + 1}`;
      const stereotype = cls.stereotype || "entity";
      const attrs = Array.isArray(cls.attributes) ? cls.attributes : [];
      const meths = Array.isArray(cls.methods) ? cls.methods : [];
      const match = matchChangeStatus(name);

      resultClasses.push({
        id: `sem-${idx}-${name}`,
        name,
        stereotype,
        attributes: attrs,
        methods: meths,
        status: match.status,
        changeIndex: match.changeIndex,
      });
    });

    if (Array.isArray(parsed.relationships)) {
      parsed.relationships.forEach((rel: any) => {
        resultRelationships.push({
          source: rel.source,
          target: rel.target,
          type: rel.type || "asociación",
        });
      });
    }

    return { classes: resultClasses, relationships: resultRelationships };
  }

  // 3. Python Code text format
  const normalized = normalizeDesignContent(trimmed);
  const classBlocks = normalized.split(/(?=^class\s+)/m);
  const foundClassNames = new Set<string>();

  classBlocks.forEach((block) => {
    const headerMatch = block.match(
      /^class\s+([A-Za-z0-9_]+)(?:\(([^)]*)\))?:\s*(?:#\s*<<?([A-Za-z0-9_]+)>?>?)?/m,
    );
    if (headerMatch) {
      foundClassNames.add(headerMatch[1]);
    }
  });

  classBlocks.forEach((block, idx) => {
    const headerMatch = block.match(
      /^class\s+([A-Za-z0-9_]+)(?:\(([^)]*)\))?:\s*(?:#\s*<<?([A-Za-z0-9_]+)>?>?)?/m,
    );
    if (!headerMatch) return;

    const name = headerMatch[1];
    const lowerName = name.toLowerCase();
    const stereotype =
      headerMatch[3] ||
      (name.endsWith("Create") ||
      name.endsWith("Out") ||
      name.endsWith("DTO") ||
      name.endsWith("Schema") ||
      lowerName.includes("schema")
        ? "schema"
        : name.endsWith("Service") || lowerName.includes("service")
          ? "service"
          : name.endsWith("Repository") || name.endsWith("Repo") || lowerName.includes("repository")
            ? "repository"
            : name.endsWith("Controller") ||
                name.endsWith("Router") ||
                lowerName.includes("controller") ||
                lowerName.includes("router")
              ? "controller"
              : "entity");
    const lines = block.split("\n");
    const attrs: string[] = [];
    const meths: string[] = [];

    lines.forEach((line) => {
      const trimmedLine = line.trim();
      if (trimmedLine.startsWith("def ")) {
        meths.push(trimmedLine.replace(/^def\s+/, "").replace(/:$/, ""));
      } else if (
        trimmedLine &&
        !trimmedLine.startsWith("class ") &&
        !trimmedLine.startsWith("#") &&
        !trimmedLine.startsWith("pass")
      ) {
        if (trimmedLine.includes(":") && !trimmedLine.startsWith("def ")) {
          attrs.push(trimmedLine);
        }
      }

      // Check for referenced classes using exact whole-word boundary regex to avoid partial substring matching
      foundClassNames.forEach((targetCls) => {
        if (targetCls !== name) {
          const wordRegex = new RegExp(`\\b${targetCls}\\b`);
          if (wordRegex.test(trimmedLine)) {
            const alreadyExists = resultRelationships.some(
              (r) => r.source === name && r.target === targetCls,
            );
            if (!alreadyExists) {
              const isFK = trimmedLine.includes("FK") || trimmedLine.includes("id");
              resultRelationships.push({
                source: name,
                target: targetCls,
                type: isFK ? "ClassComposition" : "ClassUnidirectional",
              });
            }
          }
        }
      });
    });

    const match = matchChangeStatus(name);

    resultClasses.push({
      id: `py-${idx}-${name}`,
      name,
      stereotype,
      attributes: attrs,
      methods: meths,
      status: match.status,
      changeIndex: match.changeIndex,
    });
  });

  // Also parse explicit relation comments from full text
  const relCommentMatches = trimmed.matchAll(
    /#\s*([A-Za-z0-9_]+)\s*(?:──\[([^\]]+)\]──>|->|──>)\s*([A-Za-z0-9_]+)/g,
  );
  for (const m of relCommentMatches) {
    const src = m[1];
    const relType = m[2] || "ClassUnidirectional";
    const tgt = m[3];
    if (src && tgt && src !== tgt) {
      const already = resultRelationships.some((r) => r.source === src && r.target === tgt);
      if (!already) {
        resultRelationships.push({ source: src, target: tgt, type: relType });
      }
    }
  }

  return { classes: resultClasses, relationships: resultRelationships };
}

function ensureApollonModel(
  content: string,
  changes: Array<{ action: "modify" | "add" | "delete"; section: string; detail: string }> = [],
): ApollonModel {
  let model: ApollonModel = {
    version: "4.0.0",
    id: crypto.randomUUID(),
    type: "ClassDiagram",
    title: "Class Diagram",
    nodes: [],
    edges: [],
    assessments: {},
  };

  const trimmed = (content || "").trim();

  // 1. Try parseApollonDesign directly
  if (trimmed) {
    try {
      const parsed = parseApollonDesign(trimmed);
      if (parsed && Array.isArray(parsed.nodes) && parsed.nodes.length > 0) {
        model = parsed;
      }
    } catch {
      // Fallback to text parsing
      try {
        const { classes, relationships } = extractDesignClasses(trimmed, changes);
        if (classes.length > 0) {
          const semantic: SemanticDesign = {
            classes: classes.map((c) => ({
              name: c.name,
              stereotype: c.stereotype,
              attributes: c.attributes,
              methods: c.methods,
            })),
            relationships: relationships.map((r) => ({
              source: r.source,
              target: r.target,
              type: r.type,
            })),
          };
          model = parseApollonDesign(JSON.stringify(semantic));
        }
      } catch (e) {
        console.error("Error generating Apollon model fallback:", e);
      }
    }
  }

  // 2. Guarantee that EVERY class in `changes` (especially new ones) exists in model.nodes
  const nameToNodeMap = new Map<string, ApollonNode>();
  model.nodes.forEach((n) => {
    const nName = (n.data?.name || (n as any).name || "")
      .replace(/[^a-zA-Z0-9_]/g, "")
      .toLowerCase();
    if (nName) nameToNodeMap.set(nName, n);
  });

  changes.forEach((ch) => {
    const rawName = ch.section.split("(")[0].trim();
    const cleanName = rawName.replace(/[^a-zA-Z0-9_]/g, "");
    if (!cleanName) return;

    const lowerClean = cleanName.toLowerCase();
    let existingNode = nameToNodeMap.get(lowerClean);
    if (!existingNode) {
      // Check partial match
      for (const [key, node] of nameToNodeMap.entries()) {
        if (key.includes(lowerClean) || lowerClean.includes(key)) {
          existingNode = node;
          break;
        }
      }
    }

    if (!existingNode) {
      // Parse stereotype (prioritize schema before entity)
      const secLower = ch.section.toLowerCase();
      let stereotype: string | undefined;
      if (
        cleanName.endsWith("Create") ||
        cleanName.endsWith("Out") ||
        cleanName.endsWith("DTO") ||
        cleanName.endsWith("Schema") ||
        secLower.includes("schema") ||
        secLower.includes("dto")
      ) {
        stereotype = "schema";
      } else if (cleanName.endsWith("Service") || secLower.includes("service")) {
        stereotype = "service";
      } else if (
        cleanName.endsWith("Repository") ||
        cleanName.endsWith("Repo") ||
        secLower.includes("repository")
      ) {
        stereotype = "repository";
      } else if (
        cleanName.endsWith("Controller") ||
        cleanName.endsWith("Router") ||
        secLower.includes("controller") ||
        secLower.includes("router")
      ) {
        stereotype = "controller";
      } else {
        stereotype = "entity";
      }

      // Parse attributes and methods from detail
      const attrs: Array<{ id: string; name: string }> = [];
      const meths: Array<{ id: string; name: string }> = [];

      if (ch.detail) {
        const parts = ch.detail.split(/[,;\n]+/);
        parts.forEach((p) => {
          const t = p.trim();
          if (t.includes("(") && t.includes(")")) {
            meths.push({ id: crypto.randomUUID(), name: t.replace(/^método\s+/i, "") });
          } else if (t.includes(":")) {
            attrs.push({
              id: crypto.randomUUID(),
              name: t.replace(/^atributo\s+/i, "").replace(/^atributos:\s*/i, ""),
            });
          }
        });
      }

      if (attrs.length === 0 && meths.length === 0) {
        attrs.push({ id: crypto.randomUUID(), name: "id: int" });
        attrs.push({ id: crypto.randomUUID(), name: "created_at: datetime" });
      }

      const maxLen = Math.max(
        cleanName.length,
        ...attrs.map((a) => a.name.length),
        ...meths.map((m) => m.name.length),
        18,
      );
      const width = Math.max(200, maxLen * 8.5);
      const height = Math.max(100, 45 + (attrs.length + meths.length) * 26);

      const newNode: ApollonNode = {
        id: crypto.randomUUID(),
        type: "class",
        width,
        height,
        position: { x: 0, y: 0 },
        data: {
          name: cleanName,
          stereotype,
          attributes: attrs,
          methods: meths,
          fillColor: "#ecfdf5", // Light emerald green for new classes
          strokeColor: "#10b981", // Emerald border for new classes
        },
        measured: { width, height },
      };

      model.nodes.push(newNode);
      nameToNodeMap.set(lowerClean, newNode);
    }
  });

  // 3. Connect orphaned edges that reference class names instead of UUIDs
  model.edges.forEach((edge) => {
    if (!model.nodes.some((n) => n.id === edge.source)) {
      const srcMatch = nameToNodeMap.get(edge.source.toLowerCase().replace(/[^a-z0-9_]/g, ""));
      if (srcMatch) edge.source = srcMatch.id;
    }
    if (!model.nodes.some((n) => n.id === edge.target)) {
      const tgtMatch = nameToNodeMap.get(edge.target.toLowerCase().replace(/[^a-z0-9_]/g, ""));
      if (tgtMatch) edge.target = tgtMatch.id;
    }
  });

  // Filter out any ghost edges whose source or target do not exist, self-loops, or duplicate pairs
  const validNodeIds = new Set(model.nodes.map((n) => n.id));
  const seenEdgePairs = new Set<string>();

  model.edges = (model.edges || []).filter((edge) => {
    if (!edge || !edge.source || !edge.target) return false;
    if (!validNodeIds.has(edge.source) || !validNodeIds.has(edge.target)) return false;
    if (edge.source === edge.target) return false;
    const pair = `${edge.source}->${edge.target}`;
    if (seenEdgePairs.has(pair)) return false;
    seenEdgePairs.add(pair);
    return true;
  });

  // 4. Re-calculate Dagre layout on all combined nodes to ensure clean visual flow
  const g = new dagre.graphlib.Graph();
  g.setGraph({ rankdir: "TB", ranksep: 110, nodesep: 140 });
  g.setDefaultEdgeLabel(() => ({}));

  const nodeMap = new Map<string, ApollonNode>();
  model.nodes.forEach((node) => {
    nodeMap.set(node.id, node);
    g.setNode(node.id, {
      width: node.width || node.measured?.width || 200,
      height: node.height || node.measured?.height || 100,
    });
  });

  model.edges.forEach((edge) => {
    if (nodeMap.has(edge.source) && nodeMap.has(edge.target) && edge.source !== edge.target) {
      try {
        g.setEdge(edge.source, edge.target, { id: edge.id });
      } catch {}
    }
  });

  dagre.layout(g);

  let minX = Infinity;
  let minY = Infinity;
  model.nodes.forEach((node) => {
    const dagreNode = g.node(node.id);
    if (dagreNode) {
      const nx = dagreNode.x - dagreNode.width / 2;
      const ny = dagreNode.y - dagreNode.height / 2;
      if (nx < minX) minX = nx;
      if (ny < minY) minY = ny;
    }
  });
  if (!isFinite(minX)) minX = 0;
  if (!isFinite(minY)) minY = 0;

  model.nodes.forEach((node) => {
    const dagreNode = g.node(node.id);
    if (dagreNode) {
      node.position = {
        x: Math.max(60, Math.round(dagreNode.x - dagreNode.width / 2 - minX + 80)),
        y: Math.max(60, Math.round(dagreNode.y - dagreNode.height / 2 - minY + 80)),
      };
    }
  });

  return model;
}

function ApollonDiffCanvas({
  content,
  changes = [],
  decisionsMap = {},
  onSetDecision,
  phaseLabel,
  onAcceptAll,
  onRejectAll,
  readOnly = false,
}: {
  content: string;
  changes?: Array<{ action: "modify" | "add" | "delete"; section: string; detail: string }>;
  decisionsMap?: Record<number, ChangeDecision>;
  onSetDecision: (changeIndex: number, decision: ChangeDecision) => void;
  phaseLabel: string;
  onAcceptAll?: () => void;
  onRejectAll?: () => void;
  readOnly?: boolean;
}) {
  const { t } = useTranslation();
  const containerRef = useRef<HTMLDivElement>(null);
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const editorRef = useRef<any>(null);
  const [loading, setLoading] = useState(true);
  const [modelStats, setModelStats] = useState<{ nodes: number; edges: number }>({
    nodes: 0,
    edges: 0,
  });

  useEffect(() => {
    let destroyed = false;
    if (!containerRef.current) return;

    setLoading(true);

    const model = ensureApollonModel(content, changes);
    setModelStats({
      nodes: model.nodes?.length || 0,
      edges: model.edges?.length || 0,
    });

    // Dynamic import of Apollon editor bundle
    import("@tumaet/apollon").then((apollon) => {
      if (destroyed || !containerRef.current) return;
      const { ApollonEditor, UMLDiagramType, ApollonMode, Locale } = apollon;
      if (editorRef.current) {
        try {
          editorRef.current.destroy();
        } catch {}
        editorRef.current = null;
      }
      const editor = new ApollonEditor(containerRef.current, {
        type: UMLDiagramType.ClassDiagram,
        mode: ApollonMode.Modelling,
        locale: Locale.en,
        model: model as any,
      });
      editorRef.current = editor;
      setLoading(false);
    });
    return () => {
      destroyed = true;
      if (editorRef.current) {
        try {
          editorRef.current.destroy();
        } catch {}
        editorRef.current = null;
      }
    };
  }, [content, changes]);
  const handleFocusChangeNode = (sectionName: string) => {
    const cleanTargetName = sectionName
      .split("(")[0]
      .replace(/[^a-zA-Z0-9_]/g, "")
      .toLowerCase();
    if (!cleanTargetName) return;
    // 1. Search in Apollon nodes (prioritize exact match first)
    const nodes = editorRef.current?.getNodes?.() || [];
    let targetNode = nodes.find((n: any) => {
      const nodeName = (n.data?.name || n.name || "").replace(/[^a-zA-Z0-9_]/g, "").toLowerCase();
      return nodeName === cleanTargetName;
    });
    if (!targetNode) {
      targetNode = nodes.find((n: any) => {
        const nodeName = (n.data?.name || n.name || "").replace(/[^a-zA-Z0-9_]/g, "").toLowerCase();
        return (
          nodeName && (nodeName.startsWith(cleanTargetName) || cleanTargetName.startsWith(nodeName))
        );
      });
    }
    if (targetNode) {
      // Pan/Zoom to node using ReactFlow instance with ultra-snappy fast animation (180ms)
      const rf = (editorRef.current as any)?.reactFlowInstance;
      if (rf && typeof rf.setCenter === "function") {
        const posX = targetNode.position?.x ?? 0;
        const posY = targetNode.position?.y ?? 0;
        const w = targetNode.width || targetNode.measured?.width || 200;
        const h = targetNode.height || targetNode.measured?.height || 100;
        rf.setCenter(posX + w / 2, posY + h / 2, { zoom: 1.15, duration: 180 });
      } else if (typeof editorRef.current?.fitView === "function") {
        editorRef.current.fitView({
          nodes: [{ id: targetNode.id }],
          duration: 180,
          padding: 0.8,
        });
      }
      // Highlight the DOM element with swift, snappy glowing effect
      if (containerRef.current) {
        const domEl = containerRef.current.querySelector(
          `[data-id="${targetNode.id}"]`,
        ) as HTMLElement | null;
        if (domEl) {
          domEl.scrollIntoView({ behavior: "smooth", block: "center", inline: "center" });
          domEl.style.transition = "all 0.15s cubic-bezier(0.4, 0, 0.2, 1)";
          domEl.style.transform = "scale(1.08)";
          domEl.style.boxShadow = "0 0 0 4px #10b981, 0 10px 25px -5px rgba(16, 185, 129, 0.5)";
          domEl.style.zIndex = "1000";

          setTimeout(() => {
            domEl.style.transform = "scale(1)";
            domEl.style.boxShadow = "";
            domEl.style.zIndex = "";
          }, 1000);
        }
      }
    }
  };

  return (
    <div className="flex flex-col h-full w-full relative overflow-hidden bg-slate-100">
      {/* Apollon Canvas Mount Point — 100% full height & width */}
      <div className="flex-1 min-h-0 relative w-full h-full">
        {/* Loading Spinner */}
        {loading && (
          <div className="absolute inset-0 z-20 flex flex-col items-center justify-center bg-white/80 backdrop-blur-xs">
            <Loader2 className="h-8 w-8 text-indigo-600 animate-spin mb-2" />
            <span className="text-xs font-semibold text-slate-600">
              {t("diff.loadingApollonCanvas")}
            </span>
          </div>
        )}

        <div ref={containerRef} className="h-full w-full" style={{ minHeight: "450px" }} />
      </div>

      {/* Docked BOTTOM Toolbar with Architecture Metrics and Per-Change Action Pills */}
      <div className="bg-white border-t border-slate-200 px-5 py-2.5 flex flex-wrap items-center justify-between gap-3 shrink-0 shadow-sm z-10">
        {/* Left: Info badge */}
        <div className="flex items-center gap-2">
          <div className="p-1 rounded-lg bg-indigo-50 text-indigo-700 border border-indigo-200">
            <Layers className="h-4 w-4" />
          </div>
          <div>
            <h4 className="text-xs font-bold text-slate-800">
              {t("diff.apollonCanvas", { phase: phaseLabel })}
            </h4>
            <div className="flex items-center gap-2 text-[11px] text-slate-500">
              <span className="font-semibold text-slate-700">
                {t("diff.classes", { count: modelStats.nodes })}
              </span>
              <span>·</span>
              <span className="font-semibold text-indigo-600">
                {t("diff.connectedRelationships", { count: modelStats.edges })}
              </span>
            </div>
          </div>
        </div>

        {/* Center: Interactive Change Pills with Instant Accept/Reject & Focus Click */}
        {changes.length > 0 && (
          <div className="flex items-center gap-2 overflow-x-auto max-w-2xl py-0.5 custom-thin-scroll">
            {changes.map((ch, idx) => {
              const dec = decisionsMap[idx] || "pending";
              const isAdd = ch.action === "add";
              const isModify = ch.action === "modify";
              const isAccepted = dec === "accepted";
              const isRejected = dec === "rejected";

              return (
                <div
                  key={idx}
                  className={`flex items-center gap-1.5 px-2.5 py-1 rounded-lg border text-xs transition-all shrink-0 ${
                    isAccepted
                      ? "bg-emerald-50 text-emerald-950 border-emerald-300 shadow-2xs"
                      : isRejected
                        ? "bg-rose-50 text-rose-950 border-rose-300 opacity-75"
                        : "bg-slate-50 text-slate-800 border-slate-200"
                  }`}
                  title={t("diff.focusCanvasHint", { section: ch.section, detail: ch.detail })}
                >
                  <button
                    type="button"
                    onClick={() => handleFocusChangeNode(ch.section)}
                    className="flex items-center gap-1.5 cursor-pointer hover:opacity-80 transition text-left"
                    title={t("diff.focusInDiagram", { section: ch.section })}
                  >
                    <span
                      className={`text-[9px] font-bold uppercase tracking-wider px-1.5 py-0.2 rounded ${
                        isAdd
                          ? "bg-emerald-200 text-emerald-800"
                          : isModify
                            ? "bg-indigo-200 text-indigo-800"
                            : "bg-slate-200 text-slate-700"
                      }`}
                    >
                      {isAdd ? "+ ADD" : isModify ? "~ EDIT" : t("diff.changeShort")}
                    </span>
                    <span className="font-bold text-xs truncate max-w-[140px] hover:underline">
                      {ch.section}
                    </span>
                  </button>

                  {!readOnly && (
                    <div className="flex items-center gap-1 ml-1 pl-1 border-l border-slate-300/80">
                      <button
                        type="button"
                        onClick={() => onSetDecision(idx, isAccepted ? "pending" : "accepted")}
                        className={`p-1 rounded cursor-pointer transition ${
                          isAccepted
                            ? "bg-emerald-600 text-white shadow-2xs font-bold"
                            : "hover:bg-emerald-100 text-emerald-700"
                        }`}
                        title={t("diff.acceptChange")}
                      >
                        <Check className="h-3 w-3" />
                      </button>
                      <button
                        type="button"
                        onClick={() => onSetDecision(idx, isRejected ? "pending" : "rejected")}
                        className={`p-1 rounded cursor-pointer transition ${
                          isRejected
                            ? "bg-rose-600 text-white shadow-2xs font-bold"
                            : "hover:bg-rose-100 text-rose-700"
                        }`}
                        title={t("diff.rejectChange")}
                      >
                        <X className="h-3 w-3" />
                      </button>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}

        {/* Right: Bulk Actions */}
        {!readOnly && changes.length > 0 && (
          <div className="flex items-center gap-1.5 shrink-0">
            {onAcceptAll && (
              <button
                onClick={onAcceptAll}
                className="flex items-center gap-1 px-2.5 py-1 rounded-lg bg-emerald-50 text-emerald-800 border border-emerald-200 hover:bg-emerald-600 hover:text-white font-medium transition cursor-pointer text-[11px] shadow-2xs"
              >
                <CheckCheck className="h-3 w-3" /> {t("diff.acceptAll")}
              </button>
            )}
            {onRejectAll && (
              <button
                onClick={onRejectAll}
                className="flex items-center gap-1 px-2.5 py-1 rounded-lg bg-rose-50 text-rose-800 border border-rose-200 hover:bg-rose-600 hover:text-white font-medium transition cursor-pointer text-[11px] shadow-2xs"
              >
                <Ban className="h-3 w-3" /> {t("diff.rejectAll")}
              </button>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

function formatToHtml(content: string, isDesign: boolean = false): string {
  if (!content || !content.trim()) return "";
  let text = content.trim();
  if (isDesign) {
    text = normalizeDesignContent(text);
  }
  if (text.startsWith("<")) {
    return sanitizeHtml(text);
  }
  return mdToHtml(text);
}

function diffHighlightHtml(
  content: string,
  referenceText: string,
  mode: "proposed" | "current",
  changes: Array<{ action: "modify" | "add" | "delete"; section: string; detail: string }> = [],
  decisionsMap: Record<number, ChangeDecision> = {},
  isDesign: boolean = false,
  readOnly: boolean = false,
): string {
  const normContent = isDesign ? normalizeDesignContent(content) : content;
  const normRef = isDesign ? normalizeDesignContent(referenceText) : referenceText;
  const html = formatToHtml(normContent, isDesign);
  const refHtml = formatToHtml(normRef, isDesign);

  if (typeof window === "undefined" || typeof DOMParser === "undefined") {
    return html;
  }

  try {
    const parser = new DOMParser();
    const doc = parser.parseFromString(html, "text/html");
    const refDoc = parser.parseFromString(refHtml, "text/html");

    const refTexts = new Set(
      Array.from(refDoc.body.querySelectorAll("h1, h2, h3, h4, p, li, blockquote"))
        .map((el) => el.textContent?.trim())
        .filter(Boolean),
    );

    if (mode === "current") {
      const elements = doc.body.querySelectorAll("p, li, blockquote");
      elements.forEach((el) => {
        const txt = el.textContent?.trim() || "";
        if (txt && !refTexts.has(txt)) {
          el.classList.add("bg-slate-100", "text-slate-500", "line-through", "opacity-75");
        }
      });
      return doc.body.innerHTML;
    }

    const extractNum = (str: string, detail: string = "") => {
      const m1 = str.match(/^#?\s*(\d+)/) || str.match(/módul?o\s*(\d+)/i) || str.match(/#(\d+)/);
      if (m1) return m1[1];
      const m2 = detail.match(/módul?o\s*(\d+)/i) || detail.match(/#(\d+)/);
      return m2 ? m2[1] : "";
    };

    const changeGroups: Array<{
      groupIdx: number;
      changeIndices: number[];
      section: string;
      detail: string;
      action: "modify" | "add" | "delete";
      num: string;
    }> = [];

    const getCoreSubject = (section: string, detail: string = "") => {
      const mMatch =
        detail.match(/módul?o\s*\d+\s*[:-]?\s*([^,.\n]+)/i) ||
        section.match(/módul?o\s*\d+\s*[:-]?\s*([^,.\n]+)/i) ||
        section.match(/\d+[.)]\s*([^,.\n]+)/i);
      const subject = mMatch ? mMatch[1] : section;
      return subject
        .toLowerCase()
        .normalize("NFD")
        .replace(/[\u0300-\u036f]/g, "")
        .replace(/\bmódul?o\b\s*\d*/gi, "")
        .replace(/^#?\s*\d+[.)]\s*/g, "")
        .replace(/[^\w\s]/gi, " ")
        .replace(/\s+/g, " ")
        .trim();
    };

    changes.forEach((c, changeIdx) => {
      const num = extractNum(c.section, c.detail);
      const resolvedSection = c.section || c.detail || i18n.t("diff.module");
      const subject = getCoreSubject(resolvedSection, c.detail);

      const group = changeGroups.find((g) => {
        if (num && g.num) return num === g.num;
        if (subject.length > 3 && g.section.length > 3) {
          const gSubject = getCoreSubject(g.section, g.detail);
          return subject === gSubject || subject.includes(gSubject) || gSubject.includes(subject);
        }
        return false;
      });

      if (group) {
        group.changeIndices.push(changeIdx);
      } else {
        changeGroups.push({
          groupIdx: changeGroups.length,
          changeIndices: [changeIdx],
          section: resolvedSection,
          detail: c.detail,
          action: c.action || "modify",
          num: num,
        });
      }
    });

    changeGroups.forEach((g) => {
      const primaryIdx = g.changeIndices[0];
      const decision = decisionsMap[primaryIdx] || "pending";
      const isAccepted = decision === "accepted";
      const isRejected = decision === "rejected";

      // Pass 1: Headings (H1-H6)
      const headingCandidates = Array.from(
        doc.body.querySelectorAll("h1, h2, h3, h4, h5, h6"),
      ) as HTMLElement[];
      let targetEl =
        headingCandidates.find((el) => {
          if (el.hasAttribute("data-change-idx")) return false;
          const txt = (el.textContent || "").trim();
          const numH = extractNum(txt);
          if (g.num && numH && g.num === numH) return true;
          const elSubject = getCoreSubject(txt, "");
          const groupSubject = getCoreSubject(g.section, g.detail);
          return (
            groupSubject.length > 3 &&
            elSubject.length > 3 &&
            (groupSubject === elSubject ||
              groupSubject.includes(elSubject) ||
              elSubject.includes(groupSubject))
          );
        }) || null;

      // Pass 2: Tables & Table Cells
      if (!targetEl) {
        const tableCandidates = Array.from(
          doc.body.querySelectorAll("tr, td, th"),
        ) as HTMLElement[];
        targetEl =
          tableCandidates.find((el) => {
            if (el.hasAttribute("data-change-idx")) return false;
            const txt = (el.textContent || "").toLowerCase();
            const groupSubject = getCoreSubject(g.section, g.detail);
            return groupSubject.length > 3 && txt.includes(groupSubject);
          }) || null;
      }

      // Pass 3: List Items & Paragraphs
      if (!targetEl) {
        const bodyCandidates = Array.from(
          doc.body.querySelectorAll("li, p, blockquote"),
        ) as HTMLElement[];
        targetEl =
          bodyCandidates.find((el) => {
            if (el.hasAttribute("data-change-idx")) return false;
            const txt = (el.textContent || "").trim();
            const numH = extractNum(txt);
            if (g.num && numH && g.num === numH) return true;
            const elSubject = getCoreSubject(txt, "");
            const groupSubject = getCoreSubject(g.section, g.detail);
            return (
              groupSubject.length > 3 &&
              elSubject.length > 3 &&
              (groupSubject === elSubject ||
                groupSubject.includes(elSubject) ||
                elSubject.includes(groupSubject))
            );
          }) || null;
      }

      if (targetEl) {
        const insertTarget = targetEl.tagName.match(/^(TD|TH|TR)$/i)
          ? targetEl.closest("table") || targetEl
          : targetEl;

        g.changeIndices.forEach((idx) => {
          targetEl!.setAttribute("id", `change-idx-${idx}`);
        });
        targetEl.setAttribute("data-change-idx", String(primaryIdx));

        const toolbarContainer = doc.createElement("div");
        toolbarContainer.className =
          "not-prose my-3 flex items-center justify-between gap-2 rounded-xl bg-white px-3.5 py-2 border border-slate-200/90 shadow-sm text-xs font-sans not-italic font-normal text-slate-800";

        const rawTitle = g.section.trim();
        let shortTitle = rawTitle
          .split(/\s+para\s+/i)[0]
          .split(/\s+por\s+/i)[0]
          .trim();
        if (shortTitle.length > 50) {
          shortTitle = shortTitle.slice(0, 47) + "...";
        }

        const actionTag = g.action === "add" ? "ADD" : g.action === "delete" ? "DEL" : "EDIT";
        const actionBadgeClass =
          g.action === "add"
            ? "bg-emerald-50 text-emerald-700 border-emerald-200"
            : g.action === "delete"
              ? "bg-rose-50 text-rose-700 border-rose-200"
              : "bg-indigo-50 text-indigo-700 border-indigo-200";

        const actionVerb =
          g.action === "add"
            ? i18n.t("diff.newModule")
            : g.action === "delete"
              ? i18n.t("diff.deletedModule")
              : i18n.t("diff.modifiedModule");

        const statusRow = doc.createElement("div");
        statusRow.className = isAccepted
          ? "flex items-center gap-2 text-emerald-700 font-semibold text-[11px] min-w-0"
          : isRejected
            ? "flex items-center gap-2 text-rose-700 font-semibold text-[11px] min-w-0"
            : "flex items-center gap-2 text-slate-700 font-medium text-[11px] min-w-0";

        const statusDot = doc.createElement("span");
        statusDot.className = isAccepted
          ? "inline-flex items-center justify-center h-4 w-4 shrink-0 rounded-full bg-emerald-600 text-white text-[9px] font-bold"
          : isRejected
            ? "inline-flex items-center justify-center h-4 w-4 shrink-0 rounded-full bg-rose-600 text-white text-[9px] font-bold"
            : "h-2 w-2 shrink-0 rounded-full bg-amber-500 animate-pulse";
        statusDot.textContent = isAccepted ? "✓" : isRejected ? "✕" : "";

        const actionBadge = doc.createElement("span");
        actionBadge.className = `inline-block px-1.5 py-0.2 rounded font-mono text-[9px] font-semibold uppercase border ${actionBadgeClass}`;
        actionBadge.textContent = actionTag;

        const statusLabel = doc.createElement("span");
        statusLabel.className = "truncate max-w-[280px]";
        statusLabel.title = `${rawTitle} — ${String(g.detail ?? "")}`;
        statusLabel.textContent = isRejected
          ? `${i18n.t("diff.rejectedPrefix")}: ${shortTitle}`
          : `${actionVerb}: ${shortTitle}`;

        statusRow.append(statusDot, actionBadge, statusLabel);

        if (readOnly) {
          toolbarContainer.append(statusRow);
        } else {
          const actionsRow = doc.createElement("div");
          actionsRow.className = "flex items-center gap-1.5 shrink-0";

          const addActionButton = (action: string, label: string, className: string) => {
            const button = doc.createElement("button");
            button.dataset.action = action;
            button.dataset.idx = String(primaryIdx);
            button.className = className;
            button.textContent = label;
            actionsRow.appendChild(button);
          };

          addActionButton(
            "accept",
            `✓ ${i18n.t("diff.acceptModule")}`,
            `inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-[11px] font-semibold transition cursor-pointer ${
              isAccepted
                ? "bg-emerald-600 text-white shadow-xs ring-1 ring-emerald-500"
                : "bg-slate-100 text-slate-700 hover:bg-emerald-600 hover:text-white"
            }`,
          );
          addActionButton(
            "reject",
            `✕ ${i18n.t("diff.reject")}`,
            `inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-[11px] font-semibold transition cursor-pointer ${
              isRejected
                ? "bg-rose-600 text-white shadow-xs ring-1 ring-rose-500"
                : "bg-slate-100 text-slate-700 hover:bg-rose-600 hover:text-white"
            }`,
          );
          if (decision !== "pending") {
            const resetButton = doc.createElement("button");
            resetButton.dataset.action = "reset";
            resetButton.dataset.idx = String(primaryIdx);
            resetButton.title = i18n.t("diff.resetStatus");
            resetButton.className =
              "inline-flex items-center justify-center h-6 w-6 rounded-md bg-slate-100 text-slate-500 hover:bg-slate-200 hover:text-slate-800 transition cursor-pointer";
            resetButton.textContent = "↺";
            actionsRow.appendChild(resetButton);
          }

          toolbarContainer.append(statusRow, actionsRow);
        }

        targetEl.classList.add(
          isAccepted ? "bg-emerald-50/70" : isRejected ? "bg-rose-50/70" : "bg-amber-50/70",
          "border-l-3",
          isAccepted ? "border-emerald-500" : isRejected ? "border-rose-400" : "border-amber-500",
          isAccepted ? "text-emerald-950" : isRejected ? "text-rose-950" : "text-slate-900",
          "pl-4",
          "pr-3",
          "py-2",
          "my-2",
          "rounded-r-xl",
          "transition-all",
        );
        if (isRejected) targetEl.classList.add("line-through", "opacity-75");

        insertTarget.parentNode?.insertBefore(toolbarContainer, insertTarget);

        if (["H1", "H2", "H3", "H4"].includes(targetEl.tagName)) {
          let curr = targetEl.nextElementSibling;
          while (curr && !["H1", "H2", "H3", "H4"].includes(curr.tagName)) {
            if (!curr.classList.contains("not-prose")) {
              curr.classList.add(
                isAccepted ? "bg-emerald-50/70" : isRejected ? "bg-rose-50/70" : "bg-amber-50/70",
                "border-l-3",
                isAccepted
                  ? "border-emerald-500"
                  : isRejected
                    ? "border-rose-400"
                    : "border-amber-500",
                isAccepted ? "text-emerald-950" : isRejected ? "text-rose-950" : "text-slate-900",
                "pl-4",
                "pr-3",
                "py-2",
                "my-2",
                "rounded-r-xl",
                "transition-all",
              );
              if (isRejected) curr.classList.add("line-through", "opacity-75");
            }
            curr = curr.nextElementSibling;
          }
        }
      }
    });

    return doc.body.innerHTML;
  } catch {
    return html;
  }
}

export function DiffViewerModal({
  isOpen,
  onClose,
  currentContent,
  proposal,
  onApply,
  onDiscard,
  specs = [],
  projectName = "",
  lockedSpecIds = [],
}: {
  isOpen: boolean;
  onClose: () => void;
  currentContent: string;
  proposal: ProposalData;
  onApply: (proposal: ProposalData) => void;
  onDiscard?: (proposal: ProposalData) => void;
  specs?: SpecRef[];
  projectName?: string;
  lockedSpecIds?: string[];
}) {
  const { t } = useTranslation();
  const lockedSet = useMemo(() => new Set(lockedSpecIds), [lockedSpecIds]);
  const [viewMode, setViewMode] = useState<"split" | "proposed">("split");
  const leftPaneRef = useRef<HTMLDivElement>(null);
  const rightPaneRef = useRef<HTMLDivElement>(null);
  const scrollSync = useMemo(() => createDualPaneScrollSync(), []);

  useEffect(() => {
    scrollSync.reset();
  }, [scrollSync, isOpen, viewMode]);

  // Draggable sizing state
  const [sidebarWidth, setSidebarWidth] = useState<number>(330);
  const [topHeightPercent, setTopHeightPercent] = useState<number>(50);
  const isDraggingHorizontal = useRef<boolean>(false);
  const isDraggingVertical = useRef<boolean>(false);
  const containerRef = useRef<HTMLDivElement>(null);
  const sidebarRef = useRef<HTMLElement>(null);

  const isProposalApplied = proposal?.status === "applied";
  const isProposalDiscarded = proposal?.status === "discarded";
  const isProposalReadOnly = isProposalApplied || isProposalDiscarded;

  // Build Phase Tabs array (Global Phases + Downstream Impacts + Project Specs)
  const getDocLabel = useCallback(
    (docKey: string) => {
      switch (docKey) {
        case "roadmap":
          return t("workspace.roadmap");
        case "specs":
          return t("workspace.specs");
        case "brief":
        case "discovery":
          return t("workspace.discovery");
        case "overview":
          return t("workspace.overview");
        case "requirements":
          return t("workspace.requirements");
        case "design":
          return t("workspace.design");
        case "tasks":
          return t("workspace.tasks");
        case "code":
          return t("workspace.code");
        default:
          return t("diff.masterDocument");
      }
    },
    [t],
  );

  const detectDocKeyFromContent = (content?: string): string | null => {
    if (!content) return null;
    const trimmed = content.trim();
    if (
      trimmed.startsWith("# Roadmap") ||
      trimmed.includes("Visión y Estrategia de Arquitectura") ||
      trimmed.includes("Roadmap:")
    )
      return "roadmap";
    if (
      trimmed.startsWith("# Especificaciones") ||
      trimmed.includes("Módulos Identificados") ||
      trimmed.includes("Especificaciones del Producto")
    )
      return "specs";
    if (
      trimmed.startsWith("# Visión General") ||
      trimmed.includes("Propósito del Módulo") ||
      trimmed.includes("Visión General:")
    )
      return "overview";
    if (
      trimmed.startsWith("# Requerimientos") ||
      trimmed.includes("Requerimientos Funcionales") ||
      trimmed.includes("Requerimientos:")
    )
      return "requirements";
    if (
      trimmed.includes("class ") ||
      trimmed.includes("ClassDiagram") ||
      trimmed.includes("@tumaet/apollon")
    )
      return "design";
    if (
      trimmed.startsWith("# Discovery") ||
      trimmed.includes("Brief de Noción") ||
      trimmed.includes("Executive Summary")
    )
      return "brief";
    return null;
  };

  const detectedKeyFromContent = detectDocKeyFromContent(
    proposal?.proposed_content || proposal?.original_content || currentContent,
  );
  const primaryDocKey =
    proposal?.doc_key && proposal.doc_key !== "brief" && proposal.doc_key !== "discovery"
      ? proposal.doc_key
      : detectedKeyFromContent || proposal?.doc_key || "brief";

  const isPrimarySubphase = ["overview", "requirements", "design"].includes(primaryDocKey);
  const primarySpecId =
    proposal?.spec_id ||
    (isPrimarySubphase
      ? proposal?.downstream_impacts?.find((i) => i.spec_id)?.spec_id || specs?.[0]?.id || null
      : null);
  const primaryCategory: "global" | "spec" = isPrimarySubphase || primarySpecId ? "spec" : "global";

  // 1. Build list of phase tabs from proposal & downstream impacts
  const phaseTabs = useMemo<PhaseTab[]>(
    () => [
      {
        key: `${primaryDocKey}_${primarySpecId || "global"}`,
        label: getDocLabel(primaryDocKey),
        doc_key: primaryDocKey,
        spec_id: primarySpecId,
        spec_name:
          specDisplayName(specs?.find((s) => s.id === primarySpecId)) || proposal?.spec_name,
        category: primaryCategory,
        impact_level: "source",
        proposed_summary: proposal?.summary || t("diff.changeProposal"),
        changes: proposal?.changes || [],
        original_content: isProposalApplied
          ? proposal?.original_content || proposal?.proposed_content || ""
          : currentContent || "",
        proposed_content: proposal?.proposed_content || "",
      },
      ...(proposal?.downstream_impacts || [])
        .filter((imp) => !HIDDEN_INTERNAL_DOC_KEYS.has(imp.doc_key))
        .map((imp) => {
          const isImpSub = ["overview", "requirements", "design"].includes(imp.doc_key);
          const impCategory: "global" | "spec" = isImpSub || imp.spec_id ? "spec" : "global";
          const isLocked = Boolean(imp.spec_id && lockedSet.has(imp.spec_id));
          return {
            key: `${imp.doc_key}_${imp.spec_id || "global"}`,
            label: getDocLabel(imp.doc_key),
            doc_key: imp.doc_key,
            spec_id: imp.spec_id,
            spec_name: specDisplayName(specs?.find((s) => s.id === imp.spec_id)) || imp.spec_name,
            category: impCategory,
            impact_level: isLocked ? "sin_cambio" : imp.impact_level,
            isLocked,
            reasoning: imp.reasoning,
            proposed_summary: imp.proposed_summary,
            changes: imp.changes || [],
            original_content: isProposalApplied
              ? imp.original_content || imp.proposed_content || ""
              : imp.original_content || "",
            proposed_content: imp.proposed_content || "",
          };
        }),
    ],
    [
      specs,
      lockedSet,
      primaryDocKey,
      primarySpecId,
      primaryCategory,
      proposal,
      isProposalApplied,
      currentContent,
      getDocLabel,
      t,
    ],
  );

  const specSubphaseKeys = ["overview", "requirements"];
  const globalTabs = phaseTabs.filter((t) => t.category === "global");

  // Track expanded state for spec modules in the left sidebar tree (auto-expand specs with changes)
  const [expandedSpecs, setExpandedSpecs] = useState<Record<string, boolean>>(() => {
    const initial: Record<string, boolean> = {};
    if (primarySpecId) initial[primarySpecId] = true;
    (proposal?.downstream_impacts || []).forEach((imp) => {
      if (imp.spec_id) initial[imp.spec_id] = true;
    });
    return initial;
  });

  const toggleSpecExpand = (specId: string) => {
    setExpandedSpecs((prev) => ({
      ...prev,
      [specId]: !prev[specId],
    }));
  };

  const [activePhaseKey, setActivePhaseKey] = useState<string>(
    `${primaryDocKey}_${primarySpecId || "global"}`,
  );

  const activePhase = phaseTabs.find((t) => t.key === activePhaseKey) || phaseTabs[0];

  // Design Phase Views: 'uml' (Class Diagram) or 'structure' (Directory Tree)
  const [designTab, setDesignTab] = useState<"uml" | "structure" | "code">("uml");
  const [designFilesContent, setDesignFilesContent] = useState<string>("");

  // Load directory tree content for active spec when active phase is design
  useEffect(() => {
    if (activePhase.doc_key === "design") {
      const keys = Object.keys(localStorage).filter(
        (k) =>
          k.includes("design_files") &&
          (activePhase.spec_id ? k.includes(activePhase.spec_id) : true),
      );
      let content = "";
      if (keys.length > 0) {
        content = localStorage.getItem(keys[0]) || "";
      }
      if (!content) {
        const specNameClean = (activePhase.spec_name || activePhase.label || "module")
          .toLowerCase()
          .replace(/\s+/g, "_");
        content = `backend/\n├── app/\n│   ├── modules/\n│   │   └── ${specNameClean}/\n│   │       ├── router.py [Existente]\n│   │       ├── service.py [Modificado]\n│   │       ├── schemas.py [Modificado]\n│   │       └── models.py [Existente]\nfrontend/\n├── src/\n│   └── components/\n│       └── ${specNameClean}/`;
      }
      setDesignFilesContent(content);
    }
  }, [activePhase.doc_key, activePhase.spec_id, activePhase.spec_name, activePhase.label]);

  // Granular Item Decisions State per Phase
  const [decisions, setDecisions] = useState<Record<string, Record<number, ChangeDecision>>>(() => {
    const initial: Record<string, Record<number, ChangeDecision>> = {};
    phaseTabs.forEach((tab) => {
      initial[tab.key] = {};
      (tab.changes || []).forEach((_, idx) => {
        if (tab.isLocked || isProposalDiscarded) {
          initial[tab.key][idx] = "rejected";
        } else if (isProposalApplied) {
          initial[tab.key][idx] = "accepted";
        } else {
          initial[tab.key][idx] = "pending";
        }
      });
    });
    return initial;
  });

  // Re-sync decisions if phaseTabs or finalized read-only status changes
  useEffect(() => {
    setDecisions((prev) => {
      const next = { ...prev };
      phaseTabs.forEach((tab) => {
        if (!next[tab.key]) {
          next[tab.key] = {};
        }
        (tab.changes || []).forEach((_, idx) => {
          if (tab.isLocked || isProposalDiscarded) {
            next[tab.key][idx] = "rejected";
          } else if (isProposalApplied) {
            next[tab.key][idx] = "accepted";
          } else if (!next[tab.key][idx]) {
            next[tab.key][idx] = "pending";
          }
        });
      });
      return next;
    });
  }, [phaseTabs, isProposalApplied, isProposalDiscarded]);

  // Resizing mouse listeners
  const handleMouseMove = useCallback((e: MouseEvent) => {
    if (isDraggingHorizontal.current && containerRef.current) {
      const rect = containerRef.current.getBoundingClientRect();
      const newWidth = Math.max(260, Math.min(520, e.clientX - rect.left));
      setSidebarWidth(newWidth);
    }
    if (isDraggingVertical.current && sidebarRef.current) {
      const rect = sidebarRef.current.getBoundingClientRect();
      const relativeY = e.clientY - rect.top;
      const newPercent = Math.max(25, Math.min(75, (relativeY / rect.height) * 100));
      setTopHeightPercent(newPercent);
    }
  }, []);

  const handleMouseUp = useCallback(() => {
    isDraggingHorizontal.current = false;
    isDraggingVertical.current = false;
    document.body.style.cursor = "default";
    document.body.style.userSelect = "auto";
  }, []);

  useEffect(() => {
    window.addEventListener("mousemove", handleMouseMove);
    window.addEventListener("mouseup", handleMouseUp);
    return () => {
      window.removeEventListener("mousemove", handleMouseMove);
      window.removeEventListener("mouseup", handleMouseUp);
    };
  }, [handleMouseMove, handleMouseUp]);

  const startHorizontalDrag = () => {
    isDraggingHorizontal.current = true;
    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";
  };

  const startVerticalDrag = () => {
    isDraggingVertical.current = true;
    document.body.style.cursor = "row-resize";
    document.body.style.userSelect = "none";
  };

  const activeChangesForMemo = useMemo(() => activePhase?.changes || [], [activePhase]);
  const activeDecisionsForMemo = useMemo(
    () => (activePhase ? decisions[activePhase.key] || {} : {}),
    [activePhase, decisions],
  );
  const isNoChangeMemo =
    activePhase?.impact_level === "sin_cambio" || Boolean(activePhase?.isLocked);
  const isDesignMemo = activePhase?.doc_key === "design";

  const leftHtml = useMemo(() => {
    if (!activePhase) return "";
    return isNoChangeMemo
      ? formatToHtml(activePhase.original_content, isDesignMemo)
      : diffHighlightHtml(
          activePhase.original_content,
          activePhase.proposed_content,
          "current",
          activeChangesForMemo,
          activeDecisionsForMemo,
          isDesignMemo,
        );
  }, [activePhase, isNoChangeMemo, isDesignMemo, activeChangesForMemo, activeDecisionsForMemo]);

  const rightHtml = useMemo(() => {
    if (!activePhase || isNoChangeMemo) return "";
    return diffHighlightHtml(
      activePhase.proposed_content,
      activePhase.original_content,
      "proposed",
      activeChangesForMemo,
      activeDecisionsForMemo,
      isDesignMemo,
      isProposalReadOnly,
    );
  }, [
    activePhase,
    isNoChangeMemo,
    isDesignMemo,
    activeChangesForMemo,
    activeDecisionsForMemo,
    isProposalReadOnly,
  ]);

  if (!isOpen || !proposal) return null;

  // Smart Proportional Scroll Synchronization Handlers
  const handleScrollLeft = () => {
    scrollSync.onScrollLeft(leftPaneRef.current, rightPaneRef.current);
  };

  const handleScrollRight = () => {
    scrollSync.onScrollRight(leftPaneRef.current, rightPaneRef.current);
  };

  // Helper to set decision with Module-Level Cascading Auto-Resolution
  const setItemDecision = (phaseKey: string, changeIndex: number, decision: ChangeDecision) => {
    if (isProposalReadOnly) return;
    const targetPhase = phaseTabs.find((t) => t.key === phaseKey);
    if (!targetPhase || targetPhase.isLocked) return;

    const changes = targetPhase.changes || [];
    const targetChange = changes[changeIndex];
    if (!targetChange) return;

    const extractNum = (str: string, detail: string = "") => {
      const m1 = str.match(/^#?\s*(\d+)/) || str.match(/módul?o\s*(\d+)/i) || str.match(/#(\d+)/);
      if (m1) return m1[1];
      const m2 = detail.match(/módul?o\s*(\d+)/i) || detail.match(/#(\d+)/);
      return m2 ? m2[1] : "";
    };
    const cleanStr = (str: string) =>
      str
        .toLowerCase()
        .replace(/^#?\s*\d+[.)]\s*/, "")
        .replace(/[^\w\s]/gi, "")
        .trim();

    const targetNum = extractNum(targetChange.section, targetChange.detail);
    const targetClean = cleanStr(targetChange.section);

    setDecisions((prev) => {
      const nextPhaseMap = { ...(prev[phaseKey] || {}) };
      nextPhaseMap[changeIndex] = decision;

      changes.forEach((c, idx) => {
        const cNum = extractNum(c.section, c.detail);
        const cClean = cleanStr(c.section);

        if (targetNum && cNum) {
          if (targetNum === cNum) {
            nextPhaseMap[idx] = decision;
          }
          return;
        }

        if (targetClean && cClean && targetClean === cClean) {
          nextPhaseMap[idx] = decision;
        }
      });

      return {
        ...prev,
        [phaseKey]: nextPhaseMap,
      };
    });
  };

  // Bulk actions
  const handleAcceptAllInPhase = (phaseKey: string) => {
    if (isProposalReadOnly) return;
    const targetPhase = phaseTabs.find((t) => t.key === phaseKey);
    if (!targetPhase || targetPhase.isLocked) return;
    setDecisions((prev) => {
      const nextPhaseMap = { ...(prev[phaseKey] || {}) };
      (targetPhase.changes || []).forEach((_, idx) => {
        nextPhaseMap[idx] = "accepted";
      });
      return { ...prev, [phaseKey]: nextPhaseMap };
    });
  };

  const handleRejectAllInPhase = (phaseKey: string) => {
    if (isProposalReadOnly) return;
    const targetPhase = phaseTabs.find((t) => t.key === phaseKey);
    if (!targetPhase) return;
    setDecisions((prev) => {
      const nextPhaseMap = { ...(prev[phaseKey] || {}) };
      (targetPhase.changes || []).forEach((_, idx) => {
        nextPhaseMap[idx] = "rejected";
      });
      return { ...prev, [phaseKey]: nextPhaseMap };
    });
  };

  const handleAcceptAllGlobal = () => {
    if (isProposalReadOnly) return;
    setDecisions(() => {
      const globalNext: Record<string, Record<number, ChangeDecision>> = {};
      phaseTabs.forEach((tab) => {
        globalNext[tab.key] = {};
        (tab.changes || []).forEach((_, idx) => {
          globalNext[tab.key][idx] = tab.isLocked ? "rejected" : "accepted";
        });
      });
      return globalNext;
    });
  };

  const handleAcceptPendingGlobal = () => {
    if (isProposalReadOnly) return;
    setDecisions((prev) => {
      const globalNext: Record<string, Record<number, ChangeDecision>> = { ...prev };
      phaseTabs.forEach((tab) => {
        const existing = { ...(prev[tab.key] || {}) };
        (tab.changes || []).forEach((_, idx) => {
          if (tab.isLocked) {
            existing[idx] = "rejected";
          } else if (!existing[idx] || existing[idx] === "pending") {
            existing[idx] = "accepted";
          }
        });
        globalNext[tab.key] = existing;
      });
      return globalNext;
    });
  };

  // Click delegation for inline action buttons inside the proposed document
  const handleRightPaneClick = (e: React.MouseEvent<HTMLDivElement>) => {
    if (isProposalReadOnly) return;
    const btn = (e.target as HTMLElement).closest("button[data-action]");
    if (!btn) return;

    const action = btn.getAttribute("data-action");
    const idxStr = btn.getAttribute("data-idx");
    if (!action || idxStr === null) return;

    const idx = parseInt(idxStr, 10);
    if (isNaN(idx)) return;

    if (action === "accept") {
      setItemDecision(activePhase.key, idx, "accepted");
    } else if (action === "reject") {
      setItemDecision(activePhase.key, idx, "rejected");
    } else if (action === "reset") {
      setItemDecision(activePhase.key, idx, "pending");
    }
  };

  // Smooth scroll to section in right pane
  const handleScrollToChange = (changeIdx: number) => {
    if (!rightPaneRef.current) return;
    const targetEl = rightPaneRef.current.querySelector(`#change-idx-${changeIdx}`);
    if (targetEl) {
      targetEl.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  };

  // Metrics for active phase
  const activeChanges = activePhase.changes || [];
  const activeDecisionsMap = decisions[activePhase.key] || {};
  let activeAcceptedCount = 0;
  let activeRejectedCount = 0;

  activeChanges.forEach((_, idx) => {
    const dec = activeDecisionsMap[idx] || "pending";
    if (dec === "accepted") activeAcceptedCount++;
    else if (dec === "rejected") activeRejectedCount++;
  });

  const activePendingCount = Math.max(
    0,
    activeChanges.length - activeAcceptedCount - activeRejectedCount,
  );

  // Global metrics across all phases with changes
  let totalAcceptedGlobal = 0;
  let totalRejectedGlobal = 0;
  let totalPendingGlobal = 0;
  let totalPhasesWithChanges = 0;

  phaseTabs.forEach((tab) => {
    const tabChanges = tab.changes || [];
    if (tabChanges.length > 0) {
      totalPhasesWithChanges++;
    }
    if (tab.impact_level === "sin_cambio") return;

    const tabDecisions = decisions[tab.key] || {};

    let tAcc = 0;
    let tRej = 0;

    tabChanges.forEach((_, idx) => {
      const dec = tabDecisions[idx] || "pending";
      if (dec === "accepted") tAcc++;
      else if (dec === "rejected") tRej++;
    });

    totalAcceptedGlobal += tAcc;
    totalRejectedGlobal += tRej;
    totalPendingGlobal += Math.max(0, tabChanges.length - tAcc - tRej);
  });

  const isAllGlobalResolved = totalPendingGlobal === 0;
  const isNoChange = activePhase.impact_level === "sin_cambio" || Boolean(activePhase.isLocked);

  // Final apply handler
  const handleFinalApplySubmit = () => {
    if (isProposalReadOnly) return;
    // 1. Primary document
    const primaryKey = `${primaryDocKey}_${primarySpecId || "global"}`;
    const primaryDecisionsMap = decisions[primaryKey] || {};
    const primaryChanges = proposal.changes || [];
    // Changes that are NOT explicitly rejected are accepted
    const primaryAccepted = primaryChanges.filter(
      (_, idx) => primaryDecisionsMap[idx] !== "rejected",
    );
    const primaryAllRejected = primaryChanges.length > 0 && primaryAccepted.length === 0;

    const synthesizedPrimaryContent = primaryAllRejected
      ? currentContent
      : mergeProposalContent(
          currentContent,
          proposal.proposed_content,
          primaryChanges,
          primaryDecisionsMap,
        );

    const isSpecReqsAllRejected = (targetSpecId: string | null): boolean => {
      if (!targetSpecId) return false;
      if (primaryDocKey === "requirements" && primarySpecId === targetSpecId) {
        return primaryAllRejected;
      }
      const reqImp = (proposal.downstream_impacts || []).find(
        (cand) => cand.doc_key === "requirements" && cand.spec_id === targetSpecId,
      );
      if (!reqImp) return false;
      const reqKey = `${reqImp.doc_key}_${reqImp.spec_id || "global"}`;
      const reqDecisions = decisions[reqKey] || {};
      const reqChanges = reqImp.changes || [];
      return (
        reqChanges.length > 0 && reqChanges.every((_, idx) => reqDecisions[idx] === "rejected")
      );
    };

    // 2. Downstream Impacts
    const synthesizedImpacts: DownstreamImpact[] = (proposal.downstream_impacts || []).map(
      (imp) => {
        if (imp.spec_id && lockedSet.has(imp.spec_id)) {
          return {
            ...imp,
            impact_level: "sin_cambio",
            changes: [],
            proposed_content: imp.original_content,
          };
        }
        if (HIDDEN_INTERNAL_DOC_KEYS.has(imp.doc_key)) {
          if (isSpecReqsAllRejected(imp.spec_id)) {
            return {
              ...imp,
              impact_level: "sin_cambio",
              changes: [],
              proposed_content: imp.original_content,
            };
          }
          return imp;
        }
        const phaseKey = `${imp.doc_key}_${imp.spec_id || "global"}`;
        const impDecisionsMap = decisions[phaseKey] || {};
        const impChanges = imp.changes || [];
        // Changes that are NOT explicitly rejected are accepted
        const impAccepted = impChanges.filter((_, idx) => impDecisionsMap[idx] !== "rejected");
        const impAllRejected = impChanges.length > 0 && impAccepted.length === 0;
        const mergedContent = impAllRejected
          ? imp.original_content
          : mergeProposalContent(
              imp.original_content,
              imp.proposed_content,
              impChanges,
              impDecisionsMap,
            );

        return {
          ...imp,
          impact_level: impAllRejected ? "sin_cambio" : imp.impact_level,
          changes: impAccepted,
          proposed_content: mergedContent,
        };
      },
    );

    const finalSynthesizedProposal: ProposalData = {
      ...proposal,
      changes: primaryAccepted,
      proposed_content: synthesizedPrimaryContent,
      downstream_impacts: synthesizedImpacts,
    };

    onApply(finalSynthesizedProposal);
    onClose();
  };

  // Calculate specs impacted counts
  const totalSpecsCount = specs?.length || 0;
  const impactedSpecIds = new Set(
    (proposal?.downstream_impacts || [])
      .filter(
        (imp) =>
          imp.spec_id &&
          imp.impact_level !== "sin_cambio" &&
          !HIDDEN_INTERNAL_DOC_KEYS.has(imp.doc_key),
      )
      .map((imp) => imp.spec_id),
  );
  const impactedSpecsCount = impactedSpecIds.size;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 backdrop-blur-xs p-2 sm:p-4 animate-in fade-in duration-200">
      {/* Custom Ultra-Thin Scrollbar */}
      <style>{`
        .custom-thin-scroll::-webkit-scrollbar {
          height: 4px;
          width: 4px;
        }
        .custom-thin-scroll::-webkit-scrollbar-track {
          background: transparent;
        }
        .custom-thin-scroll::-webkit-scrollbar-thumb {
          background: #cbd5e1;
          border-radius: 9999px;
        }
        .custom-thin-scroll::-webkit-scrollbar-thumb:hover {
          background: #94a3b8;
        }
      `}</style>

      <div className="flex h-[94vh] w-[98vw] max-w-[1580px] flex-col rounded-2xl bg-white shadow-2xl overflow-hidden border border-slate-200/80">
        {/* Top Header */}
        <div className="flex items-center justify-between border-b border-slate-200/80 bg-slate-50/95 px-5 py-2.5 shrink-0 gap-4">
          <div className="flex items-center gap-3 min-w-0 flex-1">
            <div className="grid h-8.5 w-8.5 shrink-0 place-items-center rounded-xl bg-indigo-600 text-white shadow-xs">
              <FileDiff className="h-4 w-4 shrink-0" />
            </div>
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2">
                <h3 className="text-[13px] font-bold text-slate-900 tracking-tight shrink-0">
                  {t("diff.multiPhaseReview")}
                </h3>
                <span className="rounded-full bg-indigo-50 px-2 py-0.5 text-[10px] font-semibold text-indigo-700 border border-indigo-200/60 shrink-0">
                  {impactedSpecsCount > 0
                    ? t("diff.impactedSpecs", {
                        impacted: impactedSpecsCount,
                        total: totalSpecsCount || impactedSpecsCount,
                      })
                    : t("diff.phasesWithChanges", { count: totalPhasesWithChanges || 1 })}
                </span>
                {isProposalApplied && (
                  <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-semibold text-emerald-800 border border-emerald-200 shrink-0">
                    <Check className="h-3 w-3 text-emerald-700" />
                    {t("diff.appliedProposalBadge")}
                  </span>
                )}
                {isProposalDiscarded && (
                  <span className="inline-flex items-center gap-1 rounded-full bg-slate-200 px-2 py-0.5 text-[10px] font-semibold text-slate-700 border border-slate-300 shrink-0">
                    <X className="h-3 w-3 text-slate-500" />
                    {t("diff.discardedProposalBadge")}
                  </span>
                )}
              </div>
              <p
                className="text-[11px] text-slate-500 font-normal mt-0.5 leading-snug line-clamp-1 max-w-3xl"
                title={proposal.summary}
              >
                {proposal.summary}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2.5 shrink-0">
            {/* Global Bulk Accept */}
            {!isProposalReadOnly && (
              <button
                onClick={handleAcceptAllGlobal}
                className="flex items-center gap-1.5 rounded-xl bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white shadow-xs hover:bg-indigo-700 transition-all cursor-pointer whitespace-nowrap shrink-0"
                title={t("diff.acceptAllGlobalTitle")}
              >
                <CheckCheck className="h-3.5 w-3.5 shrink-0" /> {t("diff.acceptAllGlobal")}
              </button>
            )}

            {!isNoChange && (
              <div className="flex items-center rounded-xl bg-slate-200/60 p-1 text-xs font-medium text-slate-600 shrink-0">
                <button
                  onClick={() => setViewMode("split")}
                  className={`flex items-center gap-1.5 rounded-lg px-2.5 py-1 transition-all whitespace-nowrap ${
                    viewMode === "split"
                      ? "bg-white text-slate-900 shadow-xs font-semibold"
                      : "hover:text-slate-900 text-slate-500"
                  }`}
                >
                  <ArrowLeftRight className="h-3 w-3" /> {t("diff.splitView")}
                </button>
                <button
                  onClick={() => setViewMode("proposed")}
                  className={`flex items-center gap-1.5 rounded-lg px-2.5 py-1 transition-all whitespace-nowrap ${
                    viewMode === "proposed"
                      ? "bg-white text-slate-900 shadow-xs font-semibold"
                      : "hover:text-slate-900 text-slate-500"
                  }`}
                >
                  <Eye className="h-3 w-3" /> {t("diff.preview")}
                </button>
              </div>
            )}

            <button
              onClick={onClose}
              className="grid h-7.5 w-7.5 place-items-center rounded-lg text-slate-400 hover:bg-slate-200/60 hover:text-slate-700 transition shrink-0"
              title={t("common.close")}
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Modal Body: Left Inspector Sidebar + Right Content Workspace */}
        <div ref={containerRef} className="flex flex-1 min-h-0 overflow-hidden relative">
          {/* ── Left Sidebar: Git-Style 2-Part Vertical Inspector (Resizable) ── */}
          <aside
            ref={sidebarRef}
            style={{ width: `${sidebarWidth}px` }}
            className="shrink-0 border-r border-slate-200/90 bg-slate-50/60 flex flex-col min-h-0 overflow-hidden relative select-none"
          >
            {/* Top Half: Impacted Phases & Specs Tree */}
            <div
              style={{ height: `${topHeightPercent}%` }}
              className="min-h-[120px] flex flex-col overflow-hidden bg-slate-50/40"
            >
              <div className="px-3.5 py-2 border-b border-slate-200/80 bg-slate-100/60 flex items-center justify-between shrink-0">
                <div className="flex items-center gap-1.5 text-[11px] font-semibold text-slate-600 uppercase tracking-wider">
                  <Layers className="h-3 w-3 text-indigo-600" />
                  <span>{t("diff.impactedPhases")}</span>
                </div>
                <span className="text-[10px] font-medium text-indigo-700 bg-indigo-50/80 px-1.5 py-0.2 rounded border border-indigo-100">
                  {t("diff.phasesCount", { count: phaseTabs.length })}
                </span>
              </div>

              <div className="flex-1 overflow-y-auto p-2.5 space-y-3 custom-thin-scroll">
                {/* Global Phases Group */}
                <div>
                  <div className="flex items-center gap-1.5 text-[11px] font-semibold text-slate-700 uppercase tracking-wider mb-1 px-1">
                    <Layers className="h-3 w-3 text-indigo-600" />
                    <span>{t("diff.globalPhases")}</span>
                  </div>

                  <div className="space-y-0.5">
                    {globalTabs.map((tab) => {
                      const isActive = activePhaseKey === tab.key;
                      const tabChanges = tab.changes || [];
                      const tabDecisionsMap = decisions[tab.key] || {};
                      let tAcc = 0;
                      let tRej = 0;
                      tabChanges.forEach((_, idx) => {
                        const dec = tabDecisionsMap[idx] || "pending";
                        if (dec === "accepted") tAcc++;
                        else if (dec === "rejected") tRej++;
                      });
                      const tPend = Math.max(0, tabChanges.length - tAcc - tRej);
                      const isTabResolved = tabChanges.length > 0 && tPend === 0;

                      return (
                        <button
                          key={tab.key}
                          onClick={() => setActivePhaseKey(tab.key)}
                          className={`w-full flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg text-xs transition-all cursor-pointer text-left ${
                            isActive
                              ? "bg-white text-indigo-950 shadow-xs border border-indigo-200 font-semibold"
                              : "hover:bg-slate-200/50 text-slate-700 font-normal"
                          }`}
                        >
                          <div className="flex items-center gap-2 min-w-0">
                            {tab.impact_level === "source" ? (
                              isTabResolved ? (
                                <span className="h-2 w-2 shrink-0 rounded-full bg-emerald-600 shadow-2xs" />
                              ) : (
                                <span className="h-2 w-2 shrink-0 rounded-full bg-indigo-600 shadow-2xs" />
                              )
                            ) : tab.impact_level === "sin_cambio" ? (
                              <span className="h-2 w-2 shrink-0 rounded-full bg-slate-300" />
                            ) : isTabResolved ? (
                              <span className="h-2 w-2 shrink-0 rounded-full bg-emerald-600 shadow-2xs" />
                            ) : (
                              <span className="h-2 w-2 shrink-0 rounded-full bg-amber-500 shadow-2xs" />
                            )}
                            <span className="truncate">{tab.label}</span>
                          </div>

                          <div className="shrink-0">
                            {tab.impact_level === "sin_cambio" ? (
                              <span className="text-[10px] text-slate-500 font-normal bg-slate-200/70 px-2 py-0.5 rounded-full">
                                {t("diff.noChanges")}
                              </span>
                            ) : isTabResolved ? (
                              <span className="text-[10px] font-semibold text-emerald-800 bg-emerald-100/90 px-2 py-0.5 rounded-full border border-emerald-200/60 flex items-center gap-1">
                                <Check className="h-3 w-3 text-emerald-600" /> {t("diff.ready")}
                              </span>
                            ) : (
                              <span className="text-[10px] font-semibold text-amber-900 bg-amber-100/90 px-2 py-0.5 rounded-full border border-amber-200/60 flex items-center gap-1">
                                <AlertCircle className="h-3 w-3 text-amber-800 shrink-0" /> {tPend}{" "}
                                {t("diff.pendingShort")}
                              </span>
                            )}
                          </div>
                        </button>
                      );
                    })}
                  </div>
                </div>

                {/* Specifications Tree Group */}
                <div>
                  <div className="flex items-center justify-between text-[11px] font-semibold text-slate-700 uppercase tracking-wider mb-1 px-1">
                    <div className="flex items-center gap-1.5">
                      <FolderTree className="h-3 w-3 text-indigo-600" />
                      <span>{t("workspace.specs")}</span>
                    </div>
                    {specs && specs.length > 0 && (
                      <span className="text-[10px] text-slate-500 font-normal">
                        {t("diff.impactedCount", {
                          impacted: impactedSpecsCount,
                          total: specs.length,
                        })}
                      </span>
                    )}
                  </div>

                  {specs && specs.length > 0 ? (
                    <div className="space-y-1">
                      {specs.map((spec) => {
                        const isExpanded = !!expandedSpecs[spec.id];
                        const specImpacts = phaseTabs.filter((t) => t.spec_id === spec.id);
                        let specPendingTotal = 0;
                        let specChangesTotal = 0;
                        specImpacts.forEach((si) => {
                          const siChanges = si.changes || [];
                          specChangesTotal += siChanges.length;
                          const sDecMap = decisions[si.key] || {};
                          let sAcc = 0;
                          let sRej = 0;
                          siChanges.forEach((_, idx) => {
                            const dec = sDecMap[idx] || "pending";
                            if (dec === "accepted") sAcc++;
                            else if (dec === "rejected") sRej++;
                          });
                          specPendingTotal += Math.max(0, siChanges.length - sAcc - sRej);
                        });

                        return (
                          <div
                            key={spec.id}
                            className="rounded-lg bg-slate-100/40 p-0.5 border border-slate-200/50"
                          >
                            {/* Spec Node Header */}
                            <button
                              onClick={() => toggleSpecExpand(spec.id)}
                              className="w-full flex items-center justify-between gap-1.5 px-2 py-1 text-[11px] font-medium text-slate-800 hover:bg-slate-200/50 rounded transition-colors cursor-pointer text-left"
                            >
                              <div className="flex items-center gap-1.5 min-w-0">
                                {isExpanded ? (
                                  <ChevronDown className="h-3 w-3 text-slate-400 shrink-0" />
                                ) : (
                                  <ChevronRight className="h-3 w-3 text-slate-400 shrink-0" />
                                )}
                                <span
                                  className="truncate font-medium"
                                  title={specDisplayName(spec)}
                                >
                                  {specDisplayName(spec)}
                                </span>
                              </div>

                              <div className="shrink-0">
                                {specChangesTotal > 0 ? (
                                  specPendingTotal > 0 ? (
                                    <span className="text-[9px] font-semibold text-amber-900 bg-amber-100/90 px-2 py-0.5 rounded-full border border-amber-200/60 flex items-center gap-1">
                                      <AlertCircle className="h-2.5 w-2.5 text-amber-800 shrink-0" />{" "}
                                      {specPendingTotal} {t("diff.pendingShort")}
                                    </span>
                                  ) : (
                                    <span className="text-[9px] font-semibold text-emerald-800 bg-emerald-100/90 px-2 py-0.5 rounded-full border border-emerald-200/60 flex items-center gap-1">
                                      <Check className="h-2.5 w-2.5 text-emerald-600" />{" "}
                                      {t("diff.ready")}
                                    </span>
                                  )
                                ) : (
                                  <span className="text-[9px] text-slate-400 font-normal">
                                    {t("diff.noChanges")}
                                  </span>
                                )}
                              </div>
                            </button>

                            {/* Spec Subphases Tree */}
                            {isExpanded && (
                              <div className="pl-3.5 pr-1 py-0.5 space-y-0.5 border-l border-indigo-200 ml-2.5 mt-0.5">
                                {specSubphaseKeys.map((subKey) => {
                                  const matchingTabKey = `${subKey}_${spec.id}`;
                                  const subTab = phaseTabs.find((t) => t.key === matchingTabKey);
                                  const isSubActive = activePhaseKey === matchingTabKey;
                                  const subLabel = t(`diff.subphases.${subKey}`, subKey);

                                  const subChanges = subTab?.changes || [];
                                  const subDecisionsMap = subTab ? decisions[subTab.key] || {} : {};
                                  let subAcc = 0;
                                  let subRej = 0;
                                  subChanges.forEach((_, idx) => {
                                    const dec = subDecisionsMap[idx] || "pending";
                                    if (dec === "accepted") subAcc++;
                                    else if (dec === "rejected") subRej++;
                                  });
                                  const subPend = Math.max(0, subChanges.length - subAcc - subRej);

                                  return (
                                    <button
                                      key={subKey}
                                      onClick={() => {
                                        if (subTab) {
                                          setActivePhaseKey(subTab.key);
                                        }
                                      }}
                                      className={`w-full flex items-center justify-between px-2 py-0.5 rounded text-[10px] transition-all ${
                                        isSubActive
                                          ? "bg-white text-indigo-950 font-semibold shadow-2xs border border-indigo-200"
                                          : subTab
                                            ? "hover:bg-slate-200/50 text-slate-700 font-normal cursor-pointer"
                                            : "text-slate-400 cursor-default opacity-75 font-normal"
                                      }`}
                                    >
                                      <div className="flex items-center gap-1.5 min-w-0">
                                        <span
                                          className={`h-1.5 w-1.5 rounded-full shrink-0 ${
                                            subChanges.length > 0
                                              ? subPend > 0
                                                ? "bg-amber-500"
                                                : "bg-emerald-600"
                                              : "bg-slate-300"
                                          }`}
                                        />
                                        <span className="truncate">{subLabel}</span>
                                      </div>

                                      {subTab && subTab.isLocked ? (
                                        <span className="text-[9px] font-semibold text-amber-800 bg-amber-100 px-1.5 py-0.2 rounded-full border border-amber-200/60 flex items-center gap-0.5 shrink-0">
                                          <Lock className="h-2.5 w-2.5 text-amber-700 shrink-0" />
                                          {t("diff.lockedShort", "Bloqueada")}
                                        </span>
                                      ) : subTab && subChanges.length > 0 ? (
                                        subPend > 0 ? (
                                          <span className="text-[9px] font-semibold text-amber-900 bg-amber-100 px-1.5 py-0.2 rounded-full border border-amber-200/60 flex items-center gap-0.5">
                                            <AlertCircle className="h-2.5 w-2.5 text-amber-800 shrink-0" />{" "}
                                            {subPend} {t("diff.pendingShort")}
                                          </span>
                                        ) : (
                                          <span className="text-[9px] font-semibold text-emerald-800 bg-emerald-100 px-1.5 py-0.2 rounded-full border border-emerald-200/60 flex items-center gap-0.5">
                                            <Check className="h-2.5 w-2.5 text-emerald-600" />{" "}
                                            {t("diff.ready")}
                                          </span>
                                        )
                                      ) : (
                                        <span className="text-[9px] text-slate-400">—</span>
                                      )}
                                    </button>
                                  );
                                })}
                              </div>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  ) : (
                    <div className="p-2 rounded-lg bg-slate-100 text-[10px] text-slate-500 italic font-normal">
                      {t("diff.specificationsFromRoadmap")}
                    </div>
                  )}
                </div>
              </div>
            </div>

            {/* ── Distinct Draggable Separator between Top & Bottom Half ── */}
            <div
              onMouseDown={startVerticalDrag}
              className="h-2.5 bg-slate-200/90 hover:bg-indigo-300 border-y border-slate-300/80 cursor-row-resize flex items-center justify-center transition-colors group select-none shrink-0"
              title={t("diff.resizeHeight")}
            >
              <GripHorizontal className="h-3 w-3 text-slate-400 group-hover:text-indigo-700" />
            </div>

            {/* Bottom Half: Changes List of Active Phase */}
            <div className="flex-1 min-h-[120px] flex flex-col bg-white overflow-hidden">
              <div className="px-3.5 py-2 border-b border-slate-200/80 bg-slate-50/90 flex items-center justify-between shrink-0">
                <div className="flex items-center gap-1.5 text-[11px] font-semibold text-slate-700 uppercase tracking-wider">
                  <Sparkles className="h-3 w-3 text-indigo-600" />
                  <span>{t("diff.changesInPhase")}</span>
                </div>
                <span className="text-[10px] font-semibold text-slate-600 bg-slate-100 px-1.5 py-0.2 rounded-full border border-slate-200">
                  {activeChanges.length}
                </span>
              </div>

              <div className="flex-1 overflow-y-auto p-2 space-y-1 custom-thin-scroll">
                {activeChanges.length === 0 ? (
                  <div className="flex flex-col items-center justify-center h-full text-center p-3 text-slate-400">
                    <CheckCircle2 className="h-5 w-5 text-emerald-500 mb-1" />
                    <span className="text-[11px] font-medium text-slate-600">
                      {t("diff.noChangesInPhase")}
                    </span>
                    <span className="text-[10px] text-slate-400 mt-0.5 font-normal">
                      {t("diff.noChangesInPhaseDescription")}
                    </span>
                  </div>
                ) : (
                  activeChanges.map((c, i) => {
                    const dec = activeDecisionsMap[i] || "pending";
                    const isAcc = dec === "accepted";
                    const isRej = dec === "rejected";

                    const actionTag =
                      c.action === "add" ? "ADD" : c.action === "delete" ? "DEL" : "EDIT";
                    const actionBadgeClass =
                      c.action === "add"
                        ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                        : c.action === "delete"
                          ? "bg-rose-50 text-rose-700 border-rose-200"
                          : "bg-indigo-50 text-indigo-700 border-indigo-200";

                    return (
                      <button
                        key={i}
                        onClick={() => handleScrollToChange(i)}
                        className={`w-full flex items-start gap-2 p-1.5 rounded-lg border text-left transition-all cursor-pointer shadow-2xs ${
                          isAcc
                            ? "bg-emerald-50/50 border-emerald-200 text-emerald-950"
                            : isRej
                              ? "bg-rose-50/50 border-rose-200 text-rose-950 opacity-75"
                              : "bg-white hover:bg-slate-50 border-slate-200 text-slate-800"
                        }`}
                        title={t("diff.goToEditorBlock")}
                      >
                        <span
                          className={`inline-block px-1.5 py-0.2 rounded font-mono text-[9px] font-semibold uppercase shrink-0 border ${actionBadgeClass}`}
                        >
                          {actionTag}
                        </span>

                        <div className="flex-1 min-w-0">
                          <div
                            className={`text-[11px] font-medium truncate ${
                              isRej ? "line-through text-rose-800" : "text-slate-900"
                            }`}
                          >
                            {displaySpecReferences(c.section, specs || [])}
                          </div>
                          {c.detail && (
                            <div className="text-[10px] text-slate-500 truncate font-normal">
                              {c.detail}
                            </div>
                          )}
                        </div>

                        <div className="shrink-0 pt-0.5">
                          {isAcc ? (
                            <span className="text-emerald-700 font-bold text-xs">✓</span>
                          ) : isRej ? (
                            <span className="text-rose-700 font-bold text-xs">✕</span>
                          ) : (
                            <span className="h-1.5 w-1.5 rounded-full bg-amber-500 inline-block animate-pulse" />
                          )}
                        </div>
                      </button>
                    );
                  })
                )}
              </div>
            </div>
          </aside>

          {/* ── Distinct Draggable Vertical Separator between Sidebar and Main Content ── */}
          <div
            onMouseDown={startHorizontalDrag}
            className="w-1.5 bg-slate-200/90 hover:bg-indigo-400 cursor-col-resize flex items-center justify-center transition-colors group select-none shrink-0"
            title={t("diff.resizeSidebarWidth")}
          >
            <GripVertical className="h-3 w-3 text-slate-400 group-hover:text-indigo-800" />
          </div>

          {/* ── Right Content Area: Comparison Viewer ── */}
          <main className="flex-1 min-w-0 flex flex-col overflow-hidden bg-slate-50/20">
            {/* Top Subheader: Active Phase Metrics & Bulk Actions */}
            {!isNoChange && activeChanges.length > 0 && (
              <div className="border-b border-slate-200/80 bg-white px-5 py-2 flex items-center justify-between gap-4 shrink-0 text-xs shadow-2xs">
                <div className="flex items-center gap-2 text-slate-800 min-w-0">
                  <Sparkles className="h-3.5 w-3.5 text-indigo-600 shrink-0" />
                  <span className="font-semibold text-slate-900 truncate">
                    {t("diff.affectedSections", { phase: activePhase.label })}
                  </span>
                  <span className="text-[11px] text-slate-500 font-normal shrink-0">
                    (
                    {t("diff.decisionCounts", {
                      accepted: activeAcceptedCount,
                      rejected: activeRejectedCount,
                    })}{" "}
                    ·{" "}
                    <span
                      className={
                        activePendingCount > 0 ? "font-semibold text-amber-600" : "text-slate-500"
                      }
                    >
                      {t("diff.pending", { count: activePendingCount })}
                    </span>
                    )
                  </span>
                </div>

                {/* When active phase is Design, show toggle between UML Diagram, Code Diff and Directory Tree */}
                {activePhase.doc_key === "design" && (
                  <div className="flex items-center gap-1 bg-slate-100 p-0.5 rounded-lg border border-slate-200 shrink-0">
                    <button
                      onClick={() => setDesignTab("uml")}
                      className={`flex items-center gap-1.5 px-2.5 py-1 text-[11px] font-semibold rounded-md transition-all cursor-pointer ${
                        designTab === "uml"
                          ? "bg-white text-emerald-800 shadow-2xs border border-slate-200"
                          : "text-slate-600 hover:text-slate-900"
                      }`}
                    >
                      <Layers className="h-3 w-3 text-emerald-600" />
                      <span>{t("diff.apollonCanvasShort")}</span>
                    </button>
                    <button
                      onClick={() => setDesignTab("code")}
                      className={`flex items-center gap-1.5 px-2.5 py-1 text-[11px] font-semibold rounded-md transition-all cursor-pointer ${
                        designTab === "code"
                          ? "bg-white text-indigo-800 shadow-2xs border border-slate-200"
                          : "text-slate-600 hover:text-slate-900"
                      }`}
                    >
                      <FileDiff className="h-3 w-3 text-indigo-600" />
                      <span>{t("diff.codeSplitView")}</span>
                    </button>
                    <button
                      onClick={() => setDesignTab("structure")}
                      className={`flex items-center gap-1.5 px-2.5 py-1 text-[11px] font-semibold rounded-md transition-all cursor-pointer ${
                        designTab === "structure"
                          ? "bg-white text-amber-800 shadow-2xs border border-slate-200"
                          : "text-slate-600 hover:text-slate-900"
                      }`}
                    >
                      <FolderTree className="h-3 w-3 text-amber-600" />
                      <span>{t("diff.directoryStructure")}</span>
                    </button>
                  </div>
                )}

                {/* Bulk Actions for Active Phase */}
                {!isProposalReadOnly && (
                  <div className="flex items-center gap-2 shrink-0">
                    <button
                      onClick={() => handleAcceptAllInPhase(activePhase.key)}
                      className="flex items-center gap-1 px-2.5 py-1 rounded-lg bg-emerald-50 text-emerald-800 border border-emerald-200 hover:bg-emerald-600 hover:text-white font-medium transition cursor-pointer text-[11px] shadow-2xs"
                    >
                      <CheckCheck className="h-3 w-3" /> {t("diff.acceptAllInPhase")}
                    </button>
                    <button
                      onClick={() => handleRejectAllInPhase(activePhase.key)}
                      className="flex items-center gap-1 px-2.5 py-1 rounded-lg bg-rose-50 text-rose-800 border border-rose-200 hover:bg-rose-600 hover:text-white font-medium transition cursor-pointer text-[11px] shadow-2xs"
                    >
                      <Ban className="h-3 w-3" /> {t("diff.rejectAllInPhase")}
                    </button>
                  </div>
                )}
              </div>
            )}

            {/* Main Diff Content */}
            <div className="flex-1 overflow-hidden">
              {activePhase.doc_key === "design" && designTab === "structure" ? (
                /* Interactive Directory Tree View for Design */
                <DirectoryTreeTab content={designFilesContent} />
              ) : activePhase.doc_key === "design" && designTab === "uml" ? (
                /* Real Apollon Interactive UML Canvas with Docked Architectural Changes Bar */
                <ApollonDiffCanvas
                  content={activePhase.proposed_content}
                  changes={activeChanges}
                  decisionsMap={activeDecisionsMap}
                  onSetDecision={(idx, dec) => setItemDecision(activePhase.key, idx, dec)}
                  phaseLabel={activePhase.label}
                  onAcceptAll={() => handleAcceptAllInPhase(activePhase.key)}
                  onRejectAll={() => handleRejectAllInPhase(activePhase.key)}
                  readOnly={isProposalReadOnly}
                />
              ) : isNoChange ? (
                /* No changes needed view */
                <div className="flex flex-col h-full overflow-hidden bg-white">
                  <div className="bg-slate-100/70 border-b border-slate-200 px-6 py-2.5 text-xs font-semibold text-slate-700 flex items-center justify-between gap-3 shrink-0 min-w-0">
                    <div className="flex items-center gap-2 text-slate-700 min-w-0">
                      {activePhase.isLocked ? (
                        <Lock className="h-4 w-4 text-amber-600 shrink-0" />
                      ) : (
                        <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0" />
                      )}
                      <span className="truncate">
                        {activePhase.isLocked
                          ? t(
                              "diff.lockedSpecBanner",
                              "{{phase}} está bloqueada porque ya tiene código generado y no se modificará en esta cascada.",
                              { phase: activePhase.label },
                            )
                          : t("diff.currentContentNoChanges", { phase: activePhase.label })}
                      </span>
                    </div>
                    <span className="text-[10px] text-slate-500 font-normal bg-slate-200/70 px-2 py-0.5 rounded shrink-0">
                      {activePhase.isLocked
                        ? t("diff.lockedShort", "Bloqueada")
                        : t("diff.aiCompatible")}
                    </span>
                  </div>

                  {activePhase.reasoning && (
                    <div className="bg-slate-50 border-b border-slate-200/70 px-6 py-2 text-xs text-slate-600 italic font-normal">
                      💡 {activePhase.reasoning}
                    </div>
                  )}

                  <div className="flex-1 overflow-y-auto p-8 kosmo-scroll">
                    <div
                      className="markdown-body prose max-w-none text-slate-800 text-sm leading-relaxed"
                      dangerouslySetInnerHTML={{
                        __html: displaySpecHtml(leftHtml, specs || [], projectName),
                      }}
                    />
                  </div>
                </div>
              ) : viewMode === "split" ? (
                /* Split-View Side by Side */
                <div className="grid h-full grid-cols-[1fr_auto_1fr] overflow-hidden">
                  {/* Left Pane: Current Version */}
                  <div className="flex flex-col h-full overflow-hidden bg-white min-w-0">
                    <div className="bg-slate-100/70 border-b border-slate-200/80 px-5 py-2 text-xs font-semibold text-slate-700 flex items-center justify-between gap-2 shrink-0 min-w-0">
                      <div className="flex items-center gap-2 min-w-0">
                        <span className="h-2 w-2 rounded-full bg-slate-400 shrink-0" />
                        <span className="font-semibold text-slate-800 truncate">
                          {isProposalApplied
                            ? t("diff.previousVersion", { phase: activePhase.label })
                            : t("diff.currentVersion", { phase: activePhase.label })}
                        </span>
                      </div>
                      <span className="text-[10px] text-slate-500 font-normal bg-slate-200/70 px-2 py-0.2 rounded">
                        {isProposalApplied ? t("diff.historySnapshot") : t("diff.database")}
                      </span>
                    </div>
                    <div
                      ref={leftPaneRef}
                      onScroll={handleScrollLeft}
                      className="flex-1 overflow-y-auto p-6 sm:p-8 kosmo-scroll"
                    >
                      <div
                        className="markdown-body prose max-w-none text-slate-800 text-sm leading-relaxed"
                        dangerouslySetInnerHTML={{
                          __html: displaySpecHtml(leftHtml, specs || [], projectName),
                        }}
                      />
                    </div>
                  </div>

                  {/* Center Divider */}
                  <div className="w-[3px] bg-slate-200/90 relative flex items-center justify-center shrink-0">
                    <div className="absolute top-1/2 -translate-y-1/2 -translate-x-1/2 left-1/2 z-10 grid h-6 w-6 place-items-center rounded-full bg-white border border-slate-300 shadow-xs text-slate-500">
                      <ArrowLeftRight className="h-3 w-3 text-indigo-600" />
                    </div>
                  </div>

                  {/* Right Pane: Proposed Version with Inline Action Controls */}
                  <div className="flex flex-col h-full overflow-hidden bg-white min-w-0">
                    <div className="bg-emerald-50/50 border-b border-emerald-100/80 px-5 py-2 text-xs font-semibold text-emerald-950 flex items-center justify-between shrink-0 min-w-0">
                      <div className="flex items-center gap-2 min-w-0">
                        <span className="h-2 w-2 rounded-full bg-emerald-600 shrink-0" />
                        <span className="font-semibold text-emerald-950 truncate">
                          {isProposalApplied
                            ? t("diff.appliedVersion", { phase: activePhase.label })
                            : t("diff.proposedVersion", { phase: activePhase.label })}
                        </span>
                      </div>
                    </div>

                    <div
                      ref={rightPaneRef}
                      onScroll={handleScrollRight}
                      onClick={handleRightPaneClick}
                      className="flex-1 overflow-y-auto p-6 sm:p-8 kosmo-scroll"
                    >
                      <div
                        className="markdown-body prose max-w-none text-slate-800 text-sm leading-relaxed"
                        dangerouslySetInnerHTML={{
                          __html: displaySpecHtml(rightHtml, specs || [], projectName),
                        }}
                      />
                    </div>
                  </div>
                </div>
              ) : (
                /* Full Markdown Preview */
                <div className="h-full overflow-y-auto p-8 w-full kosmo-scroll">
                  <div className="mb-6 p-3.5 bg-indigo-50/70 border border-indigo-200/80 rounded-xl text-xs font-medium text-indigo-900 flex items-center gap-2.5 shadow-2xs">
                    <Eye className="h-4 w-4 shrink-0 text-indigo-600" />
                    <span>{t("diff.previewDescription", { phase: activePhase.label })}</span>
                  </div>
                  <div
                    className="markdown-body prose max-w-none bg-white p-8 rounded-2xl border border-slate-200/90 shadow-sm w-full"
                    dangerouslySetInnerHTML={{
                      __html: formatToHtml(activePhase.proposed_content),
                    }}
                  />
                </div>
              )}
            </div>
          </main>
        </div>

        {/* Footer Actions & Gatekeeping Button */}
        <div className="flex items-center justify-between border-t border-slate-200/80 bg-slate-50/95 px-5 py-2.5 shrink-0">
          {isProposalReadOnly ? (
            <>
              <div className="flex items-center gap-2 text-xs font-medium text-slate-600">
                {isProposalApplied ? (
                  <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0" />
                ) : (
                  <X className="h-4 w-4 text-slate-500 shrink-0" />
                )}
                <span>
                  {isProposalApplied
                    ? t("diff.appliedReadOnlyNotice")
                    : t("diff.discardedReadOnlyNotice")}
                </span>
              </div>
              <button
                type="button"
                onClick={onClose}
                className="flex items-center gap-1.5 rounded-xl bg-slate-800 px-5 py-2 text-xs font-semibold text-white shadow-sm hover:bg-slate-700 transition-all duration-150 cursor-pointer"
              >
                {t("common.close")}
              </button>
            </>
          ) : (
            <>
              <button
                onClick={() => {
                  if (onDiscard) onDiscard(proposal);
                  onClose();
                }}
                className="flex items-center gap-1.5 rounded-xl border border-rose-200 bg-rose-50/80 px-3.5 py-1.5 text-xs font-medium text-rose-700 shadow-2xs hover:bg-rose-600 hover:text-white hover:border-rose-600 transition-all duration-200 cursor-pointer"
              >
                <X className="h-3.5 w-3.5" /> {t("diff.discardProposal")}
              </button>

              <div className="flex items-center gap-3">
                {!isAllGlobalResolved ? (
                  <div className="flex items-center gap-2.5 flex-wrap justify-end">
                    <span className="text-xs text-amber-700 font-medium bg-amber-50 border border-amber-200/80 px-2.5 py-1 rounded-lg flex items-center gap-1.5">
                      <AlertCircle className="h-3.5 w-3.5 text-amber-600 animate-pulse" />
                      {t("diff.resolvePending", { count: totalPendingGlobal })}
                    </span>
                    <button
                      type="button"
                      onClick={handleAcceptPendingGlobal}
                      className="flex items-center gap-1.5 rounded-xl bg-indigo-50 border border-indigo-200 px-3.5 py-2 text-xs font-semibold text-indigo-700 hover:bg-indigo-600 hover:text-white hover:border-indigo-600 transition-all cursor-pointer"
                    >
                      <CheckCheck className="h-3.5 w-3.5" />
                      {t("diff.acceptPendingCount", { count: totalPendingGlobal })}
                    </button>
                    <button
                      disabled
                      className="flex items-center gap-1.5 rounded-xl bg-slate-200 px-5 py-2 text-xs font-semibold text-slate-400 shadow-none cursor-not-allowed opacity-80"
                    >
                      <ShieldCheck className="h-3.5 w-3.5" />
                      {t("diff.applyFinalProposal")}
                    </button>
                  </div>
                ) : (
                  <button
                    onClick={handleFinalApplySubmit}
                    className="flex items-center gap-1.5 rounded-xl bg-emerald-600 px-5 py-2 text-xs font-semibold text-white shadow-sm hover:bg-emerald-700 active:scale-98 transition-all duration-150 cursor-pointer"
                  >
                    <Check className="h-3.5 w-3.5" />
                    {t("diff.applyFinalProposalCounts", {
                      accepted: totalAcceptedGlobal,
                      rejected: totalRejectedGlobal,
                    })}
                  </button>
                )}
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
