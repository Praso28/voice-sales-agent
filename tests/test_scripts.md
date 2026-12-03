# Voice Agent — Interactive Test Scripts

Use these scripted dialogues to test the agent's behaviour in the interactive REPL (`python tests/repl.py`).

---

## 📋 Script 1: The "Hot Lead" (Hindi/Hinglish Code-Switching)
**Goal:** Test multilingual code-switching, budget discovery, and mid-call WhatsApp portfolio trigger.

* **🤖 Priya:** *"Hello! Main Priya baat kar rahi hoon from Northkite Studio. Are you looking to set up an e-commerce website for your business?"*
* **👤 You (Turn 1):** *"Haan Priya, hamara designer sarees aur lehengas ka brand hai. Currently Instagram pe sell karte hain par ab proper website chahiye."*
* **🤖 Priya:** *(Reacts specifically to saree/lehenga business and asks about product catalog or payment needs).*
* **👤 You (Turn 2):** *"Around 150 products hain. Humara budget lagbhag 60k-70k hai aur next month launch karna hai. Payment gateway aur automated inventory chahiye."*
* **⚡ Expected Agent Action:**
  * Model calls `classify_lead(classification="hot", budget="₹60k-₹70k", timeline="Next month", products="Designer sarees and lehengas", features="Payment gateway, automated inventory")`.
  * Mid-call WhatsApp portfolio trigger fires!
  * Priya says verbally: *"Main aapko abhi WhatsApp pe hamara portfolio bhej rahi hoon — call pe hi ek baar check kar lijiye!"*
* **👤 You (Turn 3):** *"Great, received it. I'll review and talk to you soon."*
* **👤 You (Exit):** `/end`

---

## 📋 Script 2: The Telugu Prospect (Native Script & Respectful Rapport)
**Goal:** Test Telugu language detection, authentic Telugu script generation, and warm intent objection handling.

* **🤖 Priya:** *"Hello! Main Priya baat kar rahi hoon from Northkite Studio. Are you looking to set up an e-commerce website for your business?"*
* **👤 You (Turn 1):** *"నమస్తే ప్రియ గారు, మేము ఆర్గానిక్ స్పైసెస్ మరియు పచ్చళ్ళు అమ్ముతాము. ఆన్‌లైన్ స్టోర్ పెట్టాలనుకుంటున్నాము."*
* **🤖 Priya (in Telugu):** *(Reacts in authentic Telugu script with honorary suffix 'గారు', mentioning organic spices e-commerce).*
* **👤 You (Turn 2):** *"మాకు UPI పేమెంట్స్ కావాలి. కానీ బడ్జెట్ విషయంలో మా బిజినెస్ పార్ట్నర్ తో మాట్లాడి రేపు చెప్తాను."*
* **⚡ Expected Agent Action:**
  * Model stays 100% in Telugu script.
  * Identifies the barrier (partner consultation) and asks when to follow up.
  * Calls `classify_lead(classification="warm", ...)`.
* **👤 You (Exit):** `/end`

---

## 📋 Script 3: The Busy Founder (Spoken Callback Extraction)
**Goal:** Test colloquial spoken time parsing into ISO 8601 IST datetime and registration with the persistent APScheduler.

* **🤖 Priya:** *"Hello! Main Priya baat kar rahi hoon from Northkite Studio. Are you looking to set up an e-commerce website for your business?"*
* **👤 You (Turn 1):** *"Haan hume website chahiye for our electronics store, but abhi main driving kar raha hoon. Aap mujhe kal subah 10:30 baje call back kar sakti hain?"*
* **⚡ Expected Agent Action:**
  * Model immediately fires `schedule_callback(scheduled_time_iso="2026-08-23T10:30:00+05:30", notes="Prospect requested callback while driving; wants electronics store website")`.
  * Job is persisted into SQLite database (`apscheduler_jobs`).
  * Priya confirms back verbally: *"Bilkul! Main aapko kal subah 10:30 baje call karti hoon. Drive safely!"*
* **👤 You (Exit):** `/end`

---

## 📋 Script 4: The Budget Objection & Negotiation
**Goal:** Test Article 6 objection handling without sounding defensive or robotic.

* **🤖 Priya:** *"Hello! Main Priya baat kar rahi hoon from Northkite Studio. Are you looking to set up an e-commerce website for your business?"*
* **👤 You (Turn 1):** *"Haan dekh rahe hain, par agency builds bahut expensive hoti hain. Hamara budget bahut tight hai abhi."*
* **🤖 Priya:** *(Empathizes, explains foundational packages starting at ₹30,000 including payment gateway and mobile checkout, and asks what range they had in mind).*
* **👤 You (Turn 2):** *"Around 30k-35k matches our budget for now. Can we start small and upgrade later?"*
* **🤖 Priya:** *(Confirms modular growth approach, explains timeline, and proposes next step).*
* **👤 You (Exit):** `/end`

---

## 📝 What Happens on `/end`:
Whenever you type `/end`, GPT-4o automatically:
1. Reads the complete conversation transcript.
2. Extracts specific business context (products, budget, timeline, blockers).
3. Generates a personalized, warm WhatsApp follow-up under 120 words.
4. Appends a footer with the contact number and, if set, the portfolio link.
