"""Generates architecture.png for the voice agent."""

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

from business import BUSINESS_NAME

BG, CARD, TEXT, MUTED = "#0a0e17", "#111827", "#f9fafb", "#9ca3af"

fig, ax = plt.subplots(figsize=(14, 7))
fig.patch.set_facecolor(BG)
ax.set(xlim=(0, 14), ylim=(0, 7))
ax.axis("off")


def card(x, y, title, lines, color):
    ax.add_patch(FancyBboxPatch((x, y), 3.6, 2.2, boxstyle="round,pad=0.08",
                                facecolor=CARD, edgecolor=color, linewidth=2))
    ax.text(x + 1.8, y + 1.82, title, ha="center", color=TEXT, fontsize=12, fontweight="bold")
    for i, line in enumerate(lines):
        ax.text(x + 1.8, y + 1.3 - i * 0.4, line, ha="center", color=MUTED, fontsize=10)


def arrow(start, end):
    ax.annotate("", xy=end, xytext=start, arrowprops=dict(arrowstyle="<->", color=MUTED, lw=1.6))


ax.text(7, 6.5, f"{BUSINESS_NAME}: voice sales agent", ha="center", color=TEXT,
        fontsize=17, fontweight="bold")

card(0.4, 3.4, "Caller", ["Phone call (Vapi)", "or browser simulator", "Telugu / Hindi / English"], "#06b6d4")
card(5.2, 3.4, "Voice pipeline", ["Phone: Deepgram, ElevenLabs", "Browser: Web Speech,", "Edge TTS"], "#06b6d4")
card(10.0, 3.4, "Language model", ["OpenAI or Azure OpenAI", "classify_lead", "schedule_callback"], "#6366f1")
card(10.0, 0.4, "FastAPI backend", ["Tool webhook", "Post-call follow-up"], "#6366f1")
card(5.2, 0.4, "Storage and jobs", ["SQLite sessions", "APScheduler", "(callbacks are logged only)"], "#f59e0b")
card(0.4, 0.4, "WhatsApp", ["Twilio", "Mid-call overview (hot)", "Follow-up after the call"], "#10b981")

arrow((4.1, 4.5), (5.1, 4.5))
arrow((8.9, 4.5), (9.9, 4.5))
arrow((11.8, 3.3), (11.8, 2.7))
arrow((9.9, 1.5), (8.9, 1.5))
# Backend to WhatsApp, routed underneath the storage card
ax.plot([11.8, 11.8, 2.2], [0.3, 0.1, 0.1], color=MUTED, lw=1.6)
ax.annotate("", xy=(2.2, 0.32), xytext=(2.2, 0.1), arrowprops=dict(arrowstyle="->", color=MUTED, lw=1.6))

plt.savefig("architecture.png", dpi=160, bbox_inches="tight", facecolor=BG)
print("architecture.png saved")
