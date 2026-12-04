"""Reads the JSON data files in data/ (written by tools/extract_sample_company.py)."""
import json
import os

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")


def load(name):
    with open(os.path.join(DATA_DIR, f"{name}.json"), encoding="utf-8") as handle:
        return json.load(handle)
