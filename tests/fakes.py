import copy
import json
from types import SimpleNamespace


class FakeChat:
    """Records what the bot sends; serves canned file bytes."""

    def __init__(self, files=None):
        self.files = files or {}
        self.texts, self.sent_files = [], []

    async def send_text(self, text):
        self.texts.append(text)

    async def send_file(self, name, data, mime):
        self.sent_files.append((name, data, mime))

    async def download(self, file_ref):
        return self.files[file_ref]



class FakeLLM:
    """Stands in for openai.AsyncOpenAI. Each scripted reply is either final text (str)
    or a list of (tool_name, args_dict) tool calls. Records a deep copy of every request."""

    def __init__(self, replies, repeat_last=False):
        self.replies, self.repeat_last, self.sent = list(replies), repeat_last, []
        self.chat = self
        self.completions = self

    async def create(self, **kw):
        self.sent.append(copy.deepcopy(kw))
        r = self.replies[0] if (self.repeat_last and len(self.replies) == 1) else self.replies.pop(0)
        if isinstance(r, str):
            msg = SimpleNamespace(content=r, tool_calls=None)
        else:
            msg = SimpleNamespace(content=None, tool_calls=[
                SimpleNamespace(id=f"call{i}", type="function",
                                function=SimpleNamespace(name=name, arguments=json.dumps(args)))
                for i, (name, args) in enumerate(r)])
        return SimpleNamespace(choices=[SimpleNamespace(message=msg)])
