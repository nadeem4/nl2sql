// How each provider is written on the page. The ids are the server's; anything it sends that is not listed reads as
// itself.
export const PROVIDER_NAMES = { openai: "OpenAI", openrouter: "OpenRouter", anthropic: "Anthropic", ollama: "Ollama" };

export function providerName(id) {
  return PROVIDER_NAMES[id] || id || "";
}
