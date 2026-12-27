"""Whose life a question is about: the owner's, or someone close to them.

"Who's your wife's favourite actor?" is, to a search engine, almost the same
question as "Who's your favourite actor?", so the owner's own answer comes
back as strong evidence and gets pinned on their wife. When a question asks
about someone close to the owner, only passages that mention that person count
as evidence. English and Chinese; no model call.

It also spots a visitor calling the owner's partner something they aren't.

This decides nothing about access, and never adds evidence: it only drops it.
"""

from __future__ import annotations

import re

from app.rag.conversation import Turn


class _Person:
    def __init__(self, asked_en: str, asked_zh: str, mentioned: str) -> None:
        # "your wife", "你老婆", or a question that opens with "老婆最喜欢…" —
        # but not "with your wife" or "给你老婆": there the question is about
        # something the owner does. "Your mother tongue" is nobody's mother.
        self.asked = re.compile(
            rf"(?<!\bto )(?<!\bfor )(?<!\bwith )(?<!\band )\byour (?!business )(?:\w+ )?"
            rf"(?:{asked_en})\b(?! (?:tongue|language))"
            rf"|(?<![给跟和与陪])你(?:的|家|们)?(?:{asked_zh})"
            rf"|(?:^|[\s，。,.])(?:{asked_zh})(?=的|最|喜欢|叫|是|做|多大|几岁)",
            re.IGNORECASE,
        )
        self.mentioned = re.compile(mentioned, re.IGNORECASE)


_PARTNER_ZH = "老婆|妻子|太太|媳妇|夫人|爱人|(?<!面向)对象(?!棋|存储)|伴侣|另一半|女朋友|女友|未婚妻|老公|丈夫|男朋友|男友"
_PARENTS_ZH = "爸|妈|父亲|母亲|父母|爹|娘"
_GRAND_ZH = "爷爷|奶奶|姥姥|姥爷|外公|外婆"
_SIBLINGS_ZH = "哥|姐|弟|妹|兄弟|姐妹"
_CHILDREN_ZH = "孩子|小孩|儿子|女儿|宝宝"

_PARTNER = r"\b(?:wife|spouse|husband|girlfriend|boyfriend|fianc[eé]+)\b|\b(?:my|our|your|a|life) partner\b"
_PARENTS = r"\b(?:parents?|mother|father|mom|mum|dad)s?\b"
_GRAND = r"\bgrand(?:parents?|mothers?|fathers?|mas?|pas?)\b"
_SIBLINGS = r"\b(?:siblings?|brothers?|sisters?|only child)\b"
_CHILDREN = r"\b(?:child(?:ren)?|kids?|sons?|daughters?)\b"

PEOPLE: dict[str, _Person] = {
    "partner": _Person(
        r"wife|spouse|partner|husband|girlfriend|boyfriend|fianc[eé]+|other half|significant other",
        _PARTNER_ZH, f"{_PARTNER}|{_PARTNER_ZH}",
    ),
    "grandparents": _Person(
        r"grand(?:parents?|mother|father|ma|pa)", _GRAND_ZH, f"{_GRAND}|{_GRAND_ZH}"
    ),
    "parents": _Person(
        r"parents?|mother|father|mom|mum|dad", _PARENTS_ZH, f"{_PARENTS}|{_PARENTS_ZH}"
    ),
    "siblings": _Person(
        r"siblings?|brothers?|sisters?", _SIBLINGS_ZH, f"{_SIBLINGS}|{_SIBLINGS_ZH}"
    ),
    "children": _Person(
        r"child(?:ren)?|kids?|sons?|daughters?", _CHILDREN_ZH, f"{_CHILDREN}|{_CHILDREN_ZH}"
    ),
    "family": _Person(
        r"family|relatives", "家人|家里人|亲戚",
        "|".join((
            r"\bfamily\b|\brelatives?\b|家人|亲戚", _PARTNER, _PARTNER_ZH, _PARENTS, _PARENTS_ZH,
            _GRAND, _GRAND_ZH, _SIBLINGS, _SIBLINGS_ZH, _CHILDREN, _CHILDREN_ZH,
        )),
    ),
    "friends": _Person(r"friends?", "(?:最好的)?(?:朋友|闺蜜)", r"\bfriends?\b|朋友|闺蜜"),
}

_PRONOUN = re.compile(r"\b(?:she|her|hers|he|him|his)\b|她|(?<!其)他", re.IGNORECASE)

