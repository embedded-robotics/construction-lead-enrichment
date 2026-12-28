# Submission notes

The lead enrichment MVP is ready. You give it an Excel file of leads, and it finds the developer, the person in charge, their contact details and the proof behind each answer. When it can't find something, it says so.

## What I'm sending

- **Code:** https://github.com/embedded-robotics/construction-lead-enrichment (the README covers setup from scratch)
- **Results for the five leads:** `output/lead-results.html`. Please download it and open it in a browser on your computer. Each lead shows the evidence, with links.
- **My AI chats:** sent separately, with keys removed.

## What it found

1. **Stanley, VA:** David Reed, manager and co-owner of Flowerdew Hundred LLC. dreed@reedandreedlaw.com, (540) 860-4875.
2. **Nashua, NH:** Andrew Ciardelli, the contact for Mac Milford Realty LLC and Vice President of Ciardelli Fuel. Please use the fuel company's main line, (603) 673-1336. The first number on the page comes from an airport listing and may not be the right one. The city refused this project in August, so check that it's still going ahead.
3. **Brentwood, MO:** Beau Reinberg, for the Extra Space Storage project. I found only Extra Space's general contacts, nothing direct for him.
4. **Stow, OH:** Evan VanDeusen, the applicant. Please try (330) 523-9156 first, as the first number on the page was only seen in a search preview. I also checked the county record by hand, and it links him to the company that owns the land. The tool didn't find that link itself.
5. **Mount Joy, PA:** Peter McDaniel, Hearthfire Holdings. peter.mcdaniel@hfireholdings.com, 717-884-4687 (company line). The property is for sale, so confirm who will build.

Results can vary a little between runs, because search results and websites change.

## What's left out

- **County property records:** the tool can't search most of them automatically, so it tells you what to look up by hand.
- **Websites that block automated visits:** the report lists the pages it couldn't check.
- **Logins and online hosting:** the app runs on one computer for now.

## What I'm unsure of

- **The method:** it starts with ten planned searches, then follows up on what it finds. I chose them based on where this information is usually public, such as city agendas, planning documents and company records. Your team may work differently or use sources I don't have.
- **The answers:** I had no confirmed answers to compare with. Only Lead 4 has been checked against an outside source, ConstructConnect.
- **The person's role:** public records often name the applicant or company manager, who may not be the one choosing the builder. The report says when this isn't confirmed.

## What's next

1. **Check accuracy** on leads where you already know the right person, then adjust the searches.
2. **Spend less time on pages that won't open.** A lead takes about 5 to 18 minutes. Reading pages in parallel has already cut the time by about 40% in my tests.
3. **Run several leads at once.**
4. **Add county property records,** starting with the counties you work in most.

It would help a lot if you could share a few past leads where you know who the right person was. I'm happy to walk you through everything on a call.

Awais
