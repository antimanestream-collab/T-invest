import json
import os

def patch_engine():
    engine_path = 'engine.py'
    
    if not os.path.exists(engine_path):
        print("Файл engine.py не найден. Создайте его сначала.")
        return
    
    with open(engine_path, 'r') as f:
        lines = f.readlines()
    
    # Ищем начало метода _load
    start_index = None
    for i, line in enumerate(lines):
        if 'def _load(self):' in line:
            start_index = i
            break
    
    if start_index is None:
        print("Метод _load не найден в engine.py")
        return
    
    # Вставляем новый код
    new_lines = [
        "    try:\n",
        "        with open('wallet.json', 'r') as f:\n",
        "            data = json.load(f)\n",
        "\n",
        "            # Обработка разных форматов данных\n",
        "            if isinstance(data, dict):\n",
        "                self.positions = [Position.from_dict(d) for d in data.get(\"positions\", [])]\n",
        "                self.balance = data.get(\"balance\", 1000000.0)\n",
        "            elif isinstance(data, list):\n",
        "                # Обрабатываем старый формат\n",
        "                self.positions = [Position.from_dict(d) for d in data]\n",
        "                self.balance = 1000000.0  # Устанавливаем баланс по умолчанию\n",
        "            else:\n",
        "                raise ValueError(\"Неверный формат данных в wallet.json\")\n",
        "\n",
        "    except (FileNotFoundError, json.JSONDecodeError, ValueError) as e:\n",
        "        print(f\"Ошибка загрузки кошелька: {str(e)}. Создаем новый.\")\n",
        "        self.positions = []\n",
        "        self.balance = 1000000.0\n"
    ]
    
    lines[start_index:start_index+1] = new_lines
    
    # Сохраняем изменения
    with open(engine_path, 'w') as f:
        f.writelines(lines)
    
    print("Исправление применено успешно!")

if __name__ == "__main__":
    patch_engine()
