"""Application-wide visual theme for femx-studio."""

from __future__ import annotations

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication


DARK_STYLE_SHEET = """
QWidget {
    background-color: #16191d;
    color: #e8eaed;
    selection-background-color: #536bd6;
    selection-color: #ffffff;
}

QMainWindow#mainWindow {
    background-color: #000000;
    border: 1px solid #000000;
    border-radius: 10px;
}

QWidget#windowChrome,
QWidget#windowTitleBar {
    background-color: #000000;
}

QWidget#windowTitleBar {
    border-bottom: 1px solid #1c2027;
}

QLabel#windowTitleLabel {
    color: #f2f4f7;
    background-color: transparent;
    font-weight: 600;
}

QSplitter#mainSplitter {
    background-color: #0f1114;
    border: 1px solid #000000;
}

QWidget#workspace {
    background-color: #0f1114;
}

QWidget#workspaceBar {
    min-height: 38px;
    max-height: 38px;
    background-color: #111419;
    border-bottom: 1px solid #303641;
}

QLabel#workspaceLabel {
    color: #697482;
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 1px;
}

QTabBar#workspaceTabs {
    background-color: transparent;
}

QTabBar#workspaceTabs::tab {
    min-width: 92px;
    min-height: 27px;
    padding: 2px 14px;
    margin: 4px 3px 3px 0;
    background-color: transparent;
    color: #9da6b2;
    border: 1px solid transparent;
    border-radius: 5px;
    font-weight: 600;
}

QTabBar#workspaceTabs::tab:hover {
    background-color: #202631;
    color: #eef8ff;
    border-color: #303a49;
}

QTabBar#workspaceTabs::tab:selected {
    background: qlineargradient(
        x1: 0, y1: 0, x2: 1, y2: 0,
        stop: 0 #18384c, stop: 0.55 #263b67, stop: 1 #46346c
    );
    color: #ffffff;
    border-color: #5fcff7;
}

QWidget#projectPane {
    background-color: #0d0f12;
    border-right: 1px solid #20252c;
}

QWidget#propertiesPane {
    background-color: #14171b;
    border-left: 1px solid #20252c;
}

QWidget#propertiesHeading {
    background-color: #101318;
    border-bottom: 1px solid #303641;
}

QLabel#projectPaneTitle,
QLabel#propertiesPaneTitle {
    color: #798493;
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 1px;
}

QLabel#propertiesPageTitle {
    color: #f2f5f8;
    font-size: 15px;
    font-weight: 600;
}

QTreeWidget#projectTree {
    background-color: transparent;
    color: #cbd1d9;
    border: 0;
    outline: 0;
    padding: 2px 0;
}

QTreeWidget#projectTree::item {
    height: 27px;
    padding: 1px 5px;
    border: 1px solid transparent;
    border-radius: 5px;
}

QTreeWidget#projectTree::item:hover {
    background-color: #202631;
    color: #edf7ff;
    border-color: #303a49;
}

QTreeWidget#projectTree::item:selected {
    background: qlineargradient(
        x1: 0, y1: 0, x2: 1, y2: 0,
        stop: 0 #18384c, stop: 0.55 #263b67, stop: 1 #46346c
    );
    color: #ffffff;
    border-color: #5fcff7;
}

QWidget#activityPanel {
    background-color: #101318;
    border-top: 1px solid #303641;
}

QWidget#activityHeading {
    min-height: 29px;
    max-height: 29px;
    background-color: #111419;
}

QToolButton#activityToggle {
    min-height: 23px;
    padding: 1px 7px;
    color: #b9c1cc;
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 1px;
}

QLabel#activitySummary {
    color: #7f8996;
    font-size: 11px;
}

QPlainTextEdit#activityLog {
    padding: 7px 10px;
    background-color: #0d1014;
    color: #b7c1cc;
    border: 0;
    border-top: 1px solid #242a33;
    font-family: monospace;
    font-size: 11px;
}

QStackedWidget#propertiesStack,
QWidget#propertyPage,
QScrollArea#propertiesScrollArea {
    background-color: #14171b;
}

QWidget#importPanel,
QWidget#validationPanel,
QWidget#cutPanel,
QWidget#openingsPanel,
QWidget#boundaryPanel,
QWidget#remeshPanel,
QWidget#meshingPanel {
    background-color: #22262b;
    border: 1px solid #3b4149;
    border-radius: 7px;
}

QLabel {
    background-color: transparent;
}

QLabel#panelTitle {
    color: #ffffff;
    font-size: 13px;
    font-weight: 600;
    padding: 0 0 3px 1px;
}

QLabel#validationStatus,
QLabel#cutStatus,
QLabel#openingsStatus,
QLabel#remeshStatus,
QLabel#meshingStatus {
    color: #b7bdc7;
}

QLineEdit,
QComboBox,
QDoubleSpinBox {
    min-height: 24px;
    padding: 2px 7px;
    background-color: #14171b;
    color: #f1f3f5;
    border: 1px solid #444a53;
    border-radius: 4px;
}

QLineEdit:hover,
QComboBox:hover,
QDoubleSpinBox:hover {
    border-color: #59616d;
}

QLineEdit:focus,
QComboBox:focus,
QDoubleSpinBox:focus {
    border: 1px solid #67d9ff;
}

QLineEdit:disabled,
QComboBox:disabled,
QDoubleSpinBox:disabled {
    background-color: #1b1e23;
    color: #707782;
    border-color: #2b3037;
}

QComboBox::drop-down,
QDoubleSpinBox::up-button,
QDoubleSpinBox::down-button {
    background-color: #292d34;
    border: 0;
}

QComboBox QAbstractItemView {
    background-color: #22262b;
    color: #f1f3f5;
    border: 1px solid #414852;
    selection-background-color: #536bd6;
}

QPushButton {
    min-height: 25px;
    padding: 3px 10px;
    background-color: #2b2f36;
    color: #eef0f3;
    border: 1px solid #414750;
    border-radius: 4px;
}

QPushButton:hover {
    background-color: #363c45;
    border-color: #59616d;
}

QPushButton:pressed {
    background-color: #20242a;
}

QPushButton:disabled {
    background-color: #22252a;
    color: #696f78;
    border-color: #30343a;
}

QPushButton#importButton,
QPushButton#applyPlaneCutButton,
QPushButton#capAllOpeningsButton,
QPushButton#applyBoundaryButton,
QPushButton#generateMeshButton {
    background: qlineargradient(
        x1: 0, y1: 0, x2: 1, y2: 0,
        stop: 0 #43cfff, stop: 0.52 #4f7cff, stop: 1 #9467ff
    );
    color: #ffffff;
    border-color: #79dcff;
    font-weight: 600;
}

QPushButton#importButton:hover,
QPushButton#applyPlaneCutButton:hover,
QPushButton#capAllOpeningsButton:hover,
QPushButton#applyBoundaryButton:hover,
QPushButton#generateMeshButton:hover {
    background: qlineargradient(
        x1: 0, y1: 0, x2: 1, y2: 0,
        stop: 0 #68ddff, stop: 0.52 #688dff, stop: 1 #aa7cff
    );
    border-color: #c1abff;
}

QPushButton#importButton:pressed,
QPushButton#applyPlaneCutButton:pressed,
QPushButton#capAllOpeningsButton:pressed,
QPushButton#applyBoundaryButton:pressed,
QPushButton#generateMeshButton:pressed {
    background: qlineargradient(
        x1: 0, y1: 0, x2: 1, y2: 0,
        stop: 0 #2ea4d0, stop: 0.52 #3e61cc, stop: 1 #744cc9
    );
}

QPushButton#importButton:disabled,
QPushButton#applyPlaneCutButton:disabled,
QPushButton#capAllOpeningsButton:disabled,
QPushButton#applyBoundaryButton:disabled,
QPushButton#generateMeshButton:disabled {
    background: #282d45;
    color: #72798f;
    border-color: #373e5c;
}

QTableWidget {
    background-color: #15171b;
    alternate-background-color: #1a1d22;
    color: #e5e8ec;
    gridline-color: #2d3239;
    border: 1px solid #343a43;
    border-radius: 4px;
    outline: 0;
}

QTableWidget::item {
    padding: 3px;
}

QTableWidget::item:selected {
    background-color: #4f64c8;
    color: #ffffff;
}

QHeaderView::section,
QTableCornerButton::section {
    background-color: #292d33;
    color: #cfd3da;
    padding: 5px;
    border: 0;
    border-right: 1px solid #3a4048;
    border-bottom: 1px solid #3a4048;
    font-weight: 600;
}

QMenuBar {
    background-color: #181a1e;
    color: #e4e7eb;
    border-bottom: 1px solid #2c3036;
}

QMenuBar::item {
    padding: 5px 9px;
    background: transparent;
}

QMenuBar::item:selected {
    background-color: #30353d;
}

QMenu {
    background-color: #202328;
    color: #edf0f3;
    border: 1px solid #414750;
    padding: 4px;
}

QMenu::item {
    padding: 5px 28px 5px 10px;
}

QMenu::item:selected {
    background: qlineargradient(
        x1: 0, y1: 0, x2: 1, y2: 0,
        stop: 0 #43cfff, stop: 0.55 #4f7cff, stop: 1 #9467ff
    );
    color: #ffffff;
}

QMenu::separator {
    height: 1px;
    background-color: #3a3f47;
    margin: 4px 7px;
}

QToolBar {
    spacing: 5px;
    padding: 4px;
    background-color: #1d2025;
    border: 0;
    border-bottom: 1px solid #30343b;
}

QToolButton {
    padding: 4px 8px;
    background-color: transparent;
    color: #e8eaed;
    border: 1px solid transparent;
    border-radius: 4px;
}

QToolButton:hover {
    background-color: #303747;
    border-color: #67d9ff;
}

QToolButton:checked {
    background-color: #263149;
    color: #ffffff;
    border-color: #67d9ff;
}

QToolButton:disabled {
    color: #666d77;
}

QStatusBar {
    background-color: #15171a;
    color: #aeb4bd;
    border-top: 1px solid #2d3137;
}

QScrollArea {
    background-color: #17191d;
    border: 0;
}

QFileDialog {
    background-color: #0d0f12;
    border: 1px solid #000000;
    border-radius: 10px;
}

QFileDialog QToolButton {
    min-width: 27px;
    min-height: 27px;
    padding: 2px;
    background-color: #282d35;
    border: 1px solid #424a56;
    border-radius: 4px;
}

QFileDialog QToolButton:hover {
    background-color: #333a47;
    border-color: #67d9ff;
}

QFileDialog QToolButton:pressed {
    background-color: #202633;
    border-color: #9a7cff;
}

QSplitter#mainSplitter::handle {
    background-color: #0f1114;
    width: 3px;
    margin: 0;
}

QSplitter#mainSplitter::handle:hover {
    background-color: #67d9ff;
}

QScrollBar:vertical {
    width: 11px;
    margin: 0;
    background: #16191d;
}

QScrollBar:horizontal {
    height: 11px;
    margin: 0;
    background: #16191d;
}

QScrollBar::handle {
    min-height: 24px;
    min-width: 24px;
    background: #454b54;
    border-radius: 5px;
}

QScrollBar::handle:hover {
    background: #59616c;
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
    color: #ffffff;
    border: 1px solid #555d68;
    padding: 4px;
}

QPushButton#windowMinimizeButton,
QPushButton#windowMaximizeButton,
QPushButton#windowCloseButton {
    min-width: 44px;
    max-width: 44px;
    min-height: 34px;
    max-height: 34px;
    padding: 0;
    background-color: #000000;
    color: #e9edf3;
    border: 0;
    border-radius: 0;
    font-size: 16px;
}

QPushButton#windowMinimizeButton:hover,
QPushButton#windowMaximizeButton:hover {
    background-color: #242935;
    color: #78ddff;
}

QPushButton#windowCloseButton:hover {
    background-color: #c42b3b;
    color: #ffffff;
}

QPushButton#windowMinimizeButton:pressed,
QPushButton#windowMaximizeButton:pressed {
    background-color: #343b4a;
}

QPushButton#windowCloseButton:pressed {
    background-color: #8f1f2c;
}
""".strip()


