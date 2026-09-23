"""Jev OpenRouter client for typed decisions."""

import os
import requests
from typing import Any, Dict


JEV_URL = "https://openrouter.ai/api/alpha/decisions"
JEV_MODEL = "typesafe/jev-1.13"


class JevClient:
    """Client for Jev (TypeSafe System One) via OpenRouter."""

    def __init__(self, api_key: str = None):
        self.api_key = api_key or os.getenv("OPENROUTER_API_KEY", "")
        self.url = JEV_URL
        self.model = JEV_MODEL

    def decide(self, state: str, questions: Dict[str, Any]) -> Dict[str, Any]:
        """Send a decision request to Jev."""
        if not self.api_key:
            return {"error": "No OPENROUTER_API_KEY set"}

        payload = {
            "model": self.model,
            "state": state,
            "questions": questions,
        }

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        resp = requests.post(self.url, json=payload, headers=headers, timeout=30)
        resp.raise_for_status()
        return resp.json()

    def score(self, state: str, question: str, criteria: list) -> float:
        """Get a score decision (0-1 float)."""
        result = self.decide(state, {
            "q0": {
                "type": "score",
                "instructions": question,
                "criteria": criteria,
            }
        })
        if "error" in result:
            return 0.0
        try:
            return float(result.get("decisions", {}).get("q0", 0))
        except (ValueError, TypeError):
            return 0.0

    def choice(self, state: str, question: str, options: Dict[str, str]) -> str:
        """Get a choice decision (returns chosen key)."""
        result = self.decide(state, {
            "q0": {
                "type": "choice",
                "instructions": question,
                "criteria": options,
            }
        })
        if "error" in result:
            return list(options.keys())[0]
        return result.get("decisions", {}).get("q0", list(options.keys())[0])
