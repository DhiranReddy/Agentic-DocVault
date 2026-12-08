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
