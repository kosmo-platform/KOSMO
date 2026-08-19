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

export function parseApollonDesign(jsonStr: string): ApollonModel {
  let semantic: SemanticDesign | null = null;
  try {
    semantic = JSON.parse(jsonStr) as SemanticDesign;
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
        semantic = JSON.parse(extracted);
      } catch {
        throw new Error("Invalid JSON structure returned by AI");
      }
    } else {
      throw new Error("Invalid JSON from AI");
    }
  }

  // If the JSON is already an Apollon model (e.g. fetched from DB where it was overwritten)
  const semObj = semantic as Record<string, unknown> | null;
  if (semObj && semObj.type === "ClassDiagram" && Array.isArray(semObj.nodes)) {
    return semantic as unknown as ApollonModel;
  }

  if (!semantic) return { nodes: [], edges: [] };

  const nodes: ApollonNode[] = [];
  const edges: ApollonEdge[] = [];
  const classIdMap = new Map<string, string>();

  const g = new dagre.graphlib.Graph();
  g.setGraph({ rankdir: "TB", ranksep: 80, nodesep: 100 });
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
      15, // Minimum width buffer
    );
    const width = Math.max(160, maxTextLen * 8);
    const height = 40 + (methods.length + attributes.length) * 30;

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

  for (const r of semantic.relationships || []) {
    const sourceId = classIdMap.get(r.source);
    const targetId = classIdMap.get(r.target);

    if (sourceId && targetId) {
      const edgeId = crypto.randomUUID();
      g.setEdge(sourceId, targetId, { id: edgeId });

      edges.push({
        id: edgeId,
        source: sourceId,
        target: targetId,
        type: r.type || "ClassUnidirectional",
        sourceHandle: "bottom",
        targetHandle: "top",
        data: { points: [] },
      });
    }
  }

  dagre.layout(g);

  for (const node of nodes) {
    const dagreNode = g.node(node.id);
    if (dagreNode) {
      node.position = {
        x: dagreNode.x - dagreNode.width / 2,
        y: dagreNode.y - dagreNode.height / 2,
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
