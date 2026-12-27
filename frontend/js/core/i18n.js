/**
 * The interface in the visitor's language: English or Chinese.
 *
 * It starts in the browser's language and then follows the visitor: whoever
 * asks in Chinese gets Chinese buttons. A skin takes part by exporting
 * `languages = ["en", "zh"]` and wrapping its own words in `t()`; any other
 * skin stays in English.
 *
 * English sentences are the keys, so the code reads normally and a missing
 * translation shows the English one. `{name}` marks a value to fill in.
 *
 * What the owner writes isn't translated, but may be written twice: of
 * "Work | 工作" each visitor sees their half (`pick`; the server does the same
 * in backend/app/portfolio/wording.py).
 */

import { storageKey, store } from "./storage.js";

const KEY = storageKey("language");
const CJK = /[\u3400-\u9fff]/;
// Japanese and Korean may contain Chinese characters without being Chinese.
const KANA_OR_HANGUL = /[\u3040-\u30ff\uac00-\ud7af]/;

export const ZH = {
  // Wording an owner can replace
  "Ask me anything.": "随便问我点什么。",
  "Ask a question…": "问个问题…",
  "Curious for more?": "想多了解一点？",
  "Its documents are now part of the conversation. Ask about them.": "这一层的内容现在可以问了。",
  "Answer its questions to open it.": "答对它的问题就能打开。",
  // Notes and errors
  "Answers quote the documents directly.": "回答直接引用资料原文。",
  "Answers are written by an AI model from these documents.": "回答由 AI 根据站主写的资料生成。",
  "Questions are saved so the owner can see what people ask.": "问题会保存下来，站主能看到大家问了什么。",
  "Type a question first.": "先写下你的问题。",
  "That's a lot of questions at once — give it a moment and try again.": "问得有点快，稍等一下再试。",
  "About me in 30 seconds": "30 秒了解我",
  "Enter the invitation code.": "请输入邀请码。",
  "That's too many tries for now. Wait a minute and try again.": "试得太频繁了，过一分钟再来。",
  "Can't reach the server. Check your connection.": "连不上服务器，请检查网络。",
  "{names} opened.": "“{names}”已解锁。",
  " and ": "、",
  // Tiers and their questions
  "Answer the question": "答对问题",
  "Answer both questions": "答对两个问题",
  "Answer all {total} questions": "答对全部 {total} 个问题",
  "Answer {needed} of {total} questions": "答对 {total} 个问题中的 {needed} 个",
  "open for {days} days": "解锁后开放 {days} 天",
  "Open to everyone": "对所有人开放",
  "By invitation": "凭邀请码",
  "Not open yet": "还没解锁",
  "{left} wrong answers left today": "今天还可以答错 {left} 次",
  "1 wrong answer left today": "今天还可以答错 1 次",
  "No tries left today. You can try again in about {hours} hours.": "今天的次数用完了，约 {hours} 小时后可以再试。",
  "No tries left today. You can try again within an hour.": "今天的次数用完了，一小时内可以再试。",
  "Check answer": "提交答案",
  "Need a hint?": "要提示吗？",
  "Hide hint": "收起提示",
  "Answered.": "已答对。",
  Answered: "已答对",
  "Choose or write an answer first.": "先选一个或写下答案。",
  "Checking your answer…": "正在判断…",
  "Correct.": "答对了。",
  "Not quite.": "不对哦。",
  "Your answer": "你的答案",
  "Your answer…": "你的答案…",
  "A number": "一个数字",
  Yes: "是",
  No: "否",
  // Classic
  Contents: "目录",
  "Open the contents": "打开目录",
  "Send question": "发送问题",
  "Ask a question": "问个问题",
  "Ask about {name}": "关于“{name}”可以问",
  "{name} is locked. {requirement} to open it.": "“{name}”已上锁。{requirement}即可解锁。",
  Locked: "已上锁",
  "{requirement} to open it": "{requirement}即可解锁",
  Close: "关闭",
  "You asked 1 question last time.": "你上次问了 1 个问题。",
  "You asked {count} questions last time.": "你上次问了 {count} 个问题。",
  "Show it": "显示",
  "Start over": "重新开始",
  "This visit": "本次访问",
  "Earlier conversation": "之前的对话",
  "Your earlier conversation is shown.": "已显示之前的对话。",
  You: "你",
  "Searching the portfolio": "正在查找",
  "Reading what it found": "正在阅读找到的内容",
  Thinking: "正在思考",
  "You could also ask": "还可以问",
  "There's an optional part of this portfolio: {name}. {requirement} to open it.": "这里还有一层“{name}”，{requirement}就能打开。",
  "Explore it": "去看看",
  "{names} is open": "“{names}”已解锁",
  Sources: "来源",
  "Closest match": "最相关",
  "Also cited · #{rank}": "也引用了 · 第 {rank}",
  "Source: {name}. Show excerpt.": "来源：{name}。显示摘录。",
  "{label} (opens in a new tab)": "{label}（在新标签页打开）",
  Portfolio: "作品集",
  "1 document open": "已开放 1 份资料",
  "{count} documents open": "已开放 {count} 份资料",
  "1 document": "1 份资料",
  "{count} documents": "{count} 份资料",
  "Explore more": "更多内容",
  "Optional. Answer a question or two to open each.": "可选。答对一两个问题就能打开。",
  Invited: "受邀内容",
  "Have an invitation?": "有邀请码？",
  Open: "已开放",
  "{count} of {needed} answered": "已答对 {count}/{needed}",
  "Open until {date}": "开放到 {date}",
  "Open to everyone.": "对所有人开放。",
  "Open to you through an invitation.": "通过邀请码对你开放。",
  "You've opened this.": "你已经解锁了这一层。",
  "Ask about it in the conversation.": "在对话里直接问就行。",
  "“{name}” is optional. Answer {count} questions to open it; here's the first.": "“{name}”是可选内容，答对 {count} 个问题就能打开，这是第一个。",
  "“{name}” is optional. Answer this to open it.": "“{name}”是可选内容，答对这题就能打开。",
  "To open it: {requirement}.": "解锁方式：{requirement}。",
  "If you were given an invitation code, enter it here. It opens what was shared with you.": "如果有人给了你邀请码，在这里输入，就能看到分享给你的内容。",
  "Invitation code": "邀请码",
  "Use code": "使用邀请码",
  "Invitation accepted": "邀请码有效",
  "Couldn't load the portfolio: {reason}": "网站没能加载：{reason}",
  "The portfolio failed to load.": "网站没能加载。",
  "There's nothing here to ask about yet. If this is your portfolio, add documents from the admin console.": "这里还没有可以问的内容。如果这是你的网站，请在后台添加资料。",
  Contact: "联系方式",
  // Star map
  "Star map": "星图",
  "Every star is a question. Press one to ask it; answered stars light up and join into your constellation.":
    "每颗星是一个问题，点一颗就能问。问过的星会亮起来，连成你的星座。",
  "Show other stars": "换一批星星",
  "Other stars are showing.": "已换了一批星星。",
  "{question} Asked. Go to the answer.": "{question} 已问过，跳到回答。",
  "Back to the conversation": "回到对话",
  Midnight: "子夜",
  Moonlight: "月色",
  "Deep sea": "深海",
  "Pine night": "松夜",
  "Violet night": "紫夜",
  Afterglow: "余晖",
  // Wheel
  Spin: "转",
  "Spin the wheel to pick a question": "转一下转盘，随机选一个问题",
  "Wheel of questions": "问题转盘",
  "Spin the wheel to pick a question, or press the one you like.": "转一下，让转盘替你选。也可以直接点想问的那一格。",
  "Something else? Spin again.": "想换个话题？再转一下。",
  "The wheel landed on: {question}": "转到了：{question}",
  "Ask this": "问这个",
  "Spin again": "再转一次",
  "Change colours": "换配色",
  Lagoon: "海湾",
  Sky: "晴空",
  Glacier: "冰川",
  Peach: "蜜桃",
  Matcha: "抹茶",
  "Night tide": "夜潮",
};

