"""Tests never call out: Violet stays stubbed and the per-run second opinion is off (each question is a paid agent run)."""
import os

os.environ["VIOLET_MODE"] = "stub"
os.environ["HUB2_VIOLET_ON_RUN"] = "0"
