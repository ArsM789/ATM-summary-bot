class ReactionTypeEmoji:
    def __init__(self, emoji: str):
        self.type = "emoji"
        self.emoji = emoji


class WebAppInfo:
    def __init__(self, url: str):
        self.url = url


class InlineKeyboardButton:
    def __init__(self, *, text: str, web_app=None, callback_data=None, url=None):
        self.text = text
        self.web_app = web_app
        self.callback_data = callback_data
        self.url = url


class InlineKeyboardMarkup:
    def __init__(self, *, inline_keyboard):
        self.inline_keyboard = inline_keyboard
