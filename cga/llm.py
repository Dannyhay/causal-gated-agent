"""LLM backends behind one normalised interface. Standard library only (urllib), no SDKs.

Conversation turns (normalised):
    {"role": "user", "text": str}
    {"role": "assistant", "text": str, "tool_calls": [{"id", "name", "input"}]}
    {"role": "tool", "results": [{"id", "name", "content": str}]}
Backend.chat(system, turns, tools) -> {"text": str, "tool_calls": [...], "raw_usage": {...}}
tools use the Anthropic shape: {"name", "description", "input_schema"}.
"""
import json
import os
import time
import urllib.error
import urllib.request


class LLMError(RuntimeError):
    """An HTTP error from a backend, carrying the server's own explanation."""


def post(url, headers, body, timeout, retries=2):
    """POST JSON and return the parsed response. On an HTTP error, raise LLMError with the response body,
    which is where the API says what was wrong. Retries 429 and 5xx once or twice."""
    data = json.dumps(body).encode()
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, data=data, method="POST", headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:4000]
            if e.code in (408, 429, 500, 502, 503, 529) and attempt < retries:
                time.sleep(2 ** attempt)
                continue
            raise LLMError(f"HTTP {e.code} from {url}: {detail}") from None
        except urllib.error.URLError as e:
            if attempt < retries:
                time.sleep(2 ** attempt)
                continue
            raise LLMError(f"Could not reach {url}: {e.reason}") from None


class Backend:
    name = "base"
    model = None

    def chat(self, system, turns, tools):
        raise NotImplementedError

    def describe(self):
        return dict(backend=self.name, model=self.model, temperature=getattr(self, "temperature", None))


class Claude(Backend):
    """Anthropic Messages API. Credentials, in the order the SDKs and the ant CLI use:

    ANTHROPIC_API_KEY   a Console API key (sk-ant-...), sent as x-api-key;
    ANTHROPIC_AUTH_TOKEN  an OAuth bearer token, sent as Authorization: Bearer. Get one after
                          `ant auth login` with `export ANTHROPIC_AUTH_TOKEN=$(ant auth print-credentials --access-token)`.
                          These tokens are short-lived, so re-export before a long benchmark run.
    """
    name = "claude"

    def __init__(self, model=None, temperature=None, max_tokens=2048, url=None):
        # temperature is left unset by default: current models deprecate it and reject the field.
        # Run-to-run variation is therefore measured (cga.bench --repeats), not suppressed.
        self.model = model or os.environ.get("CGA_CLAUDE_MODEL", "claude-sonnet-5-5")
        self.temperature, self.max_tokens = temperature, max_tokens
        self.url = url or os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/") + "/v1/messages"
        self.auth = self.credentials()

    @staticmethod
    def credentials(env=None):
        env = env if env is not None else os.environ
        if env.get("ANTHROPIC_API_KEY"):
            return dict(source="api_key", headers={"x-api-key": env["ANTHROPIC_API_KEY"]})
        if env.get("ANTHROPIC_AUTH_TOKEN"):
            return dict(source="auth_token", headers={"authorization": "Bearer " + env["ANTHROPIC_AUTH_TOKEN"]})
        raise RuntimeError("No credentials: set ANTHROPIC_API_KEY to a Console API key, or run `ant auth login` and "
                           "export ANTHROPIC_AUTH_TOKEN=$(ant auth print-credentials --access-token)")

    def describe(self):
        return dict(super().describe(), credential_source=self.auth["source"])

    @staticmethod
    def _messages(turns):
        out = []
        for t in turns:
            if t["role"] == "user":
                out.append({"role": "user", "content": t["text"]})
            elif t["role"] == "assistant":
                blocks = ([{"type": "text", "text": t["text"]}] if t.get("text") else [])
                blocks += [{"type": "tool_use", "id": c["id"], "name": c["name"], "input": c["input"]} for c in t.get("tool_calls", [])]
                out.append({"role": "assistant", "content": blocks})
            elif t["role"] == "tool":
                out.append({"role": "user", "content": [{"type": "tool_result", "tool_use_id": r["id"], "content": r["content"]}
                                                        for r in t["results"]]})
        return out

    def chat(self, system, turns, tools):
        body = dict(model=self.model, max_tokens=self.max_tokens, system=system,
                    tools=tools, messages=self._messages(turns))
        if self.temperature is not None:
            body["temperature"] = self.temperature
        resp = post(self.url, {**self.auth["headers"], "anthropic-version": "2023-06-01",
                               "content-type": "application/json"}, body, timeout=120)
        text = "".join(b.get("text", "") for b in resp["content"] if b["type"] == "text")
        calls = [dict(id=b["id"], name=b["name"], input=b["input"]) for b in resp["content"] if b["type"] == "tool_use"]
        return dict(text=text, tool_calls=calls, raw_usage=resp.get("usage", {}))


