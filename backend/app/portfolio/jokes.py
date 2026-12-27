"""What the site says when the portfolio has no answer: honesty, then a joke.

"I don't have that" is the right answer to a question the documents don't
cover, but on its own it ends the conversation. A short, harmless joke after
it keeps things friendly without pretending to know anything. The owner can
turn this off or replace the jokes in Console → Answers & mode.

Two rules keep it kind:

* The reply follows the visitor's language: a question written in Chinese
  gets the Chinese wording and a Chinese joke.
* Someone who sounds upset never gets a joke. They get a short, kind line
  instead.

(The patterns below avoid backslash escapes on purpose: word edges are
lookarounds, and the Chinese range is written with the characters themselves.)
"""

from __future__ import annotations

import random
import re

# Built-in jokes, used when the owner hasn't written their own.
# English: mostly from 15Dkatz/official_joke_api (MIT licence),
# https://github.com/15Dkatz/official_joke_api, plus a few folk puns.
# Chinese: mostly from Vtuber-plan/chinese_joke (MIT licence),
# https://huggingface.co/datasets/Vtuber-plan/chinese_joke, lightly edited;
# the last ten are from LooksJuicy/ruozhiba-punchline (Apache 2.0),
# https://huggingface.co/datasets/LooksJuicy/ruozhiba-punchline.
DEFAULT_JOKES_EN = (
    "Why don't scientists trust atoms? Because they make up everything.",
    'I tried to get a reservation at the library, but they were fully booked.',
    "What's the best thing about Switzerland? I don't know, but the flag is a big plus.",
    "There's a new restaurant on the moon. Great food, but no atmosphere.",
    "What's the hardest part about skydiving? The ground.",
    "Why do birds fly south for the winter? It's too far to walk.",
    "What do you call a boomerang that won't come back? A stick.",
    'What was more important than the invention of the first telephone? The second one.',
    'What do you call a fly without wings? A walk.',
    "Can a kangaroo jump higher than the Empire State Building? Of course. Buildings can't jump.",
    "What's the difference between ignorance and apathy? I don't know and I don't care.",
    "Have you heard the rumour about butter? Never mind, I shouldn't spread it.",
    "Why do you never see elephants hiding in trees? Because they're really good at it.",
    "Want a brief explanation of what an acorn is? In a nutshell, it's an oak tree.",
    "Why do scuba divers fall backwards into the water? If they fell forwards, they'd still be in the boat.",
    "I got fired from the keyboard factory. Apparently I wasn't putting in enough shifts.",
    'Hawaii passed a law limiting how loudly you can laugh. Now you can only use a low ha.',
    'My brother always tore the last pages out of my comic books. I had to draw my own conclusions.',
    '"I didn\'t see you at camouflage training this morning." "Thank you very much, sir."',
    "I bought a stereo for a dollar. The volume was stuck on high, but I couldn't turn it down.",
    'My friends wrote maths equations on me while I slept. You should have seen the expression on my face.',
    'How many optometrists does it take to change a light bulb? One or two? One… or two?',
    "What's E.T. short for? Because he's only got little legs.",
    'How many seconds are there in a year? Twelve: January 2nd, February 2nd…',
    "Why did the invisible man turn down the job? He couldn't see himself doing it.",
    'What do you call a dad who fell through the ice? A Pop-sicle.',
    "What do you call an elephant that doesn't matter? An irrelephant.",
    "I'm reading a book about anti-gravity. It's impossible to put down.",
)

