# Writing your documents

The site can only answer from what you give it. This guide covers how it
reads documents, how to write them so answers come out right, and a starter
set to prepare.

## How the app reads a document

- **Formats:** Markdown (`.md`, best), plain text, PDF, DOCX.
- **Sections become answers.** Text is split at Markdown headings (`#`, `##`,
  …) into chunks of about 800 characters. Each chunk is searched together with
  its heading, so a heading like `## Developer intern, Acme (2023)` tells the
  search what every sentence under it is about.
- **Levels decide who can read it.** Each document is assigned to one level.
  Until a visitor unlocks that level, its text is excluded from search
  entirely.
- **Citations show where an answer came from:** the document's name and the
  matching passage.
- **Two answering modes.** With an AI key, a model writes the answer from the
  matching sections. Without one, the matching passage is quoted word for
  word, so write it the way you want it read.

## Writing rules

1. **One topic per heading.** One role, one project, one opinion. Don't mix
   two jobs under one heading.
2. **Name things in headings.** `## Payments service rewrite (2024)` finds
   more than `## Project 3`.
3. **State facts plainly:** who, what, when, with what, and with what result.
   Numbers, dates, team sizes, and outcomes answer questions; adjectives don't.
4. **Use the words people will ask with.** If recruiters ask about "Kubernetes",
   write "Kubernetes", not only "container orchestration".
5. **Pick one voice.** First person ("I built…") if the site speaks as you.
   Keep it the same across documents.
6. **Answer the obvious questions directly.** A short FAQ section ("Are you open
   to remote work?") beats hoping the answer is implied somewhere.
7. **Leave out what you wouldn't say to a stranger.** Anything in any level can
   be read by whoever unlocks it, and secret levels are hidden, not private.
   No home address, ID numbers, salary history, or other people's private
   details.
8. **Keep files small and focused:** one file per level or per theme, a few
   hundred to a couple of thousand words each.

## A starter set

| File | Level | Contents |
| --- | --- | --- |
| `about.md` | Entry | Who you are in one paragraph, what you do now, what you're looking for, where you're based |
| `experience.md` | Second | One `##` section per role: title, employer, dates, what you owned, results |
| `projects.md` | Second or third | One section per project: problem, your part, stack, outcome, link |
| `skills.md` | Second | Languages, frameworks, tools, with how and where you used each |
| `education.md` | Entry or second | Degrees, schools, years, notable courses or theses |
| `how-i-work.md` | Third | Working style, values, decisions you're proud of, what you've learned from mistakes |
| `faq.md` | Entry | Direct answers: availability, remote/relocation, languages, how to contact you |
| `beyond-work.md` | Deepest | Interests, side projects, stories: the reward for getting this far |

Write the unlock questions from these documents: each level's questions should
be answerable from the levels before it. Prefer yes/no, number, and
multiple-choice questions; they are graded exactly, with no AI.

## Where to put them

- **Console → Documents**: upload, pick a level. On a host without a
  persistent disk (Render's free plan), uploads vanish on the next restart.
- **The `content/` folder**: committed with the code and indexed at every
  start, so it survives restarts. A subfolder named after a level's id or name
  puts its files in that level; see [content/README.md](content/README.md).
  **In a public repository these files are public**, locked levels included.

## Check it

1. Upload, then ask the questions a recruiter would. Check each citation
   points at the section you expected.
2. Ask something you didn't write about. The site should say it doesn't
   have that, not guess.
3. Later, read **Console → Visitor questions** for what people asked that the
   documents couldn't answer, and fill those gaps.
