"""Optional workstation model allowlist, empty until explicitly configured."""
import os

PRIMARY = os.getenv("ATLAS_MODEL", "")
REVIEW = os.getenv("ATLAS_REVIEW_MODEL", PRIMARY)
DIGEST = os.getenv("ATLAS_DIGEST_MODEL", REVIEW)
MODELS = tuple(dict.fromkeys(m for m in (PRIMARY, REVIEW, DIGEST) if m))
