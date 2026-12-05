import { marked } from 'marked';
import katex from 'katex';

function cleanMathForKatex(equation: string): string {
  let s = equation.trim();
  while (/^(?<!\\)\\[ \t]+/.test(s)) {
    s = s.replace(/^(?<!\\)\\[ \t]+/, '').trimStart();
  }
  while (true) {
    s = s.trimEnd();
    const match = s.match(/\\+$/);
    if (match && match[0].length % 2 === 1) {
      s = s.slice(0, -1);
    } else {
      break;
    }
  }
  return s.trim();
}

export function countMathEquations(markdown: string): number {
  if (!markdown) return 0;
  const displayMatches = markdown.match(/\$\$[\s\S]*?\$\$/g) || [];
  const inlineMatches = markdown.match(/(?<!\$)\$(?!\$)[^$\n]+?(?<!\$)\$(?!\$)/g) || [];
  const latexInlineMatches = markdown.match(/(?:\\\\|\\)\([\s\S]*?(?:\\\\|\\)\)/g) || [];
  const latexDisplayMatches = markdown.match(/(?:\\\\|\\)\[[\s\S]*?(?:\\\\|\\)\]/g) || [];
  return (
    displayMatches.length +
    inlineMatches.length +
    latexInlineMatches.length +
    latexDisplayMatches.length
  );
}

export function renderMarkdownWithKatex(
  markdown: string,
  emptyHtml: string,
  imageDataMap?: Record<string, string>
): string {
  if (!markdown.trim()) {
    return emptyHtml;
  }

  let text = markdown;
  const mathMap: Record<string, string> = {};
  let mathIndex = 0;

  // 1. Extract Display Math: \[ ... \] and \\[ ... \\]
  text = text.replace(/(?:\\\\|\\)\[([\s\S]*?)(?:\\\\|\\)\]/g, (_, equation) => {
    const placeholder = `%%%MATH_DISPLAY_${mathIndex}%%%`;
    mathIndex++;
    try {
      const rendered = katex.renderToString(cleanMathForKatex(equation), {
        displayMode: true,
        throwOnError: false
      });
      mathMap[placeholder] = `<div class="katex-display-container">${rendered}</div>`;
    } catch {
      mathMap[placeholder] = `<div class="katex-error">[Lỗi công thức: ${equation}]</div>`;
    }
    return placeholder;
  });

  // 2. Extract Display Math: $$ ... $$
  text = text.replace(/\$\$([\s\S]*?)\$\$/g, (_, equation) => {
    const placeholder = `%%%MATH_DISPLAY_${mathIndex}%%%`;
    mathIndex++;
    try {
      const rendered = katex.renderToString(cleanMathForKatex(equation), {
        displayMode: true,
        throwOnError: false
      });
      mathMap[placeholder] = `<div class="katex-display-container">${rendered}</div>`;
    } catch {
      mathMap[placeholder] = `<div class="katex-error">[Lỗi công thức: ${equation}]</div>`;
    }
    return placeholder;
  });

  // 3. Extract Inline Math: \( ... \) and \\( ... \\)
  text = text.replace(/(?:\\\\|\\)\(([\s\S]*?)(?:\\\\|\\)\)/g, (_, equation) => {
    const placeholder = `%%%MATH_INLINE_${mathIndex}%%%`;
    mathIndex++;
    const cleanEq = cleanMathForKatex(equation.replace(/\s+/g, ' '));
    try {
      const rendered = katex.renderToString(cleanEq, {
        displayMode: false,
        throwOnError: false
      });
      mathMap[placeholder] = `<span class="katex-inline-container">${rendered}</span>`;
    } catch {
      mathMap[placeholder] = `<span class="katex-error">[\\(${cleanEq}\\)]</span>`;
    }
    return placeholder;
  });

  // 4. Extract Inline Math: $ ... $
  text = text.replace(
    /(?<!\$)\$(?!\$)\s*([^$\n]+?(?:\n[^$\n]+?)?)\s*(?<!\$)\$(?!\$)/g,
    (fullMatch, equation) => {
      const cleanEq = cleanMathForKatex(equation.replace(/\s+/g, ' '));
      if (/^\d+([.,]\d+)?(\s*(USD|VND|k|m|b|đ|triệu|nghìn))?$/i.test(cleanEq)) {
        return fullMatch;
      }
      const placeholder = `%%%MATH_INLINE_${mathIndex}%%%`;
      mathIndex++;
      try {
        const rendered = katex.renderToString(cleanEq, {
          displayMode: false,
          throwOnError: false
        });
        mathMap[placeholder] = `<span class="katex-inline-container">${rendered}</span>`;
      } catch {
        mathMap[placeholder] = `<span class="katex-error">[$${cleanEq}$]</span>`;
      }
      return placeholder;
    }
  );

  // 5. Render markdown through marked
  let html = '';
  try {
    html = marked.parse(text, { async: false, gfm: true, breaks: false }) as string;
  } catch (e: any) {
    html = `<div class="preview-error">Lỗi hiển thị Markdown: ${e.message}</div>`;
  }

  // 6. Replace relative image paths with inline base64 preview URLs when provided
  if (imageDataMap && Object.keys(imageDataMap).length > 0) {
    html = html.replace(/<img([^>]*?)src="([^"]+)"([^>]*?)>/gi, (full, pre, src, post) => {
      const decoded = decodeURIComponent(src).replace(/^\.\//, '');
      const resolved = imageDataMap[src] || imageDataMap[decoded];
      if (resolved) {
        return `<img${pre}src="${resolved}"${post}>`;
      }
      return full;
    });
  }

  // 7. Restore KaTeX equations
  Object.keys(mathMap).forEach((placeholder) => {
    html = html.replace(new RegExp(placeholder, 'g'), mathMap[placeholder]);
  });

  return html;
}

export function triggerBlobDownload(blob: Blob, filename: string): void {
  const downloadUrl = window.URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = downloadUrl;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  window.URL.revokeObjectURL(downloadUrl);
}
