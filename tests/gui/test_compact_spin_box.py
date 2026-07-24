from studio.gui.compact_spin_box import CompactDoubleSpinBox


def test_compact_spin_box_hides_only_insignificant_zeros(qtbot) -> None:
    spin = CompactDoubleSpinBox()
    qtbot.addWidget(spin)
    spin.setDecimals(8)
    spin.setRange(-1.0e12, 1.0e12)

    spin.setValue(0.0)
    assert spin.cleanText() == "0"

    spin.setValue(0.0035)
    assert spin.cleanText() == "0.0035"

    spin.setValue(1050.0)
    assert spin.cleanText() == "1050"


def test_compact_spin_box_preserves_configured_precision(qtbot) -> None:
    spin = CompactDoubleSpinBox()
    qtbot.addWidget(spin)
    spin.setDecimals(8)

    spin.setValue(0.12345678)

    assert spin.value() == 0.12345678
    assert spin.cleanText() == "0.12345678"