def apply_dark_theme(application: QApplication) -> None:
    """Apply the dark Fusion palette and femx-studio widget styling."""

    application.setStyle("Fusion")
    palette = QPalette()
    colors = {
        QPalette.ColorRole.Window: "#16191d",
        QPalette.ColorRole.WindowText: "#e8eaed",
        QPalette.ColorRole.Base: "#14171b",
        QPalette.ColorRole.AlternateBase: "#1a1d22",
        QPalette.ColorRole.ToolTipBase: "#2a2e34",
        QPalette.ColorRole.ToolTipText: "#ffffff",
        QPalette.ColorRole.Text: "#e8eaed",
        QPalette.ColorRole.Button: "#2b2f36",
        QPalette.ColorRole.ButtonText: "#eef0f3",
        QPalette.ColorRole.BrightText: "#ffffff",
        QPalette.ColorRole.Link: "#72ddff",
        QPalette.ColorRole.Highlight: "#536bd6",
        QPalette.ColorRole.HighlightedText: "#ffffff",
        QPalette.ColorRole.PlaceholderText: "#737a84",
    }
    for role, color in colors.items():
        palette.setColor(role, QColor(color))

    disabled = QPalette.ColorGroup.Disabled
    palette.setColor(disabled, QPalette.ColorRole.WindowText, QColor("#707782"))
    palette.setColor(disabled, QPalette.ColorRole.Text, QColor("#707782"))
    palette.setColor(disabled, QPalette.ColorRole.ButtonText, QColor("#696f78"))
    palette.setColor(disabled, QPalette.ColorRole.Base, QColor("#1b1e23"))
    palette.setColor(disabled, QPalette.ColorRole.Button, QColor("#22252a"))

    application.setPalette(palette)
    application.setStyleSheet(DARK_STYLE_SHEET)