DEFAULT_JOKES_ZH = (
    '企鹅的肚子为什么是白的？因为手太短，洗澡只洗得到肚子。',
    '有只企鹅闲得没事，把自己的毛拔光了，说：“真冷。”续集：有只北极熊也闲得没事，把毛拔光了，说：“那企鹅说得没错……”',
    '北极熊嫌雪地刺眼，要戴墨镜，可墨镜找不到了，只好闭着眼在地上爬来爬去找，手脚都爬得脏兮兮的。终于戴上墨镜，一照镜子：“哦，原来我是一只熊猫。”',
    '绿豆跟女朋友分手了，一直哭一直哭……结果，它发芽了。',
    '两颗番茄逛街，第二颗一直问“我们去哪儿”。第一颗终于回过头：“我们是番茄，番茄会说话吗？”',
    '大热天，两根香蕉走在路上。前面那根说：“好热，我要把衣服脱掉。”它把皮剥了——后面那根就滑倒了。',
    '米饭和包子打架，米饭人多势众，见到包着的就打：糖包、肉包、蒸饺无一幸免。粽子被逼到墙角，把衣服一撕：“看清楚，我是卧底！”',
    '乌龟从蜗牛身上碾了过去。蜗牛醒来，警察问它当时的情况。蜗牛：“我不记得了，当时它速度太快了……”',
    '蜗牛妈妈：“你也不小了，明天带你去隔壁村相亲。”小蜗牛：“我才 12 岁，还没到法定年龄呢！”蜗牛妈妈：“等咱们走到那儿，你就够岁数了。”',
    '小蜗牛刚爬过一座桥，桥就轰隆一声塌了。它擦擦汗：“妈呀，要不是我跑得快，小命就没了。”',
    '煮螃蟹时，一只螃蟹顶开锅盖：“好热！”锅里另一只说：“想红，就得忍着。”',
    '超市里，一只五花大绑的螃蟹正拼命从 18.9 元的冰柜往 28.9 元的冰柜爬。多么励志。',
    '弟弟：“哥，蚊子好多。”哥哥：“把灯关了，蚊子就看不到我们了。”关灯后飞进来一只萤火虫。弟弟：“哥，完了，蚊子提着灯笼来找我们了！”',
    '老虎感冒了，想吃熊猫。熊猫哭着问为什么。老虎：“广告上说了，感冒就要吃白加黑。”',
    '熊猫遇见从超市气冲冲出来的袋鼠：“怎么了？”袋鼠：“他们不让我进，非让我先存包！”',
    '蚂蚁看电影，大象坐到前排挡住了屏幕。蚂蚁气得跑到大象前面一排坐下，回头恶狠狠地说：“被我挡住，你也不爽吧！”',
    '眼镜蛇高度近视，跟大象第一次约会。客套完，它对着大象的鼻子说：“来就来吧，还牵头猪来，太客气了。”',
    '鸭子和螃蟹赛跑同时到终点，裁判让它们石头剪刀布决胜负。鸭子大怒：“黑哨！它永远出剪刀，我永远出布！”',
    '一只猴子求阎王让它投胎做人。阎王：“那得先把毛拔光。”刚拔一根，猴子就喊疼。阎王：“一毛不拔，还想做人？”',
    '新来的伙计做事特别细致：打扫鸟笼花了一小时，清洗鱼缸花了两小时，又问老板还有什么要做。老板：“你带乌龟去散散步吧。”',
    '第一次坐飞机的人往窗外一看：“哇，飞得真高，人都像蚂蚁一样！”邻座：“那就是蚂蚁，飞机还没起飞。”',
    '顾客：“你们这一两的包子怎么这么小？”老板：“刚出锅时挺大，你不买。大冬天的，热胀冷缩懂不懂？”',
    '包子涨价了。顾客：“肉涨价，素包子凭什么涨？”老板：“做包子的师傅要吃肉啊！”',
    '超市试吃速冻饺子，促销员热情地让我尝一个。我吃完，她认真地问：“熟了吗？熟了我就捞起来了。”',
    '罪犯越狱被抓回来。警察：“为什么逃跑？”罪犯：“伙食太差。”警察：“那你用什么弄断的铁窗？”罪犯：“中午的馒头。”',
    '大学室友聚会，感叹当年穷，五毛钱买一个馒头三个人分。酒过三巡，当年负责买馒头的那位说出惊天内幕：那时候五毛钱能买两个。',
    '一位女士怒气冲冲地找经理：“你们卖给我的象牙盒是假的！”经理：“夫人，那只能说明那头大象镶过假牙。”',
    "学生：“历史名人都在姓后带个'子'，孔子、孟子、孙子，包拯为什么不叫包子？”老师：“他怕被人吃掉。”",
    '同事说：“电脑开机要半小时，换一批吧。”主任：“那你不会提前半小时来？”',
    '顾客吃完饭一看账单：“三万？太贵了！对同行打个折吧？”老板：“您也开餐厅？”“不是，我是抢钱的。”',
    '考试前，小 A 为讨个好兆头，早餐吃一根油条两个鸡蛋，寓意 100 分。结果第一个鸡蛋是双黄蛋，他想了想，第二个没敢吃。成绩出来，他大叫：“真准！”——18 分。',
    '老师：“觉得自己很蠢的同学请站起来。”过了一会儿，一个男生慢慢站起来。老师：“你觉得自己蠢？”男生：“不，老师，我是不忍心让您一个人站着。”',
    '小时候老师问理想，有人要当科学家，有人要当医生，我说想打工，大家都笑我。前几天同学聚会才发现，只有我的理想实现了。',
    '填空题：高山对大海说：“你如此宽广，如此浩瀚，如此澎湃！”大海对高山说：（\u3000）。有个同学填：“谢谢夸奖。”',
    '小明家的狗会算数：问 1+1，它叫两声；问 2+2，叫四声。有天邻居说这狗疯了，叫了一整夜。原来小明问它：一万加一万等于几？',
    '小明：“爸爸，我会不会是傻孩子？”爸爸：“傻孩子，你怎么会是傻孩子呢？”',
    '朋朋回家说：“我今天得奖了！老师问鹦鹉有几条腿，我说三条。”妈妈：“应该是两条啊。”朋朋：“其他同学都说四条，我最接近！”',
    "考试中广播响了：“同学们请注意，第 9 题有错误：'李雷以每小时 50 公里的速度走路……'请把李雷改成韩梅梅。”",
    "老师：“请用'要么……要么……'造句。”学生：“气球五毛一个，要么？要么？”",
    '小明：“爸爸，我是全班力气最大的！老师说只有我一个人能拖全班后腿。”',
    '老师：“一个傻瓜提的问题，十个聪明人也回答不了。”学生：“难怪我考试总不及格。”',
    '学生：“老师，李白用的墨水是白色的吗？”“不是啊。”“那书上为什么说李白字太白？”',
    '有个同学天天上课睡觉。有一天他迟到了十分钟，数学老师说：“别再迟到了，不然睡眠不足。”',
    '美术课交作业，一个学生说：“老师，能把我的放最上面吗？我画的是鸡蛋，怕压碎了。”',
    '物理考试：“为什么游泳上岸会觉得冷？”标准答案是水蒸发吸热，有位同学写的是：岸上风大。',
    '数学老师姓宇文。有同学喊他“宇老师”，他纠正：“我复姓宇文，叫宇文老师。”同学愣了一秒：“可你是数学老师啊。”',
    '排列题：十个人排队，甲不能站中间，不能站两端，要挨着乙，要和丙隔两个人，还得站丁后面。经过激烈讨论，大家一致认为：让甲滚。',
    '半命题作文《____的压力》，大家写“成长的压力”“考试的压力”，只有一位奇才写了篇说明文：《压力锅》。',
    '成语填空：（\u3000）找（\u3000）吃。正确答案是“自找苦吃”，儿子想了半天，填了“我找饭吃”。',
    '老师：“想象一下，你在恐龙的世界里，一只恐龙要吃你，怎么办？”小明：“马上停止想象。”老师：“出去！”',
    '老师让学生用“世世代代”造句，还要家长签字。牛小明写：“我们家世世代代都姓牛。”爸爸签字：“情况属实。”',
    '数学老师喜欢在作业后写个“好”字。一天同桌大喊：“我得了一个女子！”',
    '放学前老师在黑板上写“今天没有作业”，全班欢呼。老师微微一笑：“这就是今天的作文题目。”',
    '上课学 2+2=4；作业做 2+4+2=8；考试题：小强有四个苹果，自己吃了一个，给了朋友一个，请计算太阳的质量。',
    '考试时我要是匹诺曹就好了：说“选 A”，鼻子变长；说“选 B”，更长；说“选 C”，鼻子缩回去了——哦，选 C。',
    '小朋友：“老师，小明暑假常去偷西瓜。”“你怎么知道？”“他每次都分给我吃。还有，他上课什么也没干，就坐着。”“你怎么发现的？”“我一直看着他。”',
    '妈妈：“小呆平时光看笑话，数学还考了 95，你呢？”小强：“比他多一点。”“96？看不出来啊。”“不是，9.5。”',
    '老师讲课太枯燥，每次都睡倒一片。有天老师说：“今天自习，可以休息。”结果没人睡了。老师问为什么，一个同学说：“您不讲课，我们睡不着。”',
    '高数题给我的感觉：小明以每秒 3 米的速度去 1000 米外的超市，风速每秒 5 米，沿途 4 个红绿灯，每个等 30 秒，求小明会买多少个灯泡。',
    '音乐课上老师弹了一首贝多芬。小明问小华：“你懂音乐吗？知道老师在弹什么吗？”小华：“钢琴。”',
    '对外汉语听力题：“小明，晚上有课，你去不去？”“我去！我不去！”问：小明去不去？',
    '小明：“妈妈，今天在公交车上，爸爸让我给一位阿姨让座。”妈妈：“做得对呀。”小明：“可我是坐在爸爸腿上的。”',
    '放学前，老师给学生一片止痛药。学生：“我哪儿都不疼啊。”老师：“一会儿就疼了，我刚把你不及格的事告诉你爸了。”',
    '女朋友第一次带小明回家，说：“别紧张，就当回自己家。”门一开，小明脱口而出：“爸、妈，我回来了！这是我女朋友！”',
    '生物课，老师说：“最后一排戴眼镜的男生回答这题。”某男在全班崇拜的目光中，默默摘下了眼镜。',
    '小明半夜一直喊妈帮他做这做那，妈妈困极了：“再叫妈我就不理你了！”过了一会儿，小明怯怯地说：“陈太太，麻烦你……”',
    '英语课上老师要求全程用英语交流，大家都做到了。快下课时一个同学忍不住笑了出来，另一个同学立刻举手：“老师，她用汉语笑了！”',
    '爷爷过六十大寿，孙子问为什么六十叫“花甲”。爷爷说：“图个吉利。”过两天孙子考试回来：“大吉大利，考了个花甲！”',
    '高考时有个考生不会写“恩惠”的“惠”，突然想起饮料瓶盖里有“谢谢惠顾”，赶紧拧开——瓶盖上写着：“再来一瓶”。',
    '英语考试，听力一开始，前排男生就奋笔疾书，听力结束他潇洒地放下笔。这时录音机里传来：“试音结束，现在开始正式考试。”',
    '我对高数老师说：“您给我多少分，我就祝您活多少岁。”老师看了我一眼：“我今年六十多了，给你 59 吧。”',
    '老师让小明用“长城”造句。小明：“长城很长。”老师：“不行，再造一个！”小明：“凭什么，我又不是秦始皇！”',
    '美术老师：“你怎么交白卷？”学生：“我画的是牛吃草。”“草呢？”“被牛吃了。”“牛呢？”“吃完草走了。”',
    '爸爸：“今天别上学了，昨晚你妈给你生了两个弟弟，跟老师说一声。”天天：“我只说生了一个，另一个留着下星期不想上学时再说。”',
    '小明爸爸看到一张 20 分的试卷，把小明痛扁一顿。打完才发现那是自己小时候的卷子，于是又把小明揍了一顿。',
    '四级考前一个月，同学的签名是“事在人为”；考前一周改成“一切随缘”；考完改成“重在参与”。',
    '英语六级考试，监考老师发现一位同学作弊，走过去留下一句：“这个我就不抓了，正确率太低。”',
    '考试时他翻出小抄，惊喜地发现最后一道大题是原题，答案在下一张。翻到下一张：“答案见课本 P279。”',
    '庄子：“昨晚梦见我俩了。”惠子：“那你呢？”庄子：“我是你蝶。”',
    '鲁迅在桌上刻了个“早”字，从此他的书桌再也没有迟到过。',
    '我要是有钱了，就把“要是”两个字去掉。',
    '退一万步讲，你听不见。',
    '“谢邀。”明月对李白说。',
    '子在川上曰：逝者如斯夫。子在川中曰：救命。',
    '“不要打捞我，我有权保持沉没。”沉船说。',
    '我不是懒，我只是不好意思麻烦我自己。',
    '根据投票结果，目前票数最多的是投票箱。',
    '百年树人，七百年周树人。',
)

