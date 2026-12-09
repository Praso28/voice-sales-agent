# Multilingual Voice Sales Agent (proof of concept)

A voice agent that calls or talks to a prospect in **Telugu, Hindi or English**, qualifies them as hot, warm or cold, books a callback when asked, and follows up on WhatsApp. The demo business, **Northkite Studio**, is fictional.

<!-- DEMO: replace this block with the recording, e.g.
[![Watch the demo](docs/demo-thumbnail.png)](https://youtu.be/VIDEO_ID)
or drag an .mp4 into this file in the GitHub editor. -->
> 🎬 **Demo recording coming soon.**

<!-- Suggested demo script (60–90 s, browser simulator):
1. Tap the orb; the agent greets you.
2. Describe a business in Hindi or Telugu; the reply starts speaking within a few seconds.
3. Give a budget and launch date; the lead turns HOT and the agent says it is sending the WhatsApp overview.
4. Say "call me tomorrow at 5"; a callback is booked.
5. End the call; show the drafted follow-up message. -->

## What it does

- **Two front ends:** a browser voice simulator, and outbound phone calls through Vapi.
- **Streams its replies:** each sentence is spoken as soon as the model finishes writing it, instead of waiting for the whole reply.
- **Scores the lead live:** a separate model request rates the caller hot, warm or cold on every turn, alongside the reply.
- **Acts during the call:** a hot lead gets a WhatsApp overview through Twilio, and the agent says so out loud.
- **Books callbacks:** "call me tomorrow at 5" becomes a scheduled job that dials back through Vapi.
- **Follows up:** after the call, a WhatsApp message is written from the transcript.

## How a conversation works

In the browser simulator, each thing the caller says is one turn:

1. **Listen.** The browser transcribes speech with the Web Speech API in the chosen language and posts the text to `/api/voice-turn`.
2. **Reply and score at the same time.** The backend starts two model requests together:
   - the **reply**, streamed back token by token;
   - the **lead score**, a forced `classify_lead` call against a fixed rubric.

   Scoring used to be a tool call inside the reply, which meant two model calls in a row before any audio.
3. **Speak sentence by sentence.** As each sentence ends, edge-tts turns it into audio in a Telugu, Hindi or English neural voice, picked from the script the text is written in. The audio streams to the browser as JSON lines, so playback starts before the reply is finished.
4. **Book a callback only when asked.** The `schedule_callback` tool is offered to the model only when the caller's words mention calling or a time ("tomorrow", "kal", "రేపు", "5 pm"). This stops the agent from booking calls nobody asked for.
5. **Act on the score.** When the lead turns hot, the WhatsApp overview is triggered and the agent adds a spoken line saying it was sent.
6. **Save.** The transcript, score, budget, timeline and products are saved to SQLite.
7. **End the call.** `/api/end-call` writes the WhatsApp follow-up from the full transcript.

On a **phone call**, Vapi does the listening (Deepgram) and speaking (ElevenLabs) and calls the backend's `/vapi/webhook` for tool calls and the end-of-call report. This path does not yet use the streaming flow above.

The browser simulator never sends real WhatsApp messages, books real calls or dials anyone.

## Architecture

```mermaid
flowchart LR
    caller([Caller<br/>Telugu · Hindi · English])

    subgraph browser [Browser simulator]
        stt[Web Speech API<br/>speech to text]
        player[Audio player]
    end

    subgraph phone [Phone call]
        vapi[Vapi<br/>Deepgram · ElevenLabs]
    end

    subgraph backend [FastAPI backend]
        turn["/api/voice-turn<br/>streamed reply"]
        score[Lead scorer<br/>classify_lead]
        hook["/vapi/webhook<br/>tools · end of call"]
        tts[edge-tts<br/>sentence audio]
        followup[Follow-up writer]
    end

    llm[(OpenAI or<br/>Azure OpenAI)]
    db[(SQLite<br/>sessions · jobs)]
    sched[APScheduler<br/>callbacks]
    wa[WhatsApp<br/>via Twilio]

    caller --> stt --> turn
    turn --> tts --> player --> caller
    caller <--> vapi <--> hook
    turn <--> llm
    score <--> llm
    turn -. runs alongside .- score
    hook <--> llm
    turn --> db
    hook --> db
    score -->|hot lead| wa
    hook --> followup --> wa
    turn -->|schedule_callback| sched
    sched -->|dial back| vapi
    sched --- db
```

## Run it

```bash
python -m venv venv
venv\Scripts\activate          # macOS/Linux: source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env           # add an OpenAI or Azure OpenAI key
uvicorn main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000 in Chrome or Edge for the simulator (speech recognition uses the browser's Web Speech API; typing and the sample buttons work anywhere), or run `python tests/repl.py` for a text-only conversation.

Set `DRY_RUN=true` to make sure no real calls are dialled and no messages are sent. With Docker, `docker compose up --build` starts that way and listens on localhost only.

## Safety and cost controls

| Concern | What the code does |
|---|---|
| Who can call the API | Only requests from this machine, or with an `X-API-Key` matching `API_SECRET_KEY`. Requests that arrive through a proxy or tunnel are treated as remote. |
| Vapi webhook | Requires `X-Vapi-Secret` (`VAPI_WEBHOOK_SECRET`), compared in constant time. Set it before running `setup_vapi.py`. |
| Runaway spend | Per-client rate limit, caps on message length and turns per call, and a model timeout with limited retries. |
| Memory | Call histories expire when idle and are capped in number. |
| Privacy | Phone numbers are masked in logs, and `/health` shows no secrets or numbers. |
| Honest reporting | The agent only says something was sent or booked if the tool result says so. Callbacks in the past are rejected. |
| Browser | Security headers and a content security policy; no API explorer; all page text is set with `textContent`. |
| Startup | Warns about missing or inconsistent settings, by name and never by value. |

The limits and their defaults are in [config.py](config.py).

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

41 tests, with no network or paid services. CI runs the same command on every push ([workflow](.github/workflows/ci.yml)). `tests/latency_test.py`, `tests/benchmark_metrics.py` and `tests/test_o4_mini.py` call paid services, are run by hand and are not part of `pytest`. [tests/test_scripts.md](tests/test_scripts.md) has scripted conversations to try in the REPL.

## Classification check

Runs scripted conversations through your configured model and reports how often the lead is classified as expected. It uses model credits; no messages are sent and nothing is booked.

```bash
python tests/eval_classification.py
```

Latest result: 8 of 9 correct. The miss is a caller whose brother makes the decision, scored cold instead of warm.

## Response time

Measured in the browser simulator with typed input and a hosted `gpt-5.4-nano`, from the end of the caller's turn to the first spoken audio. Your numbers will differ.

| Turn | Time to first audio |
|---|---|
| First turn | about 5 s |
| Later turns | about 2.5 s |

The first sentence is usually a short acknowledgement ("Got it."), with the answer about 1–2 s later. One 17 s outlier has been seen and is not yet explained, so provider speed can vary a lot.

## Known limitations

- Phone calls through Vapi have not been verified end to end, and they still use the non-streaming flow.
- Callbacks are dialled only when Vapi is configured, and only while the server is running or within an hour of restarting.
- The browser simulator never sends WhatsApp messages, books calls or dials.
- The rate limiter and call histories are held in memory, so run **one worker**. Scaling out needs a shared store such as Redis. Sessions and callbacks use SQLite, which suits one instance.
- Twilio's WhatsApp sandbox and trial accounts can message only numbers that have joined or been verified.
- Microphone speech recognition quality and behaviour under concurrent load have not been measured.

## Going live

1. Set `API_SECRET_KEY`, `VAPI_WEBHOOK_SECRET` and `SERVER_BASE_URL`, run `python setup_vapi.py`, and put the printed `VAPI_ASSISTANT_ID` in `.env`.
2. Put a TLS-terminating proxy in front, and keep `DRY_RUN=true` until a test call behaves correctly.
3. Check `/health`: `ready` is true when a model is configured and the scheduler is running, and `warnings` counts configuration problems, which are listed in the startup log.

## Sell something else

Edit [business.py](business.py) for the name, offer, prices and features. The example objections and discovery questions in [agent/prompt.py](agent/prompt.py) are still written around online stores.

## Layout

| Path | Purpose |
|---|---|
| `main.py` | FastAPI server, streamed voice turns and Vapi webhook |
| `guard.py` | Rate limiting, call history expiry, phone masking |
| `business.py` | Business profile |
| `agent/prompt.py` | System prompt and follow-up prompt |
| `agent/tools.py` | `classify_lead` and `schedule_callback`, SQLite session store |
| `agent/classifier.py` | Parallel lead scoring and callback-cue filter |
| `agent/llm.py` | OpenAI and Azure OpenAI clients |
| `services/` | edge-tts speech, Twilio WhatsApp, Vapi dialling |
| `scheduler.py` | Callback jobs (APScheduler, stored in SQLite) |
| `templates/index.html` | Browser simulator |
| `setup_vapi.py`, `trigger_call.py` | Vapi assistant setup and dialling |
