from collections import deque
import json


def estimated_tokens(value):
    return max(1, len(json.dumps(value, ensure_ascii=False).encode('utf-8')) / 3)


class ContextBudget:
    def __init__(self, engine, model):
        large = str(model).lower().startswith(('gemini-', 'claude-', 'gpt-5'))
        self.limit = 160_000 if large else 32_000
        self.ratio = 1.0

    def observe(self, body, input_tokens):
        if input_tokens:
            self.ratio = max(0.25, input_tokens / estimated_tokens(body))

    def tokens(self, body):
        return int(estimated_tokens(body) * self.ratio)

    def needs_checkpoint(self, body):
        return self.tokens(body) >= self.limit * 0.8


class ReadLoop:
    def __init__(self):
        self.seen = set()
        self.window = deque(maxlen=24)
        self.recovered = False

    def observe(self, steps):
        for step in steps:
            if step['tool'] == 'task_state':
                continue
            key = step.get('fingerprint')
            repeated = (step['tool'] in {'read_file', 'list_dir', 'dart_get_document', 'dart_get_section'} and key in self.seen)
            self.window.append(repeated)
            if key:
                self.seen.add(key)
        if len(self.window) == 24 and not any(self.window):
            self.recovered = False
        return len(self.window) == 24 and sum(self.window) >= 20

    def recover(self):
        self.recovered = True
        self.window.clear()