# Asking for a fact about someone: who, which, how old, what they like.
_FACT = re.compile(
    r"\bfavou?rites?\b|\bnamed?\b|\bhow old\b|\bage\b|\bbirthday\b|\bwho(?:'s| is)\b"
    r"|\bdo(?:es)? .*\b(?:do|like|love)\b|\blooks? like\b|\bwhere\b"
    r"|最喜欢|最爱|喜欢什么|喜欢谁|是谁|叫什么|名字|多大|几岁|年龄|生日|哪里人|在哪"
    r"|做什么工作|什么工作|干什么的|职业|长什么样",
    re.IGNORECASE,
)


def person_asked_about(question: str, history: list[Turn] | None = None) -> str | None:
    """Who, of the people close to the owner, this question is about.

    "What's her favourite food?" is read against the visitor's last two
    questions; without anyone named there, she is probably the owner.
    """
    texts = [question]
    if _PRONOUN.search(question):
        asked = [turn.content for turn in history or [] if turn.role == "user"]
        texts += reversed(asked[-2:])
    for text in texts:
        for name, person in PEOPLE.items():
            if person.asked.search(text):
                return name
    return None


# Love, marriage and feelings, with nobody close to the owner named.
_FEELINGS = re.compile(
    r"\b(?:relationships?|romantic|romance|dating|soulmate|wedding"
    r"|(?:un)?married|marry|marriage|divorced?|(?:you|still|being) single|lonely|loneliness|heartbr\w+|broke up|break-?up"
    r"|in love|true love|first love|love life|love at first sight|(?:perfect|first|ideal) date|date night"
    r"|cry|cried|happiest|saddest|regrets?|emotional(?:ly)?)\b"
    r"|感情|情感|爱情|恋爱|恋人|初恋|暗恋|热恋|失恋|相亲|(?<!面向)对象(?!棋|存储)|脱单|单身|约会|结婚|已婚|未婚|婚姻|婚礼|求婚|催婚|离婚"
    r"|分手|吵架|爱过|爱人|情侣|情人节|孤独|寂寞|伤心|难过|哭|幸福|后悔",
    re.IGNORECASE,
)


def is_personal(question: str, history: list[Turn] | None = None) -> bool:
    """Whether this is about the owner's feelings, partner, family or friends.

    Those are answered from what the owner wrote and nothing more: a made-up
    detail there is about a real person. Being wrong costs little, since the
    answer is still the owner's own words.
    """
    if person_asked_about(question, history) or _FEELINGS.search(question):
        return True
    return any(person.mentioned.search(question) for person in PEOPLE.values())


# Work, and what people ask in an interview.
_WORK = re.compile(
    r"\b(?:work(?:s|ed|ing|place)?|jobs?|careers?|roles?|projects?|teams?|teammates?|colleagues?|co-?workers?"
    r"|managers?|manag(?:e|ed|ing|ement)|leadership|led|mentor(?:ed|ing)?|compan(?:y|ies)|employers?|industry"
    r"|hire[ds]?|hiring|interview|résumé|resume|cv|laid off|layoffs?|promot(?:ed|ion)|qualifications?"
    r"|skills?|experience[ds]?|expertise|strengths?|strong(?:est)?|weakness(?:es)?|achievements?|accomplishments?"
    r"|degrees?|stud(?:y|ied)|majors?|university|college|education|certifi(?:ed|cates?|cations?)"
    r"|tech|technolog(?:y|ies)|technical|stack|tools?|frameworks?|programming|cod(?:e|es|ed|ing|er)|software"
    r"|engineer(?:s|ing)?|develop(?:er|ers|ment|ed|ing)?|architectures?|microservices?|monolith|databases?|backend"
    r"|front-?end|back-?end|full-?stack|apis?|cloud|devops|deploy(?:s|ed|ment|ments|ing)?|ship(?:ped|ping)?|releases?"
    r"|production|bugs?|debug(?:ging)?|testing|unit tests?|code reviews?|commits?|pull requests?|repositor(?:y|ies)"
    r"|deadlines?|requirements?|stakeholders?|clients?|customers?|visa|sponsorship|patients?|clinical|nursing|surger(?:y|ies)|curriculum|classrooms?|marketing|campaigns?|sales|budgets?|accounting|audits?|legal|construction|suppliers?|inventory|licen[cs](?:es?|ed)|exhibitions?|remote|agents?|ai|website|template)\b"
    r"|工作|职业|职位|职责|岗位|公司|行业|入行|跳槽|裁员|被裁|升职|晋升|面试|简历|求职|招聘|签证"
    r"|项目|团队|同事|共事|合作|经理|领导|带人|带团队|管理|客户|需求|开会|会议|截止|排期"
    r"|技能|技术|经验|经历过什么|擅长|强项|优势|优点|弱点|缺点|短板|成就|学历|学位|专业|学的什么|毕业|证书"
    r"|患者|病人|护理|临床|教学|课堂|备课|营销|销售|预算|会计|审计|施工|供应商|执照|资格证|业绩|展览"
    r"|编程|代码|程序|软件|开发|工程师|架构|微服务|数据库|后端|前端|全栈|接口|部署|上线|生产环境|生产事故|测试|调试|网站|性能|加载",
    re.IGNORECASE,
)


