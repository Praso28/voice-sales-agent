# Multilingual Voice Sales Agent (proof of concept)

A voice agent that talks to a prospect in Telugu, Hindi or English, qualifies them as hot, warm or cold, acts during the call and drafts a WhatsApp follow-up. The demo business, **Northkite Studio**, is fictional.

![Architecture](architecture.png)

## What it does

- **Two front ends:** a browser voice simulator, and outbound phone calls through Vapi.
- **Tool calling:** `classify_lead` and `schedule_callback`.
- **Mid-call action:** a hot lead triggers a WhatsApp overview through Twilio.
- **Follow-up:** a message written from the call transcript.

## Known limitations

- Callbacks are dialled only when Vapi is configured, and only while the server is running or within an hour of restarting.
- The browser simulator never sends WhatsApp messages, books calls or dials.
- Phone calls through Vapi have not been verified end to end. Latency has not been measured here.

## Run it

```bash
python -m venv venv
venv\Scripts\activate          # macOS/Linux: source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env           # add an OpenAI or Azure OpenAI key
uvicorn main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000 for the simulator, or run `python tests/repl.py` for a text-only conversation.

The web page and APIs answer only requests from this machine, unless an `X-API-Key` matching `API_SECRET_KEY` is sent. For phone calls through a tunnel, set `VAPI_WEBHOOK_SECRET` before running `setup_vapi.py`.

## Tests

```bash
pytest tests/test_agent.py tests/test_edge_cases.py tests/test_safety.py
```

## Classification check

Runs scripted conversations through your configured model and reports how often the lead is classified as expected. It uses model credits; no messages are sent and nothing is booked.

```bash
python tests/eval_classification.py
```

## Sell something else

Edit [business.py](business.py) for the name, offer, prices and features. The example objections and discovery questions in [agent/prompt.py](agent/prompt.py) are still written around online stores.

## Layout

| Path | Purpose |
|---|---|
| `main.py` | FastAPI server and Vapi webhook |
| `business.py` | Business profile |
| `agent/` | Prompt, tools, session store, model client |
| `services/` | WhatsApp and text-to-speech |
| `scheduler.py` | Callback jobs |
| `templates/` | Browser simulator |
| `setup_vapi.py`, `trigger_call.py` | Vapi setup and dialling |
