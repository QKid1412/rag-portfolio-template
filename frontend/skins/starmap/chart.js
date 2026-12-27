/** Which questions are stars now, which wait, and where the stars stand. */

export class Chart {
  /**
   * @param {string[]} questions
   * @param {number} [size] - how many stars the sky has room for
   */
  constructor(questions, size = 12) {
    const all = [...new Set(questions)];
    this.size = size;
    this.slots = all.slice(0, size);
    this.waiting = all.slice(size);
    /** Answered questions, in the order they were asked: the constellation. */
    this.lit = [];
  }

  isLit(question) {
    return this.lit.includes(question);
  }

  /** More questions; `soon` ones come up before those already waiting. */
  add(questions, { soon = false } = {}) {
    const known = new Set([...this.slots, ...this.waiting, ...this.lit]);
    const fresh = [...new Set(questions)].filter((question) => question && !known.has(question));
    if (soon) this.waiting.unshift(...fresh);
    else this.waiting.push(...fresh);
    this._fill();
  }

  /** A sky of another size. Stars keep their places; the newest lit ones stay. */
  resize(size) {
    if (size === this.size) return;
    this.size = size;
    while (this.slots.length > size) this._leave(this._spare());
    this._fill();
  }

  /** Give a question a star, in place of one nobody has asked yet. */
  place(question) {
    if (this.slots.includes(question)) return;
    this.waiting = this.waiting.filter((other) => other !== question);
    if (this.slots.length < this.size) this.slots.push(question);
    else {
      const at = this._spare();
      const old = this.slots[at];
      this.slots[at] = question;
      if (!this.isLit(old)) this.waiting.unshift(old);
    }
  }

  /** The question has its answer. */
  light(question) {
    this.place(question);
    if (!this.isLit(question)) this.lit.push(question);
  }

  /** Swap the stars nobody has asked about for waiting ones. */
  turn() {
    const gone = [];
    this.slots = this.slots.map((question) => {
      if (this.isLit(question) || !this.waiting.length) return question;
      gone.push(question);
      return this.waiting.shift();
    });
    this.waiting.push(...gone);
  }

  /** The same questions in another language. */
  translate(words) {
    const say = (question) => words.get(question) ?? question;
    this.slots = this.slots.map(say);
    this.waiting = this.waiting.map(say);
    this.lit = this.lit.map(say);
  }

  /** The place to give up first: the last unasked star, else the oldest lit. */
  _spare() {
    const at = this.slots.findLastIndex((question) => !this.isLit(question));
    return at >= 0 ? at : this.slots.indexOf(this.lit.find((question) => this.slots.includes(question)));
  }

  _leave(at) {
    const [question] = this.slots.splice(at, 1);
    if (!this.isLit(question)) this.waiting.unshift(question);
  }

  _fill() {
    while (this.slots.length < this.size && this.waiting.length) this.slots.push(this.waiting.shift());
  }
}

/** The room one star needs with its words: the star, then up to three lines. */
export const STAR = { width: 160, height: 104, gap: 12 };

/** How many stars fit in a sky, with their words. */
export function room(width, height, most = 12) {
  const columns = Math.max(1, Math.floor(width / (STAR.width + STAR.gap)));
  const rows = Math.max(1, Math.floor(height / STAR.height));
  return Math.min(most, columns * rows);
}

/** A number from 0 to 1 that is always the same for the same place. */
export const scatter = (n) => {
  const value = Math.sin(n * 127.1 + 11.7) * 43758.5453;
  return value - Math.floor(value);
};

/**
 * The top left corner of each star's box. Each star has a cell of its own and
 * strays inside it only, so no two stars or their words can overlap.
 * @returns {{x: number, y: number}[]}
 */
export function positions(count, width, height) {
  if (!count) return [];
  const most = Math.max(1, Math.floor(width / (STAR.width + STAR.gap)));
  const rowsThatFit = Math.max(1, Math.floor(height / STAR.height));
  let columns = most;
  let best = Infinity;
  for (let tried = 1; tried <= most; tried++) {
    const rows = Math.ceil(count / tried);
    if (rows > rowsThatFit) continue;
    const off = Math.abs(Math.log(width / tried / (height / rows) / 1.6));
    if (off < best) [best, columns] = [off, tried];
  }
  const rows = Math.ceil(count / columns);
  const cellHeight = height / rows;
  return Array.from({ length: count }, (_, i) => {
    const row = Math.floor(i / columns);
    const inRow = Math.min(columns, count - row * columns);
    const cellWidth = width / inRow;
    const [spareX, spareY] = [Math.max(0, cellWidth - STAR.width - STAR.gap), Math.max(0, cellHeight - STAR.height)];
    return {
      x: (i % columns) * cellWidth + STAR.gap / 2 + spareX * scatter(i + 1),
      y: row * cellHeight + spareY * scatter(i + 41),
    };
  });
}
