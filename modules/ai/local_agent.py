"""Reading through the coding agent installed on this computer, with the person's own sign-in (build prompt 11).

    ClaudeCodeReader(model)   Claude Code in print mode, behind the ReaderProvider port

Codex is in codex_agent.py under its own rule (see "Codex" below). The rule this keeps (prompt 11): the reader only
reads, so the agent runs
with NO TOOLS AT ALL: no shell, no file reads or writes, no web, no MCP servers, no hooks, no settings files, no
memory files. The document is not left for the agent to open: it goes in on stdin as a content block, the same
`document` / `image` block the Claude API adapter sends, so no file tool is ever needed.

Each call (local_run.py, injected so tests start no process):
* runs `claude` once, non-interactively, in a NEW EMPTY temporary folder that holds only a copy of the document and
  is deleted afterwards, failure or not (never the repo, the home folder or the company folder);
* with an allow-listed environment: ANTHROPIC_API_KEY, OPENAI_API_KEY and every other variable not on the list are
  left out, so the tool uses the person's own sign-in and nothing else;
* with a 120-second limit (planning figure), after which the process is killed and the read is refused with
  LOCAL_TIMED_OUT.
The instruction and the reply schema are the Claude adapter's own (claude.py: CLAUDE_INSTRUCTIONS, the reply guide,
the small schema), and the reply is mapped back and goes through the same validator, with its one retry. The reply
is plain JSON with the schema as text (CLAUDE_SCHEMA_TEXT), not `--json-schema`: the docs say that output appears
"after the agent completes its workflow" and do not say whether it needs a tool that the tools-off flags remove, so
the plain form (the Claude adapter's own fallback form) is the default. Build prompt 14: `json_schema=True` (the
smoke tool's --cc-json-schema, opt-in) sends it through --json-schema with every tools-off flag kept and reads
`structured_output`; neither the docs nor `claude --help` say it needs a tool. A plain reply holding exactly one
JSON object (alone, in one fence, or with one short line of prose around it) is taken (reply_text.one_object); any
other reply goes to the validator, whose "not JSON" reason names its shape only. Usage: the tokens the tool reports
in its result line (input, cache creation and cache read counted as input); the cost is computed at the price
table's API price for the model (ports.API_PROVIDER), so the caps work the same way.

Claude Code: documentation read 2026-12-02; version found on this computer: 2.1.332 (`claude --version`), flags
checked against `claude --help` on this computer the same day.
    https://code.claude.com/docs/en/cli-reference   https://code.claude.com/docs/en/headless
    https://code.claude.com/docs/en/env-vars        https://code.claude.com/docs/en/memory
    https://code.claude.com/docs/en/agent-sdk/streaming-vs-single-mode   (the stdin message shape)
The flags that turn every tool off, and why each is needed:
    -p                                   print mode: one non-interactive run, then exit
    --tools ""                           "Use "" to disable all" built-in tools (Bash, Read, Edit, Write, WebFetch...)
    --disallowedTools *                  "* removes every tool", MCP tools included (--tools does not touch MCP)
    --strict-mcp-config --mcp-config {"mcpServers":{}}
                                         skip every configured MCP server (.mcp.json, ~/.claude.json, plugins) and
                                         load only those passed: none
    --restricted                         ignores user, project and local settings files (so none of their hooks,
                                         permissions or plugins); removes the command-running tools and WebFetch
    --safe-mode                          all customizations off: CLAUDE.md, skills, installed plugins, hooks, MCP
                                         servers, custom commands and agents, output styles
    --disable-slash-commands             no skills or commands
    --permission-mode dontAsk            "denies every call that would otherwise prompt"
    --permission-prompts none            nobody answers a prompt: anything that would prompt is denied
    --max-turns 1                        one model turn: no tool loop even if a tool were somehow left
    --no-session-persistence             nothing of the read is saved to disk as a session
    --no-chrome                          Claude in Chrome off
    --system-prompt <text>               replaces the whole default prompt (its tool guidance included)
    --model <id>                         the read model or the fallback model (prompt 10 rule)
    --input-format stream-json --output-format stream-json --verbose
                                         the document in as a content block on stdin; one JSON line per event out,
                                         the last a `result` line with usage (stream-json output needs --verbose)
    environment CLAUDE_CODE_DISABLE_CLAUDE_MDS=1, CLAUDE_CODE_DISABLE_AUTO_MEMORY=1
                                         no CLAUDE.md or memory file, auto memory off
Not used: --bare (it never reads the OAuth sign-in, so it would need an API key) and --fallback-model (Claude Code's
own switch when a model is busy, not the prompt 10 rule). Admin-managed (policy) settings and their hooks still apply:
nothing on the command line turns them off, and on a home computer there are none.

Codex (codex-cli 0.173.0-alpha.4.1 found on this computer, inside the ChatGPT VS Code extension, not on the PATH;
`codex exec --help` and `codex features list` read 2026-12-02; docs at https://learn.chatgpt.com/docs/non-interactive-mode,
.../config-file/config-reference, .../sandboxing, read 2026-12-02): it cannot meet this rule. There is no
documented switch that turns every tool off: tools are separate feature flags, most on by default, unified_exec
cannot be turned off, the docs name no way to turn off apply_patch or the plan tool, and the read-only sandbox still
lets a command read files. Build prompt 13 (owner 12/02 12:55 PM, "Offer it anyway, with a warning") gave Codex its
own rule: everything that can be turned off is, the rest is read-only, and the Admin ticks a warning first
(codex_agent.py, providers.choice_warnings).
"""
import json
import re
from dataclasses import dataclass

