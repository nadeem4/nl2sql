// The question box's text, one draft per conversation, so a question that did not get an answer is still there. A
// conversation not yet created has the one id `null`.
const PREFIX = "nl2sql.ui.chatDraft.";

export function createDrafts(storage) {
  // The page's own copy: storage only carries it over a reload, and can be missing or throw.
  const held = new Map();
  const listeners = new Set();
  const key = (id) => `${PREFIX}${id || "new"}`;
  const read = (id) => {
    const k = key(id);
    if (!held.has(k)) {
      let kept = "";
      try { kept = storage.getItem(k) || ""; } catch { /* nothing kept */ }
      held.set(k, kept);
    }
    return held.get(k);
  };
  const write = (id, text) => {
    const k = key(id);
    held.set(k, text);
    try {
      if (text) storage.setItem(k, text);
      else storage.removeItem(k);
    } catch { /* kept only while the page is open */ }
    listeners.forEach((l) => l());
  };
  const holds = (id, text) => read(id).trim() === text.trim();
  return {
    read,
    write,
    holds,
    move(from, to) {
      write(to, read(from));
      write(from, "");
    },
    // The turn for `question` is stored; anything typed since stays.
    sent(id, question) {
      if (holds(id, question)) write(id, "");
    },
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
  };
}
