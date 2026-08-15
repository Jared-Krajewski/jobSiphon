// Best-effort heuristic formatter that renders plain resume text into HTML
// resembling the Harvard paragraph-style resume template (harvard_template.png):
// centered name, bold ALL-CAPS section headers, and "Org — Title | Dates"
// rows with the date right-aligned, everything else as justified paragraph
// text. Resume text varies too much to parse exactly, so this is a
// close approximation rather than a structural parser.

const MONTH = '(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\\.?';
const DATE_TOKEN = `(?:${MONTH}\\s+\\d{4}|\\d{4}|Present)`;
const DATE_RANGE_RE = new RegExp(`${DATE_TOKEN}\\s*[-–—]\\s*${DATE_TOKEN}`, 'i');

function escapeHtml(text) {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
}

function isSectionHeader(line) {
  const letters = line.replace(/[^A-Za-z]/g, '');
  if (letters.length < 3 || letters.length > 40) return false;
  return letters === letters.toUpperCase() && line.trim().length < 60;
}

function splitDateRow(line) {
  if (line.includes('|')) {
    const idx = line.lastIndexOf('|');
    return [line.slice(0, idx).trim(), line.slice(idx + 1).trim()];
  }
  const match = line.match(DATE_RANGE_RE);
  if (match) {
    const left = (line.slice(0, match.index) + line.slice(match.index + match[0].length)).trim();
    return [left, match[0].trim()];
  }
  return null;
}

export function toHarvardHtml(resumeText) {
  const lines = (resumeText || '').replace(/\r\n/g, '\n').split('\n');
  const html = [];
  let firstLine = true;
  let paragraphBuffer = [];

  function flushParagraph() {
    if (paragraphBuffer.length) {
      html.push(`<p class="h-body">${escapeHtml(paragraphBuffer.join(' ').trim())}</p>`);
      paragraphBuffer = [];
    }
  }

  for (const raw of lines) {
    const line = raw.trim();
    if (!line) {
      flushParagraph();
      continue;
    }

    if (firstLine) {
      flushParagraph();
      html.push(`<h1 class="h-name">${escapeHtml(line)}</h1>`);
      firstLine = false;
      continue;
    }

    if (isSectionHeader(line)) {
      flushParagraph();
      html.push(`<h2 class="h-section">${escapeHtml(line)}</h2>`);
      continue;
    }

    const row = splitDateRow(line);
    if (row && (row[1].match(DATE_RANGE_RE) || /^\d{4}$/.test(row[1]) || /present/i.test(row[1]))) {
      flushParagraph();
      html.push(
        `<div class="h-row"><span class="h-row-left">${escapeHtml(row[0])}</span>` +
          `<span class="h-row-right">${escapeHtml(row[1])}</span></div>`
      );
      continue;
    }

    paragraphBuffer.push(line);
  }
  flushParagraph();

  return html.join('\n');
}

export const HARVARD_PRINT_CSS = `
  .h-resume {
    font-family: 'Times New Roman', Georgia, serif;
    color: #111;
    font-size: 11.5pt;
    line-height: 1.45;
  }
  .h-name {
    text-align: center;
    font-size: 14pt;
    font-weight: 700;
    margin: 0 0 10pt;
    letter-spacing: 0.02em;
  }
  .h-section {
    text-align: center;
    font-size: 11.5pt;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    border-bottom: 1px solid #111;
    padding-bottom: 2pt;
    margin: 14pt 0 8pt;
  }
  .h-row {
    display: flex;
    justify-content: space-between;
    gap: 12pt;
    font-weight: 700;
    margin: 6pt 0 0;
  }
  .h-row-left { text-align: left; }
  .h-row-right { text-align: right; white-space: nowrap; }
  .h-body {
    margin: 4pt 0 2pt;
    text-align: justify;
  }
`;
