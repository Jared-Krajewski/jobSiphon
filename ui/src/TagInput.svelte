<script>
  export let id = undefined;
  export let items = [];
  export let placeholder = '';
  export let disabled = false;
  // City entries like "Austin, TX" carry a meaningful internal comma, so
  // comma-as-separator must be opt-out for that field.
  export let splitOnComma = true;
  export let onChange = (next) => {};
  // Optional list of strings to offer as an autocomplete dropdown while typing.
  export let suggestions = [];

  let draft = '';
  let highlighted = -1;

  $: matches = (() => {
    const query = draft.trim().toLowerCase();
    if (!query || !suggestions.length) return [];
    return suggestions
      .filter((s) => s.toLowerCase().includes(query))
      .filter((s) => !items.some((existing) => existing.toLowerCase() === s.toLowerCase()))
      .sort((a, b) => {
        const aStarts = a.toLowerCase().startsWith(query) ? 0 : 1;
        const bStarts = b.toLowerCase().startsWith(query) ? 0 : 1;
        return aStarts - bStarts || a.length - b.length;
      })
      .slice(0, 8);
  })();

  $: highlighted = matches.length ? 0 : -1;

  function addAll(parts) {
    const next = [...items];
    for (const raw of parts) {
      const part = raw.trim();
      if (part && !next.some((existing) => existing.toLowerCase() === part.toLowerCase())) {
        next.push(part);
      }
    }
    onChange(next);
  }

  function commitDraft() {
    const parts = splitOnComma ? draft.split(',') : [draft];
    draft = '';
    highlighted = -1;
    addAll(parts);
  }

  function selectSuggestion(value) {
    draft = '';
    highlighted = -1;
    addAll([value]);
  }

  function removeAt(index) {
    onChange(items.filter((_, i) => i !== index));
  }

  function clearAll() {
    draft = '';
    highlighted = -1;
    onChange([]);
  }

  function handleKeydown(event) {
    if (event.key === 'ArrowDown' && matches.length) {
      event.preventDefault();
      highlighted = (highlighted + 1) % matches.length;
    } else if (event.key === 'ArrowUp' && matches.length) {
      event.preventDefault();
      highlighted = (highlighted - 1 + matches.length) % matches.length;
    } else if (event.key === 'Escape' && matches.length) {
      event.preventDefault();
      highlighted = -1;
      draft = '';
    } else if (event.key === 'Enter' || (splitOnComma && event.key === ',')) {
      event.preventDefault();
      if (highlighted >= 0 && matches[highlighted]) {
        selectSuggestion(matches[highlighted]);
      } else {
        commitDraft();
      }
    } else if (event.key === 'Backspace' && draft === '' && items.length) {
      removeAt(items.length - 1);
    }
  }

  function handlePaste(event) {
    const text = event.clipboardData?.getData('text') ?? '';
    if (!text.includes('\n')) return; // let a single-line paste land in the field normally
    event.preventDefault();
    addAll(text.split('\n'));
    draft = '';
  }
</script>

<div class="tag-input" class:disabled>
  <div class="tags">
    {#each items as item, i}
      <span class="tag">
        {item}
        <button
          type="button"
          class="tag-remove"
          aria-label={`Remove ${item}`}
          disabled={disabled}
          on:click={() => removeAt(i)}
        >×</button>
      </span>
    {/each}
    <div class="field-wrap">
      <input
        {id}
        type="text"
        class="tag-field"
        {placeholder}
        disabled={disabled}
        autocomplete="off"
        role="combobox"
        aria-expanded={matches.length > 0}
        aria-autocomplete="list"
        bind:value={draft}
        on:keydown={handleKeydown}
        on:paste={handlePaste}
        on:blur={commitDraft}
      />
      {#if matches.length}
        <ul class="suggestions">
          {#each matches as match, i}
            <li>
              <button
                type="button"
                class="suggestion"
                class:active={i === highlighted}
                on:mousedown|preventDefault={() => selectSuggestion(match)}
                on:mouseenter={() => (highlighted = i)}
              >{match}</button>
            </li>
          {/each}
        </ul>
      {/if}
    </div>
  </div>
  {#if items.length}
    <button type="button" class="clear-all" disabled={disabled} on:click={clearAll}>Clear all</button>
  {/if}
</div>

<style>
  .tag-input {
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .tag-input.disabled {
    opacity: 0.55;
  }
  .tags {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px;
    border-radius: 10px;
    border: 1px solid var(--input-border);
    background: var(--input-bg);
    padding: 8px 10px;
    min-height: 44px;
  }
  .tags:focus-within {
    border-color: var(--accent);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  .tag {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    background: var(--accent-soft);
    color: var(--accent);
    border-radius: 999px;
    padding: 4px 6px 4px 12px;
    font-size: 0.85rem;
    font-weight: 600;
    white-space: nowrap;
  }
  .tag-remove {
    all: unset;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 18px;
    height: 18px;
    border-radius: 50%;
    cursor: pointer;
    color: inherit;
    font-size: 1rem;
    line-height: 1;
  }
  .tag-remove:hover:not(:disabled) {
    background: var(--veil-hover);
  }
  .tag-remove:disabled {
    cursor: not-allowed;
  }
  .field-wrap {
    position: relative;
    flex: 1;
    min-width: 120px;
  }
  .tag-field {
    width: 100%;
    border: none;
    background: transparent;
    outline: none;
    font-size: 0.95rem;
    font-weight: 400;
    color: var(--text);
    padding: 4px 2px;
  }
  .suggestions {
    position: absolute;
    z-index: 20;
    top: calc(100% + 4px);
    left: 0;
    min-width: 220px;
    max-height: 240px;
    overflow-y: auto;
    margin: 0;
    padding: 4px;
    list-style: none;
    border-radius: 10px;
    border: 1px solid var(--input-border);
    background: var(--panel-bg, var(--input-bg));
    box-shadow: var(--shadow);
  }
  .suggestion {
    all: unset;
    display: block;
    width: 100%;
    box-sizing: border-box;
    padding: 6px 10px;
    border-radius: 6px;
    font-size: 0.9rem;
    color: var(--text);
    cursor: pointer;
    white-space: nowrap;
  }
  .suggestion.active,
  .suggestion:hover {
    background: var(--accent-soft);
    color: var(--accent);
  }
  .clear-all {
    all: unset;
    align-self: flex-start;
    cursor: pointer;
    color: var(--text-muted);
    font-size: 0.8rem;
    font-weight: 600;
    text-decoration: underline;
  }
  .clear-all:hover:not(:disabled) {
    color: var(--accent);
  }
  .clear-all:disabled {
    cursor: not-allowed;
  }
</style>