DEFAULT_JOKES = DEFAULT_JOKES_EN + DEFAULT_JOKES_ZH

# CJK unified ideographs, extension A and compatibility ideographs.
_CJK = re.compile("[㐀-䶿一-鿿豈-﫿]")


def _words(*alternatives: str, stems: bool = False) -> str:
    """Match any of these as whole words, or as word starts when `stems`."""
    end = "" if stems else "(?![a-z])"
    return "(?<![a-z])(" + "|".join(alternatives) + ")" + end


# Words that say the visitor is having a hard time. Serious ones always count.
# Milder ones ("afraid", "angry", 焦虑) count only when the visitor is talking
# about themself: "I'm so stressed" is someone struggling, "what are you
# afraid of?" is a question about the owner and can have its joke. A joke
# skipped on a happy question costs little; one told to someone in a bad way
# costs a lot.
_SERIOUS = re.compile(
    _words("suicid", "depress", "griev", "heartbr", "hopeless", stems=True)
    + "|"
    + _words(
        "kill myself", "kill himself", "kill herself", "want to die",
        "end my life", "self-harm", "self harm", "panic attack", "grief",
    )
    + "|想死|不想活|活不下去|自杀|轻生|自残|抑郁|绝望|崩溃",
    re.IGNORECASE,
)
_MILD = re.compile(
    _words("frustrat", "stress", "overwhelm", "anxi", "exhaust", stems=True)
    + "|"
    + _words(
        "sad", "lonely", "upset", "burned out", "burnt out", "burnout",
        "miserable", "scared", "afraid", "angry", "cry", "crying", "cried", "hurt",
        "lost my", "passed away", "laid off", "got fired", "broke up",
        "failing", "can't cope", "cant cope",
    )
    + "|难过|伤心|焦虑|孤独|寂寞|烦|压力|哭|痛苦|失恋|分手|去世|离世|害怕|生气|委屈"
    + "|心累|好累|太累|被裁|失业|挂科|迷茫|沮丧|郁闷|emo",
    re.IGNORECASE,
)
_ABOUT_ME = re.compile("(?<![a-z'])(i|i'm|im|i've|me|my|myself)(?![a-z'])", re.IGNORECASE)
# Chinese often drops 我 ("最近好烦"), so there it's the other way round: a
# mild word is about the visitor unless the question is addressed to 你/您.
_TO_OWNER_ZH = re.compile("[你您]")

