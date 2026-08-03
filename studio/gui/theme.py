"""Application-wide visual theme for femx-studio."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication


_BASE_STYLE_SHEET = """
QWidget {
    background-color: #1d2025;
    color: #e5e2d9;
    font-size: 10px;
    selection-background-color: #2c5279;
    selection-color: #f7f4eb;
}

QMainWindow#mainWindow {
    background-color: #17191d;
    border: 1px solid rgba(255, 255, 255, 54);
    border-radius: 12px;
}

QWidget#windowChrome,
QWidget#windowTitleBar {
    background-color: #17191d;
}

QWidget#windowTitleBar {
    border-bottom: 1px solid #2d3238;
}

QLabel#windowTitleLabel {
    color: #ede9df;
    background-color: transparent;
    font-size: 11px;
    font-weight: 600;
}

QSplitter#mainSplitter {
    background-color: #181b1f;
    border: 1px solid #111317;
}

QWidget#workspace {
    background-color: #181b1f;
}

QWidget#workspaceBar {
    min-height: 25px;
    max-height: 25px;
    background-color: #1d2025;
    border-bottom: 1px solid #30363d;
}

QLabel#workspaceLabel {
    color: #7c858f;
    font-size: 8px;
    font-weight: 700;
    letter-spacing: 1px;
}

QTabBar#workspaceTabs {
    background-color: transparent;
}

QTabBar#workspaceTabs::tab {
    min-width: 54px;
    min-height: 17px;
    padding: 0 7px;
    margin: 2px 4px 0 0;
    background-color: transparent;
    color: #a7ada6;
    border: 0;
    border-bottom: 1px solid transparent;
    font-weight: 600;
}

QTabBar#workspaceTabs::tab:hover {
    background-color: transparent;
    color: #f0ede4;
    border-bottom-color: #3b424b;
}

QTabBar#workspaceTabs::tab:selected {
    background-color: transparent;
    color: #f0ede4;
    border-bottom-color: #ff9f43;
}

QWidget#projectPane {
    background-color: #1e2227;
    border-right: 1px solid #353b43;
}

QWidget#propertiesPane {
    background-color: #1e2227;
    border-left: 1px solid #353b43;
}

QWidget#propertiesHeading {
    background-color: #22262b;
    border-bottom: 1px solid #363c44;
}

QLabel#projectPaneTitle {
    color: #858e98;
    font-size: 7px;
    font-weight: 700;
    letter-spacing: 0px;
}

QLabel#propertiesPaneTitle {
    color: #858e98;
    font-size: 8px;
    font-weight: 700;
    letter-spacing: 1px;
}

QLabel#propertiesPageTitle {
    color: #eeeae1;
    font-size: 12px;
    font-weight: 600;
}

QLabel#propertiesEmptyState {
    color: #7f8994;
    font-size: 11px;
    line-height: 1.45;
    padding: 24px;
}

QTreeWidget#projectTree {
    background-color: transparent;
    color: #c9cbc4;
    border: 0;
    border-radius: 0;
    outline: 0;
    padding: 0;
    font-size: 10px;
}

QTreeWidget#projectTree::item {
    height: 18px;
    padding: 0 2px;
    border: 1px solid transparent;
    border-radius: 2px;
}

QTreeWidget#projectTree::item:hover {
    background-color: #292e34;
    color: #eeeae1;
    border-color: #3d444d;
}

QTreeWidget#projectTree::item:selected {
    background-color: #294766;
    color: #f7f4eb;
    border-color: #506f8d;
}

QWidget#activityPanel {
    background-color: #171a1e;
    border-top: 1px solid #30363d;
}

QWidget#activityHeading {
    min-height: 23px;
    max-height: 23px;
    background-color: #1d2126;
}

QToolButton#activityToggle {
    min-height: 17px;
    padding: 0 5px;
    color: #b8beb7;
    font-size: 8px;
    font-weight: 700;
    letter-spacing: 1px;
}

QLabel#activitySummary {
    color: #89919a;
    font-size: 9px;
}

