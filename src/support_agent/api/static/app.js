"use strict";

const customer = document.querySelector("#customer");
const newChat = document.querySelector("#new-chat");
const messages = document.querySelector("#messages");
const composer = document.querySelector("#composer");
const message = document.querySelector("#message");
const send = document.querySelector("#send");
const debug = document.querySelector("#debug");
const details = document.querySelector("#details");
const status = document.querySelector("#status");
const memoriesList = document.querySelector("#memories-list");
const memoriesCount = document.querySelector("#memories-count");
const memoriesRefresh = document.querySelector("#memories-refresh");
const memoriesClear = document.querySelector("#memories-clear");
const suggestions = document.querySelectorAll("#suggestions button");

const INTRO =
  "I can help with order status, deliveries, returns, refunds, and questions about the products " +
  "in our catalog. Product and policy answers cite their sources. If the sources don't cover a " +
  "question, I pass it to a human agent instead of guessing.";

let conversationId;
let activeRequest;
let sessionRequest;
let sessionToken;
let picker;
let handoffStream;

function syncControls() {
  message.disabled = send.disabled = Boolean(activeRequest || picker || !sessionToken);
  for (const button of suggestions) button.disabled = message.disabled;
  memoriesRefresh.disabled = Boolean(!sessionToken);
  memoriesClear.disabled = Boolean(!sessionToken || !memoriesList.children.length);
  for (const control of picker?.querySelectorAll("button, input") ?? []) {
    control.disabled = Boolean(activeRequest || !sessionToken);
  }
}

async function loadMemories() {
  memoriesList.replaceChildren();
  memoriesCount.textContent = "0";
  if (!sessionToken) {
    syncControls();
    return;
  }
  try {
    const response = await fetch("/api/me/memories", {
      headers: { "Authorization": "Bearer " + sessionToken },
    });
    if (!response.ok) return;
    const items = await response.json();
    memoriesCount.textContent = String(items.length);
    for (const item of items) {
      const li = document.createElement("li");
      const day = String(item.created_at || "").slice(0, 10);
      const span = document.createElement("span");
      span.textContent = "[" + day + " · " + item.kind + "] " + item.content;
      const del = document.createElement("button");
      del.type = "button";
      del.textContent = "Delete";
      del.addEventListener("click", () => deleteMemory(item.id));
      li.append(span, del);
      memoriesList.append(li);
    }
  } finally {
    syncControls();
  }
}

async function deleteMemory(id) {
  if (!sessionToken) return;
  const response = await fetch("/api/me/memories/" + encodeURIComponent(id), {
    method: "DELETE",
    headers: { "Authorization": "Bearer " + sessionToken },
  });
  if (response.ok) await loadMemories();
}

async function clearAllMemories() {
  if (!sessionToken) return;
  const response = await fetch("/api/me/memories", {
    method: "DELETE",
    headers: { "Authorization": "Bearer " + sessionToken },
  });
  if (response.ok) await loadMemories();
}

async function listenForHumanReplies(convId) {
  if (!sessionToken || handoffStream) return;
  const controller = new AbortController();
  handoffStream = controller;
  try {
    const response = await fetch("/api/conversations/" + encodeURIComponent(convId) + "/events", {
      headers: { "Authorization": "Bearer " + sessionToken },
      signal: controller.signal,
    });
    if (!response.ok || !response.body) return;
    await readEvents(response.body, (event, data) => {
      if (handoffStream !== controller) return;
      if (event === "agent_reply") {
        addMessage("agent human", "[Human agent " + data.agent_id + "] " + data.text);
      } else if (event === "handoff_resolved") {
        addMessage("badge", "Ticket resolved (" + data.label + ")" + (data.hand_back_to_ai ? " · AI assistant resumed" : ""));
      }
      messages.scrollTop = messages.scrollHeight;
    });
  } catch (_) {
    // Stream aborted on resetChat or closed cleanly on resolution.
  } finally {
    if (handoffStream === controller) handoffStream = null;
  }
}

function resetChat() {
  activeRequest?.abort();
  activeRequest = null;
  handoffStream?.abort();
  handoffStream = null;
  picker = null;
  conversationId = crypto.randomUUID();
  messages.replaceChildren();
  addMessage("intro", INTRO);
  details.textContent = status.textContent = message.value = "";
  syncControls();
}

function addMessage(kind, text = "") {
  const bubble = document.createElement("div");
  bubble.className = kind;
  bubble.textContent = text;
  messages.append(bubble);
  return bubble;
}

function addHandoff(reason, text) {
  const card = addMessage("handoff");
  const icon = document.createElement("span");
  icon.className = "icon";
  icon.setAttribute("aria-hidden", "true");
  icon.textContent = "🧑‍💼";
  const title = document.createElement("strong");
  title.textContent = "Passed to a human agent";
  const code = document.createElement("span");
  code.className = "reason";
  code.textContent = reason;
  title.append(code);
  const body = document.createElement("p");
  body.textContent = text;
  card.append(icon, title, body);
  return card;
}

