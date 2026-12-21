"""Validate ArUco-derived student identifiers and A/B/C/D answers."""
import time
from typing import Optional


class ScanValidator:
    def __init__(self, debounce_seconds: float = 1.8):
        self.debounce_seconds = debounce_seconds
        self.last_scans = {}

    @staticmethod
    def validate_payload(payload: Optional[str]) -> bool:
        if not isinstance(payload, str):
            return False
        value = payload.strip()
        if value.startswith("S") and value[1:].isdigit():
            return int(value[1:]) > 0
        return bool(value)

    @staticmethod
    def validate_answer(answer: Optional[str]) -> bool:
        return isinstance(answer, str) and answer.strip().upper() in {"A", "B", "C", "D"}

    def is_duplicate(self, payload: str, answer: str) -> bool:
        now = time.monotonic()
        key = (payload, answer.upper())
        last = self.last_scans.get(key)
        if last is not None and now - last < self.debounce_seconds:
            return True
        self.last_scans[key] = now
        return False

    def validate_scan(self, payload: Optional[str], answer: Optional[str]) -> dict:
        if not self.validate_payload(payload):
            return {"valid": False, "status": "invalid_payload"}
        if not self.validate_answer(answer):
            return {"valid": False, "status": "invalid_answer"}
        answer = answer.strip().upper()
        if self.is_duplicate(payload, answer):
            return {"valid": False, "status": "duplicate"}
        return {"valid": True, "status": "valid", "payload": payload, "answer": answer}

    def clear_history(self):
        self.last_scans.clear()


