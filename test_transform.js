const fs = require('fs');

const data = {
    "version": "4.0.0",
    "id": "65174854-b46c-4cf1-a975-253dedd087e9",
    "type": "ClassDiagram",
    "title": "AI Generated Class Diagram",
    "nodes": [
        {
            "id": "ff887bc9-fd7a-4af3-8408-110beec03862",
            "width": 336,
            "height": 220,
            "type": "class",
            "position": { "x": 0, "y": 510 },
            "data": {
                "name": "Item",
                "attributes": [
                    { "id": "e7677de9-efe2-4203-8d08-749aa6a61e6c", "name": "+ id: String" }
                ],
                "methods": [
                    { "id": "96773975-5b96-48c8-a6f1-25b5f0cf4432", "name": "+ agregarCantidad(cantidad: Integer): Void" }
                ]
            },
            "measured": { "width": 336, "height": 220 }
        }
    ],
    "edges": [
        {
            "id": "40e0ab3b-edec-4057-a554-a1943d5980d8",
            "source": "2057d561-4a1a-4c93-a6cc-571d40d05df0",
            "target": "ff887bc9-fd7a-4af3-8408-110beec03862",
            "type": "ClassComposition",
            "sourceHandle": "bottom",
            "targetHandle": "top",
            "data": { "points": [] }
        }
    ],
    "assessments": {}
};

function hydrateEdgeData(edge) {
  const sourceData = (edge.data ?? {});
  const hasComputedSegments = Object.prototype.hasOwnProperty.call(
    sourceData,
    "computedSegments"
  );
  if (edge.data != null && !hasComputedSegments) {
    return edge;
  }
  const data = { ...sourceData };
  delete data.computedSegments;
  return { ...edge, data };
}

function transformEdges(model) {
  const hydratedEdges = model.edges.map(hydrateEdgeData);
  const anyChanged = hydratedEdges.some((edge, i) => edge !== model.edges[i]);
  if (!anyChanged) return model;
  return {
    ...model,
    edges: hydratedEdges,
  };
}

try {
    const res = transformEdges(data);
    console.log("Success:", !!res);
} catch (e) {
    console.error("Error:", e);
}