let current = "en";

export function currentLanguage() {
  return current;
}

/** The words for `text` in the language in use, with `{name}`s filled in. */
export function t(text, values = {}) {
  const words = current === "zh" ? ZH[text] ?? text : text;
  return words.replace(/\{(\w+)\}/g, (mark, name) => (name in values ? String(values[name]) : mark));
}

/** The visitor's half of an owner's "Work | 工作"; any other text unchanged. */
export function pick(text) {
  if (typeof text !== "string") return text;
  const halves = text.trim().split(/\s*[|｜]\s*/);
  if (halves.length !== 2 || !halves[0] || !halves[1]) return text;
  const chinese = halves.map((half) => CJK.test(half));
  if (chinese[0] === chinese[1]) return text;
  return halves[chinese.indexOf(current === "zh")];
}

/** "zh" or "en" for what somebody typed; null when it doesn't say ("C#?"). */
export function languageOf(text) {
  if (CJK.test(text) && !KANA_OR_HANGUL.test(text)) return "zh";
  return (text.match(/[a-z]{2,}/gi) ?? []).length >= 2 ? "en" : null;
}

/** Where to start: the visitor's last choice here, else the browser's language. */
export function startingLanguage() {
  try {
    const saved = store.getItem(KEY);
    if (saved === "en" || saved === "zh") return saved;
  } catch {
    /* start from the browser's */
  }
  return /^zh\b/i.test(globalThis.navigator?.language ?? "") ? "zh" : "en";
}

/** Switch. Returns whether anything changed. `remember` keeps it for next time. */
export function setLanguage(language, { remember = false } = {}) {
  if (remember) {
    try {
      store.setItem(KEY, language);
    } catch {
      /* it just won't be remembered */
    }
  }
  const changed = language !== current;
  current = language;
  document.documentElement.lang = language === "zh" ? "zh-CN" : "en";
  return changed;
}