NO_ANSWER = {
    "en": "I don't have an answer to that one yet.",
    "zh": "这个问题我暂时还没有答案。",
}
MORE_LINKS = {
    "en": " There may be more where these lead.",
    "zh": "下面的链接里也许有更多。",
}
JOKE_INTRO = {
    "en": "To make up for it, a terrible joke: ",
    "zh": "作为补偿，讲个冷笑话：",  # Chinese punctuation carries its own space
}
KIND_LINE = {
    "en": "I hope things get easier soon. Talking it through with someone you trust usually helps.",
    "zh": "希望你一切会慢慢好起来。找个信任的人聊聊，通常会好受一些。",
}
# The button that puts the question on the owner's to-answer list, and what
# replaces it once pressed.
WANT_LABEL = {"en": "Want to know? Tell me", "zh": "想知道？点这里告诉我"}
WANT_THANKS = {
    "en": "Got it. It's on my list to answer.",
    "zh": "收到，已经加到我的待回答清单里了。",
}
PARAGRAPH = chr(10) * 2


def language(text: str) -> str:
    """"zh" when the text contains Chinese characters, otherwise "en"."""
    return "zh" if _CJK.search(text or "") else "en"


def sounds_upset(text: str) -> bool:
    text = text or ""
    if _SERIOUS.search(text):
        return True
    if not _MILD.search(text):
        return False
    if language(text) == "zh":
        return not _TO_OWNER_ZH.search(text)
    return bool(_ABOUT_ME.search(text))


