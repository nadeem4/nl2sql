// `isComposing`, and key code 229 where a browser does not set it, mark the Enter that confirms an input method.
export function keyAction(event) {
  if (event.key !== "Enter" || event.isComposing || event.keyCode === 229) return null;
  return event.shiftKey ? "newline" : "send";
}

// A conversation keeps the datasource it was started on; the pick counts only before that.
export function datasourceFor(sources, conversation, picked) {
  const id = conversation ? conversation.datasource_id : picked;
  return sources.find((d) => d.id === id) || (id ? undefined : sources[0]);
}

// Focus may move to the box from nothing, from the button that started the run (disabled meanwhile) or from the
// composer itself.
export const mayTakeFocus = (at) => !at || at.localName === "body" || Boolean(at.disabled || at.closest(".chat-composer"));

export function startersToShow(questions, expanded) {
  const shown = expanded ? questions : questions.slice(0, 4);
  return { shown, hidden: questions.length - shown.length };
}
