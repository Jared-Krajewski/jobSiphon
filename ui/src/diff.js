// Word-level LCS diff. Resumes are short enough (a few hundred tokens) that
// the O(n*m) dynamic-programming table is cheap — no need for a smarter
// algorithm or an external dependency.
export function diffWords(oldText, newText) {
  const oldTokens = (oldText || '').split(/(\s+)/).filter((t) => t.length);
  const newTokens = (newText || '').split(/(\s+)/).filter((t) => t.length);
  const n = oldTokens.length;
  const m = newTokens.length;

  const dp = Array.from({ length: n + 1 }, () => new Uint32Array(m + 1));
  for (let i = n - 1; i >= 0; i--) {
    for (let j = m - 1; j >= 0; j--) {
      dp[i][j] =
        oldTokens[i] === newTokens[j]
          ? dp[i + 1][j + 1] + 1
          : Math.max(dp[i + 1][j], dp[i][j + 1]);
    }
  }

  const ops = [];
  let i = 0;
  let j = 0;
  while (i < n && j < m) {
    if (oldTokens[i] === newTokens[j]) {
      ops.push({ type: 'equal', text: oldTokens[i] });
      i++;
      j++;
    } else if (dp[i + 1][j] >= dp[i][j + 1]) {
      ops.push({ type: 'remove', text: oldTokens[i] });
      i++;
    } else {
      ops.push({ type: 'add', text: newTokens[j] });
      j++;
    }
  }
  while (i < n) ops.push({ type: 'remove', text: oldTokens[i++] });
  while (j < m) ops.push({ type: 'add', text: newTokens[j++] });

  // Merge consecutive same-type tokens so highlighted spans read cleanly.
  const merged = [];
  for (const op of ops) {
    const last = merged[merged.length - 1];
    if (last && last.type === op.type) {
      last.text += op.text;
    } else {
      merged.push({ ...op });
    }
  }
  return merged;
}

// Line-level LCS diff, used to build the GitHub-style split view below.
function diffLines(oldText, newText) {
  const oldLines = (oldText || '').split('\n');
  const newLines = (newText || '').split('\n');
  const n = oldLines.length;
  const m = newLines.length;

  const dp = Array.from({ length: n + 1 }, () => new Uint32Array(m + 1));
  for (let i = n - 1; i >= 0; i--) {
    for (let j = m - 1; j >= 0; j--) {
      dp[i][j] =
        oldLines[i] === newLines[j]
          ? dp[i + 1][j + 1] + 1
          : Math.max(dp[i + 1][j], dp[i][j + 1]);
    }
  }

  const ops = [];
  let i = 0;
  let j = 0;
  while (i < n && j < m) {
    if (oldLines[i] === newLines[j]) {
      ops.push({ type: 'equal', text: oldLines[i] });
      i++;
      j++;
    } else if (dp[i + 1][j] >= dp[i][j + 1]) {
      ops.push({ type: 'remove', text: oldLines[i] });
      i++;
    } else {
      ops.push({ type: 'add', text: newLines[j] });
      j++;
    }
  }
  while (i < n) ops.push({ type: 'remove', text: oldLines[i++] });
  while (j < m) ops.push({ type: 'add', text: newLines[j++] });
  return ops;
}

// Builds GitHub-style split-diff rows: unchanged lines aligned on both
// sides, a deleted block zippered against the insertion that immediately
// follows it (so a one-line edit reads as a single left/right "change" row
// with word-level highlighting instead of a bare delete followed by a bare
// insert), and any length mismatch left as add-only/remove-only rows.
export function buildSideBySideRows(oldText, newText) {
  const ops = diffLines(oldText, newText);
  const rows = [];
  let removeBuf = [];
  let addBuf = [];
  let oldNum = 1;
  let newNum = 1;

  function flush() {
    const len = Math.max(removeBuf.length, addBuf.length);
    for (let k = 0; k < len; k++) {
      const left = removeBuf[k];
      const right = addBuf[k];
      if (left !== undefined && right !== undefined) {
        rows.push({
          type: 'change',
          leftNum: oldNum++,
          rightNum: newNum++,
          leftText: left,
          rightText: right,
          wordDiff: diffWords(left, right)
        });
      } else if (left !== undefined) {
        rows.push({ type: 'remove', leftNum: oldNum++, rightNum: null, leftText: left, rightText: null });
      } else {
        rows.push({ type: 'add', leftNum: null, rightNum: newNum++, leftText: null, rightText: right });
      }
    }
    removeBuf = [];
    addBuf = [];
  }

  for (const op of ops) {
    if (op.type === 'equal') {
      flush();
      rows.push({ type: 'equal', leftNum: oldNum++, rightNum: newNum++, leftText: op.text, rightText: op.text });
    } else if (op.type === 'remove') {
      removeBuf.push(op.text);
    } else {
      addBuf.push(op.text);
    }
  }
  flush();
  return rows;
}
