import React, { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import {
  chatTools, correct, deleteConversation, getConversation, getTrace, listConversations, rate, retryTurn, runTool,
  saveAnswer, saveChoice, startConversation, streamTurn,
} from "./api.js";
import { listApprovals } from "../../shared/api/approvals.js";
import { listDatasources } from "../../shared/api/datasources.js";
import { downloadCsv, downloadVegaLite, getChart, getResultPage } from "../../shared/api/results.js";
import Composer from "./Composer.jsx";
import ConversationList from "./ConversationList.jsx";
import Fault from "./Fault.jsx";
import Starters from "./Starters.jsx";
import Spine from "./Spine.jsx";
import Turn from "./Turn.jsx";
import { datasourceFor, mayTakeFocus } from "./composer.js";
import { addressChange, withConversation, withTurn } from "./convstate.js";
import { createDrafts } from "./draft.js";
import { endedFault, faultOf, loadFault, thrownFault } from "./errors.js";
import { liveFor, runningTurn, sendTurn } from "./send.js";
import { EMPTY_SPINE } from "./spine.js";
import { statusText } from "./turns.js";
import { hashFor } from "../../shared/lib/router.js";

// Where storage is blocked, the drafts last only while the page is open.
const storage = () => { try { return window.sessionStorage; } catch { return undefined; } };
const drafts = createDrafts(storage());
// Conversations the server may still be running a turn this app stopped or lost; a send there waits for it.
const held = new Set();

// What the transcript's parts may call.
const calls = {
  listApprovals, onSaveChoice: saveChoice, onRate: rate, onCorrect: correct, onSaveAnswer: saveAnswer,
  fetchTrace: getTrace,
};
const results = { getChart, getResultPage, downloadCsv, downloadVegaLite };

// The turn that stays on the page after a send that stored none.
const leftOver = ({ id, spine, unfinished }, label) =>
  (unfinished ? { conversationId: id, label, spine: spine || EMPTY_SPINE, ended: true } : null);

// The conversation page: a list of the caller's conversations and one transcript. A turn streams its steps while it
// runs and is then replaced by the stored turn the server sends last, so what stays is exactly what was saved.
// `starter` is a question another page wants asked (Home's sample question); `onStarter` says it was taken.
// `meta` is `GET /meta`: it says whether a failure should point to Settings (the hosted demo).
export default function Chat({ param, starter, onStarter, meta = null }) {
  const [list, setList] = useState([]);
  const [conv, setConv] = useState(null);
  const [tools, setTools] = useState([]);
  const [datasources, setDatasources] = useState(null);
  const [datasource, setDatasource] = useState(null);
  // The turn in flight, or (`ended`) the one the connection dropped; each, like `notice`, belongs to a conversation.
  const [live, setLive] = useState(null);
  const [notice, setNotice] = useState(null);
  // How the last run ended, for the status line.
  const [done, setDone] = useState(null);
  const boxRef = useRef(null);
  const runningRef = useRef(null);
  const transcriptRef = useRef(null);
  // The running turns this page already waits for.
  const awaitedRef = useRef(new WeakSet());
  // The loads that failed, by name.
  const [failed, setFailed] = useState({});
  const abortRef = useRef(null);
  const createdRef = useRef(null);
  // A send still waiting for the previous turn is given up when the page is left; an accepted one runs on.
  const waitingRef = useRef(false);
  const goneRef = useRef(false);
  // The conversation the address names now; a load that answers for another one is dropped.
  const paramRef = useRef(param);
  paramRef.current = param;
  const busy = live !== null && !live.ended;

  const load = useCallback((name, call, apply, isCurrent = () => true) => call()
    .then((value) => { if (isCurrent()) { apply(value); setFailed((f) => ({ ...f, [name]: null })); } })
    .catch((e) => { if (isCurrent()) setFailed((f) => ({ ...f, [name]: e })); }), []);
  const refreshList = useCallback(() => load("list", listConversations, setList), [load]);
  const loadOthers = useCallback(() => {
    load("tools", chatTools, setTools);
    load("datasources", () => listDatasources().catch((e) => { setDatasources([]); throw e; }), setDatasources);
  }, [load]);

  useEffect(() => {
    refreshList();
    loadOthers();
  }, [refreshList, loadOthers]);

  const openConversation = (id) => {
    const isCurrent = () => paramRef.current === id;
    return load("conversation",
      () => getConversation(id).catch((e) => { if (isCurrent()) setConv(null); throw e; }), setConv, isCurrent);
  };

  useEffect(() => {
    goneRef.current = false;
    return () => {
      goneRef.current = true;
      if (waitingRef.current) abortRef.current.abort();
    };
  }, []);

  // The asker may have opened another conversation while a turn ran; its outcome belongs to the one it was sent for.
  const show = (outcome, body) => {
    const { kind, id } = outcome;
    if (outcome.conversation) setConv((cur) => withConversation(cur, outcome.conversation));
    else if (outcome.turn) setConv((cur) => withTurn(cur, id, outcome.turn));
    if (kind === "ended") setNotice({ conversationId: id, ended: body });
    else if (kind === "failed") setNotice({ conversationId: id, fault: faultOf(outcome.failed, meta) });
    else if (kind === "refused") setNotice({ conversationId: id, fault: thrownFault(outcome.error, meta) });
  };

  // The box takes focus back when a run ends, unless the asker has moved on to something else.
  const focusBox = (id) => {
    if ((paramRef.current || null) === id && mayTakeFocus(document.activeElement)) boxRef.current?.focus({ preventScroll: true });
  };

  // The address names the conversation. One this page just started is already loaded, so the hash change it makes
  // must not read it again over the stream.
  useEffect(() => {
    const change = param ? addressChange(param, createdRef.current) : null;
    if (change) createdRef.current = change.created;
    if (!change || change.load) {
      setNotice(null);
      setDone(null);
      setLive((l) => (l && l.ended ? null : l));
      setFailed((f) => ({ ...f, conversation: null }));
    }
    if (!change) setConv(null);
    else if (change.load) openConversation(param);
  }, [param]); // eslint-disable-line react-hooks/exhaustive-deps

  // A turn still running in the conversation the address names is shown, once no other turn holds the page.
  useEffect(() => {
    const turn = param && runningTurn(param);
    if (!turn) return;
    const { body, label, controller, done } = turn;
    if (!busy) {
      abortRef.current = controller;
      setLive({ conversationId: param, label, spine: EMPTY_SPINE, stoppable: true, done });
    }
    if (awaitedRef.current.has(done)) return;
    awaitedRef.current.add(done);
    done.then((outcome) => {
      setLive((l) => (l && l.done === done ? leftOver(outcome, label) : l));
      setDone({ conversationId: param, kind: outcome.kind, turn: outcome.turn });
      show(outcome, body);
      focusBox(param);
      // The first read may have been answered before the turn was stored.
      if (paramRef.current === param) openConversation(param);
      refreshList();
    });
  }, [param, busy]); // eslint-disable-line react-hooks/exhaustive-deps

  const retryLoads = () => {
    refreshList();
    loadOthers();
    if (param) openConversation(param);
  };

  const send = async (body, label) => {
    if (busy) return;
    setNotice(null);
    setDone(null);
    const controller = new AbortController();
    abortRef.current = controller;
    const shown = conv ? conv.id : null;
    setLive({ conversationId: shown, label, spine: EMPTY_SPINE, stoppable: true });
    const patch = (change) => setLive((l) => ({ ...l, ...change }));
    const outcome = await sendTurn({
      body,
      label,
      conversationId: shown,
      drafts,
      start: () => startConversation(datasource ? { datasource_id: datasource } : {}),
      stream: streamTurn,
      reload: getConversation,
      controller,
      held: held.has(shown),
      onStarted: (c) => {
        createdRef.current = c.id;
        setConv(c);
        patch({ conversationId: c.id });
        if (!goneRef.current) window.location.hash = hashFor("chat", c.id);
      },
      onSpine: (spine) => patch({ spine }),
      onWaiting: () => {
        waitingRef.current = true;
        if (goneRef.current) controller.abort();
        patch({ waiting: true });
      },
      onAccepted: () => {
        waitingRef.current = false;
        patch({ waiting: false });
      },
    });
    const { kind, id } = outcome;
    abortRef.current = null;
    waitingRef.current = false;
    if (kind === "stopped" || kind === "ended") held.add(id);
    else held.delete(id);
    setLive(leftOver(outcome, label));
    setDone({ conversationId: id, kind, turn: outcome.turn });
    show(outcome, body);
    focusBox(id);
    refreshList();
  };

  // A starter question from another page is asked once, as soon as the datasources are known.
  useEffect(() => {
    if (starter && datasources && !busy && !param) {
      onStarter();
      send({ text: starter, execute: true }, starter);
    }
  }, [starter, datasources]); // eslint-disable-line react-hooks/exhaustive-deps

  // `pending` names the pressed button, so that it can say what it is doing.
  const act = async (pending, work) => {
    if (busy || !conv) return;
    setNotice(null);
    setDone(null);
    const id = conv.id;
    setLive({ conversationId: id, label: "", spine: EMPTY_SPINE, stoppable: false, pending });
    try {
      const turn = await work(id);
      setConv((cur) => withTurn(cur, id, turn));
      setDone({ conversationId: id, kind: "stored", turn, added: true });
    } catch (e) {
      setNotice({ conversationId: id, fault: thrownFault(e, meta) });
      setDone({ conversationId: id, kind: "refused" });
    } finally {
      setLive(null);
      focusBox(id);
    }
  };

  const remove = async (id) => {
    try {
      await deleteConversation(id);
      drafts.write(id, "");
      if (conv && conv.id === id) window.location.hash = hashFor("chat");
      refreshList();
    } catch (e) {
      setNotice({ conversationId: conv ? conv.id : null, fault: thrownFault(e, meta) });
    }
  };

  const sources = datasources || [];
  const shownId = conv ? conv.id : null;
  const here = liveFor(live, shownId);
  const said = liveFor(notice, shownId);
  const unloaded = loadFault(failed);
  const draftId = param || shownId;
  const draft = useSyncExternalStore(drafts.subscribe, () => drafts.read(draftId));
  const running = here && !here.ended && here.label;
  useEffect(() => {
    if (running) runningRef.current?.scrollIntoView({ block: "start" });
  }, [running]);
  useEffect(() => {
    if (done && done.added && done.conversationId === shownId) {
      transcriptRef.current.lastElementChild?.scrollIntoView({ block: "start" });
    }
  }, [done]); // eslint-disable-line react-hooks/exhaustive-deps
  const chosen = datasourceFor(sources, conv, datasource);
  const loading = Boolean(param) && shownId !== param;
  const empty = !here && !loading && (!conv || conv.turns.length === 0);
  const ask = (text) => send({ text, execute: true }, text);
  const fault = said && (said.ended ? endedFault(said.ended, drafts.holds(draftId, said.ended.text || "")) : said.fault);
  return (
    <div className="chat">
      <ConversationList list={list} currentId={shownId} failed={Boolean(failed.list)} onDelete={remove} />
      <section className="chat-main">
        {unloaded && <Fault fault={unloaded} onRetry={retryLoads} />}
        <p className="visually-hidden" role="status">{statusText(here && !here.ended ? { running: true } : liveFor(done, shownId))}</p>
        <div ref={transcriptRef} className="chat-transcript">
          {conv && conv.turns.map((turn) => (
            <Turn key={turn.index} turn={turn} conversation={conv} tools={tools} busy={busy} meta={meta} calls={calls} results={results}
              pending={here && here.pending && here.pending.turn === turn.index ? here.pending.key : null}
              onPick={(option) => send({ choice: option.id, execute: true }, option.label)}
              onRetry={(ids) => act({ turn: turn.index, key: "retry" }, (id) => retryTurn(id, ids))}
              onResend={ask}
              onTool={(name, args, key) => act({ turn: turn.index, key }, (id) => runTool(id, name, args))} />
          ))}
          {here && here.label && (
            <article ref={runningRef} className="chat-turn" aria-label={here.ended ? "Unfinished" : "Running"}>
              <p className="chat-said">{here.label}</p>
              {here.spine.answer.summary && <p className="answer-text" data-live>{here.spine.answer.summary}</p>}
              {here.waiting
                ? <p className="notice chat-waiting" role="status">The previous question is still running. Yours is sent as soon as it has finished.</p>
                : !(here.ended && here.spine === EMPTY_SPINE) && <Spine spine={here.spine} ended={here.ended} />}
            </article>
          )}
          {empty && <Starters key={chosen ? chosen.id : ""} questions={(chosen && chosen.sample_questions) || []} disabled={busy} onAsk={ask} />}
        </div>
        {fault && <Fault fault={fault} />}
        <Composer boxRef={boxRef} busy={busy} loading={loading} canStop={Boolean(busy && here && here.stoppable)}
          waiting={Boolean(here && here.waiting)} fresh={!conv} datasources={sources}
          chosen={chosen} onDatasource={setDatasource}
          text={draft} onText={(text) => drafts.write(draftId, text)}
          onSend={ask}
          onStop={() => abortRef.current && abortRef.current.abort()} />
      </section>
    </div>
  );
}
