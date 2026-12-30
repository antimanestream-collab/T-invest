# -*- coding: utf-8 -*-
"""fix_style.py — чинит блок STYLE в main.py.

Ошибка: TypeError: not enough arguments for format string (got 14)
Запуск: python fix_style.py   (лежать должен рядом с main.py)
"""
import ast
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(HERE, "main.py")

NEW_BLOCK = 'STYLE = f"""\nQWidget {{ background: {DARK_BG}; color: {TEXT}; font-size: 12px; }}\nQLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{\n    background: {PANEL_BG}; border: 1px solid {BORDER}; padding: 3px; color: {TEXT};\n}}\nQTabWidget::pane {{ border: 1px solid {BORDER}; }}\nQTabBar::tab {{ background: {PANEL_BG}; padding: 5px 14px; border: 1px solid {BORDER}; }}\nQTabBar::tab:selected {{ background: {BORDER}; color: #ffffff; }}\nQHeaderView::section {{ background: {PANEL_BG}; border: none; padding: 4px; }}\nQTableWidget {{ gridline-color: {BORDER}; }}\nQPushButton {{ padding: 6px 14px; border: 1px solid {BORDER}; }}\nQPushButton:hover {{ border-color: #555; }}\nQStatusBar {{ border-top: 1px solid {BORDER}; }}\nQToolBar {{ border-bottom: 1px solid {BORDER}; spacing: 4px; }}\nQListWidget, QTableWidget {{ background: {PANEL_BG}; }}\n"""\n'

def main():
    if not os.path.exists(PATH):
        print("НЕ НАЙДЕН main.py в папке:", HERE)
        print("Положи fix_style.py в ту же папку, где main.py, и запусти ещё раз.")
        return 1

    with open(PATH, encoding="utf-8") as f:
        src = f.read()

    marker_f = 'STYLE = f"""'
    if marker_f in src:
        print("Блок STYLE уже исправлен — ничего делать не нужно.")
        return 0

    marker = 'STYLE = """'
    i = src.find(marker)
    if i == -1:
        print("Не нашёл начало блока STYLE. Пришли main.py — разберёмся вручную.")
        return 1

    j = src.find('"""', i + len(marker))
    if j == -1:
        print("Не нашёл конец строкового литерала блока STYLE.")
        return 1

    k = src.find(")", j)
    if k == -1:
        print("Не нашёл конец кортежа аргументов после блока STYLE.")
        return 1

    backup = PATH + ".bak"
    shutil.copy2(PATH, backup)

    new_src = src[:i] + NEW_BLOCK + src[k + 1:]

    try:
        ast.parse(new_src)
    except SyntaxError as e:
        print("После правки файл не компилируется:", e)
        print("Восстанавливаю из резервной копии:", backup)
        shutil.copy2(backup, PATH)
        return 1

    with open(PATH, "w", encoding="utf-8") as f:
        f.write(new_src)

    print("ГОТОВО: блок STYLE исправлен.")
    print("Резервная копия старого файла:", backup)
    print("Теперь запускай: python main.py")
    return 0

if __name__ == "__main__":
    sys.exit(main())