QPlainTextEdit#activityLog {
    padding: 5px 8px;
    background-color: #181b1f;
    color: #b8bbb4;
    border: 0;
    border-top: 1px solid #242a33;
    font-family: monospace;
    font-size: 9px;
}

QStackedWidget#propertiesStack,
QWidget#propertyPage,
QScrollArea#propertiesScrollArea {
    background-color: #1e2227;
}

QWidget#importPanel,
QWidget#validationPanel,
QWidget#cutPanel,
QWidget#openingsPanel,
QWidget#boundaryPanel,
QWidget#cfdPanel,
QWidget#meshDisplayPanel,
QWidget#remeshPanel,
QWidget#meshingPanel {
    background-color: transparent;
    border: 0;
}

QWidget#propertySection {
    background-color: transparent;
    border: 0;
}

QToolButton#propertySectionToggle {
    min-height: 21px;
    max-height: 21px;
    padding: 0 3px;
    background-color: #282d33;
    color: #e8e4db;
    border: 1px solid #3b424b;
    border-radius: 3px;
    font-size: 9px;
    font-weight: 600;
    text-align: left;
}

QToolButton#propertySectionToggle:hover {
    background-color: #30363d;
    border-color: #59616c;
}

QToolButton#propertySectionToggle[expanded="true"] {
    border-bottom-left-radius: 0;
    border-bottom-right-radius: 0;
}

QWidget#propertySectionBody {
    background-color: #282d33;
    border: 1px solid #3b424b;
    border-top: 0;
    border-bottom-left-radius: 3px;
    border-bottom-right-radius: 3px;
}

QWidget[cfdCard="true"] {
    background-color: #282d33;
    border: 1px solid #3b424b;
    border-radius: 4px;
}

QLabel#cfdPageDescription,
QLabel#cfdCardDescription {
    color: #89919a;
}

QLabel#cfdSectionTitle {
    color: #e8e4db;
    font-size: 10px;
    font-weight: 700;
}

QLabel[readiness="ready"] {
    color: #e8e4db;
    font-weight: 600;
}

QLabel[readiness="pending"] {
    color: #89919a;
}

QLabel[metricState="good"] {
    color: #9fc6a3;
    font-weight: 600;
}

QLabel[metricState="caution"] {
    color: #d4a95c;
    font-weight: 600;
}

QLabel[metricState="warning"] {
    color: #e17b72;
    font-weight: 600;
}

QLabel[metricState="pending"] {
    color: #89919a;
}

QWidget#cutIdleState,
QWidget#cutEditorState {
    background-color: transparent;
}

QLabel {
    background-color: transparent;
}

QLabel#panelTitle {
    color: #f2eee5;
    font-size: 11px;
    font-weight: 600;
    padding: 0 0 2px 1px;
}

QLabel#fieldLabel {
    color: #adb1aa;
    font-size: 9px;
}

QLabel#validationStatus,
QLabel#cutStatus,
QLabel#openingsStatus,
QLabel#remeshStatus,
QLabel#meshingStatus {
    color: #b5bab3;
}

QLineEdit,
QComboBox,
QDoubleSpinBox {
    min-height: 20px;
    padding: 1px 6px;
    background-color: #1c2025;
    color: #ece8df;
    border: 1px solid #3a4149;
    border-radius: 3px;
}

QLineEdit:hover,
QComboBox:hover,
QDoubleSpinBox:hover {
    border-color: #587994;
}

QLineEdit:focus,
QComboBox:focus,
QDoubleSpinBox:focus {
    border: 1px solid #669dcc;
}

QLineEdit:disabled,
QComboBox:disabled,
QDoubleSpinBox:disabled {
    background-color: #22262b;
    color: #707782;
    border-color: #2b3037;
}

QComboBox::drop-down,
QDoubleSpinBox::up-button,
QDoubleSpinBox::down-button {
    background-color: #2b3036;
    border: 0;
}

QComboBox QAbstractItemView {
    background-color: #24292f;
    color: #ece8df;
    border: 1px solid #3d444c;
    selection-background-color: #2c5279;
}

QCheckBox {
    spacing: 6px;
    color: #e8e4db;
}

