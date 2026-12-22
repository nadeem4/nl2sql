// One message, from the question box to what came of it. Plain data and calls in, so `npm test` covers it.
import { EMPTY_SPINE, spineOf } from "./spine.js";

const RETRY_MS = 1000;

export const liveFor = (live, conversationId) => (live && live.conversationId === conversationId ? live : null);

// `kind` is `stored` (the turn is in `turn`), `failed` (`run.failed`), `ended` (the stream stopped short), `stopped`
// (the asker's Stop) or `refused` (a call threw). `conversation` is the stored one read again, or null when it was not
// needed (a turn that went straight through) or could not be read.
export async function sendTurn({
  body, conversationId, drafts, start, stream, reload, signal, stopped = false,
  wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
  onStarted = () => {}, onSpine = () => {}, onWaiting = () => {}, onAccepted = () => {},
}) {
  if (body.text) drafts.write(conversationId, body.text);
  let id = conversationId;
  if (!id) {
    let conversation;
    try {
      conversation = await start();
    } catch (error) {
      return { kind: "refused", id: null, error, conversation: null };
    }
    id = conversation.id;
    drafts.move(null, id);
    onStarted(conversation);
  }
  let spine = EMPTY_SPINE;
  let error = null;
  let waited = false;
  const read = () => reload(id).catch(() => null);
  for (;;) {
    try {
      await stream(id, body, (frame) => {
        spine = spineOf(spine, frame);
        onSpine(spine);
      }, signal, onAccepted);
    } catch (e) {
      // The step a Stop interrupted still holds the conversation; the question goes once it lets go.
      if (stopped && e.status === 409) {
        waited = true;
        onWaiting();
        await wait(RETRY_MS);
        continue;
      }
      error = e;
    }
    break;
  }
  if (spine.turn) {
    if (body.text) drafts.sent(id, body.text);
    // A turn stopped just before this one may have been stored after all.
    return { kind: "stored", id, turn: spine.turn, conversation: waited ? await read() : null };
  }
  let kind = "ended";
  if (spine.failed) kind = "failed";
  else if (error && error.name === "AbortError") kind = "stopped";
  // A NETWORK error with a status is a response that was cut; with 0 the server was never reached.
  else if (error && !(error.code === "NETWORK" && error.status)) kind = "refused";
  return { kind, id, error, failed: spine.failed, spine, conversation: await read() };
}