from modules.ai import local_run
from modules.ai.banklines import category_from_reply, lookup_schema, merchant_name
from modules.ai.claude import _file_block, claude_reply_schema, map_reply, reply_guide
from modules.ai.fields import DOCUMENT_TYPES
from modules.ai.https import DECLINED, NO_REPLY, TOO_LONG, count, model_id, require_file
from modules.ai.instructions import (CLAUDE_INSTRUCTIONS, CLAUDE_SCHEMA_TEXT, LOOKUP_INSTRUCTIONS,
                                     STATEMENT_TEXT_NOTE, TYPE_HINT_TEXT, statement_text)
from modules.ai.ports import FOUND_NOT_SIGNED_IN, FOUND_SIGNED_IN, NOT_FOUND, tools_unread
from modules.ai.provider import CutOffError, ProviderError, ProviderReply, ReaderProvider, transcript_text
from modules.ai.reply_text import one_object

COMMAND = "claude"
TIME_LIMIT_SECONDS = 120              # planning figure (prompt 11, Part A item 5)
STATUS_TIME_LIMIT_SECONDS = 20        # --version and auth status: no model call
NO_MCP = json.dumps({"mcpServers": {}}, separators=(",", ":"))
TOOLS_OFF = ("--tools", "", "--disallowedTools", "*", "--strict-mcp-config", "--mcp-config", NO_MCP, "--restricted",
             "--safe-mode", "--disable-slash-commands", "--permission-mode", "dontAsk", "--permission-prompts", "none",
             "--max-turns", "1", "--no-session-persistence", "--no-chrome")
STREAM = ("--input-format", "stream-json", "--output-format", "stream-json", "--verbose")
CHILD_ENVIRONMENT = {"CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1", "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"}

LOCAL_NOT_FOUND = "Claude Code was not found on this computer. Install it here, or choose another AI provider on " \
                  "the AI settings page."
LOCAL_NOT_SIGNED_IN = "Claude Code on this computer is not signed in. Sign in to Claude Code, then try again."
LOCAL_TIMED_OUT = "Claude Code did not finish within 120 seconds, so the read was stopped."
LOCAL_FAILED = "Claude Code on this computer could not read the file. Try again later."
_VERSION = re.compile(r"\b(\d+\.\d+\.\d+[0-9A-Za-z.\-]*)")
LISTS_TOOLS = ("codex_local",)        # agents whose answer is good only with a readable list of tools still on


# --- Detection (build prompt 11, Part B) -----------------------------------------------------------------------------