QCheckBox::indicator,
QTreeWidget#projectTree::indicator {
    width: 12px;
    height: 12px;
    background-color: transparent;
    border: 1px solid #4a525c;
    border-radius: 2px;
}

QCheckBox::indicator:hover,
QTreeWidget#projectTree::indicator:hover {
    border-color: #6f95b9;
}

QCheckBox::indicator:checked,
QTreeWidget#projectTree::indicator:checked {
    background-color: transparent;
    border-color: #7db1db;
}

QPushButton {
    min-height: 21px;
    padding: 1px 7px;
    background-color: #292e34;
    color: #e9e6dd;
    border: 1px solid #3d444d;
    border-radius: 3px;
}

QPushButton:hover {
    background-color: #333940;
    border-color: #5d6670;
}

QPushButton:pressed {
    background-color: #20242a;
}

QPushButton:disabled {
    background-color: #22252a;
    color: #696f78;
    border-color: #30343a;
}

QPushButton#planeCutToolButton,
QPushButton#browseButton,
QPushButton#importButton {
    min-height: 19px;
    max-height: 19px;
    padding: 0 7px;
    text-align: left;
    background-color: #262b31;
    color: #d8d9d1;
    border-color: #3a4149;
    border-radius: 3px;
    font-weight: 600;
}

QPushButton#planeCutToolButton:hover,
QPushButton#browseButton:hover,
QPushButton#importButton:hover {
    background-color: #30363d;
    border-color: #597b96;
}

QPushButton#planeCutToolButton:disabled,
QPushButton#browseButton:disabled,
QPushButton#importButton:disabled {
    background-color: #22262b;
    color: #676e77;
    border-color: #30363d;
}

QPushButton#normalCutSideButton,
QPushButton#oppositeCutSideButton,
QPushButton#cancelPlaneCutButton,
QPushButton#applyPlaneCutButton {
    min-height: 19px;
    max-height: 19px;
    padding: 0 7px;
    background-color: #262b31;
    color: #cdd0c8;
    border-color: #3a4149;
    border-radius: 3px;
}

QPushButton#normalCutSideButton:hover,
QPushButton#oppositeCutSideButton:hover,
QPushButton#cancelPlaneCutButton:hover,
QPushButton#applyPlaneCutButton:hover {
    background-color: #30363d;
    color: #f7f4eb;
    border-color: #637b8d;
}

QPushButton#normalCutSideButton:checked,
QPushButton#oppositeCutSideButton:checked {
    background-color: #334f73;
    color: #f7f4eb;
    border-color: #7099bf;
    font-weight: 600;
}

QPushButton#cancelPlaneCutButton:pressed,
QPushButton#applyPlaneCutButton:pressed {
    background-color: #1e2227;
}

QPushButton#applyPlaneCutButton {
    color: #f0ede4;
    border-color: #607789;
    font-weight: 600;
}

QPushButton#capAllOpeningsButton,
QPushButton#applyBoundaryButton,
QPushButton#generateMeshButton,
QPushButton#runCfdButton {
    background-color: #315f8d;
    color: #f4f0e7;
    border-color: #5f86ad;
    font-weight: 600;
}

QPushButton#capAllOpeningsButton:hover,
QPushButton#applyBoundaryButton:hover,
QPushButton#generateMeshButton:hover,
QPushButton#runCfdButton:hover {
    background-color: #3d72a3;
    border-color: #76a4cc;
}

QPushButton#capAllOpeningsButton:pressed,
QPushButton#applyBoundaryButton:pressed,
QPushButton#generateMeshButton:pressed,
QPushButton#runCfdButton:pressed {
    background-color: #274d73;
}

QPushButton#capAllOpeningsButton:disabled,
QPushButton#applyBoundaryButton:disabled,
QPushButton#generateMeshButton:disabled,
QPushButton#runCfdButton:disabled {
    background-color: #24282d;
    color: #6d737c;
    border-color: #343a42;
}

