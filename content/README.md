# content/

**The four documents here are fictional samples** that match the sample
levels in `config/portfolio.json`, so the site works the moment it starts.
Replace them with your own (or delete them and upload in the console).

Documents in this folder are indexed every time the server starts. Use it
for the documents the site should always have, including on hosts that wipe
uploads on restart (Render's free plan).

```
content/
  about.md               entry level (files at the top)
  work/experience.md     the level with id "work" (or named "Work")
  _drafts/ideas.md       ignored: names starting with _ or .
  README.md              ignored
```

- **Formats:** `.md`, `.txt`, `.pdf`, `.docx`.
- **Levels:** a subfolder named after a level's id or name puts its files in
  that level. Level ids are in `config/portfolio.json`. Anything else goes
  to the entry level.
- **Changes:** edit or delete a file and restart (or redeploy). Only changed
  files are re-indexed. Deleting a content document in the console lasts only
  until the next restart; delete the file instead.
- **Privacy:** this folder is committed and built into the image. In a public
  repository, every file here is public, **including files in locked or
  secret levels**. Keep private documents out of git and upload them in the
  console, or make the repository private.

How to write documents that answer well: [content-guide.md](../content-guide.md).
