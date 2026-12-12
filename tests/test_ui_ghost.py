# -*- coding: utf-8 -*-
"""透明模式全量重绘：QListView 的 update 是带参重载，不能再无参调用。"""
from wordmem.ui.main_window import refresh_widgets


class _ItemViewLike:
    """模拟 QListView：update 必须带 QModelIndex，无参调用会 TypeError。"""

    def __init__(self) -> None:
        self.repainted = False
        self.updated_without_arg = False

    def update(self, index) -> None:  # noqa: ANN001 - 故意模拟 Qt 的带参重载
        self.updated_without_arg = True

    def repaint(self) -> None:
        self.repainted = True


def test_refresh_widgets_uses_repaint_for_item_views():
    view = _ItemViewLike()
    refresh_widgets([view])
    assert view.repainted is True
    assert view.updated_without_arg is False
