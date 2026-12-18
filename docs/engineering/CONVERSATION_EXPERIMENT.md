# Conversation and WhatsApp experiment

Status: **experiment, disabled by default, not approved for real users.** WhatsApp
and native apps are listed as out of scope in `CLAUDE.md` and `docs/PRD.md`. This
experiment exists because the owner asked for it on 16 Dec 2026. The scope change
itself is recorded as Proposed (ADR-11 to ADR-13 in `docs/delivery/DECISION_LOG.md`)
and is not accepted.

What works offline today:
- the channel-independent contract and router;
- guided flows (greeting, help, menu, topic choice);
- urgent interruption, using the existing provisional rules;
- personal-advice and scope refusals, using the existing question screen;
- a fictional mock evidence service with failure and timeout handling;
- Twilio webhook authentication;
- a Dialogflow ES adapter, tested only against a fake transport;
- temporary in-memory state.

Pending live verification or further approval:
- connecting the Twilio sandbox;
- opening a public tunnel;
- making live Dialogflow calls;
- using the real evidence engine.

## Components

| File | Role |
| --- | --- |
| `app/schemas/conversation.py` | `ConversationRequest` / `ConversationReply`, shared by every channel |
| `app/services/conversation/router.py` | The one place where decisions are made |
| `app/services/conversation/intents.py` | `LocalIntentRecognizer` (default) and `DialogflowRecognizer` |
| `app/services/conversation/state.py` | In-memory, expiring, capped state; holds no message text |
| `app/services/conversation/evidence.py` | `EvidenceService` protocol and `AfyaHerEvidenceService` (the shared engine). The fictional `MockEvidenceService` lives in `backend/tests/conversation_fakes.py`, for tests only |
| `app/services/conversation/twilio.py` | Signature check, form parsing, sender hashing, TwiML |
| `app/api/v1/conversation.py` | Thin adapters: `POST /api/v1/conversation` (JSON) and `POST /api/v1/channels/whatsapp/webhook` |

Both endpoints return **404** unless they are enabled with `CONVERSATION_ENABLED` and
`WHATSAPP_ENABLED`. Neither appears in the published OpenAPI contract. The JSON
endpoint refuses `channel: "whatsapp"`, so the signature check cannot be bypassed
through it.

## Request lifecycle (WhatsApp)

```
User's phone -> WhatsApp (Meta) -> Twilio -> HTTPS POST (form body, X-Twilio-Signature)
  -> tunnel -> FastAPI webhook
      1. 404 unless WHATSAPP_ENABLED; 503 if token, URL or id secret are missing
      2. 415 unless form-encoded; 413 above 16 KiB; 400 if not valid form data
      3. 403 unless the signature matches (constant-time compare)
      4. 400 unless From is "whatsapp:..." and MessageSid looks like a Twilio SID
      5. media-only or over-long messages get a fixed reply; media is never fetched
      6. From -> HMAC-SHA256 -> opaque conversation id ("wa_..."); the number is dropped
      7. ConversationRouter.handle(ConversationRequest)
           a. duplicate MessageSid -> empty reply
           b. urgent wording first, then self-assessment refusal before recognition
           c. intent: local rules, or Dialogflow with local fallback on error or timeout
           d. guided flows -> fixed copy
           e. questions -> existing screen_question (personal advice, scope)
              -> evidence service with timeout -> channel evidence policy
           f. save topic and step only; log channel, intent and reply kind only
      8. Reply -> plain text (sources and quick-reply hints added) -> TwiML <Message>
  <- 200 application/xml, Cache-Control: no-store
Twilio -> WhatsApp -> user
```

Web and mobile skip steps 2 to 6. They send JSON with their own opaque
`conversation_id` and `message_id`, and receive `ConversationReply` as JSON with
structured `quick_replies` and `citations`.

## Webhook authentication

Twilio signs every request. It takes the full webhook URL, appends each POST
parameter's name and value sorted by name (no delimiters), computes HMAC-SHA1 with
the account auth token, and base64-encodes the result into `X-Twilio-Signature`. Our
implementation reproduces the worked example on Twilio's security page
(`L/OH5YylLD5NRKLltdqwSvS0BnU=`), and a test pins it.

