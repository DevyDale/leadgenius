"""
The communication-promise check (docs/COMMUNICATION_CAPABILITIES.md).

Seen live (OpenAI integration, 2026-12-07): a customer gave only an email
address, the lead was saved, and the model replied that "the team can follow
up with you by phone". The prompt rules and the tool results describe what
is possible; this is the check in code, run on every customer-facing AI
reply before it is stored or sent.

A sentence that promises the business will contact the customer through a
channel that is not available for this customer is removed, and one
accurate sentence (from capabilities.follow_up_sentence) is added. With no
channel at all, a generic "we'll be in touch" is treated the same way.
Nothing else in the reply changes. Capabilities are only resolved when a
reply contains such a promise, so ordinary replies cost no queries.
"""
import logging
import re

from . import capabilities as caps
from . import promise_lexicon as lexicon

logger = logging.getLogger(__name__)

_SUBJECT = r"(?:we|us|we(?:'|’)ll|we will|we can|(?:our|the) (?:\w+ )?team|they|they(?:'|’)ll|someone|a team member|" \
           r"a member of (?:our|the) team|staff|i|i(?:'|’)ll|i will|i can|the (?:restaurant|clinic|shop|office))"
_REACH = r"(?:follow(?:ing)?[ -]up|get(?:ting)? back to you|contact(?:ing)? you|reach(?:ing)? (?:out(?: to you)?|you)|" \
         r"be in touch|get in touch|update you|let you know|confirm|notify you|send (?:you )?(?:a |the )?confirmation)"

_PATTERNS = {
    caps.PHONE_CALL: [
        rf"\b{_SUBJECT}\b[^.!?\n]{{0,40}}?\b(?:call|phone|ring)(?:ing)?\s+(?:you|u)\b",
        r"\bgive you a (?:quick )?(?:call|ring|bell)\b",
        r"\b(?:a|the) (?:phone )?call (?:from|back)\b",
        r"\bcall(?:ing)? you back\b",
        rf"\b{_REACH}\b[^.!?\n]{{0,50}}?\b(?:by|via|over the|on the) (?:phone|telephone)\b",
        r"\bby (?:phone|telephone) call\b",
    ],
    caps.SMS: [
        rf"\b{_SUBJECT}\b[^.!?\n]{{0,40}}?\btext(?:ing)? you\b",
        r"\bsend (?:you )?(?:a |an )?(?:text|sms|text message)\b",
        rf"\b{_REACH}\b[^.!?\n]{{0,50}}?\b(?:by|via|over) (?:text(?: message)?|sms)\b",
    ],
    caps.EMAIL: [
        rf"\b{_SUBJECT}\b[^.!?\n]{{0,40}}?\be-?mail(?:ing)? you\b",
        r"\bsend (?:you )?(?:an |the )?(?:e-?mail|confirmation e-?mail)\b",
        rf"\b{_REACH}\b[^.!?\n]{{0,50}}?\b(?:by|via|over) e-?mail\b",
        r"\b(?:an |the )?e-?mail (?:from (?:us|the team|our team)|confirmation)\b",
    ],
    caps.WHATSAPP: [
        rf"\b{_SUBJECT}\b[^.!?\n]{{0,40}}?\bwhats\s?app(?:ing)? you\b",
        rf"\b(?:{_REACH}|message you|send you)\b[^.!?\n]{{0,50}}?\b(?:by|via|on|over) whats\s?app\b",
    ],
    caps.INSTAGRAM: [rf"\b(?:{_REACH}|message you|send you|dm you)\b[^.!?\n]{{0,50}}?\b(?:by|via|on|over) instagram\b"],
    caps.MESSENGER: [rf"\b(?:{_REACH}|message you|send you)\b[^.!?\n]{{0,50}}?\b(?:by|via|on|over) "
                     r"(?:facebook(?: messenger)?|messenger)\b"],
}
_COMPILED = {channel: [re.compile(p, re.IGNORECASE) for p in patterns] for channel, patterns in _PATTERNS.items()}
# "The team will get back to you" with no channel named. Narrower than _REACH:
# "the team will confirm your request" is about the request, not a contact
# promise, so it is left alone.
_REACH_GENERIC = r"(?:follow(?:ing)?[ -]up with you|get(?:ting)? back to you|contact(?:ing)? you|" \
                 r"reach(?:ing)? (?:out to )?you|be in touch|get in touch with you)"
