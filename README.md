# Multilingual Voice Sales Agent

A voice agent that talks to a prospect in Telugu, Hindi or English, scores them as hot, warm or cold while the call is still going, acts on it (WhatsApp overview, callback booking) and writes a personal follow-up afterwards. The demo business, **Northkite Studio**, is fictional.

![Architecture](architecture.png)

Two ways to use it:

- **Browser simulator:** talk or type, with a live panel showing the lead score, tool calls, the WhatsApp message and response times. It costs only model credits: nothing is dialled or sent.
- **Phone calls through Vapi:** outbound calls and scheduled callbacks. Needs Vapi and Twilio accounts.

## How a turn works

1. The browser sends what the caller said to `/api/voice-turn`.
2. The reply model streams its answer. Each finished sentence is turned into speech and sent back immediately, so the caller hears the first sentence while the rest is still being written.
3. Lead scoring runs as a **separate request in parallel**, not as a tool call inside the reply. Letting the reply model call `classify_lead` meant two model calls in a row before any audio.
4. If the lead is hot, the WhatsApp overview is triggered and the agent announces it. `schedule_callback` is offered to the reply model only when the caller's message mentions calling or a time, because the model otherwise booked calls nobody asked for.

## Measured results

Measured on a development machine with a hosted `gpt-5.4-nano`, using typed input. Your numbers will differ, and the provider's speed varies a lot.

| What | Result |
|---|---|
| Time to first audible sentence | about 2.3–5.6 s (one 17 s outlier seen) |
| Lead scoring on 9 scripted conversations | 8 of 9 correct (a "my brother decides" case was scored cold, not warm) |
| Tests | 41 pass, with no network or paid services |

The first sentence is usually a short acknowledgement ("Got it."), followed by the answer about 1–2 s later.

Not measured here: real phone calls, microphone speech recognition quality, and behaviour under concurrent load.

## Run it

```bash
python -m venv venv
venv\Scripts\activate          # macOS/Linux: source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env           # add an OpenAI or Azure OpenAI key
uvicorn main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000 in Chrome or Edge. Speech recognition uses the browser's own Web Speech API, so it needs one of those. Typing and the sample buttons work anywhere.

With Docker: `docker compose up --build` (starts with `DRY_RUN=true` and listens on localhost only).

## Safety and cost controls

| Concern | What the code does |
|---|---|
| Who can call the API | Only requests from this machine, or with an `X-API-Key` matching `API_SECRET_KEY`. Requests that arrive through a proxy or tunnel are treated as remote. |
| Vapi webhook | Requires `X-Vapi-Secret` (`VAPI_WEBHOOK_SECRET`), compared in constant time. |
| Runaway spend | Per-client rate limit, a cap on message length and turns per call, and a model timeout with limited retries. |
| Memory | Call histories expire when idle and are capped in number. |
| Privacy | Phone numbers are masked in logs, and `/health` shows no secrets or numbers. |
| Honest reporting | The agent only says something was sent or booked if the tool result says so. Callbacks in the past are rejected. |
| Browser | Security headers and a content security policy; no API explorer; all page text is set with `textContent`. |
| Startup | Warns about missing or inconsistent settings, by name and never by value. |

Limits and their defaults are in [config.py](config.py).

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

CI runs the same command on every push ([workflow](.github/workflows/ci.yml)). The scripts in `tests/` that call paid services (`latency_test.py`, `benchmark_metrics.py`, `test_o4_mini.py`) are run by hand and are not part of `pytest`.

### Classification check

Runs scripted conversations through your configured model and reports how often the lead is scored as expected. It uses model credits; nothing is sent or booked.

```bash
python tests/eval_classification.py
```

## Known limitations

- The rate limiter and call histories are held in memory, so run **one worker**. Scaling out needs a shared store such as Redis.
- Sessions and scheduled callbacks use SQLite, which suits one instance.
- Callbacks are dialled only when Vapi is configured, and only while the server is running or within an hour of restarting.
- Phone calls follow the older non-streaming flow, so the speed-ups above apply to the browser simulator only. They have not been verified end to end.
- The browser simulator never sends WhatsApp messages, books calls or dials.
- Twilio's WhatsApp sandbox and trial accounts can message only numbers that have joined or been verified.
- The example objections in [agent/prompt.py](agent/prompt.py) are still written around online stores.

## Going live

1. Set `API_SECRET_KEY`, `VAPI_WEBHOOK_SECRET` and `SERVER_BASE_URL`, then run `python setup_vapi.py` and put the printed `VAPI_ASSISTANT_ID` in `.env`.
2. Put a TLS-terminating proxy in front and keep `DRY_RUN=true` until a test call behaves correctly.
3. Check `/health`: `ready` is true when a model is configured and the scheduler is running, and `warnings` counts configuration problems (they are listed in the startup log).

## Sell something else

Edit [business.py](business.py) for the name, offer, prices and features.

## Layout

| Path | Purpose |
|---|---|
| `main.py` | FastAPI server, streaming turns, Vapi webhook |
| `guard.py` | Rate limiting, call history expiry, phone masking |
| `business.py` | Business profile |
| `agent/` | Prompt, tools, lead scorer, session store, model client |
| `services/` | WhatsApp, Vapi, text-to-speech |
| `scheduler.py` | Callback jobs |
| `templates/` | Browser simulator |
| `setup_vapi.py`, `trigger_call.py` | Vapi setup and dialling |
