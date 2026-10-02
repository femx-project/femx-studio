"""Application theme tests."""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPalette
from PySide6.QtWidgets import (
    QCheckBox,
    QStyle,
    QStyleOptionButton,
    QTreeWidget,
    QTreeWidgetItem,
)

from studio.gui.theme import (
    StudioTheme,
    apply_theme,
    style_sheet_for,
    viewer_colors_for,
)


@pytest.mark.parametrize(
    (
        "theme",
        "window",
        "text",
        "highlight",
        "tab_accent",
        "checkmark",
        "style_sheet",
    ),
    (
        (
            StudioTheme.DARK,
            "#070707",
            "#ffffff",
            "#202020",
            "#ff9f43",
            "checkbox-check-white.svg",
            style_sheet_for(StudioTheme.DARK),
        ),
        (
            StudioTheme.LIGHT,
            "#e6e8ea",
            "#121416",
            "#d4d6d8",
            "#ff9f43",
            "checkbox-check-black.svg",
            style_sheet_for(StudioTheme.LIGHT),
        ),
    ),
)
def test_named_themes_apply_coordinated_palettes(
    qapp,
    theme: StudioTheme,
    window: str,
    text: str,
    highlight: str,
    tab_accent: str,
    checkmark: str,
    style_sheet: str,
) -> None:
    previous_palette = qapp.palette()
    previous_style_sheet = qapp.styleSheet()
    try:
        assert apply_theme(qapp, theme) is theme
        palette = qapp.palette()
        assert palette.color(QPalette.ColorRole.Window).name() == window
        assert palette.color(QPalette.ColorRole.WindowText).name() == text
        assert palette.color(QPalette.ColorRole.Highlight).name() == highlight
        assert qapp.styleSheet() == style_sheet
        assert "QTreeWidget#projectTree::item:selected" in style_sheet
        assert "QTabBar#workspaceTabs::tab:selected" in style_sheet
        assert f"border-bottom: 1px solid {tab_accent}" in style_sheet
        assert "QTreeWidget#projectTree::branch:selected" not in style_sheet
        assert "QCheckBox::indicator:checked" in style_sheet
        assert "QTreeWidget#projectTree::indicator:checked" in style_sheet
        assert "background-color: transparent;" in style_sheet
        assert checkmark in style_sheet
    finally:
        qapp.setPalette(previous_palette)
        qapp.setStyleSheet(previous_style_sheet)


@pytest.mark.parametrize(
    ("theme", "check_color"),
    (
        (StudioTheme.DARK, "#ffffff"),
        (StudioTheme.LIGHT, "#121416"),
    ),
)
def test_checked_box_renders_inverse_theme_checkmark(
    qapp,
    theme: StudioTheme,
    check_color: str,
) -> None:
    previous_palette = qapp.palette()
    previous_style_sheet = qapp.styleSheet()
    checkbox = QCheckBox()
    try:
        apply_theme(qapp, theme)
        checkbox.setChecked(True)
        checkbox.resize(30, 20)
        checkbox.ensurePolished()
        image = QImage(checkbox.size(), QImage.Format.Format_ARGB32)
        image.fill(Qt.GlobalColor.transparent)
        checkbox.render(image)
        option = QStyleOptionButton()
        checkbox.initStyleOption(option)
        indicator = checkbox.style().subElementRect(
            QStyle.SubElement.SE_CheckBoxIndicator,
            option,
            checkbox,
        )
        indicator_colors = {
            image.pixelColor(x_coordinate, y_coordinate).name()
            for x_coordinate in range(indicator.left(), indicator.right() + 1)
            for y_coordinate in range(indicator.top(), indicator.bottom() + 1)
        }

        assert check_color in indicator_colors
    finally:
        checkbox.deleteLater()
        qapp.setPalette(previous_palette)
        qapp.setStyleSheet(previous_style_sheet)


@pytest.mark.parametrize(
    ("theme", "check_color"),
    (
        (StudioTheme.DARK, "#ffffff"),
        (StudioTheme.LIGHT, "#121416"),
    ),
)
def test_project_tree_visibility_box_uses_the_same_checkmark(
    qapp,
    theme: StudioTheme,
    check_color: str,
) -> None:
    previous_palette = qapp.palette()
    previous_style_sheet = qapp.styleSheet()
    tree = QTreeWidget()
    try:
        apply_theme(qapp, theme)
        tree.setObjectName("projectTree")
        tree.setHeaderHidden(True)
        tree.resize(50, 30)
        item = QTreeWidgetItem(("",))
        item.setCheckState(0, Qt.CheckState.Checked)
        tree.addTopLevelItem(item)
        tree.ensurePolished()
        tree.doItemsLayout()
        image = QImage(tree.size(), QImage.Format.Format_ARGB32)
        image.fill(Qt.GlobalColor.transparent)
        tree.render(image)
        colors = {
            image.pixelColor(x_coordinate, y_coordinate).name()
            for x_coordinate in range(image.width())
            for y_coordinate in range(image.height())
        }

        assert check_color in colors
    finally:
        tree.deleteLater()
        qapp.setPalette(previous_palette)
        qapp.setStyleSheet(previous_style_sheet)


@pytest.mark.parametrize("theme", tuple(StudioTheme))
def test_viewer_uses_one_fluorescent_highlight_across_themes(
    theme: StudioTheme,
) -> None:
    colors = viewer_colors_for(theme)

    assert colors.edge == (0.0, 0.0, 0.0)
    assert colors.openings == colors.selection == colors.cut_plane
    assert colors.openings == pytest.approx((57 / 255, 1.0, 136 / 255))