class Ollama(Backend):
    """Local open-weight model through Ollama's /api/chat (tool calling). No data leaves the machine."""
    name = "ollama"

    def __init__(self, model=None, temperature=0.0, url=None):
        self.model = model or os.environ.get("CGA_OLLAMA_MODEL", "qwen3:8b")
        self.temperature = temperature      # Ollama accepts it; left at 0 for the local backend
        self.url = url or os.environ.get("OLLAMA_URL", "http://localhost:11434") + "/api/chat"

    @staticmethod
    def _messages(system, turns):
        out = [{"role": "system", "content": system}]
        for t in turns:
            if t["role"] == "user":
                out.append({"role": "user", "content": t["text"]})
            elif t["role"] == "assistant":
                out.append({"role": "assistant", "content": t.get("text", ""),
                            "tool_calls": [{"function": {"name": c["name"], "arguments": c["input"]}} for c in t.get("tool_calls", [])]})
            elif t["role"] == "tool":
                out += [{"role": "tool", "content": r["content"], "tool_name": r["name"]} for r in t["results"]]
        return out

    def chat(self, system, turns, tools):
        body = dict(model=self.model, stream=False,
                    options={} if self.temperature is None else {"temperature": self.temperature},
                    messages=self._messages(system, turns),
                    tools=[{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                             "parameters": t["input_schema"]}} for t in tools])
        resp = post(self.url, {"content-type": "application/json"}, body, timeout=600)
        msg = resp.get("message", {})
        calls = []
        for i, c in enumerate(msg.get("tool_calls") or []):
            args = c["function"].get("arguments", {})
            if isinstance(args, str):
                args = json.loads(args)
            calls.append(dict(id=f"call_{len(turns)}_{i}", name=c["function"]["name"], input=args))
        return dict(text=msg.get("content", ""), tool_calls=calls,
                    raw_usage={k: resp.get(k) for k in ("prompt_eval_count", "eval_count", "total_duration")})


class Mock(Backend):
    """Replays a script: a list of responses, each {"text": ..., "tool_calls": [{"name", "input"}]}."""
    name = "mock"

    def __init__(self, script, model="scripted"):
        self.script, self.model, self.calls = list(script), model, 0

    def chat(self, system, turns, tools):
        if self.calls >= len(self.script):
            raise RuntimeError("Mock script exhausted")
        r = self.script[self.calls]
        self.calls += 1
        names = {t["name"] for t in tools}
        calls = []
        for i, c in enumerate(r.get("tool_calls", [])):
            if c["name"] not in names:
                raise RuntimeError(f"Mock called unknown tool {c['name']}")
            calls.append(dict(id=f"mock_{self.calls}_{i}", name=c["name"], input=c["input"]))
        return dict(text=r.get("text", ""), tool_calls=calls, raw_usage={})


def backend(name, **kw):
    return {"claude": Claude, "ollama": Ollama}[name](**kw)


def _check(argv=None):
    """Smallest possible calls, to separate credentials from the tool schema.

        python -m cga.llm [--backend claude|ollama] [--model ID]
    """
    import argparse
    from .planner import _tools
    p = argparse.ArgumentParser(description=_check.__doc__)
    p.add_argument("--backend", choices=["claude", "ollama"], default="claude")
    p.add_argument("--model")
    p.add_argument("--temperature", type=float, help="only for models that still accept it")
    a = p.parse_args(argv)
    kw = {k: v for k, v in (("model", a.model), ("temperature", a.temperature)) if v is not None}
    b = backend(a.backend, **kw)
    print("backend:", b.describe())
    for label, tools in (("plain message", []), ("with the planner's tools", _tools())):
        try:
            r = b.chat("Reply with the single word: ok", [{"role": "user", "text": "ping"}], tools)
            print(f"  {label}: ok -- {r['text'][:60]!r} tool_calls={len(r['tool_calls'])} usage={r['raw_usage']}")
        except LLMError as e:
            print(f"  {label}: FAILED\n    {e}")
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(_check())
