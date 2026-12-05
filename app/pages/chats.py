from ..chat_list import ChatList
from ..widgets import Page, label


class ChatsPage(Page):
    def __init__(self, core):
        super().__init__(core, "Чаты", scroll=False)
        self.box.addWidget(label("Включите чаты, в которых искать заказы.", "muted"))
        self.list = ChatList(core)
        self.box.addWidget(self.list, 1)

    def on_show(self) -> None:
        self.list.load()