def is_work(question: str) -> bool:
    """Whether this is plainly about work: such an answer is never a joke.

    By the words alone. What it misses, the tier of the evidence or the model
    itself still recognises (`RAGService.query`).
    """
    return bool(_WORK.search(question)) or names_a_technology(question)


# Technologies people hire for. The first group are names only a technology
# has; the second are everyday words too, so they need a "do you know" in front.
_TECHNOLOGY = re.compile(
    r"\b(?:kubernetes|k8s|docker|aws|amazon web services|gcp|google cloud|azure|terraform|ansible|jenkins|helm"
    r"|java|kotlin|scala|python|ruby|rails|php|laravel|golang|perl|haskell|elixir|javascript|typescript"
    r"|angular|vue(?:\.?js)?|next\.?js|node\.?js|react\.?js|react native|svelte|jquery|django|flask|fastapi|spring boot"
    r"|postgres(?:ql)?|mysql|mongo(?:db)?|redis|cassandra|dynamodb|elasticsearch|oracle|sqlite|snowflake|databricks|bigquery"
    r"|kafka|rabbitmq|graphql|grpc|websockets?|hadoop|airflow|tensorflow|pytorch|langchain|llms?"
    r"|linux|ios|android|webassembly|blazor|unity|salesforce|sap|power ?bi|tableau|figma)\b"
    r"|\breact(?=\s+(?:experience|developer|projects?|apps?|components?)\b)"
    r"|\bc(?:\+\+|#)|\.net\b"
    r"|(?:\b(?:know|knows|use|used|using|with|learn(?:ed|t)?)\s+|会(?:用|写)?|用过|懂|熟悉|写过|学过|接触过|了解)\s*"
    r"(?:react|go|rust|swift|spring|flutter|express|spark|helm|r)(?![a-z])(?!\s+(?:to|on|for|over)\b)",
    re.IGNORECASE | re.ASCII,
)


def names_a_technology(question: str) -> bool:
    """Whether a particular technology is asked about, by its name."""
    return bool(_TECHNOLOGY.search(question))


def asks_for_a_fact(question: str) -> bool:
    return bool(_FACT.search(question))


def about(person: str | None, hits: list[dict]) -> list[dict]:
    """The hits that can be evidence about `person`.

    Judged on the passage and its heading. The document's title doesn't
    count: "Family and friends" would vouch for everything in it.
    """
    if person is None:
        return hits
    mentioned = PEOPLE[person].mentioned
    return [
        hit for hit in hits
        if mentioned.search(f"{hit.get('section') or ''}\n{hit.get('text') or ''}")
    ]


def _people_in(text: str) -> set[str]:
    return {name for name, person in PEOPLE.items() if person.mentioned.search(text)}


def brought_up_unasked(
    answer: str, notes: str, evidence: str, question: str, history: list[Turn] | None = None
) -> bool:
    """Whether an answer talks about someone only the owner's notes mention.

    The notes go to the model with every question, and it sometimes answers an
    unrelated one with them. `evidence` is the documents the answer cites. A
    short follow-up ("why?") still belongs to the question before it.
    """
    if not (_people_in(answer) & _people_in(notes)) - _people_in(evidence):
        return False
    asked = [turn.content for turn in history or [] if turn.role == "user"][-1:]
    return not (is_personal(question, history) or any(is_personal(text) for text in asked))


# -- the wrong word for the owner's partner --------------------------------