QTableWidget {
    background-color: #1d2126;
    alternate-background-color: #23282e;
    color: #dedfd8;
    gridline-color: #30363d;
    border: 1px solid #373e46;
    border-radius: 3px;
    outline: 0;
}

QTableWidget::item {
    padding: 2px;
}

QTableWidget::item:selected {
    background-color: #2c5279;
    color: #f7f4eb;
}

QHeaderView::section,
QTableCornerButton::section {
    background-color: #2b3036;
    color: #c9ccc4;
    padding: 3px;
    border: 0;
    border-right: 1px solid #3a4048;
    border-bottom: 1px solid #3a4048;
    font-weight: 600;
}

QMenuBar {
    background-color: #1b1e23;
    color: #deddd6;
    border-bottom: 1px solid #2c3137;
}

QMenuBar::item {
    padding: 3px 8px;
    background: transparent;
}

QMenuBar::item:selected {
    background-color: #2b3036;
}

QMenu {
    background-color: #22262b;
    color: #ebe7de;
    border: 1px solid #3c434b;
    padding: 3px;
}

QMenu::item {
    padding: 4px 25px 4px 9px;
}

QMenu::item:selected {
    background-color: #2c4d70;
    color: #f7f4eb;
    border-left: 2px solid #d4a95c;
}

QMenu::separator {
    height: 1px;
    background-color: #3a3f47;
    margin: 4px 7px;
}

QToolBar {
    spacing: 3px;
    padding: 2px;
    background-color: #20242a;
    border: 0;
    border-bottom: 1px solid #30343b;
}

QToolButton {
    padding: 3px 7px;
    background-color: transparent;
    color: #e9e6dd;
    border: 1px solid transparent;
    border-radius: 4px;
}

QToolButton:hover {
    background-color: #30363d;
    border-color: #5d82a7;
}

QToolButton:checked {
    background-color: #2b4e72;
    color: #f7f4eb;
    border-color: #608db6;
}

QToolButton:disabled {
    color: #666d77;
}

QStatusBar {
    background-color: #1a1d21;
    color: #adb3ac;
    border-top: 1px solid #2d3137;
}

QScrollArea {
    background-color: #1d2025;
    border: 0;
}

QFileDialog {
    background-color: #181b20;
    border: 1px solid #101216;
    border-radius: 12px;
    font-size: 11px;
}

QFileDialog QToolButton {
    min-width: 18px;
    max-width: 18px;
    min-height: 18px;
    max-height: 18px;
    padding: 0;
    background-color: #292d33;
    border: 1px solid #454b53;
    border-radius: 2px;
}

QFileDialog QToolButton:hover {
    background-color: #383d44;
    border-color: #7091aa;
}

QFileDialog QToolButton:pressed {
    background-color: #22262b;
    border-color: #759ab5;
}

QSplitter#mainSplitter::handle {
    background-color: #181b1f;
    width: 3px;
    margin: 0;
}

QSplitter#mainSplitter::handle:hover {
    background-color: #4f7fa8;
}

QScrollBar:vertical {
    width: 9px;
    margin: 0;
    background: #1d2025;
}

QScrollBar:horizontal {
    height: 9px;
    margin: 0;
    background: #1d2025;
}

QScrollBar::handle {
    min-height: 20px;
    min-width: 20px;
    background: #454b54;
    border-radius: 5px;
}

QScrollBar::handle:hover {
    background: #597184;
}

QScrollBar::add-line,
QScrollBar::sub-line,
QScrollBar::add-page,
QScrollBar::sub-page {
    width: 0;
    height: 0;
    background: transparent;
}

QToolTip {
    background-color: #2a2e34;
    color: #f7f4eb;
    border: 1px solid #566f82;
    padding: 3px;
}

QPushButton#windowMinimizeButton,
QPushButton#windowMaximizeButton,
QPushButton#windowCloseButton {
    min-width: 44px;
    max-width: 44px;
    min-height: 34px;
    max-height: 34px;
    padding: 0;
    background-color: #17191d;
    color: #e9e6dd;
    border: 0;
    border-radius: 0;
    font-size: 16px;
}

