// One message, from the question box to what came of it. Plain data and calls in, so `npm test` covers it.
import { EMPTY_SPINE, spineOf } from "./spine.js";

const RETRY_MS = 1000;
const pause = (ms, signal) => new Promise((resolve) => {
  setTimeout(resolve, ms);
  signal?.addEventListener("abort", resolve, { once: true });
});

// Accepted turns by conversation id, each with what was sent, the controller that stops it and, in `done`, its outcome. The server runs them on after
// the page that sent them is left.
const running = new Map();
export const runningTurn = (id) => running.get(id);

export const liveFor = (live, conversationId) => (live && live.conversationId === conversationId ? live : null);

// `kind` is `stored` (the turn is in `turn`), `failed` (`run.failed`), `ended` (the stream stopped short), `stopped`
// (the asker's Stop) or `refused` (a call threw). `conversation` is the stored one read again, or null when it could not
// be. `unfinished` says the question has to stay on the page, as it is not in the box or may still be running.
export async function sendTurn({
  body, label, conversationId, drafts, start, stream, reload, controller = new AbortController(), held = false, wait = pause,
  onStarted = () => {}, onSpine = () => {}, onWaiting = () => {}, onAccepted = () => {},
}) {
  if (body.text && !drafts.read(conversationId).trim()) drafts.write(conversationId, body.text);
  const lost = (id) => Boolean(body.text) && !drafts.holds(id, body.text);
  let id = conversationId;
  if (!id) {
    let conversation;
    try {
      conversation = await start();
    } catch (error) {
      return { kind: "refused", id: null, error, conversation: null, unfinished: lost(null) };
    }
    id = conversation.id;
    drafts.move(null, id);
    onStarted(conversation);
  }
  let spine = EMPTY_SPINE;
  let error = null;
  let finish;
  const done = new Promise((resolve) => { finish = resolve; });
  for (;;) {
    try {
      await stream(id, body, (frame) => {
        spine = spineOf(spine, frame);
        onSpine(spine);
      }, controller.signal, () => {
        running.set(id, { body, label, controller, done });
        onAccepted();
      });
    } catch (e) {
      // A turn that was stopped or cut off still holds the conversation; the question goes once it lets go.
      if (held && e.status === 409) {
        onWaiting();
        await wait(RETRY_MS, controller.signal);
        continue;
      }
      error = e;
    }
    break;
  }
  if (spine.turn && body.text) drafts.sent(id, body.text);
  const conversation = await reload(id).catch(() => null);
  const settle = (outcome) => {
    if (runningTurn(id)?.done === done) running.delete(id);
    finish(outcome);
    return outcome;
  };
  if (spine.turn) return settle({ kind: "stored", id, turn: spine.turn, conversation, unfinished: false });
  let kind = "ended";
  if (spine.failed) kind = "failed";
  else if (error && error.name === "AbortError") kind = "stopped";
  // A NETWORK error with a status is a response that was cut; with 0 the server was never reached.
  else if (error && !(error.code === "NETWORK" && error.status)) kind = "refused";
  const unfinished = kind === "ended" || lost(id);
  return settle({ kind, id, error, failed: spine.failed, spine, conversation, unfinished });
}