function showTyping() {
  const dots = addMessage("typing");
  dots.setAttribute("aria-label", "Assistant is typing");
  dots.append(...Array.from({ length: 3 }, () => document.createElement("span")));
  return dots;
}

function attachFeedbackBar(bubble, messageId, traceId) {
  const bar = document.createElement("div");
  bar.className = "feedback-bar";
  const up = document.createElement("button");
  up.type = "button";
  up.textContent = "👍";
  up.title = "Helpful";
  const down = document.createElement("button");
  down.type = "button";
  down.textContent = "👎";
  down.title = "Not helpful";
  const sendFb = async (rating) => {
    if (!sessionToken) return;
    const reason = rating === "down" ? (window.prompt("Optional: what was wrong?") || null) : null;
    up.disabled = down.disabled = true;
    await fetch("/api/feedback", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Authorization": "Bearer " + sessionToken,
      },
      body: JSON.stringify({
        message_id: messageId,
        conversation_id: conversationId,
        rating,
        reason,
        trace_id: traceId,
      }),
    }).catch(() => {});
    bar.textContent = rating === "up" ? "Thanks for the feedback 👍" : "Feedback recorded 👎";
  };
  up.addEventListener("click", () => sendFb("up"));
  down.addEventListener("click", () => sendFb("down"));
  bar.append(up, down);
  bubble.append(bar);
}

function renderCitations(bubble, answer, citations) {
  const headings = new Map(citations.map(({ n, heading_path }) => [String(n), heading_path]));
  bubble.replaceChildren();
  for (const part of answer.split(/(\[\d+\])/)) {
    const heading = /^\[(\d+)\]$/.exec(part);
    if (heading && headings.has(heading[1])) {
      const chip = document.createElement("span");
      chip.className = "citation";
      chip.textContent = part;
      chip.tabIndex = 0;
      chip.title = headings.get(heading[1]);
      chip.setAttribute("aria-label", heading[0] + " " + chip.title);
      bubble.append(chip);
    } else {
      bubble.append(document.createTextNode(part));
    }
  }
  if (!citations.length) return;
  const sources = document.createElement("ol");
  sources.className = "sources";
  sources.setAttribute("aria-label", "Sources");
  for (const { n, heading_path } of citations) {
    const item = document.createElement("li");
    const label = document.createElement("b");
    label.textContent = "[" + n + "]";
    item.append(label, document.createTextNode(heading_path));
    sources.append(item);
  }
  bubble.append(sources);
}

function showPicker(orders, allowManualEntry = false, promptText = "") {
  picker = addMessage("picker");
  const prompt = document.createElement("p");
  prompt.textContent = promptText || "Which order is this about?";
  picker.append(prompt);
  for (const order of orders) {
    const label = [
      order.order_id, order.order_date, order.status,
      order.total + " " + order.currency, order.item_names.join(", "),
    ].join(" · ");
    addChoice(order.order_id, label);
  }
  if (allowManualEntry) {
    const form = document.createElement("form");
    form.className = "picker-manual";
    const input = document.createElement("input");
    input.type = "text";
    input.placeholder = "Or enter order ID (e.g. ORD-000001)";
    input.maxLength = 128;
    input.setAttribute("aria-label", "Order ID");
    const submit = document.createElement("button");
    submit.type = "submit";
    submit.textContent = "Use order ID";
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      const value = input.value.trim();
      if (value) run("resume", { value });
    });
    form.append(input, submit);
    picker.append(form);
  }
  addChoice("none", "None of these");
  syncControls();
}

function showStatusCheck(data) {
  picker = addMessage("picker");
  const prompt = document.createElement("p");
  prompt.textContent = data.prompt || ("Order " + data.order_id + " is " + data.status + ".");
  picker.append(prompt);
  addChoice("another", "Choose another order");
  addChoice("this_order", "Yes, this order");
  syncControls();
}

function showConfirm(data) {
  picker = addMessage("picker");
  const prompt = document.createElement("p");
  const items = (data.items || []).map((item) => item.quantity + " x " + item.name).join(", ");
  prompt.textContent = "Order " + data.order_id + " can be returned" + (items ? ": " + items : "")
    + ". Do you want me to start a refund request?";
  picker.append(prompt);
  addChoice("confirm", "Yes, start the refund request");
  addChoice("decline", "No, not now");
  syncControls();
}

function addChoice(value, label) {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = label;
  button.addEventListener("click", () => run("resume", { value }));
  picker.append(button);
}

async function readEvents(body, handle) {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let separator;
      while ((separator = /\r?\n\r?\n/.exec(buffer))) {
        const frame = buffer.slice(0, separator.index).split(/\r?\n/);
        buffer = buffer.slice(separator.index + separator[0].length);
        const event = frame.find((line) => line.startsWith("event: "));
        const data = frame.filter((line) => line.startsWith("data: "));
        if (event && data.length) {
          handle(event.slice(7), JSON.parse(data.map((line) => line.slice(6)).join("\n")));
        }
      }
    }
  } finally {
    await reader.cancel();
    reader.releaseLock();
  }
}

