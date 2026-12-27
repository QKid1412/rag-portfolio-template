# Question templates

Fill-in-the-blanks documents that teach your site to answer the questions
people actually ask: the recruiter ones ("Why should we hire you?"), the
small-talk ones ("What's your favourite food?", "Cats or dogs?"), the deep
ones ("What's the meaning of life to you?"), and the ones where a visitor
needs a kind word ("I'm very frustrated, what should I do?"). They suit any
line of work; `by-profession` adds questions for teachers, designers, nurses,
tradespeople, salespeople, researchers and others.

```
content-templates/
  en/   21 files in English
  zh/   21 files in Chinese, written for Chinese (诗词歌赋、星座生肖、甜咸之争、内卷躺平…)
```

The Chinese set isn't a translation: each language asks what people in it
actually ask. Fill in one set or both.

## How to fill one in

1. **Copy the file somewhere outside this folder** (say `my-documents/`,
   which git ignores if you add it to `.git/info/exclude`), so your answers
   don't end up in a commit by accident.
2. **Answer under each `##` question** in first person ("I…"), a few
   sentences each. Be specific: a name, a year, a number, a reason.
3. **Skip what you like.** A question with nothing under it is left out of
   the index, so you can upload a half-filled file. Delete it or leave it.
4. **Reword or add questions freely.** Keep a heading the way a visitor would
   ask it; the heading is searched together with your answer.
5. **The `<!-- … -->` hints are never shown or searched.** Leave them in or
   delete them.
6. **Leave out** phone numbers, home addresses, ID numbers, salary history,
   and other people's names or private details.

## Where each file goes

Upload in **Console → Documents** and pick a tier. A sensible start:

| Kind of file | English | 中文 | Tier |
| --- | --- | --- | --- |
| Work | `about-me`, `career-story`, `projects-in-depth`, `interview-stories`, `working-with-me`, `craft-and-technical-views`, `by-profession`, `faq` | `关于我`、`职业经历`、`项目详解`、`面试问答`、`和我共事`、`专业观点`、`按职业选答`、`常见问题` | Public |
| Everyday | `food-and-drink`, `books-film-music-games`, `hobbies-sports-and-health`, `travel-and-places`, `daily-life`, `just-for-fun`, `poetry-art-and-ideas` | `吃喝`、`书影音`、`爱好与运动`、`城市与旅行`、`日常生活`、`随便聊聊`、`诗词歌赋` | Public, or an optional "Beyond work" tier |
| Views | `opinions-and-hot-topics`, `values-and-philosophy`, `future-and-dreams`, `advice-and-support` | `观点与热点`、`人生哲学`、`未来规划`、`建议与安慰` | Public or optional |
| Personal | `family-friends-and-love`, `growing-up` | `家人朋友与感情`、`成长经历` | Optional or invitation |

- **Some themes answer only from public documents** (Bento, for one). With
  one of those, anything in an optional or invitation tier is unreachable;
  pick a theme with tiers in Console → Appearance, or keep files public.
- **An optional tier needs a question or two** a visitor can answer from your
  public documents (Console → Access tiers).
- Don't upload this README.

## Languages

A visitor gets the answer in the language they asked in, even when your
documents are in the other one (with an AI provider set up). Answers come
out best when the language of the question has its own document, which is
why there are two sets.

## When there's still no answer

Nobody fills in everything. When a question isn't covered, the site says so
and then tells a short joke in the visitor's language (a cold pun in English,
a 冷笑话 in Chinese). Someone who sounds upset gets a kind line instead.
Turn it off or write your own jokes in **Console → Answers & mode**.

After a week or two, read **Console → Visitor questions** for what people
asked that your documents couldn't answer, and add those questions here.
