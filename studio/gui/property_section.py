"""Collapsible sections used by the property inspector."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QLabel,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)


class PropertySection(QWidget):
    """Present one property group behind a compact clickable heading."""

    def __init__(self,
                 title: str,
                 content: QWidget,
                 expanded: bool = False,
                 parent: QWidget | None = None
        ) -> None:
        super().__init__(parent)
        self.setObjectName("propertySection")
        self.content = content

        self.toggle_button = QToolButton()
        self.toggle_button.setObjectName("propertySectionToggle")
        self.toggle_button.setText(title)
        self.toggle_button.setCheckable(True)
        self.toggle_button.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonTextBesideIcon
        )
        self.toggle_button.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Fixed,
        )

        self.body = QWidget()
        self.body.setObjectName("propertySectionBody")
        body_layout = QVBoxLayout(self.body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(0)
        body_layout.addWidget(content)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.toggle_button)
        layout.addWidget(self.body)

        title_label = content.findChild(QLabel, "panelTitle")
        if title_label is not None:
            title_label.setVisible(False)
        content_layout = content.layout()
        if content_layout is not None:
            content_layout.setContentsMargins(8, 7, 8, 7)

        self.toggle_button.toggled.connect(self.set_expanded)
        self.set_expanded(expanded)

    @property
    def title(self) -> str:
        return self.toggle_button.text()

    @property
    def is_expanded(self) -> bool:
        return self.toggle_button.isChecked()

    def set_expanded(self,
                     expanded: bool
        ) -> None:
        """Show or hide the section body while retaining its controls."""

        self.toggle_button.setChecked(expanded)
        self.toggle_button.setArrowType(
            Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow
        )
        self.toggle_button.setProperty("expanded", expanded)
        self.body.setVisible(expanded)
        style = self.toggle_button.style()
        style.unpolish(self.toggle_button)
        style.polish(self.toggle_button)
