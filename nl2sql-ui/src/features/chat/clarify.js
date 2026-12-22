// Remembering a clarification's reading for the next asker.

export function rememberBody(request, option, term) {
  const body = { choice: { request, option_id: option.id } };
  const t = (term || "").trim();
  return t ? { ...body, term: t } : body;
}
