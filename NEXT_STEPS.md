# Next steps

Not built yet. Listed in the order I'd do them.

## Speed

A lead now takes about 10 to 20 minutes. Measured over about 114 minutes of real runs, the time went on opening pages (32%), Claude reading pages (28%), Claude deciding (16%), Claude sorting search results (13%) and Google searches (11%). Most of it is waiting, because everything runs one step after another.

Times below are estimates, not tested.

- [ ] **Work in parallel within a lead.** Run searches together, and open and read about four pages at once. Still one lead at a time. Likely 4 to 6 minutes per lead.
- [ ] **Wait less.** Give up sooner on slow pages, and remember for a week which sites refuse access. Likely saves 1 to 3 minutes per lead.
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