def pick_joke(jokes: list[str], lang: str, rng: random.Random | None = None) -> str | None:
    """A joke in the visitor's language: the owner's if they wrote any in it,
    otherwise a built-in one."""
    rng = rng or random
    own = [joke.strip() for joke in jokes if joke and joke.strip()]
    pool = [joke for joke in own if language(joke) == lang]
    if not pool:
        pool = [joke for joke in DEFAULT_JOKES if language(joke) == lang]
    return rng.choice(pool) if pool else None


# To a visitor who calls the owner's partner something they aren't. A fixed
# reply: a small model corrects it one time and goes along with it the next.
WRONG_WORD = {
    "en": "“{word}”? Not quite, it's “{right}”",
    "zh": "“{word}”？不对哦，是“{right}”",
}
WRONG_WORD_JOKE = {
    "en": ". Here's a joke on the house.",
    "zh": "。附送个冷笑话吧。",
}
WRONG_WORD_PLAIN = {"en": "It's “{right}”, not “{word}”.", "zh": "不是“{word}”，是“{right}”。"}


def wrong_partner_message(
    question: str,
    word: str,
    *,
    partner: str,
    joking: bool = True,
    jokes: list[str] | None = None,
    rng: random.Random | None = None,
) -> str:
    """The correction, with a joke thrown in unless jokes are off."""
    lang = language(question)
    right = {"she": "她", "he": "他"}[partner] if lang == "zh" else partner
    if not joking:
        return WRONG_WORD_PLAIN[lang].format(word=word.lower(), right=right)
    opening = WRONG_WORD[lang].format(word=word.capitalize(), right=right)
    return opening + WRONG_WORD_JOKE[lang] + PARAGRAPH + pick_joke(jokes or [], lang, rng)


def no_answer_message(
    question: str,
    *,
    has_links: bool = False,
    jokes_enabled: bool = True,
    jokes: list[str] | None = None,
    rng: random.Random | None = None,
) -> str:
    """The whole "nothing on that" reply, in the visitor's language."""
    lang = language(question)
    message = NO_ANSWER[lang] + (MORE_LINKS[lang] if has_links else "")
    if sounds_upset(question):
        return message + PARAGRAPH + KIND_LINE[lang]
    if jokes_enabled:
        joke = pick_joke(jokes or [], lang, rng)
        if joke:
            return message + PARAGRAPH + JOKE_INTRO[lang] + joke
    return message
