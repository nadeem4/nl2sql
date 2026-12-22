// `isComposing`, and key code 229 where a browser does not set it, mark the Enter that confirms an input method.
export function keyAction(event) {
  if (event.key !== "Enter" || event.isComposing || event.keyCode === 229) return null;
  return event.shiftKey ? "newline" : "send";
}

export function startersToShow(questions, expanded) {
  const shown = expanded ? questions : questions.slice(0, 4);
  return { shown, hidden: questions.length - shown.length };
}