@dataclass(frozen=True)
class Detection:
    """What this computer has: one of ports.FOUND_SIGNED_IN, FOUND_NOT_SIGNED_IN, NOT_FOUND, and the version found.
    Nothing else of the tool's answers is kept (the status command also names the account). `still_on` (Codex only,
    build prompt 13): the feature flags still on with every lock applied, for the warning's details. `path` (Codex
    only, build prompt 18): the full path that was run, stored with the Admin's tick."""
    status: str
    version: str = ""
    still_on: tuple = ()
    path: str = ""


def detect(*, runner=local_run.run, folder=local_run.empty_folder, environment=local_run.child_environment,
           find=local_run.find_command):
    """Claude Code on this computer, from its own commands only (no model call): the command on the PATH (or in its
    native-install folder), `claude --version`, and `claude auth status --json` ("loggedIn"). Run like a read: in an
    empty folder, with the same allow-listed environment, so an API key variable cannot make it look signed in."""
    command = find(COMMAND)
    if not command:
        return Detection(NOT_FOUND)
    env = environment(CHILD_ENVIRONMENT)
    with folder(None, None) as (where, _):
        try:
            code, out = runner([command, "--version"], where, env, b"", STATUS_TIME_LIMIT_SECONDS)
        except (local_run.LocalTimeout, OSError):
            return Detection(NOT_FOUND)
        found = _VERSION.search((out or b"").decode("utf-8", "replace")) if code == 0 else None
        if found is None:
            return Detection(NOT_FOUND)
        try:
            code, out = runner([command, "auth", "status", "--json"], where, env, b"", STATUS_TIME_LIMIT_SECONDS)
        except (local_run.LocalTimeout, OSError):
            return Detection(FOUND_NOT_SIGNED_IN, found.group(1))
    try:
        status = json.loads((out or b"").decode("utf-8", "replace"))
    except ValueError:
        status = None
    signed_in = code == 0 and isinstance(status, dict) and status.get("loggedIn") is True
    return Detection(FOUND_SIGNED_IN if signed_in else FOUND_NOT_SIGNED_IN, found.group(1))


class ThisComputer:
    """The local_agents port (ports.AiPorts.local_agents): what THIS computer has. The provider choice is stored with
    the company, but the answer comes from here, so a company file opened on a computer without the tool gets
    "Not found" and the gate makes no call. Each agent is asked separately (Claude Code, and Codex from build prompt
    13). Only a fully good answer is kept for this run of the app: signed in, and for Codex also a readable,
    non-empty list of tools still on (build prompt 17). Any other answer is asked again on the next status call, so
    signing in or fixing Codex needs no restart; the status commands make no model call, so asking again is cheap.
    `detector` alone is Claude Code's only.

    When agents are checked (build prompt 16, Part B): the app builds its port with `at_app_start()`, which detects
    every agent at once; the AI settings page will call `refresh()`, which forgets the kept answers for Claude Code
    and Codex and detects them again, so an Admin who updates Codex during a session can re-check without
    restarting. A changed list of Codex tools still on then clears the Admin's tick at the next read (gate, prompt
    15). The page's button is a view, for the design lane later. Nothing calls `at_app_start()` yet: the step that
    connects the AI to the app (after the services-only boundary) builds the port with it (build prompt 17, Q2)."""

    @classmethod
    def at_app_start(cls, detector=None, *, detectors=None, installs=None, lists=None):
        computer = cls(detector, detectors=detectors, installs=installs, lists=lists)
        computer.check_all()
        return computer

    def __init__(self, detector=None, *, detectors=None, installs=None, lists=None):
        """`installs` and `lists` (build prompt 18): provider code -> the version check run before every read, and
        -> the tool-list re-read for a path. By default Codex's (codex_agent.check_install, read_still_on) when the
        detectors are the default ones; none otherwise, so an agent without a check is not found at read time."""
        if detectors is None:
            if detector is not None:
                detectors = {"claude_code_local": detector}
            else:
                from modules.ai import codex_agent
                detectors = {"claude_code_local": detect, "codex_local": codex_agent.detect}
                installs = {"codex_local": codex_agent.check_install} if installs is None else installs
                lists = {"codex_local": codex_agent.read_still_on} if lists is None else lists
        self._detectors = dict(detectors)
        self._installs, self._lists = dict(installs or {}), dict(lists or {})
        self._signed_in = {}
        self._checked = {}

    def status(self, provider):
        return self.detection(provider).status

    def still_on(self, provider):
        """The tools still on that this computer's agent reports (Codex; build prompt 15, Part B)."""
        return self.detection(provider).still_on

    def detection(self, provider):
        if provider not in self._detectors:
            return Detection(NOT_FOUND)
        if provider in self._signed_in:
            return self._signed_in[provider]
        found = self._detectors[provider]()
        if found.status == FOUND_SIGNED_IN and not (provider in LISTS_TOOLS and tools_unread(found.still_on)):
            self._signed_in[provider] = found
        return found

    def check_install(self, provider):
        """`--version` now, before a read (build prompt 18): CodexInstall or None. Never kept for the session: the
        path it ran is remembered for the read that follows, and a failed check forgets any earlier one."""
        self._checked.pop(provider, None)
        install = self._installs[provider]() if provider in self._installs else None
        if install is not None:
            self._checked[provider] = install.path
        return install

    def read_still_on(self, provider, path):
        """The tools still on for the agent at `path`, read now (build prompt 18); ("unknown",) with no way to read."""
        return self._lists[provider](path) if provider in self._lists else ("unknown",)

    def checked_path(self, provider):
        """The path the last check_install ran, for the read (never a path found earlier); None when it failed."""
        return self._checked.get(provider)

    def check_all(self):
        """Every agent's answer now, provider code -> Detection (a kept signed-in answer is not asked again)."""
        return {provider: self.detection(provider) for provider in self._detectors}

    def refresh(self):
        """Forget the kept answers and detect every agent again; returns check_all()'s answers for the page."""
        self._signed_in.clear()
        return self.check_all()


