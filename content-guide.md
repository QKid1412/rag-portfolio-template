# Writing your documents

The site can only answer from what you give it. This guide covers how it
reads documents, how to write them so answers come out right, and a starter
set to prepare.

## How the app reads a document

- **Formats:** Markdown (`.md`, best), plain text, PDF, DOCX.
- **Sections become answers.** Text is split at Markdown headings (`#`, `##`,
  …) into chunks of about 800 characters. Each chunk is searched together with
  its heading, so a heading like `## Event assistant, Acme (2023)` tells the
  search what every sentence under it is about.
- **Tiers decide who can read it.** Each document is assigned to one tier:
  public (your portfolio, open to everyone), optional (opened by answering
  that tier's questions) or invitation (only people you invite). Until a
  visitor can open a tier, its text is excluded from search entirely.
- **Citations show where an answer came from:** the document's name and the
  matching passage.
- **Two answering modes.** With an AI key, a model writes the answer from the
  matching sections. Without one, the matching passage is quoted word for
  word, so write it the way you want it read.

## Writing rules

1. **One topic per heading.** One role, one project, one opinion. Don't mix
   two jobs under one heading.
2. **Name things in headings.** `## Spring food festival (2024)` finds
   more than `## Project 3`.
3. **State facts plainly:** who, what, when, with what, and with what result.
   Numbers, dates, team sizes, and outcomes answer questions; adjectives don't.
4. **Use the words people will ask with.** If recruiters ask about "first aid",
   write "first aid", not only "emergency response".
5. **Pick one voice.** First person ("I organised…") if the site speaks as you.
   Keep it the same across documents.
6. **Answer the obvious questions directly.** A short FAQ section ("Are you open
   to remote work?") beats hoping the answer is implied somewhere.
   Questions about pay, your notice period or your CV are the exception: once
   you have a contact set up, they always get a fixed "ask me directly, by email
   or LinkedIn" reply, whatever your documents say.
7. **Leave out what you wouldn't say to a stranger.** Anything in an optional
   tier can be read by whoever answers its questions, and answers can be
   guessed or shared. Put what's meant for people you know in an
   **invitation** tier.
   No phone number, home address, ID numbers, salary history, or other
   people's private details. Check the header of an old CV before uploading it.
8. **Keep files small and focused:** one file per tier or per theme, a few
   hundred to a couple of thousand words each.
9. **Link with `[label](https://…)`.** When an answer uses that section, the link
   shows as a button under it and opens in a new tab.

## A starter set

| File | Tier | Contents |
| --- | --- | --- |
| `about.md` | Public | Who you are in one paragraph, what you do now, what you're looking for, where you're based |
| `experience.md` | Public | One `##` section per role: title, employer, dates, what you owned, results |
| `projects.md` | Public | One section per project: problem, your part, stack, outcome, link |
| `skills.md` | Public | Languages, frameworks, tools, with how and where you used each |
| `education.md` | Public | Degrees, schools, years, notable courses or theses |
| `faq.md` | Public | Direct answers: availability, remote/relocation, languages, how to contact you |
| `how-i-work.md` | Public or optional | Working style, values, decisions you're proud of, what you've learned from mistakes |
| `beyond-work.md` | Optional | Interests, side projects, stories: for visitors curious enough to explore |

**Question templates.** [content-templates/](content-templates/README.md)
has 20 fill-in files in English and 20 in Chinese: work and interview
questions, but also food, books, family, opinions on AI or the stock market,
life philosophy, advice for a visitor who's having a bad day, and the silly
ones ("superpower?"). Answer the questions you want, leave the rest empty
(empty questions aren't indexed), and upload.

A locked tier's questions decide who gets in. Ask what a visitor can find in
the public portfolio, or what only people who know you can answer ("When is
my birthday?"). Then check that no public document gives the answer away:
visitors can simply ask the site. Short answers, dates, numbers and choices
are graded with little or no AI, and you set how many wrong answers a visitor
gets per day.

The questions you use as headings also become suggestions under other
answers, but only for visitors who can open the document's tier.

## Where to put them

- **Console → Documents**: upload, pick a tier. On a host without a
  persistent disk (Render's free plan), uploads vanish on the next restart
  unless a database and R2 are set up ([deployment-guide.md](deployment-guide.md)).
  To replace a document, upload the new version and delete the old one:
  uploading the same file name again adds a second copy.
- **The `content/` folder**: committed with the code and indexed at every
  start, so it survives restarts. A subfolder named after a tier's id or name
  puts its files in that tier; see [content/README.md](content/README.md).
  **In a public repository these files are public**, optional and invitation
  tiers included.

## What search engines read

Search engines and AI crawlers never read your documents. They get your
profile (Console → Profile: name, headline, bio, site name and tagline), the
30-second intro if you show it, the names and descriptions of public tiers,
your starter questions and footer links. Write those as you would want them
quoted, and keep anything private out of a public tier's description. Details:
[deployment-guide.md](deployment-guide.md#search-engines-and-ai-crawlers).

## Check it

1. Upload, then ask the questions a recruiter would. Check each citation
   points at the section you expected.
2. Ask something you didn't write about. The site should say it doesn't
   have an answer yet (and tell a joke, if jokes are on), not guess.
3. Later, read **Console → Visitor questions** for what people asked that the
   documents couldn't answer, and fill those gaps. Start with the **To
   answer** filter: visitors pressed a button to say they want those.
