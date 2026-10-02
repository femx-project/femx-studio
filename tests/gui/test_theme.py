"""Application theme tests."""

import pytest
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPalette
from PySide6.QtWidgets import (
    QCheckBox,
    QStyle,
    QStyleOption,
    QStyleOptionButton,
    QTreeWidget,
    QTreeWidgetItem,
)

from studio.gui.main_window import _ConnectedProjectTreeStyle
from studio.gui.theme import (
    StudioTheme,
    apply_theme,
    coerce_theme,
    style_sheet_for,
    viewer_colors_for,
)


def test_dark_theme_sets_fusion_palette_and_widget_styles(qapp) -> None:
    previous_palette = qapp.palette()
    previous_style_sheet = qapp.styleSheet()
    try:
        apply_theme(qapp, StudioTheme.DARK)

        palette = qapp.palette()
        assert palette.color(QPalette.ColorRole.Window).name() == "#070707"
        assert palette.color(QPalette.ColorRole.WindowText).name() == "#ffffff"
        assert palette.color(QPalette.ColorRole.Highlight).name() == "#202020"
        assert "background-color: #f2f2f2" in qapp.styleSheet()
        assert "background-color: rgba(255, 255, 255, 28)" in qapp.styleSheet()
        assert "#465b72" not in qapp.styleSheet()
        assert "#356c60" not in qapp.styleSheet()
        assert "#7d5bc5" not in qapp.styleSheet()
        assert "QWidget#windowTitleBar" in qapp.styleSheet()
        assert "QPushButton#windowCloseButton:hover" in qapp.styleSheet()
        assert "QSplitter#mainSplitter::handle" in qapp.styleSheet()
        assert "QTreeWidget#projectTree::item:selected" in qapp.styleSheet()
        assert "QTreeWidget#projectTree {\n    background-color: transparent;" in (
            qapp.styleSheet()
        )
        assert "QWidget#propertiesPane" in qapp.styleSheet()
        assert "QToolButton#propertySectionToggle" in qapp.styleSheet()
        assert 'QToolButton#propertySectionToggle[expanded="true"]' in (
            qapp.styleSheet()
        )
        assert "border-radius: 12px" in qapp.styleSheet()
        assert qapp.styleSheet() == style_sheet_for(StudioTheme.DARK)
    finally:
        qapp.setPalette(previous_palette)
        qapp.setStyleSheet(previous_style_sheet)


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


def test_invalid_saved_theme_falls_back_to_light() -> None:
    assert coerce_theme("retired-theme") is StudioTheme.LIGHT
    assert coerce_theme("black_and_white") is StudioTheme.LIGHT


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


def test_project_tree_style_draws_vertical_connectors_only(qapp) -> None:
    style = _ConnectedProjectTreeStyle()
    option = QStyleOption()
    option.rect = QRect(0, 0, 20, 20)
    option.state = QStyle.StateFlag.State_Item | QStyle.StateFlag.State_Sibling
    option.palette.setColor(QPalette.ColorRole.Text, QColor("white"))
    image = QImage(20, 20, QImage.Format.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)

    style.drawPrimitive(
        QStyle.PrimitiveElement.PE_IndicatorBranch,
        option,
        painter,
    )
    painter.end()

    assert image.pixelColor(9, 0).alpha() > 0
    assert image.pixelColor(9, 19).alpha() > 0
    assert image.pixelColor(19, 9).alpha() == 0

    parent_option = QStyleOption(option)
    parent_option.state |= QStyle.StateFlag.State_Children
    parent_image = QImage(20, 20, QImage.Format.Format_ARGB32)
    parent_image.fill(0)
    parent_painter = QPainter(parent_image)
    style.drawPrimitive(
        QStyle.PrimitiveElement.PE_IndicatorBranch,
        parent_option,
        parent_painter,
    )
    parent_painter.end()

    assert parent_image.pixelColor(9, 0).alpha() > 0
    assert parent_image.pixelColor(9, 19).alpha() > 0
    assert parent_image.pixelColor(19, 9).alpha() == 0


@pytest.mark.parametrize("theme", tuple(StudioTheme))
def test_viewer_uses_one_fluorescent_highlight_across_themes(
    theme: StudioTheme,
) -> None:
    colors = viewer_colors_for(theme)

    assert colors.edge == (0.0, 0.0, 0.0)
    assert colors.openings == colors.selection == colors.cut_plane
    assert colors.openings == pytest.approx((57 / 255, 1.0, 136 / 255))
