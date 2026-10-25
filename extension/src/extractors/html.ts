const SKIP = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE', 'SVG', 'IFRAME']);
const BLOCK = new Set([
  'P', 'DIV', 'SECTION', 'ARTICLE', 'UL', 'OL', 'TABLE', 'TR', 'BLOCKQUOTE',
  'H1', 'H2', 'H3', 'H4', 'H5', 'H6',
]);

/** Readable plain text from a DOM node: keeps paragraph/list structure, drops scripts/styles. */
export function nodeToText(root: Node): string {
  const out: string[] = [];
  const walk = (node: Node) => {
    if (node.nodeType === 3) {
      out.push(node.textContent ?? '');
      return;
    }
    if (node.nodeType !== 1) return;
    const el = node as Element;
    const tag = el.tagName.toUpperCase();
    if (SKIP.has(tag) || el.hasAttribute('hidden')) return;
    if (tag === 'BR') {
      out.push('\n');
      return;
    }
    if (tag === 'LI') out.push('\n- ');
    else if (BLOCK.has(tag)) out.push('\n');
    el.childNodes.forEach(walk);
    if (BLOCK.has(tag)) out.push('\n');
  };
  walk(root);
  return tidy(out.join(''));
}

function tidy(text: string): string {
  return text
    .replace(/[ \t  ]+/g, ' ')
    .split('\n')
    .map((l) => l.trim())
    .join('\n')
    .replace(/\n{3,}/g, '\n\n')
    .trim();
}

/**
 * HTML string -> text. Parsed in a detached document, so nothing in it can execute.
 * JSON-LD descriptions are often double-encoded (`&lt;p&gt;`), hence the second pass.
 */
export function htmlToText(html: string, doc: Document): string {
  const parse = (s: string) => {
    const d = doc.implementation.createHTMLDocument('');
    d.body.innerHTML = s;
    return nodeToText(d.body);
  };
  let text = parse(html);
  if (/<\/?[a-z][^>]*>/i.test(text)) text = parse(text);
  return text;
}
