"""Dataset generator: public base data plus synthetic enrichment.

This package is not part of the application. It writes RAW data, as it would arrive
at the payment gateway: card numbers, CVVs, names, phone numbers and IP addresses are
in clear text. Tokenisation is the application's job at ingestion, not the generator's.

Ground-truth labels are written to a separate `labels/` folder that the application
never ingests; they are for evaluation only.
"""
