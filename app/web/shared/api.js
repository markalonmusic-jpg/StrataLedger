/* The one way a page talks to Python (plan 3A): api.call("area.action", params).

   Resolves with the action's result, or rejects with an api.ApiError in the contract's error shape
   (docs/contracts/reports.md section 9): {kind, message, field, problems, ref}, plus current_version on a conflict.
   The page picks its shared component by `kind` and shows `message` as is; it writes no error text of its own.

   Request ids: a writing action repeated with the same id returns the first result, and for a long call the id is
   its task_id. Each call gets a new id unless the caller passes one: api.call(name, params, {requestId}).
   A form must keep one id per submission, so a double click or a retry never writes twice (3.1-D's form helper).

   Every call settles. With no answer within 30 s it rejects with kind "unavailable"; a long call (api.start) waits
   while its progress keeps arriving within 30 s, and can be cancelled.

   Transports: the desktop pywebview bridge (one method, `call`; no network port) or, under the test-only HTTP
   adapter and later the hosted edition, a POST to /api/call on the page's own origin. Progress of long calls comes
   through one shared hook, window.__apiEvent, the only function Python calls in the page. */
(function () {
  "use strict";

  var TIMEOUT_MS = 30000;
  var NO_ANSWER = "The app did not answer. Restart it if this keeps happening.";
  var TIMED_OUT = "The app did not answer in time. Try again, and restart the app if this keeps happening.";

  function ApiError(error) {
    this.name = "ApiError";
    this.kind = error.kind || "unavailable";
    this.message = error.message || NO_ANSWER;
    this.field = error.field === undefined ? null : error.field;
    this.problems = error.problems || [];
    this.ref = error.ref === undefined ? null : error.ref;
    if (error.current_version !== undefined) {
      this.current_version = error.current_version;
    }
  }
  ApiError.prototype = Object.create(Error.prototype);
  ApiError.prototype.constructor = ApiError;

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
      return envelope.result;
    }
    throw new ApiError((envelope && envelope.error) || {});
  }

  function call(action, params, options) {
    var requestId = (options && options.requestId) || newRequestId();
    var onProgress = options && options.onProgress;
    return new Promise(function (resolve, reject) {
      var timer = null;
      var finished = false;

      function finish() {
        finished = true;
        clearTimeout(timer);
        delete listeners[requestId];
      }

      function arm() {
        clearTimeout(timer);
        timer = setTimeout(function () {
          if (finished) { return; }
          finish();
          reject(new ApiError({ kind: "unavailable", message: TIMED_OUT }));
        }, TIMEOUT_MS);
      }

      if (onProgress) {
        listeners[requestId] = function (progress) {
          if (finished) { return; }
          arm();                                 /* progress within 30 s keeps a long call waiting */
          onProgress(progress);
        };
      }
      arm();
      Promise.resolve()
        .then(function () { return send(action, params || {}, requestId); })
        .then(function (envelope) {
          if (finished) { return; }              /* a late answer after the timeout is ignored */
          finish();
          try { resolve(settle(envelope)); } catch (error) { reject(error); }
        }, function (failure) {
          if (finished) { return; }
          finish();
          reject(failure instanceof ApiError ? failure : new ApiError({ kind: "unavailable", message: NO_ANSWER }));
        });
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
