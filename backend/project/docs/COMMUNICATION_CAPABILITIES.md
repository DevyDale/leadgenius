# Communication capabilities

**As of 2026-12-10.** How LeadGenius decides which ways a business can actually reach a customer, and how the AI agents are stopped from promising anything else.

**Voice calling is not supported.** LeadGenius has no voice integration. It cannot place, receive or record phone calls. A phone number on file means the team can send a text message (if SMS is connected) or call from their own phone. It never means LeadGenius or the AI can call the customer.

## 1. The incident

During the OpenAI integration check, a customer gave only an email address. The lead was saved, and the model replied that "the team can follow up with you by phone".

Three things allowed it:

- The model had no information about which channels existed for the business or for this customer.
- Tool results said only "Saved the customer's details".
- No code checked contact promises in AI replies. The canned "details received" reply also said "they'll be in touch" whether or not any channel could reach the customer.

## 2. One resolver

The resolver is [`receptionist/messaging/capabilities.py`](../receptionist/messaging/capabilities.py). It is the only place availability is decided. These all use it:

- the tool engine;
- the reply checks in `chatbot.py`;
- the staff API, and through it the web dashboard and the Flutter app.

Neither client works out channel availability itself.

### Business level: `business_channels(business)`

The state comes from records LeadGenius already keeps: `Channel.status`, the last connection test (`health`), the last message received and sent, and the last send error. No provider is contacted and no test message is sent to work it out.

| State | Staff see | Meaning | The AI may promise it |
|---|---|---|---|
| `verified` | Working: messages received and sent | Connected, and a real message has been received and sent on it (or `live_tested_at` is recorded), with no newer send error | **Yes**, the only such state |
| `connected` | Connected, not yet verified with a real message | The provider accepted the settings, but no real message exchange yet | No |
| `temporarily_unavailable` | Temporarily unavailable: the last message failed to send | Was working, but the latest send failed. It clears after a later successful send or connection test | No |
| `provider_error` | Provider error: the connection test failed | `Channel.status = ERROR` | No |
| `awaiting_credentials` | Awaiting credentials | `AWAITING_CREDENTIALS` | No |
| `not_set_up` | Not set up | No channel of this type | No |
| `disabled` | Switched off | `DISABLED` | No |
| `unsupported` | Not supported by LeadGenius | `PHONE_CALL` always, and any type with no adapter | No |

Valid settings are never reported as working, and the AI only promises `verified` channels. A newly connected channel becomes promisable after its first real conversation: a customer writes and the team replies.

When a business has several rows of one type, the most usable one counts.

The API also returns:

- `state_label` and `level` (`ok` / `info` / `warning` / `error` / `neutral`): the web and Flutter apps show the label and pick the colour from the level, with no logic of their own;
- `supported`, `set_up` (`verified`, `connected` or `temporarily_unavailable`), `verified`, `enabled` and `live_tested`.

States and labels avoid the word "config" because members' channel views must never contain it (`test_omnichannel`).

### Customer level: `resolve(business, lead=, customer=, conversation=, purpose='SERVICE')`

For each channel, every check must pass before the channel is offered for follow-up:

1. **Supported and operational** for this business.
2. **Address known.**
   - Email and SMS addresses come from the lead's email or phone, the customer's contacts, channel identities, or the conversation's own address.
   - WhatsApp, Instagram and Messenger need a channel identity: the customer must have written on that channel. A phone number typed in the website chat is not a WhatsApp conversation.
3. **Consent.** The resolver uses `messaging/policy.consent_ok`, the same check every outbound message passes. A service opt-out on the channel, or on `ANY`, blocks it.
4. **Platform rules.**
   - WhatsApp, Instagram and Messenger allow a business-initiated message only within 24 hours of the customer's last message on that channel.
   - Outside that window, WhatsApp is still eligible if the channel has approved templates (`needs_template: true`), but only a person can send a template.
   - Instagram and Messenger are not eligible outside the window.
5. **Purpose.** Only `SERVICE` is ever offered. LeadGenius sends no marketing, so asking for `MARKETING` returns no channels (`marketing_not_permitted`).

Each option reports `available`, `business_state`, `address_known`, `consent` (`granted` / `not_recorded` / `withdrawn`), `eligible`, `needs_template` and `reason`.

## 3. Phone calls compared with SMS

