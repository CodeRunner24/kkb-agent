"""End-to-end data verification: raw -> bronze -> silver -> gold, value by value.

Written independently of the pipeline: raw files are re-read with separate code (no imports from
kkb_agent.lakehouse.bronze/silver/gold), and every derived value is re-computed in pandas.
Run: python scripts/60_verify_data.py  (read-only; writes outputs/verification/)
"""
