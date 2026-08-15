<script>
  import { diffWords, buildSideBySideRows } from './diff.js';
  import { toHarvardHtml, HARVARD_PRINT_CSS } from './harvardFormat.js';
  import { providerModel, providerLabel } from './llmProvider.js';

  export let job;
  export let resumeText;
  export let config;
  export let onClose = () => {};
  export let onMarkApplied = () => {};

  // If this job was already tailored in a previous session, jump straight
  // to reviewing that saved version instead of starting over.
  let step = job.tailored_resume ? 'review' : 'confirm'; // confirm | questions_loading | questions | loading | review | error
  let error = '';
  let questions = [];
  let answers = [];
  let tailoredText = job.tailored_resume || '';
  let viewMode = 'inline'; // inline | side
  let editing = false;
  let copyStatus = '';

  $: diffTokens = tailoredText ? diffWords(resumeText, tailoredText) : [];
  $: sideRows = viewMode === 'side' && tailoredText ? buildSideBySideRows(resumeText, tailoredText) : [];

  function jobPayload() {
    return {
      title: job.title,
      company: job.company,
      location: job.location,
      employment_type: job.employment_type,
      description: job.description,
      reason: job.reason
    };
  }

  async function loadQuestions() {
    step = 'questions_loading';
    error = '';
    try {
      const response = await fetch('/api/resume/questions', {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ resumeText, config, model: providerModel(config), job: jobPayload() })
      });
      const payload = await response.json();
      questions = (payload.ok && payload.questions) || [];
      answers = questions.map(() => '');
      if (questions.length) {
        step = 'questions';
      } else {
        await generate();
      }
    } catch (_) {
      // Clarifying questions are a nicety, not a hard requirement — fall
      // back to generating straight away if that call fails.
      questions = [];
      answers = [];
      await generate();
    }
  }

  async function generate() {
    step = 'loading';
    error = '';
    editing = false;
    try {
      const qa = questions.map((q, i) => ({ question: q, answer: answers[i] || '' }));
      const response = await fetch('/api/resume/customize', {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ resumeText, config, model: providerModel(config), job: jobPayload(), qa })
      });
      const payload = await response.json();
      if (!payload.ok) {
        throw new Error(payload.error || 'Tailoring failed');
      }
      tailoredText = payload.resumeText;
      step = 'review';
      saveTailored();
    } catch (err) {
      error = err.message;
      step = 'error';
    }
  }

  // Best-effort persistence — the tailored resume is saved per job so it's
  // still there if the user closes the modal and comes back later.
  async function saveTailored() {
    if (!tailoredText.trim()) return;
    job.tailored_resume = tailoredText;
    try {
      await fetch('/api/jobs/tailored_resume', {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ url: job.url, resumeText: tailoredText })
      });
    } catch (_) {
      // Non-fatal: the in-memory job object still has the latest text for
      // this session even if the save request itself failed.
    }
  }

  function toggleEdit() {
    if (editing) saveTailored();
    editing = !editing;
  }

  function handleClose() {
    if (editing) saveTailored();
    onClose();
  }

  function handleMarkApplied() {
    if (editing) saveTailored();
    onMarkApplied();
  }

  async function copyToClipboard() {
    try {
      await navigator.clipboard.writeText(tailoredText);
      copyStatus = 'Copied!';
    } catch (_) {
      copyStatus = 'Copy failed — select and copy manually.';
    }
    setTimeout(() => (copyStatus = ''), 2000);
  }

  function downloadTxt() {
    const blob = new Blob([tailoredText], { type: 'text/plain' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `resume - ${job.company || 'tailored'}.txt`.replace(/[/\\]/g, '-');
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  }

  function downloadPdf() {
    const html = `<!doctype html>
<html>
<head>
<meta charset="utf-8">
<title>Resume - ${job.company || ''}</title>
<style>
  @page { margin: 0.75in; }
  body { margin: 0; }
  ${HARVARD_PRINT_CSS}
</style>
</head>
<body>
  <div class="h-resume">${toHarvardHtml(tailoredText)}</div>
</body>
</html>`;

    const iframe = document.createElement('iframe');
    iframe.style.position = 'fixed';
    iframe.style.right = '0';
    iframe.style.bottom = '0';
    iframe.style.width = '0';
    iframe.style.height = '0';
    iframe.style.border = '0';
    document.body.appendChild(iframe);
    iframe.srcdoc = html;
    iframe.onload = () => {
      iframe.contentWindow.focus();
      iframe.contentWindow.print();
      setTimeout(() => iframe.remove(), 1000);
    };
  }
</script>

<svelte:window on:keydown={(e) => e.key === 'Escape' && handleClose()} />

<div class="overlay" role="presentation" on:click|self={handleClose} on:keydown|self={(e) => e.key === 'Escape' && handleClose()}>
  <div class="modal" class:wide={viewMode === 'side' && step === 'review'}>
    <div class="modal-head">
      <h2>Apply — {job.title} at {job.company}</h2>
      <button class="close-btn" on:click={handleClose} aria-label="Close">×</button>
    </div>

    {#if step === 'confirm'}
      <div class="modal-body">
        <p>
          This uses AI to rewrite your resume for this specific posting — rephrasing and
          re-emphasizing your real experience, in Harvard-style paragraph format. It will
          not invent employers, titles, dates, or skills you don't already have on your resume.
        </p>
        <p>
          It'll first act as an expert resume writer and ask a couple of quick clarifying
          questions if any would help. You'll then see a full diff of every change before
          you can copy or download anything, and you're responsible for reviewing it and
          confirming nothing is false before you use it.
        </p>
      </div>
      <div class="modal-footer">
        <button class="secondary" on:click={handleClose}>Cancel</button>
        <button class="primary" on:click={loadQuestions}>Continue</button>
      </div>
    {:else if step === 'questions_loading'}
      <div class="modal-body loading">
        <p>Thinking through what would help tailor this best…</p>
      </div>
    {:else if step === 'questions'}
      <div class="modal-body">
        <p class="hint">
          A couple of quick questions before tailoring — answer any that are useful, leave
          the rest blank.
        </p>
        {#each questions as q, i}
          <label class="question-field">
            {q}
            <textarea rows="2" bind:value={answers[i]} placeholder="Optional…"></textarea>
          </label>
        {/each}
      </div>
      <div class="modal-footer">
        <button class="secondary" on:click={handleClose}>Cancel</button>
        <span class="spacer" />
        <button class="primary" on:click={generate}>Generate tailored resume</button>
      </div>
    {:else if step === 'loading'}
      <div class="modal-body loading">
        <p>{config.LLM_PROVIDER === 'ollama' ? 'Starting Ollama and tailoring your resume…' : `Asking ${providerLabel(config)} to tailor your resume…`}</p>
      </div>
    {:else if step === 'error'}
      <div class="modal-body">
        <div class="banner error">{error}</div>
      </div>
      <div class="modal-footer">
        <button class="secondary" on:click={handleClose}>Close</button>
        <button class="primary" on:click={generate}>Try again</button>
      </div>
    {:else if step === 'review'}
      <div class="modal-body">
        <div class="review-toolbar">
          <div class="view-toggle">
            <button class="toggle-btn" class:active={viewMode === 'inline'} on:click={() => (viewMode = 'inline')}>Inline diff</button>
            <button class="toggle-btn" class:active={viewMode === 'side'} on:click={() => (viewMode = 'side')}>Side by side</button>
          </div>
          <button class="link-action" on:click={generate}>Regenerate</button>
        </div>

        <div class="pane-box">
          <div class="pane-box-head">
            <h3>Tailored resume</h3>
            <div class="pane-box-actions">
              {#if copyStatus}<span class="hint inline">{copyStatus}</span>{/if}
              <button class="pane-action-btn" on:click={toggleEdit}>{editing ? 'Preview diff' : 'Edit'}</button>
              <button class="pane-action-btn" on:click={copyToClipboard}>Copy</button>
            </div>
          </div>

          {#if editing}
            {#if viewMode === 'inline'}
              <textarea class="diff-pane edit-textarea" bind:value={tailoredText} on:blur={saveTailored}></textarea>
            {:else}
              <div class="edit-side-by-side">
                <div class="edit-col">
                  <div class="edit-col-label">Original</div>
                  <textarea class="diff-pane edit-textarea" readonly value={resumeText}></textarea>
                </div>
                <div class="edit-col">
                  <div class="edit-col-label">Tailored</div>
                  <textarea class="diff-pane edit-textarea" bind:value={tailoredText} on:blur={saveTailored}></textarea>
                </div>
              </div>
            {/if}
          {:else if viewMode === 'inline'}
            <div class="diff-pane inline-diff">
              {#each diffTokens as tok}
                {#if tok.type === 'equal'}<span>{tok.text}</span>
                {:else if tok.type === 'remove'}<del>{tok.text}</del>
                {:else}<ins>{tok.text}</ins>{/if}
              {/each}
            </div>
          {:else}
            <div class="gh-diff">
              {#each sideRows as row}
                {#if row.type === 'equal'}
                  <div class="gh-num">{row.leftNum}</div>
                  <div class="gh-cell">{row.leftText}</div>
                  <div class="gh-num">{row.rightNum}</div>
                  <div class="gh-cell">{row.rightText}</div>
                {:else if row.type === 'change'}
                  <div class="gh-num gh-num-remove">{row.leftNum}</div>
                  <div class="gh-cell gh-cell-remove">{#each row.wordDiff as tok}{#if tok.type !== 'add'}<span class:gh-word-hl={tok.type === 'remove'}>{tok.text}</span>{/if}{/each}</div>
                  <div class="gh-num gh-num-add">{row.rightNum}</div>
                  <div class="gh-cell gh-cell-add">{#each row.wordDiff as tok}{#if tok.type !== 'remove'}<span class:gh-word-hl={tok.type === 'add'}>{tok.text}</span>{/if}{/each}</div>
                {:else if row.type === 'remove'}
                  <div class="gh-num gh-num-remove">{row.leftNum}</div>
                  <div class="gh-cell gh-cell-remove">{row.leftText}</div>
                  <div class="gh-num gh-num-empty"></div>
                  <div class="gh-cell gh-cell-empty"></div>
                {:else}
                  <div class="gh-num gh-num-empty"></div>
                  <div class="gh-cell gh-cell-empty"></div>
                  <div class="gh-num gh-num-add">{row.rightNum}</div>
                  <div class="gh-cell gh-cell-add">{row.rightText}</div>
                {/if}
              {/each}
            </div>
          {/if}
        </div>

      </div>
      <div class="modal-footer">
        <button class="secondary" on:click={handleClose}>Close</button>
        <button class="secondary" on:click={handleMarkApplied}>Mark as applied</button>
        <span class="spacer" />
        <button class="secondary" on:click={downloadTxt}>Download .txt</button>
        <button class="primary" on:click={downloadPdf}>Download PDF</button>
      </div>
    {/if}
  </div>
</div>

<style>
  .overlay {
    position: fixed;
    inset: 0;
    background: var(--overlay);
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 24px;
    z-index: 1000;
  }
  .modal {
    background: var(--surface);
    color: var(--text);
    border-radius: 16px;
    box-shadow: var(--shadow);
    width: min(760px, 100%);
    max-height: 90vh;
    display: flex;
    flex-direction: column;
    transition: width 0.15s ease;
  }
  .modal.wide {
    width: min(1200px, 100%);
  }
  .modal-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 20px 24px;
    border-bottom: 1px solid var(--surface-border);
  }
  .modal-head h2 {
    margin: 0;
    font-size: 1.1rem;
  }
  .close-btn {
    all: unset;
    cursor: pointer;
    font-size: 1.4rem;
    line-height: 1;
    color: var(--text-muted);
    padding: 4px;
  }
  .close-btn:hover {
    color: var(--text);
  }
  .modal-body {
    padding: 20px 24px;
    overflow-y: auto;
    flex: 1;
    color: var(--text);
  }
  .modal-body p {
    line-height: 1.6;
    margin: 0 0 12px;
  }
  .modal-body.loading {
    display: flex;
    align-items: center;
    justify-content: center;
    min-height: 160px;
    color: var(--text-muted);
    font-weight: 600;
  }
  .modal-body.loading p {
    margin: 0;
  }
  .modal-footer {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 16px 24px;
    border-top: 1px solid var(--surface-border);
  }
  .spacer {
    flex: 1;
  }
  button {
    cursor: pointer;
    font-weight: 600;
    font-size: 0.9rem;
    border-radius: 10px;
    padding: 9px 16px;
    border: 1px solid transparent;
    color: var(--text);
  }
  button:disabled {
    opacity: 0.5;
    cursor: not-allowed;
  }
  button.primary {
    background: var(--accent);
    color: white;
  }
  button.secondary {
    background: transparent;
    border-color: var(--input-border);
    color: var(--text);
  }
  button.secondary:hover:not(:disabled) {
    border-color: var(--accent);
    color: var(--accent);
  }
  .link-action {
    all: unset;
    cursor: pointer;
    color: var(--accent);
    font-weight: 600;
    font-size: 0.85rem;
  }
  .link-action:hover {
    text-decoration: underline;
  }

  .banner.error {
    background: var(--error-bg);
    color: var(--error-text);
    border: 1px solid var(--error-border);
    padding: 12px 16px;
    border-radius: 10px;
    font-size: 0.9rem;
  }

  .hint {
    color: var(--text-muted);
    font-size: 0.85rem;
    line-height: 1.5;
    margin: 0 0 14px;
  }

  .question-field {
    display: flex;
    flex-direction: column;
    gap: 6px;
    font-size: 0.9rem;
    font-weight: 600;
    color: var(--text);
    margin-bottom: 14px;
  }
  .question-field:last-child {
    margin-bottom: 0;
  }
  .question-field textarea {
    font-weight: 400;
    font-family: inherit;
    font-size: 0.9rem;
    color: var(--text);
    background: var(--input-bg);
    border: 1px solid var(--input-border);
    border-radius: 10px;
    padding: 8px 10px;
    resize: vertical;
  }
  .question-field textarea:focus {
    outline: none;
    border-color: var(--accent);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }

  .review-toolbar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 14px;
  }
  .view-toggle {
    display: inline-flex;
    border: 1px solid var(--input-border);
    border-radius: 10px;
    overflow: hidden;
  }
  .toggle-btn {
    border: none;
    border-radius: 0;
    background: transparent;
    padding: 7px 14px;
    font-size: 0.85rem;
    color: var(--text-muted);
  }
  .toggle-btn.active {
    background: var(--accent-soft);
    color: var(--accent);
  }

  .pane-box {
    border: 1px solid var(--surface-border);
    border-radius: 12px;
    overflow: hidden;
  }
  .pane-box-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    padding: 10px 14px;
    background: var(--input-bg);
    border-bottom: 1px solid var(--surface-border);
  }
  .pane-box-head h3 {
    margin: 0;
    font-size: 0.85rem;
    font-weight: 700;
    color: var(--text);
  }
  .pane-box-actions {
    display: flex;
    align-items: center;
    gap: 8px;
  }
  .pane-action-btn {
    border: 1px solid var(--input-border);
    background: var(--surface);
    color: var(--text);
    padding: 5px 12px;
    font-size: 0.8rem;
    border-radius: 8px;
  }
  .pane-action-btn:hover:not(:disabled) {
    border-color: var(--accent);
    color: var(--accent);
  }
  .pane-box .diff-pane {
    border: none;
    border-radius: 0;
  }

  .edit-textarea {
    width: 100%;
    box-sizing: border-box;
    font-family: inherit;
    resize: vertical;
  }
  .edit-textarea:focus {
    outline: none;
  }
  .edit-side-by-side {
    display: flex;
    gap: 1px;
    background: var(--surface-border);
  }
  .edit-col {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    background: var(--surface);
  }
  .edit-col-label {
    padding: 6px 16px;
    font-size: 0.75rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: var(--text-muted);
    background: var(--input-bg);
  }
  .edit-col .diff-pane {
    flex: 1;
    max-height: 55vh;
  }

  .diff-pane {
    border: 1px solid var(--surface-border);
    background: var(--input-bg);
    color: var(--text);
    border-radius: 10px;
    padding: 14px 16px;
    white-space: pre-wrap;
    line-height: 1.6;
    font-size: 0.9rem;
    max-height: 45vh;
    overflow-y: auto;
    margin: 0;
  }
  .inline-diff del {
    color: var(--error-text);
    background: rgba(var(--error-rgb), 0.12);
    text-decoration: line-through;
  }
  .inline-diff ins {
    color: var(--success-text);
    background: rgba(var(--success-rgb), 0.14);
    text-decoration: none;
  }

  /* GitHub-style split diff: two aligned columns of line-number + content
     cells, laid out as an implicit 4-column grid (one row per diff line). */
  .gh-diff {
    display: grid;
    grid-template-columns: 36px minmax(0, 1fr) 36px minmax(0, 1fr);
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 0.8rem;
    line-height: 1.6;
    border: 1px solid var(--surface-border);
    border-radius: 10px;
    max-height: 55vh;
    overflow: auto;
  }
  .gh-num {
    padding: 1px 8px;
    text-align: right;
    color: var(--text-muted);
    background: var(--input-bg);
    user-select: none;
    border-right: 1px solid var(--surface-border);
    border-bottom: 1px solid var(--surface-border);
    white-space: nowrap;
  }
  .gh-cell {
    padding: 1px 10px;
    white-space: pre-wrap;
    word-break: break-word;
    color: var(--text);
    background: var(--surface);
    border-right: 1px solid var(--surface-border);
    border-bottom: 1px solid var(--surface-border);
  }
  .gh-cell:last-child {
    border-right: none;
  }
  .gh-num-remove {
    background: rgba(var(--error-rgb), 0.16);
  }
  .gh-cell-remove {
    background: rgba(var(--error-rgb), 0.09);
  }
  .gh-num-add {
    background: rgba(var(--success-rgb), 0.18);
  }
  .gh-cell-add {
    background: rgba(var(--success-rgb), 0.11);
  }
  .gh-num-empty,
  .gh-cell-empty {
    background: repeating-linear-gradient(
      45deg,
      var(--input-bg),
      var(--input-bg) 6px,
      var(--surface-border) 6px,
      var(--surface-border) 7px
    );
  }
  .gh-cell-remove .gh-word-hl {
    background: rgba(var(--error-rgb), 0.4);
    border-radius: 2px;
  }
  .gh-cell-add .gh-word-hl {
    background: rgba(var(--success-rgb), 0.45);
    border-radius: 2px;
  }

  .hint.inline {
    color: var(--text-muted);
    font-size: 0.85rem;
    margin: 0;
  }
</style>