| | Phone call | SMS |
|---|---|---|
| Integration | None | Twilio adapter (`twilio_sms`), built and mock-tested |
| Available to the AI | Never | Only when an SMS channel is operational and the customer gave a phone number |
| Follow-up task | Customer-facing AI: refused (`channel_unavailable`). Staff: allowed as a reminder (`FollowUp.kind = CALL`), with a note that someone must call from their own phone | Allowed when available |
| How the AI words it | Must not offer it | "by text message", never "call" |

## 4. Enforcement (backend)

Enforcement does not rely on prompts alone. There are four layers.

### 4.1 Tool results tell the model what is possible

In `tools/engine.py`, `Outcome.for_model()` adds `contact_options` to the result of every contact-related tool. It does this only in customer-facing conversations (actor `RECEPTIONIST`).

The tools are `capabilities.CONTACT_TOOLS`:

- `create_lead` and `update_lead`;
- `create_follow_up_task`;
- `create_appointment_request`;
- `request_human_handoff` and `escalate_conversation`;
- `record_support_issue` and `record_qualification`;
- `create_reservation_request`, `create_reservation`, `join_waitlist` and `create_order`.

Example result:

```json
"contact_options": {
  "team_can_follow_up_by": ["email"],
  "not_available": {"phone call": "LeadGenius cannot place phone calls (no voice integration), even when a phone number is known.",
                    "text message (SMS)": "not set up for this business"},
  "how_to_mention_follow_up": "If you mention a follow-up, say: \"Our team can follow up with you by email.\" Do not promise any other way of contacting the customer."
}
```

If the resolver fails, the field is left out and the tool result is unchanged. A description must never break an action.

### 4.2 The follow-up tool validates the channel

`create_follow_up_task` takes an optional `channel` (`EMAIL`, `SMS`, `WHATSAPP`, `INSTAGRAM`, `MESSENGER`, `PHONE_CALL`):

- **Customer-facing AI.** The channel must be available for this customer. Otherwise the tool fails with `channel_unavailable`, says why, and lists the channels that are available. The transaction is rolled back, so no task and no lead are left behind.
- **Staff.** Any channel is accepted as a reminder for a person. The result notes when LeadGenius cannot send it itself, for example a call.
- **Both.** The result says "Nothing has been sent to the customer" (`customer_contacted: false`). A follow-up is a task, not a message.

A value outside the enum is rejected by argument validation (`invalid_arguments`) before anything runs.

### 4.3 Every customer-facing reply is checked

`chatbot.check_contact_promises` uses [`messaging/promises.py`](../receptionist/messaging/promises.py). It runs on:

- the tool-path reply, after the booking-claim correction;
- the grounded reply with no tools.

How it works:

- It finds sentences in which the business promises to contact the customer, such as "we'll call you", "the team can follow up by phone", "we'll text you" or "we'll send you an email".
- It removes any such sentence whose channel is not available, and puts one accurate sentence in its place, **in the language of the removed sentence**.
- With no channel at all, a generic "the team will get back to you" is replaced in the same way.
- Promises about the chat itself ("we'll reply here") are left alone, and so is the customer calling the business ("you can call us on…", "llámenos", "rufen Sie uns an").
- The resolver runs only when a reply contains a promise, so ordinary replies add no database queries. There is no extra AI request.

#### Languages

Every bot language (`tone.LANGUAGE_NAMES`: English, Spanish, French, German, Portuguese, Italian, Dutch, Arabic, Chinese and Hindi) has its own rules in [`messaging/promise_lexicon.py`](../receptionist/messaging/promise_lexicon.py). They are written in that language's grammar, not translated English keywords:

- **contact phrases** with the customer as the object, so the customer contacting the business never counts;
- **channel verbs** aimed at the customer ("te llamaremos", "wir rufen Sie … an", "给您打电话");
- **"by channel" phrases** ("por correo", "per E-Mail", "عبر واتساب");
- **"here" phrases**;
- a few common words, used to recognise the language (Arabic, Chinese and Hindi are recognised by their script);
- the **replacement sentences** and channel names in that language.

Every sentence is checked against every language's rules, so a reply in a language other than the bot's setting is still covered.

Where meaning is ambiguous, the rules take the safe side. For example, Arabic "سنتصل بك" ("we will contact or call you") is treated as a call, so it is always replaced.

**Fallback for other languages.** A sentence in none of these languages (for example Swahili), with at least four words, is checked only for channel names (WhatsApp, SMS, Instagram, Messenger, email). If it names an unavailable channel, it is removed **without** a replacement, because LeadGenius cannot write in that language. The reply is never answered in English instead. If nothing would be left, the bot's configured language is used. Short labels such as "WhatsApp: 0772 000111" are never touched.

