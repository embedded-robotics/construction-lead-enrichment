# Next steps

Ticked items are done. The rest are not built yet, listed in the order I'd do them.

## Speed

A lead takes about 5 to 18 minutes, measured on the five trial leads. Working in parallel cut the time by about 40% on the four leads that could be compared. Much of what is left is waiting for pages that never open, and for Claude to decide, which has to happen in order.

- [x] **Work in parallel within a lead.** Searches run together, and up to four pages open and are read at once. Still one lead at a time.
- [ ] **Wait less on pages that will not open.** Next in line. No searches or steps are skipped. Likely saves 1 to 3 minutes per lead (an estimate, not tested).
  - Give up after 15 to 20 seconds instead of 45, with longer for PDFs, because council files can be large and slow.
  - Skip the second try when the first one timed out.
  - Remember for a week which sites refuse access, and use their search previews straight away.
- [ ] **Several leads at once.** Only after single leads are fast and reliable.
- [ ] **Early answer.** Show a first result as soon as the applicant is found, marked "still checking", then improve it.
- [ ] **Run in the background.** Process new leads overnight, so results are ready in the morning.
- [ ] **Quick mode (optional).** Stop once the evidence is strong. Faster, but it may miss better contacts, so it should not be the default.

## Access

- [ ] **Assisted run (`--assist`).** Pause so a person can pass a "verify you are human" check. The normal run stays fully automatic.
- [ ] **Test from a US server**, to see which refusals depend on location.
- [ ] **County property portals.** The tool can't search most of them itself, so it lists the owner lookup in the report.

## Interface

- [x] **A simple UI** (React and FastAPI).
- [ ] **A login**, before anyone uses it on a shared server.
