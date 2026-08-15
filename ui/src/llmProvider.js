export function providerModel(cfg) {
  if (cfg.LLM_PROVIDER === 'claude') return cfg.CLAUDE_MODEL;
  if (cfg.LLM_PROVIDER === 'gemini') return cfg.GEMINI_MODEL;
  if (cfg.LLM_PROVIDER === 'openai_compatible') return cfg.OPENAI_COMPAT_MODEL;
  return cfg.OLLAMA_MODEL;
}

export function providerLabel(cfg) {
  if (cfg.LLM_PROVIDER === 'claude') return 'Claude';
  if (cfg.LLM_PROVIDER === 'gemini') return 'Gemini';
  if (cfg.LLM_PROVIDER === 'openai_compatible') return 'the OpenAI-compatible endpoint';
  return 'Ollama';
}