QPushButton#windowMinimizeButton:hover,
QPushButton#windowMaximizeButton:hover {
    background-color: #292e34;
    color: #f7f4eb;
}

QPushButton#windowCloseButton:hover {
    background-color: #b84b4b;
    color: #f7f4eb;
}

QPushButton#windowMinimizeButton:pressed,
QPushButton#windowMaximizeButton:pressed {
    background-color: #2d4a68;
}

QPushButton#windowCloseButton:pressed {
    background-color: #843737;
}
""".strip()


class StudioTheme(StrEnum):
    """Selectable application themes exposed by the View menu."""

    DARK = "dark"
    LIGHT = "light"


DEFAULT_THEME = StudioTheme.DARK

THEME_LABELS = {
    StudioTheme.DARK: "Dark",
    StudioTheme.LIGHT: "Light",
}

THEME_DESCRIPTIONS = {
    StudioTheme.DARK: "Obsidian White (11)",
    StudioTheme.LIGHT: "Architectural Gray (18)",
}


@dataclass(frozen=True)
class ViewerColors:
    """VTK colors coordinated with one application theme."""

    background: tuple[float, float, float]
    background_top: tuple[float, float, float]
    edge: tuple[float, float, float]
    openings: tuple[float, float, float]
    selection: tuple[float, float, float]
    cut_plane: tuple[float, float, float]


@dataclass(frozen=True)
class _ThemeSpec:
    chrome: str
    base: str
    pane: str
    surface: str
    card: str
    raised: str
    border: str
    strong: str
    text: str
    muted: str
    dim: str
    selection: str
    selection_hover: str
    selection_overlay: str
    selection_border: str
    selection_text: str
    primary: str
    primary_hover: str
    primary_pressed: str
    primary_text: str
    focus: str
    active: str
    active_border: str
    active_text: str
    viewer: ViewerColors


def _rgb(color: str) -> tuple[float, float, float]:
    value = QColor(color)
    return value.redF(), value.greenF(), value.blueF()


_WORKSPACE_TAB_ACCENT = "#ff9f43"
_VIEWER_FLUORESCENT_ACCENT = _rgb("#39ff88")
_CHECKMARK_ICONS = {
    StudioTheme.DARK: "checkbox-check-white.svg",
    StudioTheme.LIGHT: "checkbox-check-black.svg",
}


_THEME_SPECS = {
    StudioTheme.DARK: _ThemeSpec(
        chrome="#020202",
        base="#070707",
        pane="#0d0d0d",
        surface="#111111",
        card="#171717",
        raised="#1d1d1d",
        border="#2d2d2d",
        strong="#555555",
        text="#ffffff",
        muted="#d2d2d2",
        dim="#858585",
        selection="#202020",
        selection_hover="#2a2a2a",
        selection_overlay="rgba(255, 255, 255, 28)",
        selection_border="rgba(255, 255, 255, 54)",
        selection_text="#ffffff",
        primary="#f2f2f2",
        primary_hover="#ffffff",
        primary_pressed="#d0d0d0",
        primary_text="#050505",
        focus="#f2f2f2",
        active="#202020",
        active_border="#4a4a4a",
        active_text="#ffffff",
        viewer=ViewerColors(
            background=_rgb("#000000"),
            background_top=_rgb("#262626"),
            edge=_rgb("#000000"),
            openings=_VIEWER_FLUORESCENT_ACCENT,
            selection=_VIEWER_FLUORESCENT_ACCENT,
            cut_plane=_VIEWER_FLUORESCENT_ACCENT,
        ),
    ),
    StudioTheme.LIGHT: _ThemeSpec(
        chrome="#c9cdd1",
        base="#e6e8ea",
        pane="#dfe2e5",
        surface="#f1f2f3",
        card="#ffffff",
        raised="#d2d5d8",
        border="#a6abb0",
        strong="#70767c",
        text="#121416",
        muted="#42474c",
        dim="#666c72",
        selection="#d4d6d8",
        selection_hover="#c8cbcd",
        selection_overlay="rgba(0, 0, 0, 20)",
        selection_border="rgba(0, 0, 0, 42)",
        selection_text="#121416",
        primary="#17191b",
        primary_hover="#2b2e31",
        primary_pressed="#000000",
        primary_text="#ffffff",
        focus="#555b60",
        active="#d4d6d8",
        active_border="#a6abb0",
        active_text="#121416",
        viewer=ViewerColors(
            background=_rgb("#bcc2c7"),
            background_top=_rgb("#e9ecee"),
            edge=_rgb("#000000"),
            openings=_VIEWER_FLUORESCENT_ACCENT,
            selection=_VIEWER_FLUORESCENT_ACCENT,
            cut_plane=_VIEWER_FLUORESCENT_ACCENT,
        ),
    ),
}


_SEMANTIC_COLOR_GROUPS = {
    "chrome": (
        "#17191d",
        "#181b1f",
        "#181b20",
        "#171a1e",
        "#1b1e23",
        "#1a1d21",
    ),
    "base": ("#1d2025",),
    "pane": ("#1e2227", "#22262b", "#22252a", "#24282d"),
    "surface": ("#20242a", "#1d2126", "#1c2025"),
    "card": ("#23282e", "#24292f", "#262b31", "#282d33"),
    "raised": (
        "#292d33",
        "#292e34",
        "#2a2e34",
        "#2b3036",
        "#30363d",
        "#333940",
        "#383d44",
    ),
    "border": (
        "#2d3238",
        "#30343a",
        "#30343b",
        "#353b43",
        "#363c44",
        "#373e46",
        "#3a4048",
        "#3a4149",
        "#3a3f47",
    ),
    "strong": (
        "#101216",
        "#111317",
        "#3b424b",
        "#3c434b",
        "#3d444c",
        "#3d444d",
        "#454b53",
        "#454b54",
        "#59616c",
    ),
    "text": (
        "#e5e2d9",
        "#ede9df",
        "#f0ede4",
        "#eeeae1",
        "#f2eee5",
        "#ece8df",
        "#e8e4db",
        "#e9e6dd",
        "#d8d9d1",
        "#cdd0c8",
        "#f4f0e7",
        "#dedfd8",
        "#c9ccc4",
        "#deddd6",
        "#ebe7de",
        "#f7f4eb",
    ),
    "muted": (
        "#a7ada6",
        "#c9cbc4",
        "#b8beb7",
        "#b8bbb4",
        "#adb1aa",
        "#b5bab3",
        "#adb3ac",
    ),
    "dim": (
        "#858e98",
        "#7c858f",
        "#89919a",
        "#707782",
        "#696f78",
        "#676e77",
        "#6d737c",
        "#666d77",
        "#737a84",
    ),
    "selection": ("#294766", "#2c5279", "#334f73", "#2b4e72", "#2c4d70"),
}


def coerce_theme(value: object) -> StudioTheme:
    """Return a valid selectable theme, falling back to the default."""

    try:
        return StudioTheme(str(value))
    except ValueError:
        return DEFAULT_THEME


def _theme_replacements(theme: StudioTheme) -> dict[str, str]:
    spec = _THEME_SPECS[theme]
    replacements = {
        color: getattr(spec, role)
        for role, colors in _SEMANTIC_COLOR_GROUPS.items()
        for color in colors
    }
    replacements.update(
        {
            "#315f8d": spec.primary,
            "#3d72a3": spec.primary_hover,
            "#274d73": spec.primary_pressed,
            "#669dcc": spec.focus,
            "#72a8d5": spec.focus,
            "#506f8d": spec.strong,
            "#5f86ad": spec.focus,
            "#76a4cc": spec.focus,
            "#7099bf": spec.focus,
            "#5f8fbb": spec.primary,
            "#7db1db": spec.focus,
            "#597b96": spec.strong,
            "#637b8d": spec.strong,
            "#607789": spec.strong,
            "#5d82a7": spec.strong,
            "#608db6": spec.focus,
            "#4f7fa8": spec.strong,
            "#7091aa": spec.strong,
            "#759ab5": spec.strong,
            "#d6b36d": spec.active,
            "#e4c27d": spec.active_border,
            "#d4a95c": spec.active_border,
        }
    )
    return replacements


def style_sheet_for(theme: StudioTheme | str) -> str:
    """Build the widget stylesheet for one named theme."""

    selected_theme = coerce_theme(theme)
    spec = _THEME_SPECS[selected_theme]
    checkmark_path = (
        Path(__file__).resolve().parents[1]
        / "assets"
        / "icons"
        / _CHECKMARK_ICONS[selected_theme]
    ).as_posix()
    replacements = _theme_replacements(selected_theme)
    style_sheet = re.sub(
        r"#[0-9a-f]{6}",
        lambda match: replacements.get(match.group(0), match.group(0)),
        _BASE_STYLE_SHEET,
    )
    return (
        style_sheet
        + "\n\n"
        + f"""

