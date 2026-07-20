"""Provider implementations for the AI client (F4-pre step 3).

Each provider is a THIN adapter over one vendor SDK: it performs the raw call and
maps its SDK exceptions onto the standard ``ErrorClass``. Providers hold no
retry/fallback/breaker/metrics logic — that lives in the ExecutionPipeline.
"""
