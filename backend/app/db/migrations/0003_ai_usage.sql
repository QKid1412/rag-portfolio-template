-- AI answers used today, for the per-visitor daily allowance. `holder` is a
-- hash that changes every day (app/llm/visitor_allowance.py): never an IP
-- address or a visitor id. The app removes rows from earlier days.
CREATE TABLE ai_usage (
    day TEXT NOT NULL,
    holder TEXT NOT NULL,
    used INTEGER NOT NULL,
    PRIMARY KEY (day, holder)
);
