-- More AI providers: the embedding choice and a model name per provider.
-- Keys and the OpenAI-compatible base URL are never stored; they come from
-- the environment (see app/services/ai_config.py).
ALTER TABLE ai_settings ADD COLUMN embedding_provider TEXT;
ALTER TABLE ai_settings ADD COLUMN anthropic_model TEXT;
ALTER TABLE ai_settings ADD COLUMN gemini_model TEXT;
ALTER TABLE ai_settings ADD COLUMN gemini_embedding_model TEXT;
ALTER TABLE ai_settings ADD COLUMN compatible_model TEXT;
ALTER TABLE ai_settings ADD COLUMN compatible_embedding_model TEXT;
