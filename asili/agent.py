"""Drive the node with a local model (Ollama) or any OpenAI-compatible server.

ponytail: stdlib urllib, no openai or ollama client package. Both endpoints are
one POST with JSON. A dependency here would buy retries we do not need yet.

Ollama is not itself an MCP client, so for a researcher who just wants to ask a
question of their own local model this is the shortest path that works. People
who prefer Claude Desktop, Cursor or Cline should use `asili mcp` instead --
both faces call the same services.CATALOGUE.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request

from . import services

SYSTEM = """You are a research assistant on an Asili Biogen node: open
drug-discovery infrastructure for African pathogens and medicinal plants.

Rules you must follow:
1. Use the tools. Never answer from memory about a plant, compound or
   interaction -- call a tool and report what it returns.
2. Every claim carries an evidence tier. Carry it into your prose: write
   "predicted to bind (tier C)", never "binds". C is a computational
   prediction with no experiment behind it -- a different kind of claim from
   E0-E4, not a lower grade.
3. If a record is unverified, say so in the same sentence as the claim.
4. Absence of a toxicity or interaction record means UNKNOWN, never safe.
5. You propose; a human decides. Never state or imply clinical advice.
6. If a tool returns nothing, say so plainly. Do not fill the gap.
"""


#: Generous by design. A large local model loading cold can take minutes to
#: produce a first token, and a timeout here reads to the user as a crash.
DEFAULT_TIMEOUT = 900


def _post(url: str, payload: dict, timeout: int = DEFAULT_TIMEOUT) -> dict:
    """POST JSON and parse the JSON reply.

    Tests replace this function wholesale to drive the loop without a model,
    which is why it is a module-level function rather than inlined.
    """
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def available(host: str = "http://localhost:11434") -> list[str]:
    """Which local models are installed. Empty list if Ollama is not running."""
    try:
        with urllib.request.urlopen(f"{host}/api/tags", timeout=3) as r:
            return [m["name"] for m in json.loads(r.read()).get("models", [])]
    except Exception:
        return []


def ask(
    con,
    question: str,
    model: str = "qwen3:8b",
    host: str = "http://localhost:11434",
    max_rounds: int = 8,
    verbose: bool = True,
    timeout: int = DEFAULT_TIMEOUT,
) -> dict:
    """Run a question to completion. Returns the answer and the full trace."""
    installed = available(host)
    if installed and model not in installed:
        raise RuntimeError(
            f"model {model!r} is not installed. You have: "
            f"{', '.join(installed)}\n"
            f"Pull it with `ollama pull {model}`, or pass --model with one of "
            f"the above. Smaller models answer faster; the model must support "
            f"tool calling."
        )

    tools = [
        {
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t["description"],
                "parameters": t["inputSchema"],
            },
        }
        for t in services.tool_schemas()
    ]
    messages = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": question},
    ]
    trace: list[dict] = []

    for _ in range(max_rounds):
        try:
            resp = _post(
                f"{host}/api/chat",
                {"model": model, "messages": messages, "tools": tools, "stream": False},
                timeout=timeout,
            )
        except TimeoutError as exc:
            # socket timeouts are NOT wrapped in URLError on this path
            raise RuntimeError(
                f"{model} did not answer within {timeout}s.\n"
                f"  - a large model loading cold can take several minutes; "
                f"try again, or raise --timeout\n"
                f"  - or use a smaller model: --model llama3.2:3b\n"
                f"  - check it is loading: `ollama ps`"
            ) from exc
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:300]
            raise RuntimeError(
                f"the model server rejected the request ({exc.code}): {detail}\n"
                f"If it mentions tools, this model does not support tool "
                f"calling. Try --model qwen3:8b or llama3.1:8b."
            ) from exc
        except (urllib.error.URLError, OSError) as exc:
            raise RuntimeError(
                f"cannot reach a local model at {host}. Is Ollama running? "
                f"Start it with `ollama serve` and pull a tool-capable model, "
                f"e.g. `ollama pull qwen3:8b`. ({exc})"
            ) from exc

        msg = resp.get("message", {})
        messages.append(msg)
        calls = msg.get("tool_calls") or []
        if not calls:
            return {
                "answer": msg.get("content", "").strip(),
                "trace": trace,
                "model": model,
                "rounds": len(trace),
            }

        for c in calls:
            fn = c.get("function", {})
            name, args = fn.get("name", ""), fn.get("arguments") or {}
            if isinstance(args, str):
                # Small local models emit malformed JSON often enough that
                # this cannot raise: one bad brace would end a run that may
                # already be several minutes and several tool calls deep.
                # Hand the parse error back as the tool result instead, and
                # the model usually repairs it on the next round.
                try:
                    args = json.loads(args or "{}")
                except json.JSONDecodeError as exc:
                    trace.append(
                        {"tool": name, "args": args, "result": {"error": str(exc)}}
                    )
                    messages.append(
                        {
                            "role": "tool",
                            "name": name,
                            "content": f"Your arguments were not valid JSON ({exc}). "
                            "Send them again as a JSON object.",
                        }
                    )
                    continue
            if not isinstance(args, dict):
                args = {}
            try:
                result = services.call(con, name, args)
            except Exception as exc:  # noqa: BLE001 -- a bad call must not end the run
                result = {"error": str(exc)}
            if verbose:
                print(
                    f"  -> {name}({', '.join(f'{k}={v!r}' for k, v in args.items())})"
                )
            trace.append({"tool": name, "args": args, "result": result})
            messages.append(
                {
                    "role": "tool",
                    "name": name,
                    "content": json.dumps(result, default=str)[:8000],
                }
            )

    return {
        "answer": "Stopped: the model kept calling tools without "
        f"concluding after {max_rounds} rounds.",
        "trace": trace,
        "model": model,
        "rounds": len(trace),
    }
