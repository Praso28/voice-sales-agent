# Multilingual Voice Sales Agent (proof of concept)

A voice agent that talks to a prospect in Telugu, Hindi or English, qualifies them as hot, warm or cold, acts during the call and drafts a WhatsApp follow-up. The demo business, **Northkite Studio**, is fictional.

![Architecture](architecture.png)

## What it does

- **Two front ends:** a browser voice simulator, and outbound phone calls through Vapi.
- **Tool calling:** `classify_lead` and `schedule_callback`.
- **Mid-call action:** a hot lead triggers a WhatsApp overview through Twilio.
- **Follow-up:** a message written from the call transcript.

## Known limitations

- Scheduled callbacks are logged when they fire; no call is placed.
- The model is not given today's date, so spoken times can resolve to the wrong day.
- A callback that fails to book still reports success.
- Some failed or simulated WhatsApp sends are reported as delivered.
- `/api/voice-turn` and `/api/end-call` have no authentication, and the tool panel is open to script injection. **Run it locally only.**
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

Note that ending a call sends a real WhatsApp if Twilio credentials are set. Set `DRY_RUN=true` to prevent that.

## Tests

```bash
pytest tests/test_agent.py tests/test_edge_cases.py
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
