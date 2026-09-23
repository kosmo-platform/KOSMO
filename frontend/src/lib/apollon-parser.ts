import dagre from "dagre";

export interface SemanticClass {
  name: string;
  stereotype?: string;
  attributes?: string[];
  methods?: string[];
}

export interface SemanticRelationship {
  source: string;
  target: string;
  type: string;
}

export interface SemanticDesign {
  classes?: SemanticClass[];
  relationships?: SemanticRelationship[];
}

export interface ApollonNode {
  id: string;
  width: number;
  height: number;
  type: string;
  position: { x: number; y: number };
  data: Record<string, unknown>;
  measured?: { width: number; height: number };
}

export interface ApollonEdge {
  id: string;
  source: string;
  target: string;
  type?: string;
  sourceHandle?: string;
  targetHandle?: string;
  data?: Record<string, unknown>;
}

export interface ApollonModel {
  version?: string;
  id?: string;
  type?: string;
  title?: string;
  size?: { width: number; height: number };
  nodes: ApollonNode[];
  edges: ApollonEdge[];
  assessments?: Record<string, unknown>;
}

export function extractSemanticDesignFallback(text: string): SemanticDesign {
  const classesMap = new Map<string, SemanticClass>();
  const relationships: SemanticRelationship[] = [];
  const addedRelKeys = new Set<string>();

  const addRel = (source: string, target: string, type: string) => {
    if (!source || !target || source === target) return;
    const key = `${source}::${target}::${type}`;
    if (!addedRelKeys.has(key)) {
      addedRelKeys.add(key);
      relationships.push({ source, target, type });
    }
  };

  const inferStereotype = (name: string, rawStereo?: string): string => {
    if (rawStereo) return rawStereo.toLowerCase().replace(/[^a-z0-9_]/g, "");
    const lower = name.toLowerCase();
    if (lower.endsWith("service") || lower.includes("service")) return "service";
    if (lower.endsWith("repository") || lower.endsWith("repo") || lower.includes("repository"))
      return "repository";
    if (lower.endsWith("controller") || lower.endsWith("router") || lower.includes("router"))
      return "controller";
    if (
      lower.endsWith("create") ||
      lower.endsWith("read") ||
      lower.endsWith("update") ||
      lower.endsWith("dto") ||
      lower.endsWith("schema") ||
      lower.includes("schema")
    )
      return "schema";
    return "entity";
  };

  // 1. Check for Mermaid or braces blocks: class ClassName { ... }
  const classBlockRegex = /class\s+([A-Za-z0-9_]+)(?:\s*<<([A-Za-z0-9_]+)>>)?\s*\{([\s\S]*?)\}/g;
  let match: RegExpExecArray | null;
  while ((match = classBlockRegex.exec(text)) !== null) {
    const name = match[1];
    let stereotype = match[2];
    const body = match[3];

    const attributes: string[] = [];
    const methods: string[] = [];

    for (const rawLine of body.split("\n")) {
      const line = rawLine.trim();
      if (!line) continue;

      const stereoMatch = line.match(/^<<([A-Za-z0-9_]+)>>$/);
      if (stereoMatch) {
        stereotype = stereoMatch[1];
        continue;
      }

      if (line.includes("(") && line.includes(")")) {
        const cleanMethod = line.replace(/^[+\-#~]\s*/, "").trim();
        if (cleanMethod) methods.push(cleanMethod);
      } else {
        const cleanAttr = line.replace(/^[+\-#~]\s*/, "").trim();
        if (cleanAttr) attributes.push(cleanAttr);
      }
    }

    classesMap.set(name, {
      name,
      stereotype: inferStereotype(name, stereotype),
      attributes,
      methods,
    });
  }

  // 2. Check for relationship lines: ClassA "1" --> "0..*" ClassB
  const relRegex =
    /^\s*([A-Za-z0-9_]+)\s*(?:"[^"]*")?\s*([<\-*o.|]{2,10}[>*\-o.|]?)\s*(?:"[^"]*")?\s*([A-Za-z0-9_]+)/gm;
  while ((match = relRegex.exec(text)) !== null) {
    const src = match[1];
    const arrow = match[2];
    const tgt = match[3];
    if (src === "class" || tgt === "class") continue;

    let type = "ClassUnidirectional";
    if (arrow.includes("<|--") || arrow.includes("--|>")) type = "ClassInheritance";
    else if (arrow.includes("*--") || arrow.includes("--*")) type = "ClassComposition";
    else if (arrow.includes("o--") || arrow.includes("--o")) type = "ClassAggregation";
    else if (arrow.includes("..>")) type = "ClassDependency";
    else if (arrow.includes("--")) type = "ClassBidirectional";

    addRel(src, tgt, type);
    if (!classesMap.has(src))
      classesMap.set(src, {
        name: src,
        stereotype: inferStereotype(src),
        attributes: [],
        methods: [],
      });
    if (!classesMap.has(tgt))
      classesMap.set(tgt, {
        name: tgt,
        stereotype: inferStereotype(tgt),
        attributes: [],
        methods: [],
      });
  }

  // 3. Check for Python class blocks: class ClassName: ...
  const pyBlocks = text.split(/(?=^class\s+[A-Za-z0-9_]+)/m);
  for (const block of pyBlocks) {
    const headerMatch = block.match(
      /^class\s+([A-Za-z0-9_]+)(?:\(([^)]*)\))?:\s*(?:#\s*<<?([A-Za-z0-9_]+)>?>?)?/m,
    );
    if (!headerMatch) continue;

    const name = headerMatch[1];
    const baseClass = headerMatch[2]?.trim();
    const explicitStereo = headerMatch[3];

    const stereotype = inferStereotype(name, explicitStereo);
    const attrs: string[] = [];
    const meths: string[] = [];

    for (const rawLine of block.split("\n")) {
      const line = rawLine.trim();
      if (!line) continue;
      if (line.startsWith("def ")) {
        meths.push(
          line
            .replace(/^def\s+/, "")
            .replace(/:$/, "")
            .replace(/\(self,?\s*/, "("),
        );
      } else if (
        !line.startsWith("class ") &&
        !line.startsWith("#") &&
        !line.startsWith('"""') &&
        !line.startsWith("pass") &&
        !line.startsWith("__")
      ) {
        if (line.includes(":") && !line.startsWith("def ")) {
          attrs.push(line.split("=")[0].trim());
        }
      }
    }

    if (!classesMap.has(name)) {
      classesMap.set(name, { name, stereotype, attributes: attrs, methods: meths });
    }
    if (baseClass && baseClass !== "Base" && baseClass !== "object") {
      addRel(name, baseClass, "ClassInheritance");
    }
  }

  return {
    classes: Array.from(classesMap.values()),
    relationships,
  };
}

export function parseApollonDesign(jsonStr: string): ApollonModel {
  if (!jsonStr || !jsonStr.trim()) {
    return {
      version: "4.0.0",
      id: crypto.randomUUID(),
      type: "ClassDiagram",
      title: "AI Generated Class Diagram",
      nodes: [],
      edges: [],
      assessments: {},
    };
  }

  let semantic: SemanticDesign | null = null;
  try {
    const direct = JSON.parse(jsonStr);
    if (direct && direct.type === "ClassDiagram" && Array.isArray(direct.nodes)) {
      const rawModel = direct as ApollonModel;
      rawModel.nodes = (rawModel.nodes || []).map((n) => ({
        ...n,
        type: "class",
      }));
      return rawModel;
    }
    if (direct && Array.isArray(direct.classes)) {
      semantic = direct as SemanticDesign;
    }
  } catch {
    // Attempt to extract JSON if it's wrapped in markdown code blocks
    const match = jsonStr.match(/```(?:json)?\s*([\s\S]*?)\s*```/);
    let extracted = match ? match[1] : null;

    // If no code blocks, attempt to find the outermost curly braces
    if (!extracted) {
      const startIdx = jsonStr.indexOf("{");
      const endIdx = jsonStr.lastIndexOf("}");
      if (startIdx !== -1 && endIdx !== -1 && endIdx > startIdx) {
        extracted = jsonStr.substring(startIdx, endIdx + 1);
      }
    }

    if (extracted) {
      try {
        const blockParsed = JSON.parse(extracted);
        if (
          blockParsed &&
          blockParsed.type === "ClassDiagram" &&
          Array.isArray(blockParsed.nodes)
        ) {
          const rawModel = blockParsed as ApollonModel;
          rawModel.nodes = (rawModel.nodes || []).map((n) => ({
            ...n,
            type: "class",
          }));
          return rawModel;
        }
        if (blockParsed && Array.isArray(blockParsed.classes)) {
          semantic = blockParsed as SemanticDesign;
        }
      } catch {
        semantic = extractSemanticDesignFallback(jsonStr);
      }
    } else {
      semantic = extractSemanticDesignFallback(jsonStr);
    }
  }

  if (!semantic || !Array.isArray(semantic.classes) || semantic.classes.length === 0) {
    // Try fallback extraction if classes array is empty or missing
    if (
      typeof jsonStr === "string" &&
      (jsonStr.includes("class ") || jsonStr.includes("classes"))
    ) {
      semantic = extractSemanticDesignFallback(jsonStr);
    }
  }

  // If the JSON is already an Apollon model (e.g. fetched from DB where it was overwritten)
  const semObj = semantic as Record<string, unknown> | null;
  if (semObj && semObj.type === "ClassDiagram" && Array.isArray(semObj.nodes)) {
    const rawModel = semantic as unknown as ApollonModel;
    rawModel.nodes = (rawModel.nodes || []).map((n) => ({
      ...n,
      type: "class",
    }));
    return rawModel;
  }

  if (!semantic || !Array.isArray(semantic.classes) || semantic.classes.length === 0) {
    return {
      version: "4.0.0",
      id: crypto.randomUUID(),
      type: "ClassDiagram",
      title: "AI Generated Class Diagram",
      nodes: [],
      edges: [],
      assessments: {},
    };
  }

  const nodes: ApollonNode[] = [];
  const edges: ApollonEdge[] = [];
  const classIdMap = new Map<string, string>();

  const g = new dagre.graphlib.Graph();
  g.setGraph({ rankdir: "TB", ranksep: 110, nodesep: 140 });
  g.setDefaultEdgeLabel(() => ({}));

  for (const c of semantic.classes || []) {
    const classId = crypto.randomUUID();
    classIdMap.set(c.name, classId);

    const methods = (c.methods || []).map((m: string) => ({ id: crypto.randomUUID(), name: m }));
    const attributes = (c.attributes || []).map((a: string) => ({
      id: crypto.randomUUID(),
      name: a,
    }));

    const maxTextLen = Math.max(
      c.name.length,
      ...methods.map((m) => m.name.length),
      ...attributes.map((a) => a.name.length),
      20,
    );
    const width = Math.max(200, maxTextLen * 8.5);
    const height = Math.max(100, 45 + (methods.length + attributes.length) * 26);

    g.setNode(classId, { width, height });

    nodes.push({
      id: classId,
      width,
      height,
      type: "class",
      position: { x: 0, y: 0 },
      data: {
        name: c.name,
        stereotype: c.stereotype || undefined,
        attributes,
        methods,
      },
      measured: { width, height },
    });
  }

  // Helper to map relation string to Apollon UML relationship type
  const mapRelationType = (typeStr?: string): string => {
    const t = (typeStr || "").toLowerCase();
    if (
      t.includes("herencia") ||
      t.includes("inheritance") ||
      t.includes("extends") ||
      t.includes("generaliz")
    ) {
      return "ClassInheritance";
    }
    if (t.includes("composi") || t.includes("composition")) {
      return "ClassComposition";
    }
    if (t.includes("agrega") || t.includes("aggregation")) {
      return "ClassAggregation";
    }
    if (t.includes("realiz") || t.includes("implements") || t.includes("implementa")) {
      return "ClassRealization";
    }
    if (t.includes("bidirec") || t.includes("asociación bidireccional")) {
      return "ClassBidirectional";
    }
    if (t.includes("dep") || t.includes("dependencia") || t.includes("use")) {
      return "ClassDependency";
    }
    return "ClassUnidirectional";
  };

  for (const r of semantic.relationships || []) {
    const sourceId = classIdMap.get(r.source);
    const targetId = classIdMap.get(r.target);

    if (sourceId && targetId && sourceId !== targetId) {
      const edgeId = crypto.randomUUID();
      try {
        g.setEdge(sourceId, targetId, { id: edgeId });
      } catch {}

      edges.push({
        id: edgeId,
        source: sourceId,
        target: targetId,
        type: mapRelationType(r.type),
        sourceHandle: "bottom",
        targetHandle: "top",
        data: { points: [] },
      });
    }
  }

  dagre.layout(g);

  // Compute minimum bounding box to normalize all node coordinates positively
  let minX = Infinity;
  let minY = Infinity;
  for (const node of nodes) {
    const dagreNode = g.node(node.id);
    if (dagreNode) {
      const nx = dagreNode.x - dagreNode.width / 2;
      const ny = dagreNode.y - dagreNode.height / 2;
      if (nx < minX) minX = nx;
      if (ny < minY) minY = ny;
    }
  }
  if (!isFinite(minX)) minX = 0;
  if (!isFinite(minY)) minY = 0;

  for (const node of nodes) {
    const dagreNode = g.node(node.id);
    if (dagreNode) {
      node.position = {
        x: Math.max(60, Math.round(dagreNode.x - dagreNode.width / 2 - minX + 80)),
        y: Math.max(60, Math.round(dagreNode.y - dagreNode.height / 2 - minY + 80)),
      };
    }
  }

  return {
    version: "4.0.0",
    id: crypto.randomUUID(),
    type: "ClassDiagram",
    title: "AI Generated Class Diagram",
    nodes,
    edges,
    assessments: {},
  };
}
