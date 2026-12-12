"""
The LeadGenius product guide's engines (Dale). See docs/AI_GUIDE.md.

  catalog    - Product Knowledge + Navigation: what each feature is, where it
               lives (page, section, on-screen anchor), who may use it, and
               the walkthroughs built from it.
  progress   - Progress: the setup checklist, derived from real records.
  diagnose   - Diagnostics: why the assistant may not be answering, from
               real state, each finding with the place to fix it.
  recommend  - Recommendations: the next useful things, from real records,
               minus what the user dismissed.
  intents    - Guide intelligence: which kind of help a message asks for,
               answered from facts first (works with no AI at all).
  actions    - Actions the guide may offer; each runs through an existing,
               permission-checked endpoint and is verified afterwards.
  state      - Per-user, per-business continuity and the analytics events.

dale_guide.py keeps the conversational answer (one AI task through the
shared provider chain); these modules give it, and the apps, structured
facts.
"""