**Not detectable:** a phone-call promise in a language without rules has no channel name to find. Bots can only be set to the ten languages above, so this arises only when the model ignores its language instruction.

### 4.4 Canned replies

The "details received" reply (`tone.text`) now depends on the resolver, counting an address typed in the current message:

- When a channel can reach the customer, it uses `contact_received` ("…they'll be in touch").
- Otherwise it uses `contact_received_here` ("…you can carry on the conversation right here").

Both exist in all four tones and in the nine translations.

## 5. Execution statuses

Requested, accepted, queued, delivered and failed are never conflated.

| What the model sees | Meaning |
|---|---|
| `status: requested`, `awaiting_approval` | Nothing has happened yet. A person must approve |
| `status: completed`, `ok: true` | The action ran. For follow-ups: a task exists and nothing was sent |
| `data.delivery: "queued"` + `delivery_note` | Accepted for sending. It "has not reached anyone yet" |
| `status: failed`, `ok: false`, `error` | It did not happen, and the reason is given |
| `request_human_handoff` completed | A person will pick the conversation up in the inbox. Contact options say whether they can reach out anywhere else |

Outbound customer messages are recorded separately (`ChatMessage.delivery_status`: `SENT` means the provider accepted it, `DELIVERED` means the provider confirmed delivery). The inbox labels follow the same rule ("Sent (provider accepted it)"). AI tools never message customers directly.

## 6. Agent instructions

There is one short rule, `capabilities.COMMUNICATION_POLICY`. It is appended to the shared tool instructions (`tools/agent.py` `INSTRUCTIONS`), which every customer-facing agent uses: receptionist, sales, support, booking and follow-up. It is not copied into each agent.

- **Staff assistants** (`agents/staff.py`, "Ask your team") get `STAFF_COMMUNICATION_NOTE`: LeadGenius cannot place calls, and a queued item has not reached anyone.
- **Dale's product guide** says LeadGenius cannot place phone calls, and that the receptionist only offers working channels for which the customer gave an address.

## 7. API (staff, read-only, every member of the business)

| Endpoint | Returns |
|---|---|
| `GET businesses/{id}/communication-capabilities/` | `voice_calls_supported: false`, `voice_calls_note`, one row per channel with its state, `operational` list |
| `GET businesses/{id}/channels/` | As before, plus the same block as `communication` |
| `GET businesses/{id}/inbox/{conversation_id}/contact-options/` | This customer's options and the accurate follow-up sentence. Location and department scope apply |

Other tenants get 404. The web Channels page and the Flutter Channels screen both show the `communication` block as returned.

## 8. Tests

`receptionist/test_communication_capabilities.py` has 59 tests, with every provider mocked:

- the resolver scenarios: email only, phone without voice, SMS, WhatsApp eligible and ineligible, not set up, awaiting credentials, connected but unverified, provider error, temporarily unavailable (and recovery after a later test or send), disabled, opted out, no details, several channels, marketing, tenant isolation;
- promise detection and replacement;
- **every bot language**: a call promise is replaced in the same language; the customer calling the business is left alone; a working-channel promise is kept and an unavailable one removed; unavailable channels stay unavailable; replacements never add a promise and pass the check again unchanged; the fallback for a language without rules; a Spanish bot end to end;
- engine behaviour: contact options, refused unavailable channel, invalid value, queued compared with delivered, failure, human follow-up, resolver failure;
- the receptionist, sales and support agents end to end;
- the grounded path;
- fallback without a duplicated action;
- a failed tool that cannot become a success claim;
- the canned replies and the API, including that members never see settings, credentials or provider wording.

On the Flutter side:

- `mobile/test/inbox_test.dart` checks that the app shows the server's labels as given.
- `mobile/test/channels_capabilities_test.dart` renders the Channels screen at 320, 390 and 820 px for a full business, an empty business, an API failure and an older server. Layout overflow fails these tests.

## 9. Limitations

- The promise check is pattern based. It covers the common ways each of the ten languages promises contact (§4.3). An unusual phrasing can still get through, in which case the tool results and the prompt rule are the remaining safeguards.
- A phone-call promise in a language without rules cannot be detected (§4.3, fallback).
- A channel counts as `verified` after a real message has been received and sent. "Sent" means the provider accepted the message, not that it was confirmed delivered. No customer channel has been live-tested in a real deployment yet (COM-01).
- The resolver follows `policy.consent_ok`. A `PHONE` consent withdrawal does not block SMS, because SMS consent is recorded separately.
- Voice calling, call tracking and click-to-call are not built.
