"""Rule constants. Nothing else in the solver may hardcode rule data (no IDs, routes, gates, dates).

Each constant names the sentence of the participant kit it comes from.
"""
from datetime import timedelta, timezone

# GUIDE.md, passage: "Read emails from tickets@tamarind.example only."
TICKET_SENDER = "tickets@tamarind.example"

# GUIDE.md, time: "All shifts and deadlines concern Monday 14 December 2026 in India."
SERVICE_TZ = timezone(timedelta(hours=5, minutes=30))

# None: the service day is the India-time date of each question's own clock (F9).
# Set to "YYYY-MM-DD" to pin it.
SERVICE_DAY = None

# GUIDE.md, decision: a sheet must be approved, a marshal confirmed.
SHEET_KIND, SHEET_OK = "sheet", "approved"
MARSHAL_KIND, MARSHAL_OK = "marshal", "confirmed"

# Story PDF p.2: "It takes four minutes to walk between the gates."
WALK_MINUTES = 4

# Story PDF p.2, exact wording when the records disagree or a confirmation is missing.
DESK_LINE = "We’re still checking your gate. Please ask the transport desk."

# Passage: must the recipient's owner at the SENT time also be an active staff member?
# GUIDE.md only says "Only a unique match to this same employee counts". Both readings PASS the
# checker at both sizes, so the data can't tell them apart. We keep the literal reading (no
# activity check at send time) and list it under "needs human judgement".
RECIPIENT_MUST_BE_ACTIVE = False

# Story PDF p.2: "If Mira leaves at 9:05 am, she'll make it with a minute to spare."
SPARE_MINUTES = 1
