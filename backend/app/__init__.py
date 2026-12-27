import os

# chromadb 0.6.x emits noisy telemetry errors on every client start. Disabling
# before any chromadb import keeps server logs readable.
os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")
