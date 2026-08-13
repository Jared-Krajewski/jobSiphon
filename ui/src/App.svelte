<script>
  import { onMount } from 'svelte';

  let config = {};
  let resumeText = '';
  let status = 'Loading…';
  let error = '';
  let isSaving = false;
  let isTuning = false;
  let isRunning = false;

  const textAreaFields = [
    'SEARCH_TERMS',
    'JOBSPY_LOCATIONS',
    'JOBSPY_SITES',
    'REMOTE_ONLY_SOURCES',
    'US_ONLY_TERMS',
    'GLOBAL_REMOTE_TERMS',
    'NON_US_COUNTRY_TERMS',
    'DIRECT_ROLE_TITLE_TERMS',
    'BLOCKED_TITLE_TERMS',
    'BLOCKED_TITLE_EXCEPTIONS'
  ];

  async function loadData() {
    status = 'Loading…';
    error = '';
    try {
      const [configRes, resumeRes] = await Promise.all([
        fetch('/api/config'),
        fetch('/api/resume')
      ]);
      const configPayload = await configRes.json();
      const resumePayload = await resumeRes.json();
      config = configPayload;
      resumeText = resumePayload.resumeText || '';
      status = 'Ready';
    } catch (err) {
      error = err.message;
      status = 'Failed';
    }
  }

  async function saveConfig() {
    isSaving = true;
    error = '';
    try {
      const response = await fetch('/api/config', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(config)
      });
      const payload = await response.json();
      config = payload;
      status = 'Saved';
    } catch (err) {
      error = err.message;
    } finally {
      isSaving = false;
    }
  }

  async function saveResume() {
    isSaving = true;
    error = '';
    try {
      await fetch('/api/resume', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ resumeText })
      });
      status = 'Resume saved';
    } catch (err) {
      error = err.message;
    } finally {
      isSaving = false;
    }
  }

  async function tuneFromResume() {
    isTuning = true;
    error = '';
    try {
      const response = await fetch('/api/tune', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ resumeText, model: config.OLLAMA_MODEL })
      });
      const payload = await response.json();
      if (!payload.ok) {
        throw new Error(payload.error || 'Tuning failed');
      }
      config = payload.config;
      status = 'Tuned from resume';
    } catch (err) {
      error = err.message;
    } finally {
      isTuning = false;
    }
  }

  async function runPipeline() {
    isRunning = true;
    error = '';
    try {
      const response = await fetch('/api/run', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ config })
      });
      const payload = await response.json();
      if (!payload.ok) {
        throw new Error(payload.error || 'Run failed');
      }
      status = 'Pipeline completed';
    } catch (err) {
      error = err.message;
    } finally {
      isRunning = false;
    }
  }

  function updateList(key, value) {
    config[key] = value.split('\n').map((item) => item.trim()).filter(Boolean);
  }

  onMount(loadData);
</script>

<svelte:head>
  <title>Job Siphon UI</title>
</svelte:head>

<div class="shell">
  <header>
    <div>
      <h1>Job Siphon</h1>
      <p>Adjust the job-search constants, paste a resume, and run the pipeline from one place.</p>
    </div>
    <div class="status">{status}</div>
  </header>

  {#if error}
    <div class="error">{error}</div>
  {/if}

  <section class="card">
    <h2>Resume</h2>
    <textarea bind:value={resumeText} rows="12" placeholder="Paste your resume text here"></textarea>
    <div class="actions">
      <button on:click={saveResume} disabled={isSaving}>{isSaving ? 'Saving…' : 'Save resume'}</button>
      <button on:click={tuneFromResume} disabled={isTuning}>{isTuning ? 'Tuning…' : 'Tune from resume'}</button>
    </div>
  </section>

  <section class="card">
    <h2>Core settings</h2>
    <div class="grid">
      <label>
        Ollama model
        <input bind:value={config.OLLAMA_MODEL} />
      </label>
      <label>
        Minimum match score
        <input type="number" bind:value={config.MIN_MATCH_SCORE} />
      </label>
      <label>
        Results per site
        <input type="number" bind:value={config.RESULTS_PER_SITE} />
      </label>
      <label>
        Max jobs to score
        <input type="number" bind:value={config.MAX_JOBS_TO_SCORE} />
      </label>
      <label>
        Max workers (scrape)
        <input type="number" bind:value={config.MAX_WORKERS_SCRAPE} />
      </label>
      <label>
        Max workers (JobSpy)
        <input type="number" bind:value={config.MAX_WORKERS_JOBSPY} />
      </label>
      <label>
        Scraper timeout (seconds)
        <input type="number" bind:value={config.SCRAPER_TIMEOUT_SECS} />
      </label>
      <label>
        Requests per second
        <input step="0.1" type="number" bind:value={config.REQUESTS_PER_SECOND} />
      </label>
    </div>
  </section>

  <section class="card">
    <h2>Search terms and filters</h2>
    {#each textAreaFields as field}
      <label>
        {field}
        <textarea value={Array.isArray(config[field]) ? config[field].join('\n') : ''} rows="5" on:input={(event) => updateList(field, event.currentTarget.value)}></textarea>
      </label>
    {/each}
  </section>

  <section class="card actions-row">
    <button on:click={saveConfig} disabled={isSaving}>{isSaving ? 'Saving…' : 'Save config'}</button>
    <button on:click={runPipeline} disabled={isRunning}>{isRunning ? 'Running…' : 'Run pipeline'}</button>
  </section>
</div>

<style>
  :global(body) {
    font-family: Inter, system-ui, sans-serif;
    margin: 0;
    background: #0f172a;
    color: #e2e8f0;
  }
  .shell {
    max-width: 1100px;
    margin: 0 auto;
    padding: 24px;
  }
  header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 16px;
  }
  .card {
    background: #111827;
    border: 1px solid #334155;
    border-radius: 12px;
    padding: 16px;
    margin-bottom: 16px;
  }
  .grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
    gap: 12px;
  }
  label {
    display: flex;
    flex-direction: column;
    gap: 6px;
    font-size: 0.95rem;
  }
  input, textarea, button {
    border-radius: 8px;
    border: 1px solid #475569;
    padding: 10px;
    background: #020617;
    color: #f8fafc;
  }
  textarea {
    min-height: 90px;
    resize: vertical;
  }
  button {
    cursor: pointer;
    font-weight: 600;
    min-width: 140px;
  }
  .actions, .actions-row {
    display: flex;
    gap: 10px;
    flex-wrap: wrap;
    margin-top: 10px;
  }
  .error {
    background: #7f1d1d;
    color: #fee2e2;
    padding: 10px 12px;
    border-radius: 8px;
    margin-bottom: 12px;
  }
  .status {
    color: #93c5fd;
  }
</style>