QTabBar#workspaceTabs::tab:selected {{
    background-color: transparent;
    color: {spec.active_text};
    border-bottom: 1px solid {_WORKSPACE_TAB_ACCENT};
}}

QTreeWidget#projectTree::item:selected,
QTableWidget::item:selected,
QMenu::item:selected,
QToolButton:checked {{
    background-color: {spec.selection_overlay};
    color: {spec.selection_text};
    border-color: {spec.selection_border};
}}

QCheckBox::indicator:checked,
QTreeWidget#projectTree::indicator:checked {{
    background-color: transparent;
    image: url("{checkmark_path}");
}}

QPushButton#capAllOpeningsButton,
QPushButton#applyBoundaryButton,
QPushButton#generateMeshButton,
QPushButton#runCfdButton {{
    color: {spec.primary_text};
}}
""".strip()
    )


def viewer_colors_for(theme: StudioTheme | str) -> ViewerColors:
    """Return coordinated 3D-view colors for one named theme."""

    return _THEME_SPECS[coerce_theme(theme)].viewer


def apply_theme(application: QApplication, theme: StudioTheme | str) -> StudioTheme:
    """Apply a named Fusion palette and coordinated widget stylesheet."""

    selected_theme = coerce_theme(theme)
    spec = _THEME_SPECS[selected_theme]
    application.setStyle("Fusion")
    palette = QPalette()
    colors = {
        QPalette.ColorRole.Window: spec.base,
        QPalette.ColorRole.WindowText: spec.text,
        QPalette.ColorRole.Base: spec.surface,
        QPalette.ColorRole.AlternateBase: spec.card,
        QPalette.ColorRole.ToolTipBase: spec.raised,
        QPalette.ColorRole.ToolTipText: spec.text,
        QPalette.ColorRole.Text: spec.text,
        QPalette.ColorRole.Button: spec.raised,
        QPalette.ColorRole.ButtonText: spec.text,
        QPalette.ColorRole.BrightText: spec.text,
        QPalette.ColorRole.Link: spec.focus,
        QPalette.ColorRole.Highlight: spec.selection,
        QPalette.ColorRole.HighlightedText: spec.selection_text,
        QPalette.ColorRole.PlaceholderText: spec.dim,
    }
    for role, color in colors.items():
        palette.setColor(role, QColor(color))

    disabled = QPalette.ColorGroup.Disabled
    palette.setColor(disabled, QPalette.ColorRole.WindowText, QColor(spec.dim))
    palette.setColor(disabled, QPalette.ColorRole.Text, QColor(spec.dim))
    palette.setColor(disabled, QPalette.ColorRole.ButtonText, QColor(spec.dim))
    palette.setColor(disabled, QPalette.ColorRole.Base, QColor(spec.surface))
    palette.setColor(disabled, QPalette.ColorRole.Button, QColor(spec.pane))

    application.setPalette(palette)
    application.setStyleSheet(style_sheet_for(selected_theme))
    return selected_theme


def apply_dark_theme(application: QApplication) -> None:
    """Apply the default dark theme for backward compatibility."""

    apply_theme(application, StudioTheme.DARK)


DARK_STYLE_SHEET = style_sheet_for(StudioTheme.DARK)
LIGHT_STYLE_SHEET = style_sheet_for(StudioTheme.LIGHT)
