/**
 * Which questions are on the wheel, and which wait their turn.
 *
 * A question that comes up leaves the wheel and a waiting one takes its
 * place. Skipped questions go to the back of the queue and may return;
 * asked ones don't, while there is anything else to show.
 */

export class Pool {
  /** @param {string[]} questions @param {number} size - places on the wheel */
  constructor(questions = [], size = 6) {
    this.size = size;
    this.slots = [];
    this.waiting = [...new Set(questions)];
    this.asked = new Set();
    this.grow();
  }

  has(question) {
    return this.slots.includes(question) || this.waiting.includes(question);
  }

  /** Add questions at the back of the queue. */
  add(questions = []) {
    for (const question of questions) if (question && !this.has(question)) this.waiting.push(question);
  }

  /** Fill empty places. Returns whether the wheel got more of them. */
  grow() {
    const before = this.slots.length;
    while (this.slots.length < this.size) {
      const next = this.waiting.findIndex((question) => !this.asked.has(question));
      if (next < 0) break;
      this.slots.push(...this.waiting.splice(next, 1));
    }
    return this.slots.length !== before;
  }

  markAsked(question) {
    this.asked.add(question);
  }

  /** Take the question at `index` off the wheel; a waiting one moves in. */
  take(index) {
    const taken = this.slots[index];
    let next = this.waiting.findIndex((question) => !this.asked.has(question));
    // Only asked ones are left: better one of those than the same one twice.
    if (next < 0 && this.asked.has(taken) && this.waiting.length) next = 0;
    if (next >= 0) {
      this.slots[index] = this.waiting.splice(next, 1)[0];
      this.waiting.push(taken);
    }
    return taken;
  }

  /** The same questions in another language: `words` maps old to new. */
  translate(words) {
    const change = (question) => words.get(question);
    const asked = [...this.asked].map(change).filter(Boolean);
    const all = [...this.slots, ...this.waiting].map(change).filter(Boolean);
    const places = this.slots.length;
    this.asked = new Set(asked);
    this.slots = all.slice(0, places);
    this.waiting = all.slice(places);
  }
}
