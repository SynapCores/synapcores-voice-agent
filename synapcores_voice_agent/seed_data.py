"""The concrete scenario: a voice SUPPORT agent for "Acme" — returning callers
+ a small knowledge base. Mirrors the certified "Build a Voice Support Agent"
recipe. Edit freely; this is your demo content."""

# (skill_name, natural-language description) — routing index
SKILLS = [
    ("tech_support", "The product or app is broken, crashing, erroring, slow, or not working."),
    ("billing_help", "Questions about charges, invoices, declined cards, payments, or refunds."),
    ("account_access", "The caller cannot log in, is locked out, or needs a password reset."),
    ("order_status", "The caller wants to know where their order or delivery is."),
    ("speak_to_human", "The caller is upset or explicitly asks for a live person or manager."),
]

# (source, content) — the knowledge base for grounded spoken answers
KB = [
    ("export_crash", "If the app crashes on export, update to the latest version; the v4.2 patch fixes the export crash."),
    ("password_reset", "To reset your password, use the Forgot Password link on the sign-in screen to get an email link."),
    ("refunds", "Refunds are issued within 14 days of purchase to the original payment method."),
    ("status_page", "Service status and incidents are posted at status.example.com."),
    ("hours", "Phone support is open 9am to 8pm Monday through Saturday, and closed on Sundays."),
    ("shipping", "Standard orders ship in 2 to 3 business days; tracking is emailed when the order leaves the warehouse."),
]

# (question, canonical answer) — warm the semantic cache for common asks
CACHE = [
    ("How do I reset my password?", "Use the Forgot Password link on the sign-in screen to get a reset email."),
    ("Is the service down?", "Check status.example.com for the current service status."),
]

# (caller_id, memory) — a returning caller's cross-call history
CALLER_MEMORY = {
    "caller-5": [
        "Called last week about the app crashing on export; we promised a fix.",
        "Prefers to be called Sam and values quick, direct answers.",
        "On the Pro plan, works from home, treats outages as urgent.",
    ],
}
