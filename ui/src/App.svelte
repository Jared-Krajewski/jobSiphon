<script>
  import { onMount, onDestroy } from 'svelte';
  import TagInput from './TagInput.svelte';
  import ApplyModal from './ApplyModal.svelte';
  import { providerModel } from './llmProvider.js';
  import { US_CITIES } from './usCities.js';

  const LOCAL_CONFIG_KEY = 'jobSiphonConfig';
  const LOCAL_RESUME_KEY = 'jobSiphonResume';
  const LOCAL_TUNED_RESUME_KEY = 'jobSiphonTunedResumeText';
  const LOCAL_THEME_KEY = 'jobSiphonTheme';

  let theme = (typeof localStorage !== 'undefined' && localStorage.getItem(LOCAL_THEME_KEY)) || 'dark';
  $: if (typeof document !== 'undefined') document.documentElement.dataset.theme = theme;

  function setTheme(next) {
    theme = next;
    try {
      localStorage.setItem(LOCAL_THEME_KEY, next);
    } catch (_) {
      // Non-fatal: theme just won't persist across reloads.
    }
  }

  let config = {};
  let resumeText = '';
  let tunedResumeText = null;
  let countries = [];
  let error = '';
  let isTuning = false;
  let isRunning = false;
  let results = [];
  let progress = { stage: 'idle' };
  let pollHandle = null;
  let step2Confirmed = false;
  let showRunModal = false;

  // Mirrors config_runtime._TUNE_KEYS -- the only fields tune_config_from_resume
  // actually writes. Used to merge the tune response into the live config
  // instead of replacing it wholesale, so edits made to other fields while a
  // tune is in flight (step 2 becomes editable immediately) aren't clobbered
  // when the response lands.
  const TUNE_FIELDS = [
    'SEARCH_TERMS', 'JOBSPY_LOCATIONS', 'DIRECT_ROLE_TITLE_TERMS',
    'BLOCKED_TITLE_TERMS', 'BLOCKED_TITLE_EXCEPTIONS', 'SCORING_RUBRIC',
    'STACK_MATCH_TERMS', 'INCOMPATIBLE_STACK_SIGNALS', 'STACK_FREQUENCY_BLOCK_TERMS',
    'TECH_CONTEXT_TERMS', 'PEOPLE_FORWARD_TERMS', 'SAAS_EDTECH_SIGNAL_TERMS',
    'PROGRAM_BUILDER_SIGNAL_TERMS', 'TARGET_EMPLOYER_TERMS', 'CANDIDATE_YEARS_EXPERIENCE',
    'TARGET_COMPANY_BOARD_TOKENS',
  ];

  // The subset of TUNE_FIELDS actually editable on step 2 -- greyed out and
  // locked while a tune is running so the LLM's in-flight write can't race a
  // user edit to the same field.
  const TUNING_LOCKED_FIELDS = ['SEARCH_TERMS', 'JOBSPY_LOCATIONS', 'BLOCKED_TITLE_TERMS', 'TARGET_COMPANY_BOARD_TOKENS'];

  const FILTER_LABELS = [
    ['dismissed', 'You marked "not a fit" previously'],
    ['seen', 'Already evaluated in the last 7 days'],
    ['blocked_title', 'Title contains a blocked term'],
    ['low_signal', "Title/description doesn't match target roles"],
    ['location', "Location doesn't match your search"],
    ['experience', 'Requires more experience than configured'],
    ['blocked_company', 'Company is on your blocked list'],
    ['stack', 'Tech stack looks incompatible'],
    ['salary', "Posted salary is outside your range"],
    ['no_desc', 'No description available'],
    ['error_page', 'Posting page looks like an error/closed page'],
    ['company_cap', 'Too many postings already kept from this company'],
  ];

  $: progressPercent = (progress.stage === 'scoring' && progress.to_score_total)
    ? Math.min(100, Math.round(((progress.scored_count || 0) / progress.to_score_total) * 100))
    : null;

  $: visibleResults = results.filter((r) => r.status !== 'dismissed');

  // Mirrors the backend's TUNED / TUNED_RESUME_HASH gate in ui_server.py
  // (run_pipeline_route) so the button reflects reality before the user
  // even clicks it, instead of just surfacing the server's 400.
  $: needsTune = !config.TUNED || !resumeText.trim() || resumeText !== tunedResumeText;
  $: step1Done = !needsTune;
  $: step2Done = step2Confirmed;

  let currentStep = 1;

  $: steps = [
    { num: 1, label: 'Tune from resume', done: step1Done },
    { num: 2, label: 'Job preferences', done: step2Done },
    { num: 3, label: 'Results', done: false },
  ];

  let applyJob = null;
  let showAiMenu = false;

  function clickOutside(node, callback) {
    const handleClick = (event) => {
      if (node && !node.contains(event.target)) {
        callback();
      }
    };
    document.addEventListener('click', handleClick, true);
    return {
      destroy() {
        document.removeEventListener('click', handleClick, true);
      }
    };
  }

  function persistLocal() {
    localStorage.setItem(LOCAL_CONFIG_KEY, JSON.stringify(config));
    localStorage.setItem(LOCAL_RESUME_KEY, resumeText);
    if (tunedResumeText === null) {
      localStorage.removeItem(LOCAL_TUNED_RESUME_KEY);
    } else {
      localStorage.setItem(LOCAL_TUNED_RESUME_KEY, tunedResumeText);
    }
  }

  async function loadCountries() {
    try {
      const response = await fetch('/api/countries', { credentials: 'include' });
      const payload = await response.json();
      countries = payload.countries || [];
    } catch (_) {
      countries = [];
    }
  }

  async function loadResults() {
    try {
      const response = await fetch('/api/results', { credentials: 'include' });
      const payload = await response.json();
      results = payload.results || [];
    } catch (_) {
      // Non-fatal: no prior run yet, or server unreachable.
    }
  }

  const TERMINAL_STAGES = ['idle', 'done', 'error', 'cancelled'];

  async function checkInFlightRun() {
    try {
      const response = await fetch('/api/progress', { credentials: 'include' });
      const p = await response.json();
      if (p.stage && !TERMINAL_STAGES.includes(p.stage)) {
        progress = p;
        isRunning = true;
        step2Confirmed = true;
        showRunModal = true;
        startPolling();
      }
    } catch (_) {
      // Non-fatal: server unreachable, or no run has ever started.
    }
  }

  async function loadData() {
    error = '';
    try {
      let storedConfig = null;
      const rawConfig = localStorage.getItem(LOCAL_CONFIG_KEY);
      if (rawConfig) {
        try {
          const candidate = JSON.parse(rawConfig);
          if (candidate && Object.keys(candidate).length) {
            storedConfig = candidate;
          }
        } catch (_) {
          storedConfig = null;
        }
      }

      if (storedConfig) {
        config = storedConfig;
        resumeText = localStorage.getItem(LOCAL_RESUME_KEY) || '';
        tunedResumeText = localStorage.getItem(LOCAL_TUNED_RESUME_KEY);
      } else {
        const response = await fetch('/api/defaults', { credentials: 'include' });
        const payload = await response.json();
        config = payload.config;
        resumeText = payload.resumeText || '';
        tunedResumeText = null;
        persistLocal();
      }

      await Promise.all([loadCountries(), loadResults()]);
      await checkInFlightRun();
    } catch (err) {
      error = err.message;
    }
  }

  async function tuneFromResume() {
    isTuning = true;
    error = '';
    currentStep = 2;
    try {
      const response = await fetch('/api/tune', {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          resumeText,
          config,
          model: providerModel(config)
        })
      });
      const payload = await response.json();
      if (!payload.ok) {
        throw new Error(payload.error || 'Tuning failed');
      }
      // Merge in only the fields tuning actually produced -- a full
      // `config = payload.config` would stomp any edit the user made to an
      // untouched field (e.g. salary, employment type) while this request
      // was in flight, since step 2 is editable as soon as tuning starts.
      for (const key of TUNE_FIELDS) {
        if (key in payload.config) config[key] = payload.config[key];
      }
      config.TUNED = payload.config.TUNED;
      config.TUNED_RESUME_HASH = payload.config.TUNED_RESUME_HASH;
      config = config;
      tunedResumeText = resumeText;
      persistLocal();
    } catch (err) {
      error = err.message;
    } finally {
      isTuning = false;
    }
  }

  async function runPipeline() {
    isRunning = true;
    error = '';
    progress = { stage: 'starting' };
    step2Confirmed = true;
    showRunModal = true;
    try {
      persistLocal();
      const response = await fetch('/api/run', {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ resumeText, config })
      });
      const payload = await response.json();
      if (!payload.ok) {
        throw new Error(payload.error || 'Run failed');
      }
      startPolling();
    } catch (err) {
      error = err.message;
      isRunning = false;
      showRunModal = false;
    }
  }

  async function pollProgress() {
    let p;
    try {
      const response = await fetch('/api/progress', { credentials: 'include' });
      p = await response.json();
    } catch (_) {
      return;
    }
    progress = p;

    if (TERMINAL_STAGES.includes(p.stage)) {
      await loadResults();
      stopPolling();
      isRunning = false;
      showRunModal = false;
      if (p.stage === 'error') {
        error = p.error || p.message || 'Run failed';
      } else {
        currentStep = 3;
      }
      return;
    }

    // Results are written incrementally as jobs qualify, so refresh the
    // table mid-run too instead of waiting for the run to finish.
    await loadResults();
  }

  async function cancelRun() {
    try {
      const response = await fetch('/api/cancel', { method: 'POST', credentials: 'include' });
      const payload = await response.json();
      if (!payload.ok) {
        throw new Error(payload.error || 'Cancel failed');
      }
    } catch (err) {
      error = err.message;
    }
  }

  async function setJobStatus(row, newStatus) {
    const previous = row.status;
    row.status = newStatus;
    results = results;
    try {
      const response = await fetch('/api/jobs/status', {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ url: row.url, status: newStatus })
      });
      const payload = await response.json();
      if (!payload.ok) {
        throw new Error(payload.error || 'Failed to update job status');
      }
    } catch (err) {
      row.status = previous;
      results = results;
      error = err.message;
    }
  }

  function startPolling() {
    stopPolling();
    pollProgress();
    pollHandle = setInterval(pollProgress, 1200);
  }

  function stopPolling() {
    if (pollHandle) {
      clearInterval(pollHandle);
      pollHandle = null;
    }
  }

  function setList(key, items) {
    config[key] = items;
    config = config;
    persistLocal();
  }

  const JOB_TYPES = [
    ['fulltime', 'Full-time'],
    ['parttime', 'Part-time'],
    ['contract', 'Contract'],
    ['internship', 'Internship'],
  ];

  function toggleJobType(value) {
    const current = Array.isArray(config.JOBSPY_JOB_TYPE) ? config.JOBSPY_JOB_TYPE : [];
    const next = current.includes(value)
      ? current.filter((v) => v !== value)
      : [...current, value];
    setList('JOBSPY_JOB_TYPE', next);
  }

  function updateField(key, value) {
    config[key] = value;
    persistLocal();
  }

  function setIncludeRemote(value) {
    config.INCLUDE_REMOTE = value;
    if (!value) config.REMOTE_ONLY = false;
    config = config;
    persistLocal();
  }

  function formatSalary(value) {
    const n = Number(value);
    return n ? n.toLocaleString('en-US') : '';
  }

  function updateSalaryField(key, inputEl) {
    const cursorPos = inputEl.selectionStart ?? inputEl.value.length;
    const digitsBeforeCursor = inputEl.value.slice(0, cursorPos).replace(/\D/g, '').length;
    const digits = inputEl.value.replace(/\D/g, '');
    const n = digits === '' ? 0 : Number(digits);
    updateField(key, n);

    const formatted = formatSalary(n);
    inputEl.value = formatted;
    let seen = 0;
    let pos = formatted.length;
    for (let i = 0; i < formatted.length; i++) {
      if (/\d/.test(formatted[i])) seen++;
      if (seen === digitsBeforeCursor) {
        pos = i + 1;
        break;
      }
    }
    if (digitsBeforeCursor === 0) pos = 0;
    inputEl.setSelectionRange(pos, pos);
  }

  function setRemoteOnly(value) {
    config.REMOTE_ONLY = value;
    if (value) config.INCLUDE_REMOTE = true;
    config = config;
    persistLocal();
  }

  onMount(loadData);
  onDestroy(stopPolling);
