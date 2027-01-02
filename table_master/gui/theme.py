"""明るい配色と暗い配色。画面の色はここに置き、使う側は用途の名前で指定する。

コピー元: TileMapMaster tile_map_master/gui/theme.py、check.png、down_dark.png、down_light.png
コミット: 9c6f68bce79e0222fcfde4fa1459463c95a9fc22
変更点: 絵の編集に使う色を除き、表の色を加えた。
"""

from pathlib import Path
from string import Template

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication

from ..adapters import settings

LIGHT, DARK = "light", "dark"
SCHEMES = {LIGHT: Qt.ColorScheme.Light, DARK: Qt.ColorScheme.Dark}

# 用途: (暗い配色, 明るい配色)
COLORS = dict(
    # 部品
    window=("#141922", "#E9EDF2"), panel=("#1E2733", "#F6F8FA"), field=("#101722", "#FFFFFF"),
    text=("#E4EAF2", "#1E2733"), weak=("#8997A9", "#5D6B7A"), title=("#66DFCC", "#0B6E66"),
    warning=("#FFB454", "#A04E00"), accent=("#48D9BE", "#0A7F74"),
    button=("#283548", "#DDE4EC"), button_edge=("#425268", "#A9B6C5"), hover=("#355263", "#BFDCE0"),
    off=("#1B2330", "#E6EAEF"), off_edge=("#2C3848", "#C9D1DA"), off_text=("#6F7D90", "#7A8694"),
    checked=("#145B59", "#BFE6E0"), selected=("#176A66", "#1B7F78"), selected_text=("#FFFFFF", "#FFFFFF"),
    check_edge=("#F2F7FC", "#5D6B7A"),
    splitter=("#3B485B", "#BCC7D3"), track=("#101722", "#DCE3EA"), handle=("#52657D", "#9AA9BA"),
    tip=("#283548", "#FFFFFF"), notice=("#FFCE65", "#6B4A00"),
    # TIPS の中の、目立たせる文字と、その下地。白い下地では黄色の文字を読めないため、明るい配色では下地を黄色にする
    marked=("#FFD84A", "#1E2733"), marked_back=("#283548", "#FFE680"),
    # 非推奨のカラムの名前
    obsolete=("#FF8050", "#B53400"),
    # 一覧の、グループの印と、テーブルの種類の印
    folder=("#D8B45C", "#D6A233"),
    enum=("#6FD08C", "#1E8040"), type=("#DCC9A3", "#A58A5A"), readOnly=("#6FB4FF", "#1C62B8"), readWrite=("#F0B04A", "#9A5600"),
    # 表
    head=("#1E2733", "#EDF1F5"), line=("#324052", "#C9D1DA"), edge=("#8997A9", "#5D6B7A"), select=("#1B4A4C", "#CFE8E5"),
    disabled=("#1B2330", "#E3E7EC"), heading=("#1D4A75", "#BCD9F7"), append=("#1D3322", "#E6F3DC"), stripe=("#13263A", "#EDF5FC"), label=("#3B3468", "#DAD5F3"), label_text=("#EFEBFF", "#33286B"), badge=("#5A3B12", "#F6DDBB"), badge_text=("#FFCE8A", "#7A3B00"),
    error=("#4E2230", "#FADADF"), error_mark=("#FF7D90", "#B8203B"), caution=("#453814", "#FBEFC4"), caution_mark=("#F2C14E", "#8A5A00"),
)

