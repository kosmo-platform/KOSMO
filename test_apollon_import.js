const { importDiagram } = require('C:/Users/User/Desktop/Apollon/Apollon/library/dist/index.js');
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
            "position": {
                "x": 0,
                "y": 510
            },
            "data": {
                "name": "Item",
                "attributes": [
                    {
                        "id": "e7677de9-efe2-4203-8d08-749aa6a61e6c",
                        "name": "+ id: String"
                    },
                    {
                        "id": "a83c55f4-e3f4-4d00-a91a-739fbb600ff5",
                        "name": "+ nombre: String"
                    },
                    {
                        "id": "87e0e3cb-0ca4-445b-b48d-061a25255b3b",
                        "name": "+ cantidad: Integer"
                    },
                    {
                        "id": "afd038d0-7b4b-4751-81fa-f994e032afd2",
                        "name": "+ um: String"
                    }
                ],
                "methods": [
                    {
                        "id": "96773975-5b96-48c8-a6f1-25b5f0cf4432",
                        "name": "+ agregarCantidad(cantidad: Integer): Void"
                    },
                    {
                        "id": "1c5295ac-51d7-4308-b0ca-01e7f8dccee3",
                        "name": "+ removerCantidad(cantidad: Integer): Void"
                    }
                ]
            },
            "measured": {
                "width": 336,
                "height": 220
            }
        },
        {
            "id": "2057d561-4a1a-4c93-a6cc-571d40d05df0",
            "width": 304,
            "height": 190,
            "type": "class",
            "position": {
                "x": 368,
                "y": 240
            },
            "data": {
                "name": "Inventario",
                "attributes": [
                    {
                        "id": "c9a5c576-7f92-4785-b956-0692adde7b09",
                        "name": "+ items: List<Item>"
                    }
                ],
                "methods": [
                    {
                        "id": "732d6228-7cc9-4205-81f3-462a24876e5d",
                        "name": "+ agregarItem(item: Item): Void"
                    },
                    {
                        "id": "38d3216e-36ec-403f-84ab-c28b7ab88cdd",
                        "name": "+ removerItem(item: Item): Void"
                    },
                    {
                        "id": "d9c3a214-2454-46f8-b277-66a9b11ba0f7",
                        "name": "+ verificarUmbral(item: Item): Boolean"
                    },
                    {
                        "id": "61578cca-3ab0-4cdd-a5a3-77592c8d6032",
                        "name": "+ generarReporte(): String"
                    }
                ]
            },
            "measured": {
                "width": 304,
                "height": 190
            }
        },
        {
            "id": "1017c787-385c-43e3-b03d-497e9e54cbdc",
            "width": 288,
            "height": 160,
            "type": "class",
            "position": {
                "x": 376,
                "y": 0
            },
            "data": {
                "name": "Usuario",
                "attributes": [
                    {
                        "id": "44b411f5-5445-4d83-ad80-201177a9fcc3",
                        "name": "+ id: String"
                    },
                    {
                        "id": "0cdd3f77-913c-4c4c-84be-17a7a5a547b1",
                        "name": "+ nombre: String"
                    },
                    {
                        "id": "10ca4a09-713b-4672-b69a-b04e4be9bed7",
                        "name": "+ email: String"
                    }
                ],
                "methods": [
                    {
                        "id": "0368d431-5022-4299-bc26-170e1d49f98d",
                        "name": "+ notificarReorden(item: Item): Void"
                    }
                ]
            },
            "measured": {
                "width": 288,
                "height": 160
            }
        },
        {
            "id": "e48c908e-fb49-430a-a6ab-dff33ef93dcc",
            "width": 208,
            "height": 190,
            "type": "class",
            "position": {
                "x": 54,
                "y": 240
            },
            "data": {
                "name": "HistorialCambio",
                "attributes": [
                    {
                        "id": "476da3ea-196c-48bf-aa90-6c436c9880f1",
                        "name": "+ fecha: Date"
                    },
                    {
                        "id": "4d052ffe-3c09-41fa-bf45-e5206aa156cd",
                        "name": "+ item: Item"
                    },
                    {
                        "id": "e1f0617e-60dd-43ad-99da-bcd35ccfd76c",
                        "name": "+ cantidadAntes: Integer"
                    },
                    {
                        "id": "a265fa71-e3b9-4d97-aa16-2c5a8007e627",
                        "name": "+ cantidadDespues: Integer"
                    }
                ],
                "methods": [
                    {
                        "id": "91cd5994-e0db-4c23-a48b-d9951b961826",
                        "name": "+ registrarCambio(): Void"
                    }
                ]
            },
            "measured": {
                "width": 208,
                "height": 190
            }
        },
        {
            "id": "cd69010a-fc18-4146-9e9b-1d4436c0684c",
            "width": 160,
            "height": 40,
            "type": "class",
            "position": {
                "x": 88,
                "y": 810
            },
            "data": {
                "name": "Umbral",
                "stereotype": "Enumeration",
                "attributes": [],
                "methods": []
            },
            "measured": {
                "width": 160,
                "height": 40
            }
        },
        {
            "id": "f983f6f5-0ae6-4fa0-abdf-a7762686c53c",
            "width": 160,
            "height": 40,
            "type": "class",
            "position": {
                "x": 450,
                "y": 600
            },
            "data": {
                "name": "EstadoInventario",
                "stereotype": "Enumeration",
                "attributes": [],
                "methods": []
            }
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
            "data": {
                "points": []
            }
        },
        {
            "id": "410844f9-9928-41b0-8e29-2ea1674dc320",
            "source": "1017c787-385c-43e3-b03d-497e9e54cbdc",
            "target": "2057d561-4a1a-4c93-a6cc-571d40d05df0",
            "type": "ClassDependency",
            "sourceHandle": "bottom",
            "targetHandle": "top",
            "data": {
                "points": []
            }
        },
        {
            "id": "5a41077f-7bc7-4226-890d-1aa1cbfdc54d",
            "source": "e48c908e-fb49-430a-a6ab-dff33ef93dcc",
            "target": "ff887bc9-fd7a-4af3-8408-110beec03862",
            "type": "ClassDependency",
            "sourceHandle": "bottom",
            "targetHandle": "top",
            "data": {
                "points": []
            }
        },
        {
            "id": "24f13807-a3ff-4f08-b48f-9c70b541042b",
            "source": "ff887bc9-fd7a-4af3-8408-110beec03862",
            "target": "cd69010a-fc18-4146-9e9b-1d4436c0684c",
            "type": "ClassDependency",
            "sourceHandle": "bottom",
            "targetHandle": "top",
            "data": {
                "points": []
            }
        },
        {
            "id": "f64cd8aa-4683-4e4c-8346-bafb06c671cd",
            "source": "2057d561-4a1a-4c93-a6cc-571d40d05df0",
            "target": "f983f6f5-0ae6-4fa0-abdf-a7762686c53c",
            "type": "ClassDependency",
            "sourceHandle": "bottom",
            "targetHandle": "top",
            "data": {
                "points": []
            }
        }
    ],
    "assessments": {}
};
try {
  importDiagram(data);
  console.log("Success");
} catch(e) {
  console.error(e.message);
}