</script>

<svelte:head>
  <title>Job Siphon</title>
</svelte:head>

<svelte:window on:keydown={(e) => { if (e.key === 'Escape') showAiMenu = false; }} />

<div class="shell">
  <header>
    <div>
      <h1>Job Siphon</h1>
    </div>
    <div class="ai-menu">
      <button
        type="button"
        class="gear-button"
        on:click={() => (showAiMenu = !showAiMenu)}
        aria-haspopup="true"
        aria-expanded={showAiMenu}
        aria-label="AI model settings"
      >⚙</button>
      {#if showAiMenu}
        <div class="ai-dropdown" use:clickOutside={() => (showAiMenu = false)}>
          <div class="theme-row">
            <span class="theme-row-label">Theme</span>
            <div class="theme-toggle" role="group" aria-label="Theme">
              <button type="button" class:active={theme === 'light'} on:click={() => setTheme('light')}>Light</button>
              <button type="button" class:active={theme === 'dark'} on:click={() => setTheme('dark')}>Dark</button>
            </div>
          </div>

          <div class="ai-dropdown-head">
            <h2>AI model</h2>
            <p class="hint">Choose what scores jobs and reads your resume: a local Ollama model (default), the Claude API, Gemini, or any OpenAI-compatible endpoint — a free-tier router like <a href="https://github.com/tashfeenahmed/freellmapi" target="_blank" rel="noopener noreferrer">FreeLLMAPI</a>, LM Studio, vLLM, or similar. Used in both step 1 (tuning) and step 3 (running).</p>
          </div>

          <div class="radio-row column">
            <label class="radio">
              <input
                type="radio"
                name="llm-provider"
                checked={(config.LLM_PROVIDER || 'ollama') === 'ollama'}
                on:change={() => updateField('LLM_PROVIDER', 'ollama')}
              />
              Ollama (local)
            </label>
            <label class="radio">
              <input
                type="radio"
                name="llm-provider"
                checked={config.LLM_PROVIDER === 'claude'}
                on:change={() => updateField('LLM_PROVIDER', 'claude')}
              />
              Claude API
            </label>
            <label class="radio">
              <input
                type="radio"
                name="llm-provider"
                checked={config.LLM_PROVIDER === 'gemini'}
                on:change={() => updateField('LLM_PROVIDER', 'gemini')}
              />
              Gemini API
            </label>
            <label class="radio">
              <input
                type="radio"
                name="llm-provider"
                checked={config.LLM_PROVIDER === 'openai_compatible'}
                on:change={() => updateField('LLM_PROVIDER', 'openai_compatible')}
              />
              OpenAI-compatible endpoint
            </label>
          </div>

          {#if config.LLM_PROVIDER === 'claude'}
            <label>
              Claude API key
              <input
                type="password"
                autocomplete="off"
                placeholder="sk-ant-…"
                value={config.CLAUDE_API_KEY || ''}
                on:input={(event) => updateField('CLAUDE_API_KEY', event.currentTarget.value)}
              />
              <span class="hint">Only ever stored in this browser and sent directly to Anthropic when scoring jobs. Get a key at <a href="https://console.anthropic.com/settings/keys" target="_blank" rel="noopener noreferrer">console.anthropic.com</a>.</span>
            </label>

            <label>
              Model
              <select
                value={config.CLAUDE_MODEL || 'claude-opus-5'}
                on:change={(e) => updateField('CLAUDE_MODEL', e.currentTarget.value)}
              >
                <option value="claude-opus-5">Claude Opus 5 (most capable)</option>
                <option value="claude-sonnet-5">Claude Sonnet 5 (faster, cheaper)</option>
                <option value="claude-haiku-4-5">Claude Haiku 4.5 (fastest, cheapest)</option>
              </select>
              <span class="hint">Scoring runs one API call per job — Sonnet or Haiku are usually the better cost/speed tradeoff for large batches.</span>
            </label>
          {:else if config.LLM_PROVIDER === 'gemini'}
            <label>
              Gemini API key
              <input
                type="password"
                autocomplete="off"
                placeholder="AIza…"
                value={config.GEMINI_API_KEY || ''}
                on:input={(event) => updateField('GEMINI_API_KEY', event.currentTarget.value)}
              />
              <span class="hint">Only ever stored in this browser and sent directly to Google when scoring jobs. Leave blank to use a <code>GEMINI_API_KEY</code> from a <code>.env</code> file in the project root instead. Get a key at <a href="https://aistudio.google.com/apikey" target="_blank" rel="noopener noreferrer">aistudio.google.com</a>.</span>
            </label>

            <label>
              Model
              <input
                type="text"
                autocomplete="off"
                placeholder="gemini-3-flash"
                value={config.GEMINI_MODEL || 'gemini-3-flash'}
                on:input={(event) => updateField('GEMINI_MODEL', event.currentTarget.value)}
              />
              <span class="hint">Any Gemini model name your key can access. Gemini 3 Flash has the most generous free tier, so it's the default.</span>
            </label>
          {:else if config.LLM_PROVIDER === 'openai_compatible'}
            <label>
              Base URL
              <input
                type="text"
                autocomplete="off"
                placeholder="http://localhost:3001/v1"
                value={config.OPENAI_COMPAT_BASE_URL || ''}
                on:input={(event) => updateField('OPENAI_COMPAT_BASE_URL', event.currentTarget.value)}
              />
              <span class="hint">The endpoint's OpenAI-compatible base URL. Defaults to a local <a href="https://github.com/tashfeenahmed/freellmapi" target="_blank" rel="noopener noreferrer">FreeLLMAPI</a> install — also works with LM Studio, vLLM, or any other OpenAI-compatible server.</span>
            </label>

            <label>
              API key
              <input
                type="password"
                autocomplete="off"
                placeholder="Leave blank if not required"
                value={config.OPENAI_COMPAT_API_KEY || ''}
                on:input={(event) => updateField('OPENAI_COMPAT_API_KEY', event.currentTarget.value)}
              />
              <span class="hint">Only ever stored in this browser and sent directly to the endpoint above.</span>
            </label>

            <label>
              Model name
              <input
                type="text"
                autocomplete="off"
                placeholder="e.g. llama-3.1-70b, gpt-4o-mini"
                value={config.OPENAI_COMPAT_MODEL || ''}
                on:input={(event) => updateField('OPENAI_COMPAT_MODEL', event.currentTarget.value)}
              />
              <span class="hint">Must match a model name the endpoint actually serves.</span>
            </label>
          {/if}
        </div>
      {/if}
    </div>
  </header>

  {#if error}
    <div class="banner error">{error}</div>
  {/if}

  <nav class="stepper" aria-label="Setup steps">
    {#each steps as s, i}
      <button
        type="button"
        class="stepper-item"
        class:active={currentStep === s.num}
        class:done={s.done}
        on:click={() => (currentStep = s.num)}
      >
        <span class="stepper-badge">{s.num}</span>
        <span class="stepper-label">{s.label}</span>
      </button>
      {#if i < steps.length - 1}
        <span class="stepper-connector" class:done={s.done}></span>
      {/if}
    {/each}
  </nav>

  {#if currentStep === 1}
    <section class="card">
      <div class="card-head">
        <h2><span class="step-badge" class:done={step1Done}>1</span>Tune from resume</h2>
        <p class="hint">Paste your resume text below. This is to tune the job search to find jobs you are a good candidate for</p>
      </div>
      <textarea
        class="resume-input"
        value={resumeText}
        placeholder="Paste your resume text here…"
        on:input={(event) => { resumeText = event.currentTarget.value; persistLocal(); }}
      ></textarea>
      <div class="actions">
        <button class="primary" on:click={tuneFromResume} disabled={isTuning}>
          {isTuning ? 'Tuning…' : 'Tune from resume'}
        </button>
        <p class="hint inline">Uses your local Ollama to set target roles and a matching rubric from your resume. Starts Ollama automatically if it isn't already running.</p>
      </div>
    </section>
  {:else if currentStep === 2}
    <section class="card">
      <div class="card-head">
        <h2><span class="step-badge" class:done={step2Done}>2</span>Job preferences</h2>
        <p class="hint">What you're looking for, and where you're allowed to work.</p>
      </div>

      <label for="search-terms">
        Job titles / roles {#if isTuning}<span class="tuning-badge">Tuning…</span>{/if}
        <TagInput
          id="search-terms"
          items={Array.isArray(config.SEARCH_TERMS) ? config.SEARCH_TERMS : []}
          placeholder="e.g. Product Manager, then Enter"
          disabled={isTuning}
          onChange={(items) => setList('SEARCH_TERMS', items)}
        />
        {#if isTuning}
          <span class="hint">Being set from your resume — locked until tuning finishes.</span>
        {/if}
      </label>

      <div class="grid two">
        <label>
          Country you can work in
          {#key countries}
            <select
              value={(config.JOBSPY_COUNTRY || 'usa').toLowerCase()}
              on:change={(e) => updateField('JOBSPY_COUNTRY', e.currentTarget.value)}
            >
              {#if countries.length === 0}
                <option value={(config.JOBSPY_COUNTRY || 'usa').toLowerCase()}>{config.JOBSPY_COUNTRY || 'USA'}</option>
              {/if}
              {#each countries as c}
                <option value={c.value}>{c.label}</option>
              {/each}
            </select>
          {/key}
        </label>

        <label for="job-cities" class:disabled={config.REMOTE_ONLY}>
          Cities (for on-site / hybrid roles) {#if isTuning}<span class="tuning-badge">Tuning…</span>{/if}
          <TagInput
            id="job-cities"
            items={Array.isArray(config.JOBSPY_LOCATIONS) ? config.JOBSPY_LOCATIONS : []}
            placeholder="e.g. Austin, TX — press Enter"
            disabled={config.REMOTE_ONLY || isTuning}
            splitOnComma={false}
            suggestions={US_CITIES}
            onChange={(items) => setList('JOBSPY_LOCATIONS', items)}
          />
          {#if config.REMOTE_ONLY}
            <span class="hint">Not used while "Remote only" is checked.</span>
          {:else if isTuning}
            <span class="hint">Being set from your resume — locked until tuning finishes.</span>
          {/if}
        </label>
      </div>

      <div class="checkbox-row">
        <label class="checkbox" class:disabled={config.REMOTE_ONLY}>
          <input
            type="checkbox"
            checked={config.INCLUDE_REMOTE}
            disabled={config.REMOTE_ONLY}
            on:change={(e) => setIncludeRemote(e.currentTarget.checked)}
          />
          Include remote roles
        </label>
        <label class="checkbox">
          <input
            type="checkbox"
            checked={config.REMOTE_ONLY}
            on:change={(e) => setRemoteOnly(e.currentTarget.checked)}
          />
          Remote only <span class="hint inline">(only remote roles open to your country — ignores cities above)</span>
        </label>
      </div>

      <label for="blocked-titles">
        Titles to avoid {#if isTuning}<span class="tuning-badge">Tuning…</span>{/if}
        <TagInput
          id="blocked-titles"
          items={Array.isArray(config.BLOCKED_TITLE_TERMS) ? config.BLOCKED_TITLE_TERMS : []}
          placeholder="e.g. Director, VP, Manager"
          disabled={isTuning}
          onChange={(items) => setList('BLOCKED_TITLE_TERMS', items)}
        />
        {#if isTuning}
          <span class="hint">Being set from your resume — locked until tuning finishes.</span>
        {/if}
      </label>

      <label for="blocked-companies">
        Companies to avoid
        <TagInput
          id="blocked-companies"
          items={Array.isArray(config.BLOCKED_COMPANIES) ? config.BLOCKED_COMPANIES : []}
          placeholder="e.g. Acme Corp, then Enter"
          onChange={(items) => setList('BLOCKED_COMPANIES', items)}
        />
      </label>

      <label for="target-companies">
        Target companies (checked directly, in addition to job boards) {#if isTuning}<span class="tuning-badge">Tuning…</span>{/if}
        <TagInput
          id="target-companies"
          items={Array.isArray(config.TARGET_COMPANY_BOARD_TOKENS) ? config.TARGET_COMPANY_BOARD_TOKENS : []}
          placeholder="e.g. asana, figma — press Enter"
          disabled={isTuning}
          onChange={(items) => setList('TARGET_COMPANY_BOARD_TOKENS', items)}
        />
        {#if isTuning}
          <span class="hint">Being set from your resume — locked until tuning finishes.</span>
        {:else}
          <span class="hint">Companies you'd love to work for. Their public Greenhouse/Lever job boards are queried directly, so postings show up here even if they don't turn up on LinkedIn/Indeed searches.</span>
        {/if}
      </label>

      <div class="grid two">
        <label>
          Minimum salary
          <div class="salary-field">
            <span class="salary-affix">$</span>
            <input
              type="text"
              inputmode="numeric"
              autocomplete="off"
              placeholder="No minimum"
              value={formatSalary(config.SALARY_MIN)}
              on:input={(e) => updateSalaryField('SALARY_MIN', e.currentTarget)}
            />
            <span class="salary-affix suffix">/yr</span>
          </div>
        </label>
        <label>
          Maximum salary
          <div class="salary-field">
            <span class="salary-affix">$</span>
            <input
              type="text"
              inputmode="numeric"
              autocomplete="off"
              placeholder="No maximum"
              value={formatSalary(config.SALARY_MAX)}
              on:input={(e) => updateSalaryField('SALARY_MAX', e.currentTarget)}
            />
            <span class="salary-affix suffix">/yr</span>
          </div>
        </label>
      </div>
      <p class="hint" style="margin-top: -10px; margin-bottom: 16px;">Only filters postings that actually disclose a salary and fall outside this range — most listings don't disclose one, and those are never dropped for it.</p>

      <div class="grid two">
        <label>
          Employment type
          <div class="pill-group" role="group" aria-label="Employment type">
            {#each JOB_TYPES as [value, jobTypeLabel]}
              <button
                type="button"
                class="pill-toggle"
                class:active={(config.JOBSPY_JOB_TYPE || []).includes(value)}
                on:click={() => toggleJobType(value)}
              >{jobTypeLabel}</button>
            {/each}
          </div>
          <span class="hint">{(config.JOBSPY_JOB_TYPE || []).length ? 'Only these types are included.' : 'Any type — none selected.'}</span>
        </label>
        <label>
          Posted within (days)
          <input
            type="number"
            min="0"
            step="1"
            placeholder="Any time"
            value={config.JOBSPY_MAX_POSTING_AGE_DAYS || ''}
            on:input={(e) => updateField('JOBSPY_MAX_POSTING_AGE_DAYS', e.currentTarget.value === '' ? 0 : Number(e.currentTarget.value))}
          />
        </label>
      </div>

      <label>
        Minimum match score ({config.MIN_MATCH_SCORE ?? 50})
        <input
          type="range"
          min="0"
          max="100"
          step="1"
          value={config.MIN_MATCH_SCORE ?? 50}
          on:input={(e) => updateField('MIN_MATCH_SCORE', Number(e.currentTarget.value))}
        />
        <span class="hint">Jobs scoring at least this high count as a match; a bit below still shows up as a "possible match".</span>
      </label>

      <div class="step-nav">
        <button class="secondary" on:click={() => (currentStep = 1)}>← Back</button>
        <span class="spacer" />
        {#if isTuning}
          <p class="hint inline">Still tuning from your resume — hang tight, this only takes a moment.</p>
        {:else if needsTune}
          <p class="hint inline">Tune from resume first — required before running, and again any time you change your resume.</p>
        {/if}
        <button class="primary" on:click={runPipeline} disabled={isRunning || isTuning || needsTune}>
          {isRunning ? 'Running…' : isTuning ? 'Tuning…' : 'Run the pipeline'}
        </button>
      </div>
    </section>
  {:else}
    <section class="card">
      <div class="card-head">
        <h2><span class="step-badge">3</span>Results {#if visibleResults.length}<span class="muted">({visibleResults.length})</span>{/if}</h2>
        <p class="hint">Jobs from your last run, ranked highest score first. "Possible match" rows scored a bit below your threshold but are close enough to be worth a glance.</p>
      </div>
      {#if progress.filter_breakdown}
        <div class="progress-block">
          <details class="filter-breakdown">
            <summary>Why jobs were filtered out before scoring{progress.filtered_count != null ? ` — ${progress.filtered_count} kept` : ''}</summary>
            <ul>
              {#each FILTER_LABELS as [key, label]}
                {#if progress.filter_breakdown[key]}
                  <li><span class="muted">{label}</span> {progress.filter_breakdown[key]}</li>
                {/if}
              {/each}
            </ul>
          </details>
        </div>
      {/if}

      {#if visibleResults.length === 0 && !isRunning}
        <p class="hint">No results yet. Run the pipeline above to see matching jobs here.</p>
      {:else if visibleResults.length}
        <div class="results-list">
          {#each visibleResults as row}
            <div class="result-card" class:applied={row.status === 'applied'}>
              <div class="result-card-header">
                <div class="result-badges">
                  {#if row.tier === 'maybe'}<span class="tier-badge maybe">Possible match</span>{/if}
                  {#if row.status === 'applied'}<span class="tier-badge applied">Applied</span>{/if}
                </div>
                <div class="result-actions">
                  <a class="link-action" href={row.url} target="_blank" rel="noopener noreferrer">View →</a>
                  <button class="link-action" on:click={() => (applyJob = row)}>Apply</button>
                  {#if row.status !== 'applied'}
                    <button class="link-action" on:click={() => setJobStatus(row, 'applied')}>Applied</button>
                  {:else}
                    <button class="link-action" on:click={() => setJobStatus(row, 'new')}>Undo</button>
                  {/if}
                  <button class="link-action muted-action" on:click={() => setJobStatus(row, 'dismissed')}>Not a fit</button>
                </div>
              </div>
              <div class="result-card-body">
                <dl class="result-meta">
                  <div class="meta-row"><dt>Score</dt><dd class="score">{row.score}</dd></div>
                  <div class="meta-row"><dt>Title</dt><dd>{row.title}</dd></div>
                  <div class="meta-row"><dt>Company</dt><dd>{row.company}</dd></div>
                  <div class="meta-row"><dt>Location</dt><dd>{row.location}</dd></div>
                  <div class="meta-row"><dt>Type</dt><dd>{row.employment_type}</dd></div>
                  {#if row.salary_min || row.salary_max}
                    <div class="meta-row">
                      <dt>Salary</dt>
                      <dd>
                        {row.salary_currency || 'USD'}
                        {#if row.salary_min && row.salary_max && row.salary_min !== row.salary_max}
                          {Number(row.salary_min).toLocaleString()}–{Number(row.salary_max).toLocaleString()}
                        {:else}
                          {Number(row.salary_min || row.salary_max).toLocaleString()}
                        {/if}
                      </dd>
                    </div>
                  {/if}
                </dl>
                <p class="result-summary">{row.summary}</p>
              </div>
            </div>
          {/each}
        </div>
      {/if}
      <div class="step-nav">
        <button class="secondary" on:click={() => (currentStep = 2)}>← Back</button>
        <span class="spacer" />
      </div>
    </section>
  {/if}
</div>

{#if showRunModal}
  <div class="run-overlay" role="presentation">
    <div class="run-modal">
      <div class="run-modal-head">
        <h2>Running the pipeline…</h2>
      </div>
      <div class="run-modal-body">
        <div class="progress-bar" class:indeterminate={progressPercent === null}>
          <div
            class="progress-bar-fill"
            style={progressPercent === null ? '' : `width: ${progressPercent}%`}
          ></div>
        </div>
        <div class="progress-meta">
          <span>{progress.message || 'Running…'}</span>
          {#if progress.stage === 'scoring' && progress.to_score_total}
            <span class="muted">{progress.scored_count || 0}/{progress.to_score_total} scored · {progress.qualified_count || 0} qualifying · {progress.maybe_count || 0} maybe</span>
          {/if}
        </div>
        {#if progress.current_job}
          <p class="hint inline">Now scoring: {progress.current_job}</p>
        {/if}
        {#if progress.filter_breakdown}
          <details class="filter-breakdown">
            <summary>Why jobs were filtered out before scoring{progress.filtered_count != null ? ` — ${progress.filtered_count} kept` : ''}</summary>
            <ul>
              {#each FILTER_LABELS as [key, label]}
                {#if progress.filter_breakdown[key]}
                  <li><span class="muted">{label}</span> {progress.filter_breakdown[key]}</li>
                {/if}
              {/each}
            </ul>
          </details>
        {/if}
      </div>
      <div class="run-modal-footer">
        <button class="secondary" on:click={cancelRun}>Cancel</button>
      </div>
    </div>
  </div>
{/if}

{#if applyJob}
  <ApplyModal
    job={applyJob}
    {resumeText}
    {config}
    onClose={() => (applyJob = null)}
    onMarkApplied={() => { setJobStatus(applyJob, 'applied'); applyJob = null; }}
  />
{/if}

<style>
  :root {
    --bg: #44506a;
    --surface: #62728c;
    --surface-border: rgba(255, 255, 255, 0.14);
    --shadow: 0 1px 2px rgba(20, 24, 34, 0.3), 0 10px 30px rgba(20, 24, 34, 0.4);
    --text: #f4f6fa;
    --text-muted: #cdd4e0;
    --accent: #5b8fd6;
    --accent-hover: #79a6e0;
    --accent-soft: rgba(91, 143, 214, 0.2);
    --input-bg: #3a4457;
    --input-border: #566379;
    --error-rgb: 235, 128, 138;
    --error-bg: rgba(235, 128, 138, 0.15);
    --error-text: #ffb0ba;
    --error-border: rgba(235, 128, 138, 0.4);
    --success-rgb: 110, 206, 176;
    --success-bg: rgba(110, 206, 176, 0.15);
    --success-text: #93e0c4;
    --success-border: rgba(110, 206, 176, 0.4);
    --success-solid: #2f8f6e;
    --warning-bg: rgba(240, 182, 120, 0.18);
    --warning-text: #f5c98a;
    --overlay: rgba(20, 24, 34, 0.62);
    --veil-hover: rgba(255, 255, 255, 0.14);
  }

  :root[data-theme='light'] {
    --bg: #eef1f6;
    --surface: #ffffff;
    --surface-border: rgba(43, 52, 70, 0.10);
    --shadow: 0 1px 2px rgba(43, 52, 70, 0.06), 0 10px 30px rgba(43, 52, 70, 0.08);
    --text: #2b3446;
    --text-muted: #64748b;
    --accent: #3f72af;
    --accent-hover: #325d8f;
    --accent-soft: rgba(63, 114, 175, 0.10);
    --input-bg: #f5f7fa;
    --input-border: #dbe1e9;
    --error-rgb: 220, 38, 38;
    --error-bg: rgba(220, 38, 38, 0.08);
    --error-text: #b91c1c;
    --error-border: rgba(220, 38, 38, 0.25);
    --success-rgb: 21, 128, 61;
    --success-bg: rgba(21, 128, 61, 0.10);
    --success-text: #15803d;
    --success-border: rgba(21, 128, 61, 0.30);
    --success-solid: #15803d;
    --warning-bg: rgba(180, 83, 9, 0.12);
    --warning-text: #b45309;
    --overlay: rgba(30, 36, 50, 0.45);
    --veil-hover: rgba(43, 52, 70, 0.08);
  }

  :global(body) {
    margin: 0;
    background: var(--bg);
    color: var(--text);
  }

  * {
    box-sizing: border-box;
  }

  .shell {
    max-width: 1440px;
    margin: 0 auto;
    padding: 40px 24px 80px;
    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Inter, sans-serif;
  }

  header {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 16px;
    margin-bottom: 28px;
  }
  h1 {
    margin: 0 0 6px;
    font-size: 1.75rem;
    letter-spacing: -0.02em;
  }
  .ai-menu {
    position: relative;
    flex-shrink: 0;
  }
  .gear-button {
    width: 40px;
    height: 40px;
    flex-shrink: 0;
    border-radius: 999px;
    border: 1px solid var(--surface-border);
    background: var(--surface);
    color: var(--text-muted);
    font-size: 1.15rem;
    line-height: 1;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 0;
    box-shadow: var(--shadow);
  }
  .gear-button:hover, .gear-button[aria-expanded="true"] {
    color: var(--accent);
    border-color: var(--accent);
  }
  .ai-dropdown {
    position: absolute;
    top: calc(100% + 8px);
    right: 0;
    width: 360px;
    max-width: calc(100vw - 48px);
    max-height: 80vh;
    overflow-y: auto;
    background: var(--surface);
    border: 1px solid var(--surface-border);
    box-shadow: var(--shadow);
    border-radius: 16px;
    padding: 20px;
    z-index: 20;
    text-align: left;
  }
  .theme-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 16px;
    padding-bottom: 16px;
    border-bottom: 1px solid var(--surface-border);
  }
  .theme-row-label {
    font-size: 0.85rem;
    font-weight: 600;
    color: var(--text-muted);
  }
  .theme-toggle {
    display: inline-flex;
    border: 1px solid var(--input-border);
    border-radius: 999px;
    padding: 2px;
    background: var(--input-bg);
  }
  .theme-toggle button {
    all: unset;
    box-sizing: border-box;
    cursor: pointer;
    padding: 5px 14px;
    border-radius: 999px;
    font-size: 0.8rem;
    font-weight: 600;
    color: var(--text-muted);
    text-align: center;
  }
  .theme-toggle button.active {
    background: var(--accent);
    color: white;
  }
  .ai-dropdown-head {
    margin-bottom: 16px;
  }
  .ai-dropdown-head h2 {
    margin: 0 0 4px;
    font-size: 1.05rem;
  }
  .radio-row.column {
    flex-direction: column;
    gap: 10px;
  }

  .card {
    background: var(--surface);
    border: 1px solid var(--surface-border);
    box-shadow: var(--shadow);
    border-radius: 16px;
    padding: 24px;
    margin-bottom: 20px;
  }
  .card-head {
    margin-bottom: 16px;
  }
  .card h2 {
    margin: 0 0 4px;
    font-size: 1.1rem;
    display: flex;
    align-items: center;
    gap: 8px;
  }
  .step-badge {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 24px;
    height: 24px;
    flex-shrink: 0;
    border-radius: 999px;
    background: var(--accent-soft);
    color: var(--accent);
    font-size: 0.8rem;
    font-weight: 700;
  }
  .step-badge.done {
    background: var(--success-solid);
    color: white;
  }

  .tuning-badge {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    font-size: 0.68rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.03em;
    color: var(--accent);
    background: var(--accent-soft);
    padding: 2px 8px 2px 6px;
    border-radius: 999px;
    vertical-align: middle;
  }
  .tuning-badge::before {
    content: '';
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: var(--accent);
    animation: tuning-pulse 1.1s ease-in-out infinite;
  }
  @keyframes tuning-pulse {
    0%, 100% { opacity: 0.35; transform: scale(0.8); }
    50% { opacity: 1; transform: scale(1); }
  }

  .stepper {
    display: flex;
    align-items: center;
    margin-bottom: 20px;
    padding: 4px 0;
  }
  .stepper-item {
    all: unset;
    display: flex;
    align-items: center;
    gap: 10px;
    cursor: pointer;
    padding: 6px 10px;
    border-radius: 999px;
  }
  .stepper-item:hover {
    background: var(--accent-soft);
  }
  .stepper-badge {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 26px;
    height: 26px;
    flex-shrink: 0;
    border-radius: 999px;
    background: var(--input-bg);
    border: 1px solid var(--input-border);
    color: var(--text-muted);
    font-size: 0.8rem;
    font-weight: 700;
  }
  .stepper-item.done .stepper-badge {
    background: var(--success-solid);
    border-color: transparent;
    color: white;
  }
  .stepper-item.active .stepper-badge {
    background: var(--accent);
    border-color: transparent;
    color: white;
  }
  .stepper-label {
    font-size: 0.9rem;
    font-weight: 600;
    color: var(--text-muted);
    white-space: nowrap;
  }
  .stepper-item.active .stepper-label {
    color: var(--text);
  }
  .stepper-connector {
    flex: 1;
    height: 2px;
    min-width: 24px;
    background: var(--input-border);
    margin: 0 4px;
  }
  .stepper-connector.done {
    background: rgba(var(--success-rgb), 0.35);
  }

  .step-nav {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 12px;
    margin-top: 20px;
    padding-top: 16px;
    border-top: 1px solid var(--surface-border);
  }
  .spacer {
    flex: 1;
  }

  .hint {
    color: var(--text-muted);
    font-size: 0.85rem;
    line-height: 1.5;
    margin: 4px 0 0;
  }
  .hint.inline {
    margin: 0;
    display: inline;
  }

  label {
    display: flex;
    flex-direction: column;
    gap: 6px;
    font-size: 0.9rem;
    font-weight: 600;
    margin-bottom: 16px;
  }
  label:last-child {
    margin-bottom: 0;
  }
  label.disabled {
    opacity: 0.55;
  }

  .grid.two {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 16px;
  }

  select, textarea {
    font-weight: 400;
    border-radius: 10px;
    border: 1px solid var(--input-border);
    padding: 10px 12px;
    background: var(--input-bg);
    color: var(--text);
    font-family: inherit;
    font-size: 0.95rem;
    transition: border-color 0.15s ease, box-shadow 0.15s ease;
  }
  input:focus, select:focus, textarea:focus {
    outline: none;
    border-color: var(--accent);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  textarea {
    resize: vertical;
    min-height: 60px;
    line-height: 1.5;
  }
  .resume-input {
    width: 100%;
    min-height: 60vh;
    max-height: 900px;
    resize: vertical;
    line-height: 1.6;
  }

  .salary-field {
    display: flex;
    align-items: center;
    border-radius: 10px;
    border: 1px solid var(--input-border);
    background: var(--input-bg);
    padding: 0 4px 0 12px;
    transition: border-color 0.15s ease, box-shadow 0.15s ease;
  }
  .salary-field:focus-within {
    border-color: var(--accent);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  .salary-affix {
    color: var(--text-muted);
    font-size: 0.95rem;
    font-weight: 600;
    user-select: none;
    flex-shrink: 0;
  }
  .salary-affix.suffix {
    font-size: 0.78rem;
    font-weight: 600;
    background: var(--accent-soft);
    color: var(--accent);
    padding: 3px 8px;
    border-radius: 7px;
  }
  .salary-field input {
    flex: 1;
    min-width: 0;
    border: none;
    background: transparent;
    padding: 10px 8px;
    font-size: 0.95rem;
    font-weight: 600;
    font-family: inherit;
    color: var(--text);
  }
  .salary-field input:focus {
    outline: none;
    border-color: transparent;
    box-shadow: none;
  }

  .checkbox-row {
    display: flex;
    flex-wrap: wrap;
    gap: 20px;
    margin: 4px 0 16px;
  }
  .checkbox {
    flex-direction: row;
    align-items: center;
    gap: 8px;
    font-weight: 500;
    margin-bottom: 0;
  }
  .checkbox input {
    accent-color: var(--accent);
    width: 16px;
    height: 16px;
  }

  .pill-group {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
  }
  .pill-toggle {
    all: unset;
    box-sizing: border-box;
    cursor: pointer;
    padding: 8px 14px;
    border-radius: 999px;
    border: 1px solid var(--input-border);
    background: var(--input-bg);
    color: var(--text-muted);
    font-size: 0.85rem;
    font-weight: 600;
    transition: background 0.15s ease, border-color 0.15s ease, color 0.15s ease;
  }
  .pill-toggle:hover {
    border-color: var(--accent);
    color: var(--accent);
  }
  .pill-toggle.active {
    background: var(--accent);
    border-color: var(--accent);
    color: white;
  }

  .radio-row {
    display: flex;
    flex-wrap: wrap;
    gap: 20px;
    margin: 4px 0 16px;
  }
  .radio {
    flex-direction: row;
    align-items: center;
    gap: 8px;
    font-weight: 500;
    margin-bottom: 0;
  }
  .radio input {
    accent-color: var(--accent);
    width: 16px;
    height: 16px;
  }

  .progress-block {
    margin-bottom: 20px;
  }
  .progress-bar {
    position: relative;
    height: 8px;
    border-radius: 999px;
    background: var(--input-bg);
    border: 1px solid var(--input-border);
    overflow: hidden;
  }
  .progress-bar-fill {
    position: absolute;
    top: 0;
    left: 0;
    height: 100%;
    background: var(--accent);
    border-radius: 999px;
    transition: width 0.3s ease;
  }
  .progress-bar.indeterminate .progress-bar-fill {
    width: 30%;
    animation: indeterminate 1.4s ease-in-out infinite;
  }
  @keyframes indeterminate {
    0% { transform: translateX(-100%); }
    100% { transform: translateX(400%); }
  }
  .progress-meta {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    gap: 12px;
    margin-top: 8px;
    font-size: 0.85rem;
    font-weight: 600;
  }
  .progress-meta .muted {
    font-weight: 500;
    white-space: nowrap;
  }

  button {
    cursor: pointer;
    font-weight: 600;
    font-size: 0.95rem;
    border-radius: 10px;
    padding: 10px 18px;
    border: 1px solid transparent;
    transition: transform 0.05s ease, background 0.15s ease, border-color 0.15s ease;
  }
  button:active {
    transform: scale(0.98);
  }
  button:disabled {
    opacity: 0.6;
    cursor: not-allowed;
  }
  button.primary {
    background: var(--accent);
    color: white;
  }
  button.primary:hover:not(:disabled) {
    background: var(--accent-hover);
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

  .actions {
    display: flex;
    align-items: center;
    gap: 14px;
    flex-wrap: wrap;
    margin-top: 14px;
  }
  .banner.error {
    background: var(--error-bg);
    color: var(--error-text);
    border: 1px solid var(--error-border);
    padding: 12px 16px;
    border-radius: 10px;
    margin-bottom: 16px;
    font-size: 0.9rem;
  }

  .muted {
    color: var(--text-muted);
    font-weight: 400;
    font-size: 0.9rem;
  }

  .results-list {
    display: flex;
    flex-direction: column;
    gap: 14px;
  }
  .result-card {
    border: 1px solid var(--surface-border);
    border-radius: 10px;
    padding: 12px 14px;
  }
  .result-card.applied {
    opacity: 0.6;
  }
  .result-card-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    min-height: 20px;
    padding-bottom: 8px;
    margin-bottom: 10px;
    border-bottom: 1px solid var(--surface-border);
  }
  .result-badges {
    display: flex;
    align-items: center;
    gap: 8px;
  }
  .result-actions {
    display: flex;
    align-items: center;
    gap: 4px;
    white-space: nowrap;
  }
  .result-card-body {
    display: flex;
    flex-wrap: wrap;
    gap: 20px;
    font-size: 0.88rem;
  }
  .result-meta {
    flex: 0 0 220px;
    display: grid;
    grid-template-columns: auto 1fr;
    column-gap: 10px;
    row-gap: 6px;
    margin: 0;
  }
  .meta-row {
    display: contents;
  }
  .result-meta dt {
    color: var(--text-muted);
    font-weight: 600;
    font-size: 0.72rem;
    text-transform: uppercase;
    letter-spacing: 0.03em;
    white-space: nowrap;
  }
  .result-meta dd {
    margin: 0;
    color: var(--text);
  }
  .result-meta dd.score {
    font-weight: 700;
    color: var(--accent);
  }
  .result-summary {
    flex: 1 1 320px;
    margin: 0;
    color: var(--text-muted);
    line-height: 1.5;
  }
  a {
    color: var(--accent);
    text-decoration: none;
    font-weight: 600;
    white-space: nowrap;
  }
  a:hover {
    text-decoration: underline;
  }

  .tier-badge {
    display: inline-block;
    font-size: 0.72rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.02em;
    padding: 2px 8px;
    border-radius: 999px;
    white-space: nowrap;
    vertical-align: middle;
  }
  .tier-badge.maybe {
    color: var(--warning-text);
    background: var(--warning-bg);
  }
  .tier-badge.applied {
    color: var(--success-text);
    background: var(--success-bg);
  }

  .link-action {
    background: none;
    border: none;
    padding: 2px 6px;
    font-size: 0.8rem;
    font-weight: 600;
    color: var(--accent);
    cursor: pointer;
  }
  .link-action:hover {
    text-decoration: underline;
  }
  .link-action.muted-action {
    color: var(--text-muted);
  }

  .filter-breakdown {
    margin-top: 12px;
    font-size: 0.85rem;
  }
  .filter-breakdown summary {
    cursor: pointer;
    font-weight: 600;
    color: var(--text-muted);
  }
  .filter-breakdown ul {
    margin: 8px 0 0;
    padding-left: 18px;
    display: grid;
    gap: 4px;
  }
  .filter-breakdown li {
    color: var(--text);
  }

  .run-overlay {
    position: fixed;
    inset: 0;
    background: var(--overlay);
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 24px;
    z-index: 1000;
  }
  .run-modal {
    background: var(--surface);
    color: var(--text);
    border-radius: 16px;
    box-shadow: var(--shadow);
    width: min(480px, 100%);
    max-height: 90vh;
    display: flex;
    flex-direction: column;
  }
  .run-modal-head {
    padding: 20px 24px;
    border-bottom: 1px solid var(--surface-border);
  }
  .run-modal-head h2 {
    margin: 0;
    font-size: 1.1rem;
  }
  .run-modal-body {
    padding: 20px 24px;
    overflow-y: auto;
    flex: 1;
  }
  .run-modal-footer {
    display: flex;
    justify-content: flex-end;
    padding: 16px 24px;
    border-top: 1px solid var(--surface-border);
  }

  @media (max-width: 640px) {
    .grid.two {
      grid-template-columns: 1fr;
    }
    header {
      flex-direction: column;
    }
  }
</style>