_GENERIC = re.compile(rf"\b{_SUBJECT}\b[^.!?\n]{{0,40}}?\b{_REACH_GENERIC}\b", re.IGNORECASE)
# ... unless it is about this chat ("reply to you here").
_HERE = re.compile(r"\b(?:here|in this (?:chat|conversation)|right here)\b", re.IGNORECASE)
_SENTENCES = re.compile(r"[^.!?。！？؟।\n]+(?:[.!?。！？؟।]+|$)\s*")
# Unidentified-language sentences are only checked for channel names when
# they are a real sentence, not a label such as "WhatsApp: 0772 000111".
_MIN_FALLBACK_WORDS = 4


def promised_channels(sentence):
    """Channels an English sentence promises the business will use to contact the customer."""
    return {channel for channel, patterns in _COMPILED.items() if any(p.search(sentence) for p in patterns)}


def analyse(sentence):
    """What a sentence promises, in any bot language.

    Returns (channels, generic, languages, identified, unverified):
    languages - the languages whose rules matched; identified - the language
    the sentence is written in (or None); unverified - True when the sentence
    is in no bot language and only channel names could be checked."""
    channels = promised_channels(sentence)
    generic = bool(_GENERIC.search(sentence)) and not _HERE.search(sentence)
    languages = ['en'] if channels or generic else []
    for code in lexicon.LANGUAGES:
        if code == 'en':
            continue
        found, gen = lexicon.channels_in(sentence, code)
        if found or gen:
            languages.append(code)
            channels |= found
            generic = generic or gen
    identified = lexicon.identify(sentence)
    unverified = False
    if not languages and identified is None and len(sentence.split()) >= _MIN_FALLBACK_WORDS:
        # A language with no rules: a sentence naming a channel is treated as
        # a promise to use it (safe side), and no sentence is added in a
        # language we cannot write.
        channels = lexicon.brand_channels(sentence)
        unverified = bool(channels)
    return channels, generic and not channels, languages, identified, unverified


# The rest of the reply already asks for the visitor's details: adding the
# "please share your name and phone number" sentence would ask twice.
_ASKS_FOR_DETAILS = re.compile(
    r"(phone|number|your name|contact details|e-?mail|tel[eé]fono|n[uú]mero|nombre|t[eé]l[eé]phone|num[eé]ro|votre nom|"
    r"telefon|nummer|ihren namen|telefone|nome|naam|هاتف|رقم|اسم|电话|号码|名字|姓名|फ़ोन|फोन|नंबर|नाम)", re.I)


def check_reply(text, resolve, language='en'):
    """(text, removed) - text with unsupported contact promises removed.

    resolve: a zero-argument callable returning ContactCapabilities, called at
    most once and only if the reply contains a contact promise.
    language: the bot's configured language, used only when the reply's own
    language cannot be recognised and nothing would be left otherwise.

    Each removed sentence is replaced (once, where the first one stood) by an
    accurate sentence in the language of the removed sentence. A sentence in
    a language without rules is removed without a replacement rather than
    answered in another language."""
    if not text:
        return text, []
    spans = [(m.start(), m.end(), m.group()) for m in _SENTENCES.finditer(text) if m.group().strip()]
    flagged = [(span, analyse(span[2].strip())) for span in spans]
    if not any(channels or generic for _, (channels, generic, *_rest) in flagged):
        return text, []
    capabilities = resolve()
    allowed = set(capabilities.follow_up_channels)
    removed, first, replacement_language = [], None, None
    keep = []
    for span, (channels, generic, languages, identified, unverified) in flagged:
        if channels - allowed or (generic and not allowed):
            removed.append(span[2].strip())
            if first is None:
                first = len(keep)
                replacement_language = _replacement_language(languages, identified, unverified)
            keep.append(None)
        else:
            keep.append(span[2])
    if not removed:
        return text, []
    parts = [p for p in keep if p is not None]
    if replacement_language is None and not any(p.strip() for p in parts):
        # Nothing would be left: answer in the bot's configured language (bots
        # only have languages with rules; 'en' only for a direct caller passing
        # an unknown code).
        replacement_language = language if language in lexicon.LEXICON else 'en'
    if replacement_language is not None:
        accurate = lexicon.sentence(replacement_language, capabilities)
        asks_already = accurate == lexicon.LEXICON[replacement_language]['say'].get('ask') and \
            _ASKS_FOR_DETAILS.search(' '.join(parts))
        if not asks_already and not any(p.strip() == accurate for p in parts):
            joiner = lexicon.LEXICON[replacement_language]['say'].get('join', ' ')
            keep[first] = accurate + joiner
    result = ''.join(p for p in keep if p is not None).strip()
    logger.info('Removed %d unsupported contact promise(s) from an AI reply (replacement language: %s)',
                len(removed), replacement_language or 'none')
    return result, removed


def _replacement_language(languages, identified, unverified):
    if unverified:
        return None
    if identified in languages:
        return identified
    if languages:
        return languages[0]
    return identified
