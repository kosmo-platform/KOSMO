import DOMPurify from "dompurify";
import { marked } from "marked";

export function escapeHtml(s: string) {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

export function sanitizeHtml(html: string): string {
  if (!html) return "";
  if (typeof window !== "undefined") {
    return DOMPurify.sanitize(html, {
      ALLOWED_TAGS: [
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "p",
        "a",
        "ul",
        "ol",
        "li",
        "code",
        "pre",
        "blockquote",
        "strong",
        "em",
        "del",
        "table",
        "thead",
        "tbody",
        "tr",
        "th",
        "td",
        "input",
        "span",
        "div",
        "hr",
        "br",
      ],
      ALLOWED_ATTR: [
        "href",
        "target",
        "rel",
        "class",
        "type",
        "checked",
        "disabled",
        "data-type",
        "data-checked",
        "id",
      ],
    });
  }
  return html;
}

export function mdInline(s: string) {
  return escapeHtml(s)
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/\*([^*]+)\*/g, "<em>$1</em>");
}

export function mdToHtml(md: string): string {
  if (!md) return "";

  // Try standard marked parser first
  try {
    const parsed = marked.parse(md, { async: false });
    if (typeof parsed === "string" && parsed.trim().length > 0) {
      return sanitizeHtml(parsed);
    }
  } catch (e) {
    // Fallback to built-in clean parser
  }

  const lines = md.split("\n");
  let html = "";
  let inCode = false;
  let codeLang = "";
  const codeBuf: string[] = [];
  const listStack: { indent: number; type: "ul" | "ol" }[] = [];

  const closeAllLists = () => {
    while (listStack.length > 0) {
      const top = listStack.pop();
      html += top?.type === "ul" ? "</ul>" : "</ol>";
    }
  };

  const syncListIndent = (indent: number, type: "ul" | "ol", isTask = false) => {
    while (listStack.length > 0 && listStack[listStack.length - 1].indent > indent) {
      const top = listStack.pop();
      html += top?.type === "ul" ? "</ul>" : "</ol>";
    }

    if (listStack.length === 0 || listStack[listStack.length - 1].indent < indent) {
      const cls = isTask
        ? 'data-type="taskList" class="list-none space-y-1 my-2"'
        : type === "ul"
          ? listStack.length > 0
            ? 'class="list-[circle] pl-5 my-1 space-y-1"'
            : 'class="list-disc pl-6 space-y-1 my-2"'
          : 'class="list-decimal pl-6 space-y-1 my-2"';
      html += `<${type} ${cls}>`;
      listStack.push({ indent, type });
    }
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
        closeAllLists();
        inCode = true;
        codeLang = raw.slice(3).trim().toLowerCase();
      }
      continue;
    }
    if (inCode) {
      codeBuf.push(raw);
      continue;
    }

    const trimmed = raw.trim();

    if (!trimmed) {
      closeAllLists();
      continue;
    }

    // Horizontal Rule (---, ***, ___)
    if (/^(\*{3,}|-{3,}|_{3,})$/.test(trimmed)) {
      closeAllLists();
      html += '<hr class="my-6 border-t border-slate-200" />';
      continue;
    }

    // Headings (#, ##, ###)
    let m: RegExpMatchArray | null;
    if ((m = trimmed.match(/^(#{1,6})\s+(.*)$/))) {
      closeAllLists();
      const lvl = m[1].length;
      html += `<h${lvl}>${mdInline(m[2])}</h${lvl}>`;
      continue;
    }

    // Bullet & Numbered Lists (with indent handling)
    const listMatch = raw.match(/^(\s*)([-*]|\d+\.)\s+(.*)$/);
    if (listMatch) {
      const indentStr = listMatch[1];
      const indent = indentStr.replace(/\t/g, "  ").length;
      const bullet = listMatch[2];
      let text = listMatch[3];
      const isNum = /^\d+\.$/.test(bullet);

      let isTask = false;
      let isChecked = false;
      const taskMatch = text.match(/^\[([ xX])\]\s+(.*)$/);
      if (taskMatch) {
        isTask = true;
        isChecked = taskMatch[1].toLowerCase() === "x";
        text = taskMatch[2];
      }

      syncListIndent(indent, isNum ? "ol" : "ul", isTask);

      if (isTask) {
        html += `<li data-type="taskItem" data-checked="${isChecked}" class="flex items-start gap-2 my-1"><label className="cursor-pointer"><input type="checkbox" ${isChecked ? 'checked="checked"' : ""} className="rounded border-slate-300"><span></span></label><div><p>${mdInline(text)}</p></div></li>`;
      } else {
        html += `<li class="my-0.5">${mdInline(text)}</li>`;
      }
      continue;
    }

    // Blockquotes
    if (trimmed.startsWith("> ")) {
      closeAllLists();
      html += `<blockquote class="border-l-4 border-indigo-500 pl-4 py-1 text-slate-600 italic my-3">${mdInline(trimmed.slice(2))}</blockquote>`;
      continue;
    }

    closeAllLists();
    html += `<p class="my-2 leading-relaxed text-slate-700">${mdInline(trimmed)}</p>`;
  }

  if (inCode) {
    const langAttr = codeLang ? ` class="language-${codeLang}"` : "";
    html += `<pre><code${langAttr}>${escapeHtml(codeBuf.join("\n"))}</code></pre>`;
  }
  closeAllLists();
  return sanitizeHtml(html);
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
  const walk = (nodes?: NodeListOf<ChildNode> | ChildNode[] | ArrayLike<Node>) => {
    if (!nodes) return;
    Array.from(nodes).forEach((n) => {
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
        if (el.childNodes) walk(el.childNodes);
      } else if (tag === "br") {
        // ignore
      } else {
        out.push(inline(el));
        out.push("");
      }
    });
  };
  if (root && root.childNodes) walk(root.childNodes);
  return (
    out
      .join("\n")
      .replace(/\n{3,}/g, "\n\n")
      .trim() + "\n"
  );
}