_MALE_EN = r"husband|hubby|boyfriend|bf"
_FEMALE_EN = r"wife|wifey|girlfriend|gf"
_MALE_ZH = "老公|丈夫|男朋友|男友|男票|未婚夫"
_FEMALE_ZH = "老婆|妻子|太太|媳妇|女朋友|女友|女票|未婚妻"


class _WrongWords:
    """Words that can't be the owner's partner, where they mean the partner.

    "Your husband", "do you have a boyfriend", "你老公", "怕老公吗": yes.
    "My husband", "your friend's husband", "are you a good husband",
    "我老公", "你朋友的老公": no, that is somebody else.
    """

    def __init__(self, en: str, zh: str, pronoun_en: str, pronoun_zh: str, right_pronoun: str):
        self.word = re.compile(
            rf"\byour (?:[\w-]+ )?({en})\b"
            rf"|\byou (?:have|got|had|want|need|dating|married to|looking for|seeing|with)"
            rf" (?:an? |any )?(?:\w+ )?({en})\b"
            # Said to the owner, or with nobody named: Chinese drops 你.
            rf"|你(?:的|家|家的|那个|那位|们)?({zh})"
            rf"|(?:^|你|现在|到底|不是)有(?:没有|过)?(?:一?个)?({zh})"
            rf"|(?:^|[\s，。？！,.?!]|怕|被|和|跟|给|爱|惹|陪|骂|哄|对)({zh})",
            re.IGNORECASE,
        )
        self.pronoun = re.compile(rf"\b({pronoun_en})\b|({pronoun_zh})", re.IGNORECASE)
        self.right_pronoun = re.compile(right_pronoun, re.IGNORECASE)


_HE = (r"he|him|his", "(?<!其)他(?!们|妈的)")
_SHE = (r"she|her|hers", "她(?!们)")
# What the owner's partner is -> what they can't be called.
_WRONG = {
    "she": _WrongWords(_MALE_EN, _MALE_ZH, *_HE, rf"\b(?:{_SHE[0]})\b|{_SHE[1]}"),
    "he": _WrongWords(_FEMALE_EN, _FEMALE_ZH, *_SHE, rf"\b(?:{_HE[0]})\b|{_HE[1]}"),
}

_YOUR_PARTNER = re.compile(
    r"\byour (?!business )(?:\w+ )?(?:wife|spouse|partner|husband|girlfriend|boyfriend"
    r"|other half|significant other)\b"
    rf"|你(?:的|家)?(?:{_PARTNER_ZH})",
    re.IGNORECASE,
)
# Anybody else a "he" or "she" in the same question could be.
_SOMEONE_ELSE = re.compile(
    "|".join((
        _PARENTS, _GRAND, _SIBLINGS, _CHILDREN, _PARENTS_ZH, _GRAND_ZH, _SIBLINGS_ZH, _CHILDREN_ZH,
        r"\b(?:friends?|boss|manager|co-?workers?|colleagues?|teacher|ex)\b",
        "朋友(?<!男朋友)(?<!女朋友)|老板|经理|同事|老师|前任|情敌",
    )),
    re.IGNORECASE,
)


def wrong_partner_word(
    question: str, partner: str, history: list[Turn] | None = None
) -> tuple[str, bool] | None:
    """The word by which the visitor got the owner's partner wrong.

    `partner` is "she" or "he". Returns the word as written, and whether it
    is a pronoun; None when nothing is wrong, or it is about somebody else.
    A pronoun counts only when it can be nobody but the partner: they are
    named in the same question, or in the one just before.
    """
    wrong = _WRONG.get(partner)
    if wrong is None:
        return None
    for match in wrong.word.finditer(question):
        word = next(group for group in match.groups() if group)
        before = question[: match.start(match.lastindex)]
        # "老公生气了我好难过" is the visitor's own; "你老公" never is.
        if _is_chinese(word) and "我" in question and not re.search("你(?:的|家|家的|那个|那位|们)?$", before):
            continue
        return word, False

    pronoun = wrong.pronoun.search(question)
    if not pronoun or wrong.right_pronoun.search(question) or _SOMEONE_ELSE.search(question):
        return None
    named = _YOUR_PARTNER.search(question)
    if named:
        return (pronoun.group(), True) if pronoun.start() > named.start() else None
    asked = [turn.content for turn in history or [] if turn.role == "user"]
    if asked and _YOUR_PARTNER.search(asked[-1]) and not _SOMEONE_ELSE.search(asked[-1]):
        return pronoun.group(), True
    return None


def _is_chinese(word: str) -> bool:
    return not word.isascii()