- **Use the configured URL, not the request URL.** Behind a tunnel, FastAPI sees
  `http://127.0.0.1:8010/...`, but Twilio signed `https://<tunnel-host>/...`.
  `TWILIO_WEBHOOK_URL` must be exactly the URL entered in the Twilio console,
  including any query string. If it differs at all, every request gets 403. That
  is the safe way to fail.
- **What the signature proves:** that the sender knew the auth token. It does
  not stop a replay of a captured request. Duplicate detection by `MessageSid`
  absorbs replays only within the state TTL. There is no timestamp in the scheme.
- **Not implemented:** JSON webhooks (`bodySHA256`), auth-token rotation (a
  secondary token), and Twilio's IP ranges. Rotating the token means a restart
  with the new value.
- **Secrets:** read from the environment as `SecretStr`, never logged, and never
  in fixtures. Tests use obvious placeholder values.

## Intent routing

Intents steer the guided flows only. They never make a safety decision and never
turn a question into an answer.

| Intent | Local rule (English) | Effect |
| --- | --- | --- |
| greeting | "hi", "hello", "habari"... (≤4 words, no `?`, no topic named) | Welcome, limits, urgent line, topic menu |
| help | "help", "what can you do" | Limits and how to ask |
| menu | "menu", "topics", "back", "0" | Clear topic, show menu |
| select_topic | "1"–"3" while on the menu, or a short topic name | Remember topic |
| ask_question | ≥3 words or contains `?` | Safety screen, then evidence |
| goodbye | "bye", "thanks" | Forget state |
| fallback | anything else | Ask to rephrase |

"STOP" is deliberately not an intent: WhatsApp and Twilio reserve it for opting
out.

**Dialogflow (ES, `detectIntent` REST)** is optional (`INTENT_RECOGNIZER=dialogflow`):
- The agent's intent display names must equal the names in the table. A `topic`
  parameter is accepted only if it is a menu topic.
- Results below 0.5 confidence, unknown intents, bad responses, network errors
  and timeouts all fall back to the local rules.
