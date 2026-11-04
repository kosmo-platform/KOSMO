/** Read generated Specs proposals in either project language. */
export function parseSpecsMarkdown(
  markdown: string,
): { name: string; description: string; dependencies?: string }[] {
  const parsedSpecs: { name: string; description: string; dependencies?: string }[] = [];
  if (!markdown || !markdown.trim()) return parsedSpecs;

  const lines = markdown.split("\n");
  let currentSpec: { name: string; description: string; dependencies?: string } | null = null;
  let currentDescLines: string[] = [];
  let currentDepsLines: string[] = [];
  let mode: "desc" | "deps" | "none" = "none";

  for (const line of lines) {
    const headerMatch = line.match(/^#{2,3}\s+(?:\d+[.-]\s*)?(.+)/);
    if (headerMatch) {
      const title = headerMatch[1].trim();
      if (
        title.toLowerCase().includes("especificaciones") ||
        title.toLowerCase().includes("product specifications") ||
        title.toLowerCase().includes("identified modules") ||
        title.toLowerCase().includes("dependency matrix") ||
        title.toLowerCase().includes("módulos identificados") ||
        title.toLowerCase().includes("matriz de dependencias")
      ) {
        continue;
      }

      if (currentSpec) {
        currentSpec.description = currentDescLines.join(" ").trim();
        if (currentDepsLines.length > 0) {
          currentSpec.dependencies = currentDepsLines.join(" ").trim();
        }
        parsedSpecs.push(currentSpec);
      }

      currentSpec = { name: title, description: "", dependencies: "Ninguna" };
      currentDescLines = [];
      currentDepsLines = [];
      mode = "desc";
      continue;
    }

    if (!currentSpec) continue;

    if (
      line.match(/^\s*-\s*\*\*(?:Dependencias|Dependencies):\*\*/i) ||
      line.match(/^\s*\*\*(?:Dependencias|Dependencies):\*\*/i)
    ) {
      mode = "deps";
      const depVal = line
        .replace(/^\s*-\s*\*\*(?:Dependencias|Dependencies):\*\*/i, "")
        .replace(/^\s*\*\*(?:Dependencias|Dependencies):\*\*/i, "")
        .trim();
      if (depVal) currentDepsLines.push(depVal);
      continue;
    }

    if (
      line.match(/^\s*-\s*\*\*(?:Descripción|Description):\*\*/i) ||
      line.match(/^\s*\*\*(?:Descripción|Description):\*\*/i)
    ) {
      mode = "desc";
      const descVal = line
        .replace(/^\s*-\s*\*\*(?:Descripción|Description):\*\*/i, "")
        .replace(/^\s*\*\*(?:Descripción|Description):\*\*/i, "")
        .trim();
      if (descVal) currentDescLines.push(descVal);
      continue;
    }

    if (mode === "deps") {
      if (line.trim()) currentDepsLines.push(line.trim());
    } else if (mode === "desc") {
      if (line.trim()) currentDescLines.push(line.trim());
    }
  }

  if (currentSpec) {
    currentSpec.description = currentDescLines.join(" ").trim();
    if (currentDepsLines.length > 0) {
      currentSpec.dependencies = currentDepsLines.join(" ").trim();
    }
    parsedSpecs.push(currentSpec);
  }

  return parsedSpecs;
}