class ClaudeCodeReader(ReaderProvider):
    """`key_source` is ignored: no key is used or passed; the person's own Claude Code sign-in reads the file."""

    def __init__(self, model, key_source=None, *, command=None, runner=local_run.run, folder=local_run.empty_folder,
                 environment=local_run.child_environment, find=local_run.find_command,
                 time_limit=TIME_LIMIT_SECONDS, json_schema=False):
        if model_id(model) is None:
            raise ValueError("A model id is letters, digits, dot, dash and underscore")
        self._model = model_id(model)
        self._command, self._find = command, find
        self._runner, self._folder, self._environment = runner, folder, environment
        self._time_limit = time_limit
        self._json_schema = bool(json_schema)           # opt-in: the smoke tool's --cc-json-schema (prompt 14)

    def __repr__(self):
        return f"ClaudeCodeReader(model={self._model!r})"

    def command_line(self, system_text, json_schema=None):
        """The argv for one call, without the document (it goes on stdin). With `json_schema` (the opt-in, build
        prompt 14) the reply schema goes through Claude Code's own --json-schema; every tools-off flag stays."""
        command = self._command or self._find(COMMAND)
        if not command:
            raise ProviderError(LOCAL_NOT_FOUND)
        schema = ("--json-schema", json.dumps(json_schema, separators=(",", ":"))) if json_schema is not None else ()
        return [command, "-p", *STREAM, "--model", self._model, "--system-prompt", system_text, *schema, *TOOLS_OFF]

    def build_message(self, content):
        """The one stdin line: a user message with the content blocks (the SDK's streaming-input shape)."""
        message = {"type": "user", "message": {"role": "user", "content": content}, "parent_tool_use_id": None}
        return (json.dumps(message, separators=(",", ":")) + "\n").encode("utf-8")

    def read_document(self, schema, file_bytes, mime_type, type_hint, retry_note=None):
        text = None if type_hint is None else TYPE_HINT_TEXT.format(label=DOCUMENT_TYPES[type_hint].label.lower())
        block = _file_block(require_file(file_bytes), mime_type)
        return self._read(schema, [block], text, retry_note, file_bytes, mime_type)

    def read_statement_part(self, schema, file_bytes, mime_type, pages, retry_note=None, page_text=None):
        if page_text is not None:                      # a statement part's text, pulled out on this computer
            content = [{"type": "text", "text": STATEMENT_TEXT_NOTE}, {"type": "text", "text": page_text}]
        else:
            content = [_file_block(require_file(file_bytes), mime_type)]
        return self._read(schema, content, statement_text(pages), retry_note, file_bytes, mime_type)

    def categorize_merchant(self, name):
        """(category, tokens in, tokens out) from model knowledge only: no tools, so no web search."""
        system = LOOKUP_INSTRUCTIONS + "\n\n" + CLAUDE_SCHEMA_TEXT + json.dumps(lookup_schema(), separators=(",", ":"))
        reply = self._call(system, [{"type": "text", "text": merchant_name(name)}], None, None)
        return category_from_reply(reply.text), reply.input_tokens, reply.output_tokens

    def chat_round(self, instructions, turns):
        """One chat round (build prompt 19, Part B): the instruction as the system prompt, the turns as one text
        message on stdin, every tools-off flag as for a read, in a new empty folder; the reply is plain JSON."""
        return self._call(instructions, [{"type": "text", "text": transcript_text(turns)}], None, None)

    def _read(self, schema, content, text, retry_note, file_bytes, mime_type):
        small = claude_reply_schema(schema)
        parts = [CLAUDE_INSTRUCTIONS, reply_guide(schema)]
        if not self._json_schema:                      # the schema as text, unless --json-schema carries it
            parts.append(CLAUDE_SCHEMA_TEXT + json.dumps(small, separators=(",", ":")))
        content = list(content) + ([{"type": "text", "text": text}] if text else []) \
            + ([{"type": "text", "text": retry_note}] if retry_note else [])
        reply = self._call("\n\n".join(parts), content, file_bytes, mime_type,
                           small if self._json_schema else None)
        return ProviderReply(map_reply(reply.text), reply.input_tokens, reply.output_tokens)

    def _call(self, system, content, file_bytes, mime_type, json_schema=None):
        argv = self.command_line(system, json_schema)
        stdin = self.build_message(content)
        with self._folder(mime_type, file_bytes) as (folder, _document):
            try:
                code, out = self._runner(argv, folder, self._environment(CHILD_ENVIRONMENT), stdin,
                                         self._time_limit)
            except local_run.LocalTimeout:
                raise ProviderError(LOCAL_TIMED_OUT) from None
            except OSError:
                raise ProviderError(LOCAL_FAILED) from None
        return parse_output(code, out)


