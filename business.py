"""Business profile for the voice agent. Edit this file to sell something else.

All names and prices here are fictional demo values.
"""

BUSINESS_NAME = "Northkite Studio"
AGENT_NAME = "Priya"
TAGLINE = "Custom online stores for growing brands"
OFFERING = "e-commerce website"
AUDIENCE = "ambitious Indian brands, manufacturers, and retailers"

STARTING_PRICE = "₹30,000"
CUSTOM_PRICE_RANGE = "₹50,000 to ₹1,20,000+"
DELIVERY_TIME = "2 to 4 weeks"

FEATURES = [
    "Mobile-first storefront with fast checkout",
    "UPI, card, net banking and cash-on-delivery payments",
    "Automated inventory and order tracking",
    "WhatsApp checkout and order notifications",
]

GREETING = (
    f"Hello! Main {AGENT_NAME} baat kar rahi hoon from {BUSINESS_NAME}. "
    f"Are you looking to set up an {OFFERING} for your business?"
)


def mid_call_message(products: str, contact_number: str, portfolio_url: str = "") -> str:
    """WhatsApp message sent while a high-intent caller is still on the line."""
    lines = [
        f"✨ *{BUSINESS_NAME}: overview*",
        "",
        f"Hi! As discussed on our call, here are the details for your {OFFERING} for *{products}*.",
        "",
        "🚀 *What's included:*",
        *[f"• {feature}" for feature in FEATURES],
        "",
        f"📞 *Call back:* {contact_number}",
    ]
    if portfolio_url:
        lines.append(f"📎 *Portfolio:* {portfolio_url}")
    return "\n".join(lines)
