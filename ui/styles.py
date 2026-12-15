"""
ورقة التنسيق (QSS) للبرنامج.
"""


STYLE = """
QMainWindow, QWidget, QDialog { background-color:#F7F6F3; color:#1C1C1A;
    font-family:'Segoe UI',Tahoma,Arial; font-size:14px; }
QLineEdit, QComboBox, QSpinBox, QDateEdit, QPlainTextEdit {
    background:#FFFFFF; border:1px solid #D3D1C7; border-radius:6px; padding:5px 10px; min-height:26px;
    text-align:right; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDateEdit:focus, QPlainTextEdit:focus {
    border:1.5px solid #534AB7; }
QComboBox::drop-down, QDateEdit::drop-down { border:none; padding-right:8px; }
QLabel { background:transparent; text-align:right; }
QPushButton { background:#FFFFFF; border:1px solid #C8C6BC; border-radius:6px;
    padding:6px 16px; min-height:28px; color:#3C3A36; }
QPushButton:hover { background:#F0EFE9; border-color:#A8A7A0; }
QPushButton:disabled { color:#A8A7A0; background:#F1EFE8; }
QPushButton#primary { background:#534AB7; color:#FFFFFF; border:none; font-weight:bold;
    font-size:14px; min-height:36px; padding:6px 22px; border-radius:8px; }
QPushButton#primary:hover { background:#4840A0; }
QPushButton#danger { color:#A32D2D; border:1px solid #F09595; }
QPushButton#danger:hover { background:#FCEBEB; }
QTableWidget { background:#FFFFFF; border:1px solid #E0DED7; border-radius:10px;
    gridline-color:#F4F2EC; alternate-background-color:#FBFAF7;
    selection-background-color:#E4E1FA; selection-color:#1C1C1A; }
QTableWidget::item { padding:6px 10px; }
QHeaderView::section { background:#FBFAF7; color:#5F5E5A; border:none;
    border-bottom:1px solid #D3D1C7; border-right:1px solid #EFEDE6;
    padding:9px 10px; font-weight:bold; font-size:12px; }
QHeaderView::section:hover { background:#F1EFE8; }
QLabel#gridEmpty { background:transparent; color:#A8A7A0; font-size:15px; }
QLabel#toast { background:#26215C; color:#FFFFFF; border:1px solid #4840A0;
    border-radius:10px; padding:10px 18px; font-size:13px; font-weight:bold; }
QLabel#diskWarning { background:#FFF3CD; color:#7A4A00; border:1px solid #F5C76A;
    border-radius:8px; padding:7px 12px; font-size:12px; font-weight:bold; }
QLabel#diskCritical { background:#FCEBEB; color:#A32D2D; border:1px solid #F09595;
    border-radius:8px; padding:7px 12px; font-size:12px; font-weight:bold; }
QLabel#dropHint { background:rgba(83,74,183,0.92); color:#FFFFFF;
    border:2px dashed #FFFFFF; border-radius:14px; padding:24px;
    font-size:17px; font-weight:bold; }
QTabBar::tab { padding:10px 18px; background:transparent; color:#5F5E5A;
    border-bottom:3px solid transparent; }
QTabBar::tab:selected { color:#3C3489; border-bottom:3px solid #534AB7; font-weight:bold; }
QTabBar::tab:hover { background:#EEEDFE; }
QListWidget { background:#FFFFFF; border:1px solid #E0DED7; border-radius:8px; }
QListWidget::item { border:2px solid transparent; border-radius:4px; padding:2px; color:#5F5E5A; }
QListWidget::item:selected { border:2px solid #534AB7; background:#EEEDFE; color:#1C1C1A; }
QScrollArea { border:1px solid #E0DED7; border-radius:8px; background:#F1EFE8; }
QFrame#panel { background:#FFFFFF; border:1px solid #E0DED7; border-radius:10px; }
QFrame#bar { background:#FFFFFF; border-bottom:1px solid #E0DED7; }
QLabel#title { font-size:22px; font-weight:bold; color:#26215C; }
QLabel#sub { font-size:12px; color:#5F5E5A; }
QLabel#key { color:#5F5E5A; }
QLabel#preview { background:#F1EFE8; border-radius:6px; color:#888780; }
QLabel#stat { background:#FFFFFF; border:1px solid #E0DED7; border-radius:8px;
    padding:12px; font-size:14px; }
QStatusBar { background:#F1EFE8; color:#5F5E5A; border-top:1px solid #D3D1C7; }
QProgressBar { border:none; background:#F1EFE8; border-radius:4px; max-height:10px; }
QProgressBar::chunk { background:#534AB7; border-radius:4px; }
QFrame#childbar { background:#FBFAF7; border-bottom:1px solid #E0DED7; }
QTabBar#childTabs::tab { padding:7px 16px; margin:4px 2px; min-width:96px; background:#EEEDFE;
    color:#3C3489; border:1px solid #D9D6F6; border-radius:7px; }
QTabBar#childTabs::tab:selected { background:#534AB7; color:#FFFFFF;
    border-color:#534AB7; font-weight:bold; }
QTabBar#childTabs::tab:hover { background:#D9D6F6; }
QTabWidget#sideTabs::pane { border:1px solid #E0DED7; border-radius:8px;
    background:#FFFFFF; top:-1px; }
QTabWidget#sideTabs QTabBar::tab { padding:8px 16px; min-width:88px; background:#F1EFE8;
    color:#5F5E5A; border:1px solid #E0DED7; border-bottom:none;
    border-top-left-radius:7px; border-top-right-radius:7px; }
QTabWidget#sideTabs QTabBar::tab:selected { background:#FFFFFF; color:#3C3489;
    font-weight:bold; }
QPushButton#iconBtn, QPushButton#iconDanger { padding:0; min-width:26px;
    max-width:26px; min-height:26px; max-height:26px; font-size:14px;
    border-radius:6px; }
QPushButton#iconDanger { color:#A32D2D; border:1px solid #F09595; }
QPushButton#iconDanger:hover { background:#FCEBEB; }
QLabel#chip { background:#EEEDFE; color:#26215C; border:1px solid #D9D6F6;
    border-radius:7px; padding:7px 4px; font-weight:bold; }
QFrame#sidePanel { background:#FFFFFF; border:none; border-right:1px solid #D3D1C7;
    border-radius:0; }
QToolButton#navCategory, QToolButton#navPage { background:transparent; border:none;
    border-radius:8px; padding:4px 5px; color:#3C3A36; font-size:11px; }
QToolButton#navCategory:hover, QToolButton#navPage:hover { background:#F0EFE9; }
QToolButton#navCategory:checked, QToolButton#navPage:checked {
    background:#EEEDFE; color:#26215C; font-weight:bold; }
QToolButton#navPage { min-width:64px; font-size:11px; padding:3px 2px; }
QDialog#filterPopup { background:#FFFFFF; border:1px solid #C8C6BC;
    border-radius:10px; }
QLabel#filterTitle { font-size:15px; font-weight:bold; color:#26215C; }
QLabel#filterCount { color:#5F5E5A; font-size:12px; }
QListWidget#filterList { border:1px solid #E0DED7; border-radius:8px;
    background:#FFFFFF; outline:none; }
QListWidget#filterList::item { padding:7px 9px; border-bottom:1px solid #F1EFE8;
    color:#1C1C1A; }
QListWidget#filterList::item:hover { background:#F7F6F3; }
QListWidget#filterList::item:selected { background:#EEEDFE; color:#26215C; }
QPushButton#filterClear { border:none; background:transparent; color:#534AB7;
    padding:6px 8px; }
QPushButton#filterClear:hover { background:#EEEDFE; }

QFrame#settingsHero { background:#FFFFFF; border:1px solid #E0DED7; border-radius:10px; }
QLabel#settingsHeroTitle { color:#26215C; font-size:22px; font-weight:bold; background:transparent; }
QLabel#settingsHeroSub { color:#5F5E5A; font-size:13px; background:transparent; }
QFrame#heroStat { background:#EEEDFE; border:1px solid #D9D6F6;
    border-radius:8px; }
QLabel#heroStatValue { color:#26215C; font-size:18px; font-weight:bold; background:transparent; }
QLabel#heroStatCaption { color:#5F5E5A; font-size:11px; background:transparent; }
QFrame#settingsNav { background:#FFFFFF; border:1px solid #E0DED7; border-radius:10px; }
QLabel#navHeading { color:#888780; font-size:11px; font-weight:bold; background:transparent;
    padding:2px 8px; }
QPushButton#settingsNav { background:transparent; border:none; border-radius:10px;
    padding:8px 10px; min-height:38px; text-align:right; color:#3C3A36; font-size:13px; }
QPushButton#settingsNav:hover { background:#F0EFE9; }
QPushButton#settingsNav:checked { background:#EEEDFE; color:#26215C; font-weight:bold; }
QFrame#searchBox { background:#FFFFFF; border:1px solid #E0DED7; border-radius:8px; }
QLineEdit#settingsSearch, QLineEdit#settingsSearch:focus {
    border:none; background:transparent; min-height:22px; padding:2px 4px; }
QScrollArea#settingsScroll { border:none; background:transparent; }
QFrame#settingsCard, QFrame#pathCard { background:#FFFFFF; border:1px solid #E0DED7; border-radius:10px; }
QLabel#sectionTitle { font-size:16px; font-weight:bold; color:#26215C; background:transparent; }
QLabel#rowTitle { font-size:14px; color:#1C1C1A; background:transparent; }
QLabel#rowHint { font-size:12px; color:#888780; background:transparent; }
QLabel#pathValue { font-size:12px; color:#1C1C1A; background:#F7F6F3; border-radius:8px;
    padding:8px 10px; }
QFrame#settingRow { background:transparent; border:none; border-bottom:1px solid #F1EFE8; }
QFrame#settingRowLast { background:transparent; border:none; }
QFrame#segment { background:#F1EFE8; border:none; border-radius:10px; }
QPushButton#segmentBtn { background:transparent; border:none; border-radius:8px;
    padding:4px 12px; min-height:26px; color:#5F5E5A; }
QPushButton#segmentBtn:hover { background:#FBFAF7; }
QPushButton#segmentBtn:checked { background:#534AB7; color:#FFFFFF; font-weight:bold; }
QFrame#themeOff, QFrame#themeOn { background:#FFFFFF; border-radius:12px; }
QFrame#themeOff { border:1px solid #E0DED7; }
QFrame#themeOn { border:2px solid #534AB7; background:#EEEDFE; }
QLabel#themeCaption { font-size:12px; color:#3C3A36; background:transparent; }
QLabel#settingsNotice { background:#EEEDFE; color:#3C3489; border:1px solid #D9D6F6;
    border-radius:10px; padding:8px 12px; }
QLabel#settingsEmpty { color:#888780; font-size:14px; background:transparent; padding:28px; }
"""
