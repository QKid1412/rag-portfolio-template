-- The owner's to-answer list: '' = not on it, 'open' = a visitor (or the
-- owner) wants this question answered, 'done' = the owner ticked it off.
ALTER TABLE visitor_questions ADD COLUMN wanted TEXT NOT NULL DEFAULT '';