def _events(out):
    for line in (out or b"").decode("utf-8", "replace").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            yield event


def parse_output(code, out):
    """The tool's stdout (stream-json lines) as a ProviderReply, or a ProviderError with a fixed sentence. Only the
    last `result` line and the last assistant message's stop reason are read; nothing of the output is kept."""
    result, stop = None, None
    for event in _events(out):
        if event.get("type") == "result":
            result = event
        elif event.get("type") == "assistant" and isinstance(event.get("message"), dict):
            stop = event["message"].get("stop_reason") or stop
    if result is None:
        raise ProviderError(LOCAL_FAILED if code else NO_REPLY)
    tokens = _tokens(result)
    stop = result.get("stop_reason") or stop
    if stop == "max_tokens":
        raise CutOffError(TOO_LONG, *tokens)
    if stop == "refusal":
        raise ProviderError(DECLINED)
    if code or result.get("is_error") or result.get("subtype") != "success":
        raise ProviderError(LOCAL_FAILED)
    structured = result.get("structured_output")
    if isinstance(structured, dict):                 # --json-schema: the validated object (opt-in, prompt 14)
        return ProviderReply(json.dumps(structured), *tokens)
    text = result.get("result")
    if not isinstance(text, str):
        raise ProviderError(NO_REPLY)
    # Exactly one JSON object, alone, in one fence or with one short line of prose around it, is taken (prompt 14);
    # anything else goes on as it came, and the validator says "not JSON" with its shape (empty, two objects, ...).
    return ProviderReply(one_object(text) or text, *tokens)


def _tokens(result):
    usage = result.get("usage") if isinstance(result.get("usage"), dict) else {}
    tokens_in = (count(usage.get("input_tokens")) + count(usage.get("cache_creation_input_tokens"))
                 + count(usage.get("cache_read_input_tokens")))
    return tokens_in, count(usage.get("output_tokens"))
