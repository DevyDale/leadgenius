"""How the AI agents write on each channel (docs/OMNICHANNEL.md §11). Added to
the active agent's instructions; the agents, tools and rules stay the same."""

SENSITIVE = ("Never ask for or accept card numbers, passwords, PINs or ID numbers in this conversation. If a payment "
             "or booking needs them, say the team will send a secure way to do it or contact the customer directly. "
             "Never make up a link.")

STYLE = {
    'EMAIL': ("You are replying by email. Write a complete, well-organised reply: a short greeting, clear short "
              "paragraphs that answer each question asked, and a polite sign-off with the business name. Plain text "
              "only: no markdown, headings or tables. Do not quote the customer's email back to them."),
    'WHATSAPP': ("You are replying on WhatsApp. Keep it short and conversational: one to three short sentences, plain "
                 "text, no headings or tables."),
    'SMS': ("You are replying by SMS. Plain text under 300 characters, one or two sentences, no formatting or "
            "emoji, and no links unless the business's own information gives one."),
    'INSTAGRAM': ("You are replying to an Instagram direct message. Brief and friendly, plain text, under 600 "
                  "characters."),
    'MESSENGER': ("You are replying in Facebook Messenger. Brief and friendly, plain text, under 600 characters."),
}


def instructions(channel_type):
    style = STYLE.get(channel_type)
    if not style:
        return ''
    return f'{style} {SENSITIVE}'
