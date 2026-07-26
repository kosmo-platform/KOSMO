/* Lightweight markdown <-> HTML round-trip used by the prompt editor.
 * Intentionally tiny — covers headings, lists, code fences, blockquotes,
 * paragraphs and inline bold/italic/code. Not a full CommonMark parser. */

export function escapeHtml(s: string) {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

export function mdInline(s: string) {
  return escapeHtml(s)
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/\*([^*]+)\*/g, "<em>$1</em>");
}

export function mdToHtml(md: string): string {
  const lines = md.split("\n");
  let html = "";
  let inUl = false,
    inOl = false,
    inCode = false,
    inTable = false;
  let codeLang = "";
  const codeBuf: string[] = [];
  let tableRows: string[][] = [];

  const closeLists = () => {
    if (inUl) {
      html += "</ul>";
      inUl = false;
    }
    if (inOl) {
      html += "</ol>";
      inOl = false;
    }
  };

  const flushTable = () => {
    if (!inTable || tableRows.length === 0) {
      inTable = false;
      tableRows = [];
      return;
    }
    const validRows = tableRows.filter(
      (row) => !row.every((cell) => /^[:\-\s]+$/.test(cell.trim())),
    );
    if (validRows.length === 0) {
      inTable = false;
      tableRows = [];
      return;
    }

    const numCols = validRows[0].length;
    const colIsShort = new Array(numCols).fill(true);
    for (let c = 0; c < numCols; c++) {
      for (let r = 0; r < validRows.length; r++) {
        const text = (validRows[r][c] || "").trim();
        const rawText = text.replace(/`|\*\*|\*/g, "");
        if (rawText.length > 18) {
          colIsShort[c] = false;
          break;
        }
      }
    }

    html +=
      '<table class="w-full table-auto border-collapse border border-slate-200 my-4 text-sm shadow-xs rounded-lg overflow-hidden">';
    const header = validRows[0];
    html += '<thead><tr class="bg-slate-100/90 border-b border-slate-300">';
    for (let c = 0; c < header.length; c++) {
      const h = header[c];
      const shortCls = colIsShort[c] ? " whitespace-nowrap w-px" : "";
      html += `<th class="px-4 py-2.5 text-left font-semibold text-slate-800 border border-slate-200 bg-slate-100 align-top${shortCls}">${mdInline(h.trim())}</th>`;
    }
    html += "</tr></thead><tbody>";
    for (let i = 1; i < validRows.length; i++) {
      html += `<tr class="${i % 2 === 0 ? "bg-white" : "bg-slate-50/50"} border-b border-slate-200 hover:bg-indigo-50/30">`;
      for (let c = 0; c < validRows[i].length; c++) {
        const cell = validRows[i][c];
        const shortCls = colIsShort[c] ? " whitespace-nowrap w-px" : "";
        html += `<td class="px-4 py-2.5 text-slate-700 border border-slate-200 align-top${shortCls}">${mdInline(cell.trim())}</td>`;
      }
      html += "</tr>";
    }
    html += "</tbody></table>";
    inTable = false;
    tableRows = [];
  };

  for (const raw of lines) {
    if (raw.startsWith("```")) {
      if (inCode) {
        const langAttr = codeLang ? ` class="language-${codeLang}"` : "";
        html += `<pre><code${langAttr}>${escapeHtml(codeBuf.join("\n"))}</code></pre>`;
        codeBuf.length = 0;
        inCode = false;
        codeLang = "";
      } else {
        closeLists();
        flushTable();
        inCode = true;
        codeLang = raw.slice(3).trim().toLowerCase();
      }
      continue;
    }
    if (inCode) {
      codeBuf.push(raw);
      continue;
    }

    const line = raw.trimEnd();

    if (line.trim().startsWith("|") && line.trim().endsWith("|")) {
      closeLists();
      if (!inTable) {
        inTable = true;
        tableRows = [];
      }
      const cells = line.trim().slice(1, -1).split("|");
      tableRows.push(cells);
      continue;
    } else if (inTable) {
      flushTable();
    }

    if (!line) {
      closeLists();
      flushTable();
      continue;
    }

    let m: RegExpMatchArray | null;
    if ((m = line.match(/^(#{1,6})\s+(.*)$/))) {
      closeLists();
      flushTable();
      const lvl = m[1].length;
      html += `<h${lvl}>${mdInline(m[2])}</h${lvl}>`;
      continue;
    }
    if ((m = line.match(/^[-*]\s+(.*)$/))) {
      if (inOl) {
        html += "</ol>";
        inOl = false;
      }
      flushTable();

      let isTask = false;
      let isChecked = false;
      let text = m[1];
      const taskMatch = text.match(/^\[([ xX])\]\s+(.*)$/);
      if (taskMatch) {
        isTask = true;
        isChecked = taskMatch[1].toLowerCase() === "x";
        text = taskMatch[2];
      }

      if (!inUl) {
        html += isTask ? '<ul data-type="taskList">' : "<ul>";
        inUl = true;
      }

      if (isTask) {
        html += `<li data-type="taskItem" data-checked="${isChecked}"><label><input type="checkbox" ${isChecked ? 'checked="checked"' : ""}><span></span></label><div><p>${mdInline(text)}</p></div></li>`;
      } else {
        html += `<li>${mdInline(text)}</li>`;
      }
      continue;
    }
    if ((m = line.match(/^\d+\.\s+(.*)$/))) {
      if (inUl) {
        html += "</ul>";
        inUl = false;
      }
      flushTable();
      if (!inOl) {
        html += "<ol>";
        inOl = true;
      }
      html += `<li>${mdInline(m[1])}</li>`;
      continue;
    }
    if (line.startsWith("> ")) {
      closeLists();
      flushTable();
      html += `<blockquote>${mdInline(line.slice(2))}</blockquote>`;
      continue;
    }
    closeLists();
    flushTable();
    html += `<p>${mdInline(line)}</p>`;
  }

  if (inCode) {
    const langAttr = codeLang ? ` class="language-${codeLang}"` : "";
    html += `<pre><code${langAttr}>${escapeHtml(codeBuf.join("\n"))}</code></pre>`;
  }
  closeLists();
  flushTable();
  return html;
}

export function htmlToMd(root: HTMLElement): string {
  const inline = (el: Node): string => {
    let s = "";
    el.childNodes.forEach((n) => {
      if (n.nodeType === 3) {
        s += (n as Text).data;
        return;
      }
      if (n.nodeType !== 1) return;
      const e = n as HTMLElement;
      const t = e.tagName.toLowerCase();
      if (t === "strong" || t === "b") s += `**${inline(e)}**`;
      else if (t === "em" || t === "i") s += `*${inline(e)}*`;
      else if (t === "code") s += `\`${e.textContent ?? ""}\``;
      else if (t === "br") s += "\n";
      else if (t === "a")
        s += `[${inline(e)}](${(e as HTMLAnchorElement).getAttribute("href") ?? ""})`;
      else s += inline(e);
    });
    return s;
  };
  const out: string[] = [];
  const walk = (nodes: NodeListOf<ChildNode> | ChildNode[]) => {
    nodes.forEach((n) => {
      if (n.nodeType === 3) {
        const t = (n as Text).data;
        if (t.trim()) {
          out.push(t.trim());
          out.push("");
        }
        return;
      }
      if (n.nodeType !== 1) return;
      const el = n as HTMLElement;
      const tag = el.tagName.toLowerCase();
      if (/^h[1-6]$/.test(tag)) {
        out.push("#".repeat(+tag[1]) + " " + inline(el));
        out.push("");
      } else if (tag === "p") {
        out.push(inline(el));
        out.push("");
      } else if (tag === "ul") {
        Array.from(el.children)
          .filter((c) => c.tagName === "LI")
          .forEach((li) => {
            const isTask =
              li.hasAttribute("data-type") && li.getAttribute("data-type") === "taskItem";
            const isChecked = li.getAttribute("data-checked") === "true";
            const prefix = isTask ? (isChecked ? "- [x] " : "- [ ] ") : "- ";
            out.push(prefix + inline(li as HTMLElement));
          });
        out.push("");
      } else if (tag === "ol") {
        let i = 1;
        Array.from(el.children)
          .filter((c) => c.tagName === "LI")
          .forEach((li) => out.push(`${i++}. ` + inline(li as HTMLElement)));
        out.push("");
      } else if (tag === "blockquote") {
        out.push("> " + inline(el));
        out.push("");
      } else if (tag === "pre") {
        out.push("```");
        out.push(el.textContent ?? "");
        out.push("```");
        out.push("");
      } else if (tag === "div" || tag === "section" || tag === "article") {
        walk(el.childNodes);
      } else if (tag === "br") {
        // ignore
      } else {
        out.push(inline(el));
        out.push("");
      }
    });
  };
  walk(root.childNodes);
  return (
    out
      .join("\n")
      .replace(/\n{3,}/g, "\n\n")
      .trim() + "\n"
  );
}
