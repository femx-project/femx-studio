"""Application theme tests."""

from PySide6.QtGui import QPalette

from femx_studio.gui.theme import DARK_STYLE_SHEET, apply_dark_theme


def test_dark_theme_sets_fusion_palette_and_widget_styles(qapp) -> None:
    previous_palette = qapp.palette()
    previous_style_sheet = qapp.styleSheet()
    try:
        apply_dark_theme(qapp)

        palette = qapp.palette()
        assert palette.color(QPalette.ColorRole.Window).name() == "#20242a"
        assert palette.color(QPalette.ColorRole.WindowText).name() == "#e8eaed"
        assert palette.color(QPalette.ColorRole.Highlight).name() == "#536bd6"
        assert "stop: 0 #35afd4" in qapp.styleSheet()
        assert "stop: 1 #7d5bc5" in qapp.styleSheet()
        assert "QWidget#windowTitleBar" in qapp.styleSheet()
        assert "QPushButton#windowCloseButton:hover" in qapp.styleSheet()
        assert "QSplitter#mainSplitter::handle" in qapp.styleSheet()
        assert "QTreeWidget#projectTree::item:selected" in qapp.styleSheet()
        assert "QWidget#propertiesPane" in qapp.styleSheet()
        assert "border-radius: 10px" in qapp.styleSheet()
        assert qapp.styleSheet() == DARK_STYLE_SHEET
    finally:
        qapp.setPalette(previous_palette)
        qapp.setStyleSheet(previous_style_sheet)
