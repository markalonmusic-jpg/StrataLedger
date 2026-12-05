/* The one way a page talks to Python (plan 3A): api.call("area.action", params).

   Resolves with the action's data, or rejects with an ApiError {code, message}; the message is the app's own
   sentence, so a page shows it as is and writes no error text of its own. Every call carries a new request id:
   a writing action repeated with the same id returns the first result, and for a long call the id is its task_id.

   Transports: the desktop pywebview bridge (one method, `call`; no network port) or, under the test-only HTTP
   adapter and later the hosted edition, a POST to /api/call on the page's own origin. Progress of long calls comes
   through one shared hook, window.__apiEvent, the only function Python calls in the page. */
(function () {
  "use strict";

  function ApiError(code, message) {
    this.name = "ApiError";
    this.code = code;
    this.message = message;
  }
  ApiError.prototype = Object.create(Error.prototype);
  ApiError.prototype.constructor = ApiError;

  var NO_ANSWER = "The app did not answer. Restart it if this keeps happening.";
  var listeners = {};

  function newRequestId() {
    if (window.crypto && window.crypto.randomUUID) {
      return window.crypto.randomUUID().replace(/-/g, "");
    }
    var bytes = new Uint8Array(16);
    window.crypto.getRandomValues(bytes);
    return Array.prototype.map.call(bytes, function (b) { return ("0" + b.toString(16)).slice(-2); }).join("");
  }

  function bridge() {
    return window.pywebview && window.pywebview.api && window.pywebview.api.call;
  }

  /* Inside WebView2 pywebview adds its bridge after the page loads: wait for it, never fall back to HTTP. */
  var bridgeReady = new Promise(function (resolve) {
    if (bridge() || !(window.chrome && window.chrome.webview)) {
      resolve();
      return;
    }
    window.addEventListener("pywebviewready", function () { resolve(); }, { once: true });
  });

  function send(action, params, requestId) {
    if (window.chrome && window.chrome.webview) {
      return bridgeReady.then(function () { return window.pywebview.api.call(action, params, requestId); });
    }
    return fetch("/api/call", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: action, params: params, request_id: requestId })
    }).then(function (response) { return response.json(); });
  }

  function settle(envelope) {
    if (envelope && envelope.ok === true) {
      return envelope.data;
    }
    var error = (envelope && envelope.error) || {};
    throw new ApiError(error.code || "internal", error.message || NO_ANSWER);
  }

  function call(action, params, options) {
    var requestId = (options && options.requestId) || newRequestId();
    var task = options && options.onProgress;
    if (task) {
      listeners[requestId] = task;
    }
    var done = function () { delete listeners[requestId]; };
    return Promise.resolve()
      .then(function () { return send(action, params || {}, requestId); })
      .then(function (envelope) { done(); return settle(envelope); },
            function (failure) {
              done();
              if (failure instanceof ApiError) { throw failure; }
              throw new ApiError("internal", NO_ANSWER);
            });
  }

  /* Over HTTP Python cannot call the page, so progress is fetched while a long call runs. */
  var polling = false;
  function pollEvents() {
    if (bridge() || polling || !Object.keys(listeners).length) { return; }
    polling = true;
    fetch("/api/events")
      .then(function (response) { return response.json(); })
      .then(function (events) { (events || []).forEach(window.__apiEvent); })
      .catch(function () {})
      .then(function () { polling = false; setTimeout(pollEvents, 250); });
  }

  /* A long call: returns {taskId, result, cancel()}; onProgress gets {done, total, text}. */
  function start(action, params, onProgress) {
    var taskId = newRequestId();
    var result = call(action, params, { requestId: taskId, onProgress: onProgress || function () {} });
    pollEvents();
    return {
      taskId: taskId,
      result: result,
      cancel: function () { return call("task.cancel", { task_id: taskId }); }
    };
  }

  window.__apiEvent = function (event) {
    if (event && event.type === "progress" && listeners[event.task_id]) {
      listeners[event.task_id]({ done: event.done, total: event.total, text: event.text });
    }
  };

  window.api = Object.freeze({ call: call, start: start, ApiError: ApiError });
})();
