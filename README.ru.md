<div align="center">

# 🏁 StintApp

**Таймер стинтов и табло Pit Wall для командных гонок в Assetto Corsa**

[English](README.md) · [Русский](README.ru.md)

[![Release](https://img.shields.io/github/v/release/Borrr1s/StintApp?style=flat-square)](https://github.com/Borrr1s/StintApp/releases/latest)
![Platform](https://img.shields.io/badge/platform-Windows-blue?style=flat-square)
![Python](https://img.shields.io/badge/python-3.x-yellow?style=flat-square)

</div>

StintApp отслеживает стинты, пит-стопы и штрафы каждой команды в гонке Assetto Corsa и выводит их на живое веб-табло (**Pit Wall**): его можно открыть в браузере или добавить в OBS как оверлей для трансляции.

## ✨ Возможности

- **Живое табло Pit Wall** на `http://localhost:8765/` — карточка на команду: текущий стинт, время на трассе и в пит-лейне, прогресс обязательных остановок.
- **Два режима гонки** — по времени и по кругам (или автоматически по сессии).
- **Правила** — диапазон длины стинта, окно пит-стопа, число обязательных остановок, норматив пит-лейна и допуск; штрафы (+15 с / +30 с) считаются автоматически.
- **Источники данных** — shared memory AC (локальный/онлайн клиент) или UDP-плагин выделенного сервера; Lua-приложение CSP `StintHUD` передаёт полный состав машин.
- **Для трансляции** — страницу можно открыть с любого ПК в сети или добавить в OBS как источник-браузер.
- **Запуск без установки** — портативная сборка со своим Python.

## 🚀 Быстрый старт

Скачайте из [**последнего релиза**](https://github.com/Borrr1s/StintApp/releases/latest):

| Файл | Для чего |
|---|---|
| `StintAPPv3-Portable.zip` | Запуск на любом ПК без установки. Табло + таймер. |
| `StintAPPv3-Setup.exe` | Полная установка в Assetto Corsa: HUD, автозапуск, мост. |

### Портативный запуск (любой ПК)

1. Распакуйте `StintAPPv3-Portable.zip`.
2. Запустите `StintAPP\START.bat` и не закрывайте окно. Откроется `http://localhost:8765/`; в окне также виден адрес для других ПК / OBS.
3. Скопируйте `StintAPP\StintHUD` в `<папка Assetto Corsa>\apps\lua\StintHUD`.
4. В Content Manager включите **Custom Shaders Patch** и Lua-приложения; в игре включите приложение **StintHUD**.
5. Зайдите в гонку. На `http://localhost:8765/health` должно быть `"source": "client"`.

> **Не** запускайте `START.bat` вместе с установленным автозапуском — мост уже работает. `--demo` нужен только чтобы посмотреть интерфейс без игры.

### Установщик

Запустите `StintAPPv3-Setup.exe`, выберите папку Assetto Corsa и нажмите **Установить**. Устанавливаются мост, Pit Wall, StintHUD и автозапуск; делаются резервные копии, кнопка «Удалить» их восстанавливает.

## 🧩 Как это работает

```
Assetto Corsa ──shared memory──▶ ac_bridge.py ──HTTP──▶ Pit Wall (браузер / OBS)
CSP StintHUD  ──roster (POST)──▶      ▲
Dedicated server ──UDP-плагин─────────┘
```

## 🛠 Сборка из исходников

```powershell
python -m unittest                 # тесты
powershell -ExecutionPolicy Bypass -File build_portable.ps1   # портативный zip
powershell -ExecutionPolicy Bypass -File build_installer.ps1  # установщик (.exe)
```

Подробности: [docs/DETAILS.ru.md](docs/DETAILS.ru.md).

## ⚠️ Статус

Версия 3 в активной разработке. Исправление таймера для онлайн-гонок (время в миллисекундах) проверено тестами, но ещё не в реальной онлайн-гонке. Issues и отзывы приветствуются.

��� ������ ��������� `BUILD.bat` � ��������� �������� � `dist\`.