async function requestError(response) {
  const error = await response.json().catch(() => ({}));
  return new Error(typeof error.detail === "string" ? error.detail : "Invalid request.");
}

async function issueSession(customerId, signal) {
  const response = await fetch("/api/session", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ customer_id: customerId }),
    signal,
  });
  if (!response.ok) throw await requestError(response);
  return (await response.json()).token;
}

async function selectCustomer() {
  sessionRequest?.abort();
  sessionToken = null;
  resetChat();
  if (!customer.value) return;
  const request = new AbortController();
  sessionRequest = request;
  try {
    const token = await issueSession(customer.value, request.signal);
    if (sessionRequest === request) {
      sessionToken = token;
      await loadMemories();
    }
  } catch (error) {
    if (sessionRequest === request) status.textContent = error.message;
  } finally {
    if (sessionRequest === request) {
      sessionRequest = null;
      syncControls();
    }
  }
}

async function run(endpoint, payload) {
  if (activeRequest || !sessionToken) return;
  const request = new AbortController();
  activeRequest = request;
  status.textContent = "";
  syncControls();
  let bubble;
  let answer = "";
  let complete = false;
  let typing = showTyping();
  messages.scrollTop = messages.scrollHeight;
  const stopTyping = () => {
    typing?.remove();
    typing = null;
  };
  try {
    const body = JSON.stringify({ conversation_id: conversationId, ...payload });
    const sendTurn = (token) => fetch("/api/" + endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/json", "Authorization": "Bearer " + token },
      body,
      signal: request.signal,
    });
    let response = await sendTurn(sessionToken);
    if (activeRequest !== request) return;
    if (response.status === 401) {
      const token = await issueSession(customer.value, request.signal);
      if (activeRequest !== request) return;
      sessionToken = token;
      response = await sendTurn(token);
    }
    if (activeRequest !== request) return;
    if (!response.ok) throw await requestError(response);
    if (endpoint === "resume") {
      picker.remove();
      picker = null;
    }
    await readEvents(response.body, (event, data) => {
      if (activeRequest !== request) return;
      if (event === "meta") {
        const check = data.own_order ? " · checked against your order" : "";
        const badge = addMessage("badge", "Path " + data.path + " · " + data.intent.replaceAll("_", " ") + check);
        badge.dataset.path = data.path;
        if (typing) messages.append(typing);
      } else {
        stopTyping();
      }
      if (event === "token") {
        bubble ??= addMessage("agent");
        answer += data.text;
        bubble.textContent = answer;
      } else if (event === "citations" && bubble) {
        renderCitations(bubble, answer, data);
      } else if (event === "interrupt" && data.type === "order_picker") {
        showPicker(data.orders, Boolean(data.allow_manual_entry), data.prompt || "");
      } else if (event === "interrupt" && data.type === "order_status_check") {
        showStatusCheck(data);
      } else if (event === "interrupt" && data.type === "refund_confirm") {
        showConfirm(data);
      } else if (event === "error") {
        addMessage("error", "The request failed (" + data.error_type + ").");
      } else if (event === "handoff") {
        addHandoff(data.reason, data.message);
        complete = true;
        listenForHumanReplies(conversationId);
      } else if (event === "done") {
        details.textContent = JSON.stringify({ gate: data.gate, trace: data.trace }, null, 2);
        if (bubble) attachFeedbackBar(bubble, crypto.randomUUID(), data.trace_id || null);
        complete = true;
      }
      messages.scrollTop = messages.scrollHeight;
    });
    if (!complete) throw new Error("The chat stream closed early.");
  } catch (error) {
    if (activeRequest === request) status.textContent = error.message;
  } finally {
    stopTyping();
    if (activeRequest === request) {
      activeRequest = null;
      syncControls();
      if (!message.disabled) message.focus();
    }
  }
}

function sendMessage(text) {
  if (!text || activeRequest || picker || !sessionToken) return;
  addMessage("user", text);
  message.value = "";
  run("chat", { message: text });
}

composer.addEventListener("submit", (event) => {
  event.preventDefault();
  sendMessage(message.value.trim());
});
for (const button of suggestions) {
  button.addEventListener("click", () => sendMessage(button.dataset.question));
}
customer.addEventListener("change", selectCustomer);
newChat.addEventListener("click", () => sessionToken ? resetChat() : selectCustomer());
debug.addEventListener("change", () => { details.hidden = !debug.checked; });
memoriesRefresh.addEventListener("click", loadMemories);
memoriesClear.addEventListener("click", clearAllMemories);

async function loadCustomers() {
  try {
    const response = await fetch("/api/customers");
    if (!response.ok) throw new Error("Could not load demo customers.");
    for (const item of await response.json()) {
      customer.add(new Option(item.name + " (" + item.customer_id + ")", item.customer_id));
    }
    if (!customer.value) throw new Error("No demo customers found.");
    customer.disabled = newChat.disabled = false;
    await selectCustomer();
  } catch (error) {
    status.textContent = error.message;
  }
}

loadCustomers();