STYLE = Template("""
QWidget { font-size:13px; color:$text; background:$window; selection-background-color:$selected; selection-color:$selected_text; }
QSplitter::handle { background:$splitter; }
QScrollBar { background:$track; }
QScrollBar:vertical { width:12px; }
QScrollBar:horizontal { height:12px; }
QScrollBar::handle { background:$handle; border-radius:4px; min-height:18px; min-width:18px; }
QScrollBar::handle:hover { background:$accent; }
QScrollBar::add-line, QScrollBar::sub-line { width:0; height:0; }
QScrollBar::add-page, QScrollBar::sub-page { background:transparent; }
QWidget:disabled { color:$weak; }
QWidget#panel, QWidget#bar, QWidget#row, QWidget#panel QLabel, QWidget#panel QCheckBox { background:$panel; }
QWidget#panel { border-radius:6px; }
QLabel { padding:2px; }
QLabel#title { color:$title; font-weight:600; }
QLabel#warning { color:$warning; }
QLabel#hint { color:$weak; font-size:11px; }
QFrame#popup { background:$panel; border:1px solid $accent; border-radius:4px; }
QFrame#popup QLabel, QFrame#popup QCheckBox { background:transparent; }
QTableView { background:$field; border:1px solid $off_edge; }
QTableView::item:selected { background:$selected; color:$selected_text; }
QHeaderView::section { background:$head; color:$weak; border:0; border-right:1px solid $line; border-bottom:1px solid $line; padding:2px 6px; }
QPushButton, QLineEdit, QPlainTextEdit, QTabBar::tab, QSpinBox, QDoubleSpinBox, QComboBox {
    background:$button; border:1px solid $button_edge; border-radius:4px; padding:4px 6px; }
QComboBox::drop-down { border:0; width:18px; }
QComboBox::down-arrow { image:url("$down"); width:12px; height:12px; }
QCheckBox::indicator { width:13px; height:13px; border:1px solid $check_edge; border-radius:2px; background:$field; }
QCheckBox::indicator:hover, QCheckBox::indicator:focus { border-color:$accent; }
QCheckBox::indicator:checked { background:$selected; image:url("$check"); }
QCheckBox::indicator:disabled { border-color:$off_text; }
QPushButton:hover, QMenu::item:selected, QMenuBar::item:selected { color:$text; background:$hover; }
QMenu::item:disabled { color:$off_text; }
QMenu::separator { height:1px; background:$button_edge; margin:4px 6px; }
QPushButton:checked, QTabBar::tab:selected { background:$checked; border-color:$accent; }
QPushButton#fold { padding:4px 0; background:$button; border-color:$button_edge; }
QPushButton#fold:hover { background:$hover; }
QPushButton:focus, QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus { border-color:$accent; }
QPushButton:disabled, QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {
    color:$off_text; background:$off; border-color:$off_edge; }
QListView, QListWidget, QTreeWidget { background:$field; border:1px solid $off_edge; }
QTreeWidget { alternate-background-color:$stripe; }
QListView::item, QTreeWidget::item { padding:3px; }
QListView::item:selected, QTreeWidget::item:selected { background:$selected; color:$selected_text; }
QStatusBar::item { border:0; }
QToolTip { background:$tip; color:$notice; border:1px solid $button_edge; }
QLabel#tips { background:$tip; color:$text; border:1px solid $accent; padding:5px 8px; font-size:12px; font-weight:normal; }
""")

current = DARK


def code(name):
    """用途の名前から、今の配色の色を #RRGGBB で返す。"""
    return COLORS[name][current == LIGHT]


def color(name):
    return QColor(code(name))


def style():
    """主画面と、主画面を持たないダイアログに設定するスタイル。"""
    images = {name: Path(__file__).with_name(file).as_posix() for name, file in (("check", "check.png"), ("down", f"down_{current}.png"))}
    return STYLE.substitute({name: code(name) for name in COLORS}, **images)


def restore():
    """選んである配色にする。選んでいなければ、Windows の設定に従う。どちらかわからなければ、暗くする。

    窓の枠や、スタイルを指定していない部品は Qt の配色に従うため、そちらも揃える。
    """
    global current
    hints, name = QApplication.styleHints(), settings.theme()
    if name:
        hints.setColorScheme(SCHEMES[name])
        current = name
    else:
        hints.unsetColorScheme()
        current = LIGHT if hints.colorScheme() == Qt.ColorScheme.Light else DARK
