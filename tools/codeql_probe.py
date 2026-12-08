"""Temporary negative check of the CodeQL gate (#638): logs a password in clear text. Reverted before merge."""
import os

password = os.environ.get("PROBE_PASSWORD", "")
print("password:", password)