- Opaque IDs over the [ES limit of 36 characters](https://docs.cloud.google.com/dialogflow/es/docs/agents-sessions) are hashed to 36 hex characters.
- The host is fixed to `dialogflow.googleapis.com`, and the project id is
  validated.
- This adapter supports Dialogflow ES only.

### Dialogflow ES authentication

Keep `INTENT_RECOGNIZER=local` for offline testing. The local rules need no Google
credentials. Live tests require the owner’s Google account setup. Use synthetic messages only.

For an approved private test, set `CONVERSATION_ENABLED=true`,
`INTENT_RECOGNIZER=dialogflow` and `DIALOGFLOW_PROJECT_ID` in `backend/.env`.
Choose the project containing the ES agent. Leave `DIALOGFLOW_ACCESS_TOKEN` empty
to use [Application Default Credentials](https://docs.cloud.google.com/docs/authentication/application-default-credentials).
The identity needs permission to call [detectIntent](https://docs.cloud.google.com/dialogflow/es/docs/reference/rest/v2/projects.agent.sessions/detectIntent).

- For a local backend, run `gcloud auth application-default login` under the same
  OS user as the API. Alternatively, export `GOOGLE_APPLICATION_CREDENTIALS` in
  the backend process environment pointing to a trusted credential configuration
  outside the repository. The settings loader alone does not export variables.
  Containers need a readable path inside the container, mounted read-only.
- The first eligible message triggers discovery. The backend caches credentials
  in memory and lets `google-auth` refresh missing or expiring access tokens before
  requests. Authentication and the REST call share `DIALOGFLOW_TIMEOUT_SECONDS`
  (default 3 seconds). Discovery failures, refresh failures, rejected requests and
  timeouts return local results without replaying the message.
- For temporary development testing, a nonempty `DIALOGFLOW_ACCESS_TOKEN`
  takes precedence and bypasses ADC. It cannot refresh. If rejected, local rules
  apply. Clear it and restart the backend to restore ADC.
- Keep credentials out of source control, frontend settings, logs and screenshots.
  Offline tests use fake credentials and a fake REST transport.

**Why urgent screening comes before Dialogflow:** so that urgent wording is never
delayed by, or dependent on, a third-party call. Even so, messages that pass urgent and personal self-assessment
screening are sent to Google when Dialogflow is on. See the privacy review below.

## Session state (milestone 10)

**Requirements.** A conversation needs to remember:
- the selected topic;
- the guided-flow step;
- which message IDs it has already processed (for duplicate webhooks).

It does not need the message text, previous answers or the phone number.

| Option | Verdict |
| --- | --- |
| Nothing server-side | Not possible for WhatsApp: the client can't send context back, and duplicates couldn't be detected |
| **In-memory, TTL, capped (implemented)** | Topic, step, last activity, ≤50 recent message ids per conversation; 30 min TTL; ≤1000 conversations; lost on restart |
| Redis | Excluded by the brief. It would be needed for multiple workers or restarts |
| Database | Rejected: it becomes chat-history storage, which is out of scope |

Consequences:
- **Single process only.** Two workers would each have their own state and
  duplicate detection.
- **A restart forgets topics** and may re-process a webhook retry that arrives
  across the restart.
- **Opaque id.** The id is an HMAC of the WhatsApp sender with
  `CONVERSATION_ID_SECRET`. The same person gets the same id until the secret
  changes, so it still identifies a person to anyone who holds the secret. Treat
  it as pseudonymous, not anonymous.
- **Questions are not kept.** If a question arrives before a topic is chosen, the
  user is asked to choose a topic and then ask again.
- **Relation to ADR-06.** Proposed ADR-06 says context should be held by the
  client. WhatsApp makes that impossible, so ADR-12 proposes this narrow
  server-side exception. Web and mobile could still hold their own context later.

## Synchronous vs asynchronous messaging

**Synchronous (implemented).** The reply goes back as TwiML in the webhook's HTTP
response:
- Simple, with no outbound credentials and no background jobs.
- The whole turn has to fit inside Twilio's webhook timeout. Twilio's security
  page does not state that timeout, so check Twilio's webhook documentation
  before relying on a number.
- The defaults (8 s evidence timeout, 3 to 4 s intent timeout) keep a turn
  short. The mock evidence service answers instantly.

**Asynchronous (not implemented).** The webhook returns empty TwiML at once, and
the answer is sent later through Twilio's Messages REST API:
- Needed if the real engine plus verification is slow.
- Requires an outbound API credential, a task runner and retry handling. Without
  a queue or Redis, work is lost if the process dies.
- WhatsApp only allows free-form replies within the customer-service window that
  the user's message opens.
- Recommendation: stay synchronous until measured latency of the approved
  evidence path says otherwise.

**Streaming** is not used on any channel. Unverified medical text is never
streamed (ADR-07).

## Replacing the mock with the AfyaHer evidence engine (milestone 9)

**Done 17 December 2026.** The running app and the WhatsApp sandbox always use
`AfyaHerEvidenceService`; the mock is a test double only. See
`docs/delivery/PROGRESS.md`. The plan below is kept for reference.

The router depends only on `EvidenceService.answer(topic, question)`. The
replacement is an adapter, not a second knowledge base:

1. Add `AfyaHerEvidenceService` that calls `app.services.questions.answer_question`
   with `EducationalRequest(topic, question)` and the app `Settings`.
2. Map its result:
   - an `AnswerResponse` gives `ANSWERED` with `label = grounding`
     (`development_unreviewed` today, `approved` only once clinically approved
     content exists);
   - an abstention `QuestionResponse` gives `INSUFFICIENT`;
   - `SERVICE_UNAVAILABLE` raises `EvidenceUnavailable`.
3. Turn `short_answer`, key points and citations into reply text of at most 1600
   characters plus `ConversationCitation`s. Never truncate mid-claim; if it is
   too long, reply with a limitation instead.
4. Leave the channel policy unchanged. WhatsApp shows only `approved` or
   `fictional_mock`, so with today's corpus WhatsApp would always answer
   "limited to reviewed information". That is intended.
5. Wire it in `factory.py` behind an explicit setting, add contract tests with
   the synthetic answers library, and remove `fictional_mock` from the WhatsApp
   policy before any non-test use.

Preconditions: an owner decision on ADR-11, clinically approved passages for any
real-user channel, and the privacy review below.

## Third-party data handling: review before real questions

This is a list of what must be reviewed, not legal advice or a conclusion. No
review has been done.

- **Kenya Data Protection Act, 2019.** Health information is treated as sensitive
  personal data. Before any real user message is processed, review:
  - lawful basis and explicit consent wording;
  - registration with the ODPC as a data controller or processor;
  - a data protection impact assessment;
  - cross-border transfer, since Twilio, Meta and Google process data outside
    Kenya.
- **Meta (WhatsApp).** Meta and WhatsApp see message metadata, and WhatsApp
  Business has its own policies. Review:
  - the WhatsApp Business Messaging and Commerce policies on health topics;
  - opt-in requirements;
  - the 24-hour session rule.
- **Twilio.** Message bodies and phone numbers pass through Twilio and are kept
  in its message logs. Review:
  - Twilio's data processing addendum;
  - message-body retention and redaction settings;
  - the region.
- **Google (Dialogflow).** Eligible message text is sent to Google when enabled.
  Review:
  - the data processing terms;
  - agent interaction logging and data retention settings;
  - the region.
  Until that review, prefer the local recogniser.
- **Tunnel provider.** The tunnel sees all traffic in plain text at its edge.
  Review its terms before use, and only with synthetic messages.
- **Our side.**
  - Nothing is stored except the expiring state above.
  - Logs carry only channel, intent and reply kind; tests check that message
    text, numbers and tokens are absent.
  - Uvicorn access logs record path and status only.

## Stage 1 — owner-only WhatsApp Sandbox

Use the [Twilio Sandbox guide](https://www.twilio.com/docs/whatsapp/sandbox).
Only the owner's joined phone and synthetic messages are approved. Twilio,
Meta and the tunnel operator may process phone numbers and message content.
Do not capture or share credentials, traffic dumps or screenshots.

1. Sign in and confirm the Sandbox terms. Send the prefilled join message
   from the owner's WhatsApp and wait for Twilio's confirmation.
2. In the ignored `backend/.env`, keep `WHATSAPP_ENABLED=false`,
   `CONVERSATION_ENABLED=false`, `INTENT_RECOGNIZER=local` and
   `DEV_EVIDENCE_ENABLED=false`. Use the correct account's `TWILIO_AUTH_TOKEN`
   and a separate high-entropy `CONVERSATION_ID_SECRET` of at least 32 characters.
   Set `TWILIO_WEBHOOK_URL` to the assigned HTTPS origin followed by
   `/api/v1/channels/whatsapp/webhook`. No query, fragment or trailing slash.
3. From `backend/` run `.venv/bin/python -m scripts.whatsapp_sandbox`.
   Running this command explicitly enables WhatsApp for this listener only.
   It forces local intents, the shared evidence engine and disabled development
   answers regardless of the main app's settings. With no approved evidence it
   replies that it lacks checked information: no fiction, no unreviewed text. Restart after any change to the URL.
   Enter the joined number at the hidden prompt with + and country code.
   Only its keyed HMAC is kept for the sender check. This listener binds to
   `127.0.0.1:8011` with one POST route. Access logging, proxies' forwarded
   headers, docs, schema, redirects and WebSockets are disabled. Do not tunnel
   the main app, frontend, Typesense or Ollama.
4. Verify unrelated paths return 404 and an unsigned form POST returns 403.
   Only then use a temporary HTTPS ngrok endpoint with inspection disabled.
   With an available configured agent and assigned domain, run
   `ngrok http http://127.0.0.1:8011 --inspect=false` in a separate terminal.
   Verify the assigned HTTPS origin and inspection setting. If the origin has
   changed, update the webhook URL and restart the listener before testing.
5. In Sandbox settings set **When a message comes in** to the exact
   `TWILIO_WEBHOOK_URL`, method POST. Save. Leave status callbacks unset.
6. Send `Hello`, `1`, `What is PCOS?`, then `bye` separately. Wait for each
   reply. Expect a menu, topic selection, explicitly fictional answer and
   goodbye. Send `stop` last to disconnect. Twilio manages membership and
   may consume STOP without notifying the application. A forwarded signed
   STOP clears the sender's session and produces empty TwiML.
7. Close the test tunnel immediately, verify it is absent, stop the listener,
   remove the temporary webhook from Twilio and set `WHATSAPP_ENABLED=false`.

## Verification record — 17 December 2026

The owner confirmed joining. The prior tunnel to port 3000 was stopped with
approval and the agent reported zero active tunnels. No live WhatsApp reply
or live Google call has yet been verified. The general API on port 8010 is
unsuitable for tunnelling.

The offline suite covered valid and invalid signatures, sender filtering,
route isolation, duplicate delivery, expiry, bounded storage, opt-out handling,
urgent precedence, personal refusal, greeting, selection, open questions,
credential refresh, failure, timeout, local fallback and log exclusions.
The HMAC test compares against keyed SHA-256, truncated to 40 hex digits.
Replays are accepted after expiry, eviction, state clearing or process restart.
Signatures alone cannot prove freshness. Ten signed synthetic TestClient
turns had median latency 4.29 ms and maximum 6.70 ms. Live network and provider
latency for a valid Twilio message remain unmeasured.

The originally configured domain was unavailable on the working ngrok account.
With the owner's approval the test switched to the assigned free HTTPS domain.
Inspection was disabled. Public POST probes to health, OpenAPI, questions and
conversation returned 404. An intentional unsigned webhook probe returned 403
in 1,338 ms and produced the expected signature rejection warning. A signed
loopback POST for a synthetic sender outside the allowlist returned 200 with
empty TwiML in 11.30 ms. This verifies URL loading and sender exclusion only.

The owner initially received Twilio's demo reply. The incoming field later
showed the correct webhook and POST method. One additional connection was
observed after the probes. With inspection off, this cannot establish a valid
Twilio delivery or an AfyaHer reply. The temporary agent subsequently timed
out. Its management port was offline and the other agent listed zero tunnels.
WhatsApp was disabled for future backend starts. Stop the existing loopback
listener and remove the temporary URL in Twilio. Reconfirm the assigned domain
before any retry. Live menu, topic, fictional answer, STOP and end-to-end latency
remain unverified.

Backend verification from `backend/` used `uv lock --check`,
`.venv/bin/ruff check .`, `.venv/bin/ruff format --check .` and
`timeout 90 .venv/bin/pytest -q`. Lock and lint checks passed, 102 files were
formatted, 894 tests passed, one known Swahili gap was expected to fail and
Starlette emitted one TestClient deprecation warning.

A subsequent workspace run with the isolated listener's explicit mock-only
guard and concurrent evidence-engine edits passed 906 tests with the same
expected failure and warning. Ruff lint and formatting passed across 103 files.
The isolated listener rejects a non-mock engine before binding a port.

## Listener retry — 17 December 2026

A new free ngrok domain invalidated the previous signing URL. The running
listener returned 403 for a local test signed for the new address. A restart
using the short command initially failed because WhatsApp was disabled in the
main settings. The launcher now opts in for its own process. After restart a
signed synthetic non-owner POST returned 200 with empty TwiML in 34.51 ms.
The tunnel session ended before an owner reply could be confirmed.
No end-to-end success inferred. No credentials or sender values recorded.

## Stage 2 — separate local ES verification

After closing the Sandbox tunnel, select the project that owns the existing
ES agent. Check the [Dialogflow API](https://console.cloud.google.com/apis/library/dialogflow.googleapis.com)
is enabled and use an identity with detectIntent permission. Follow the ADC
instructions above. Compare existing intent display names and topic parameters
with the table before editing the agent. Keep fulfillment and medical content
out of this integration. Exercise greeting, topic selection and an open-ended
synthetic prompt against the local recognizer and verify the returned source
is `dialogflow`. A local fallback alone cannot confirm live connectivity.
Keep WhatsApp disabled and do not tunnel the JSON API.

## Known limitations

- The urgent and personal-advice rules are the existing provisional, English-only
  rules. Personal self-assessment patterns are provisional. Swahili urgent
  wording remains a known gap. Clinical review is required.
- Multi-turn means guided state only. A follow-up such as "tell me more" is
  answered as a new question about the selected topic; no earlier answer is
  remembered.
- The isolated listener ignores proxy headers. Requests through the tunnel
  share the loopback limit of 12 webhook POSTs per minute.
- All copy is provisional and needs product and clinical review.
