import { afterEach, describe, expect, test } from "bun:test";
import { publishGeneratedDesign } from "../src/lib/generated-design";

const originalStorage = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
const originalWindow = Object.getOwnPropertyDescriptor(globalThis, "window");

afterEach(() => {
  for (const [key, original] of [
    ["localStorage", originalStorage],
    ["window", originalWindow],
  ] as const) {
    if (original) Object.defineProperty(globalThis, key, original);
    else Reflect.deleteProperty(globalThis, key);
  }
});

function browserState() {
  const stored = new Map<string, string>();
  const events: Array<{ key: string; value: string }> = [];
  Object.defineProperty(globalThis, "localStorage", {
    configurable: true,
    value: {
      setItem: (key: string, value: string) => stored.set(key, value),
      getItem: (key: string) => stored.get(key) ?? null,
    },
  });
  Object.defineProperty(globalThis, "window", {
    configurable: true,
    value: {
      dispatchEvent: (event: CustomEvent) => {
        events.push(event.detail);
        return true;
      },
    },
  });
  return { stored, events };
}

describe("Completed design publication", () => {
  test("replaces the old diagram and notifies the mounted editor before dialog acceptance", () => {
    const { stored, events } = browserState();
    const key = "kosmo.apollon.project.spec_design";
    stored.set(key, "old diagram");
    const serialized = publishGeneratedDesign(
      "project",
      "spec",
      JSON.stringify({
        classes: [{ name: "FreshClass", attributes: ["+ id: UUID"], methods: [] }],
        relationships: [],
      }),
      "src/\n  backend/",
    );
    expect(stored.get(key)).toBe(serialized);
    expect(JSON.parse(serialized).nodes[0].data.name).toBe("FreshClass");
    expect(events[0]).toEqual({ key, value: serialized });
    expect(JSON.parse(stored.get("kosmo.mock.generated.project")!).spec_design).toBe(true);
    expect(stored.get("kosmo.phase.project.spec_design_files")).toContain("backend/");
  });

  test("invalid results never erase an existing diagram or announce successful content", () => {
    const { stored, events } = browserState();
    stored.set("kosmo.apollon.project.spec_design", "old diagram");
    expect(() =>
      publishGeneratedDesign("project", "spec", "No pude generar el diseño", ""),
    ).toThrow();
    expect(stored.get("kosmo.apollon.project.spec_design")).toBe("old diagram");
    expect(events).toHaveLength(0);
  });

  test("publishing another module keeps the current module cache intact", () => {
    const { stored } = browserState();
    stored.set("kosmo.apollon.project.first_design", "first diagram");
    publishGeneratedDesign(
      "project",
      "second",
      JSON.stringify({
        classes: [{ name: "SecondClass" }],
        relationships: [],
      }),
      "",
    );
    expect(stored.get("kosmo.apollon.project.first_design")).toBe("first diagram");
    expect(JSON.parse(stored.get("kosmo.apollon.project.second_design")!).nodes).toHaveLength(1);
  });
});
